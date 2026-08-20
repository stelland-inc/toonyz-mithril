"""Per-provider health metrics — health monitoring phase 4 (#787).

`app/providers/registry.py.get_provider()` returns every VideoProvider
wrapped in `ProviderMetricsProxy` — one wrapper, every provider, no handler
changes (the "registry wrapper" option from the issue). Confirmed against
`app/core/retry.py`: `with_retry()` is never called anywhere in this repo,
so there is no internal retry loop inside a single wrapped call that could
be double-counted. Job-level retries (`retry_failed_job`, triggered from
`_handle_error` in `app/workers/handlers/video_generation.py`) re-run the
whole handler as a brand-new Taskiq task, which legitimately calls
`submit_job` again — that is a distinct wire request to the provider and is
correctly counted as its own attempt, not a duplicate of the first.

Two kinds of record, both Redis hourly buckets like `health_metrics.py`:

* Per-call (`record_provider_call`) — one per `submit_job`/`check_status`/
  `download_video` invocation. Feeds request-latency p50/p95 and a raw
  success/fail count per call kind. This is what answers "is the provider's
  API itself slow or erroring," independent of whether the video ever
  finishes.
* Per-attempt (`record_provider_attempt`) — one per submit-to-terminal
  sequence: a single job's one provider generation attempt, before any
  job-level retry. This is "success rate" and "error breakdown by
  ErrorCode" at the provider level. Resolved at whichever of these happens
  first, tracked via a monotonic clock stashed on the job's ContextVar
  (`app.observability.current_job_context`, already carried per-task by
  `bind_job_context`) so no Redis round trip is needed to correlate submit
  with its eventual outcome:
    - `submit_job` raises                -> failure, error from the exception
    - `check_status` returns "completed" -> success, submit-to-complete latency
    - `check_status` returns "failed"    -> failure, PROVIDER_ERROR
    - `check_status` raises              -> failure, error from the exception
  `download_video` failures are NOT attributed to the attempt outcome: by
  the time it runs, the provider has already reported "completed" — a
  failure fetching the artifact is our infrastructure, not the provider's
  generation success. It still gets its own per-call latency/success
  record under kind="download".

Poll timeouts (`_stage_poll`'s own max-attempts loop in the handler, not a
provider response) never happen because `check_status` returns an
unresolved status — no attempt outcome is recorded for that edge case. This
is a documented gap, not a routing bug: the phase 1 job-level metric already
tags that failure as `error_code=timeout` at the job level.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from app.observability import current_job_context
from app.services.health_metrics import (
    _DURATION_SAMPLE_CAP,
    _RETENTION_SECONDS,
    _buckets_for_range,
    _get_redis,
    _hour_bucket,
    _percentile,
)

if TYPE_CHECKING:
    from app.models.provider import VideoStatusResult, VideoSubmitResult
    from app.providers.base import VideoProvider

logger = logging.getLogger(__name__)

CALL_KINDS = ("submit", "poll", "download")

_ATTEMPT_CLOCK_KEY = "provider_attempt_submit_monotonic"


def _call_counter_key(bucket: str) -> str:
    return f"mithril:health:{bucket}:provider_call_count"


def _call_latency_key(bucket: str, provider_id: str, kind: str) -> str:
    return f"mithril:health:{bucket}:provider_call_latency:{provider_id}:{kind}"


def _attempt_counter_key(bucket: str) -> str:
    return f"mithril:health:{bucket}:provider_attempt_count"


def _attempt_error_key(bucket: str) -> str:
    return f"mithril:health:{bucket}:provider_attempt_error"


def _attempt_latency_key(bucket: str, provider_id: str) -> str:
    return f"mithril:health:{bucket}:provider_attempt_latency:{provider_id}"


# ---------------------------------------------------------------------------
# Attempt-clock stash — task-local via job_context_var, no Redis round trip
# ---------------------------------------------------------------------------


def _mark_attempt_start() -> None:
    ctx = current_job_context()
    if ctx is not None:
        ctx[_ATTEMPT_CLOCK_KEY] = time.monotonic()


def _attempt_elapsed_seconds() -> float | None:
    ctx = current_job_context()
    if ctx is None:
        return None
    start = ctx.get(_ATTEMPT_CLOCK_KEY)
    return None if start is None else max(0.0, time.monotonic() - start)


def _clear_attempt_start() -> None:
    ctx = current_job_context()
    if ctx is not None:
        ctx.pop(_ATTEMPT_CLOCK_KEY, None)


# ---------------------------------------------------------------------------
# Write side
# ---------------------------------------------------------------------------


async def record_provider_call(
    provider_id: str,
    kind: str,
    *,
    success: bool,
    latency_seconds: float,
) -> None:
    """Record one submit_job/check_status/download_video invocation.

    Best-effort: a Redis hiccup must never fail the provider call it rides
    along with.
    """
    bucket = _hour_bucket()
    status = "success" if success else "failure"
    try:
        r = _get_redis()
        pipe = r.pipeline(transaction=False)

        pipe.hincrby(_call_counter_key(bucket), f"{provider_id}:{kind}:{status}", 1)
        pipe.expire(_call_counter_key(bucket), _RETENTION_SECONDS)

        lat_key = _call_latency_key(bucket, provider_id, kind)
        pipe.lpush(lat_key, latency_seconds)
        pipe.ltrim(lat_key, 0, _DURATION_SAMPLE_CAP - 1)
        pipe.expire(lat_key, _RETENTION_SECONDS)

        await pipe.execute()
    except Exception:
        logger.warning("[provider-metrics] failed to record provider call", exc_info=True)


async def record_provider_attempt(
    provider_id: str,
    *,
    success: bool,
    error_code: str | None = None,
    submit_to_complete_seconds: float | None = None,
) -> None:
    """Record one submit-to-terminal provider generation attempt."""
    bucket = _hour_bucket()
    status = "success" if success else "failure"
    try:
        r = _get_redis()
        pipe = r.pipeline(transaction=False)

        pipe.hincrby(_attempt_counter_key(bucket), f"{provider_id}:{status}", 1)
        pipe.expire(_attempt_counter_key(bucket), _RETENTION_SECONDS)

        if not success and error_code:
            pipe.hincrby(_attempt_error_key(bucket), f"{provider_id}:{error_code}", 1)
            pipe.expire(_attempt_error_key(bucket), _RETENTION_SECONDS)

        if submit_to_complete_seconds is not None:
            key = _attempt_latency_key(bucket, provider_id)
            pipe.lpush(key, submit_to_complete_seconds)
            pipe.ltrim(key, 0, _DURATION_SAMPLE_CAP - 1)
            pipe.expire(key, _RETENTION_SECONDS)

        await pipe.execute()
    except Exception:
        logger.warning("[provider-metrics] failed to record provider attempt", exc_info=True)


# ---------------------------------------------------------------------------
# Proxy — wraps every VideoProvider returned by the registry
# ---------------------------------------------------------------------------


class ProviderMetricsProxy:
    """Transparent VideoProvider wrapper that times and counts every call.

    Not a VideoProvider subclass — `__getattr__` forwards everything not
    explicitly instrumented (`id`, `name`, `get_constraints`,
    `validate_request`, `map_duration`, ...) straight to the wrapped
    instance. The handler only ever calls methods on whatever
    `get_provider` returns, never `isinstance`-checks it, so no ABC
    registration is needed.
    """

    def __init__(self, inner: VideoProvider) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def submit_job(self, request: Any, api_key: str) -> VideoSubmitResult:
        start = time.monotonic()
        try:
            result = await self._inner.submit_job(request, api_key)
        except Exception as exc:
            await self._record_failure("submit", start, exc)
            raise
        else:
            await record_provider_call(
                self._inner.id, "submit", success=True, latency_seconds=time.monotonic() - start
            )
            _mark_attempt_start()
            return result

    async def check_status(self, job_id: str, api_key: str) -> VideoStatusResult:
        start = time.monotonic()
        try:
            result = await self._inner.check_status(job_id, api_key)
        except Exception as exc:
            await self._record_failure("poll", start, exc)
            raise

        await record_provider_call(
            self._inner.id, "poll", success=True, latency_seconds=time.monotonic() - start
        )

        if result.status == "completed":
            await record_provider_attempt(
                self._inner.id,
                success=True,
                submit_to_complete_seconds=_attempt_elapsed_seconds(),
            )
            _clear_attempt_start()
        elif result.status == "failed":
            await record_provider_attempt(self._inner.id, success=False, error_code="provider_error")
            _clear_attempt_start()

        return result

    async def download_video(self, job_id: str, api_key: str) -> bytes:
        start = time.monotonic()
        try:
            result = await self._inner.download_video(job_id, api_key)
        except Exception as exc:
            from app.core.errors import classify_exception

            error_code = classify_exception(exc).code.value
            await record_provider_call(
                self._inner.id, "download", success=False, latency_seconds=time.monotonic() - start
            )
            logger.warning(
                f"[provider-metrics] {self._inner.id} download failed ({error_code}), "
                "not attributed to attempt outcome"
            )
            raise
        else:
            await record_provider_call(
                self._inner.id, "download", success=True, latency_seconds=time.monotonic() - start
            )
            return result

    async def _record_failure(self, kind: str, start: float, exc: Exception) -> None:
        from app.core.errors import classify_exception

        error_code = classify_exception(exc).code.value
        await record_provider_call(
            self._inner.id, kind, success=False, latency_seconds=time.monotonic() - start
        )
        await record_provider_attempt(self._inner.id, success=False, error_code=error_code)
        _clear_attempt_start()


# ---------------------------------------------------------------------------
# Read side — /monitoring/provider-metrics
# ---------------------------------------------------------------------------


async def get_provider_metrics(minutes: int) -> dict[str, dict[str, Any]]:
    """Per-provider rollup: attempt success rate, error breakdown, and
    request/submit-to-complete latency percentiles, over the window.
    """
    buckets = _buckets_for_range(minutes)
    r = _get_redis()

    pipe = r.pipeline(transaction=False)
    for bucket in buckets:
        pipe.hgetall(_attempt_counter_key(bucket))
    for bucket in buckets:
        pipe.hgetall(_attempt_error_key(bucket))
    for bucket in buckets:
        pipe.hgetall(_call_counter_key(bucket))
    results = await pipe.execute()

    n = len(buckets)
    attempt_maps, error_maps, call_maps = results[:n], results[n : 2 * n], results[2 * n : 3 * n]

    attempt_totals: dict[str, dict[str, int]] = {}
    for field_map in attempt_maps:
        for field, value in field_map.items():
            provider_id, status = field.rsplit(":", 1)
            attempt_totals.setdefault(provider_id, {}).setdefault(status, 0)
            attempt_totals[provider_id][status] += int(value)

    error_totals: dict[str, dict[str, int]] = {}
    for field_map in error_maps:
        for field, value in field_map.items():
            provider_id, error_code = field.rsplit(":", 1)
            error_totals.setdefault(provider_id, {}).setdefault(error_code, 0)
            error_totals[provider_id][error_code] += int(value)

    call_totals: dict[str, dict[str, int]] = {}
    for field_map in call_maps:
        for field, value in field_map.items():
            provider_id, kind, status = field.split(":")
            key = f"{provider_id}:{kind}"
            call_totals.setdefault(key, {}).setdefault(status, 0)
            call_totals[key][status] += int(value)

    provider_ids = sorted(attempt_totals.keys())

    # Fetch attempt (submit-to-complete) and per-kind call latencies in one pipeline.
    latency_pipe = r.pipeline(transaction=False)
    for provider_id in provider_ids:
        for bucket in buckets:
            latency_pipe.lrange(_attempt_latency_key(bucket, provider_id), 0, -1)
        for kind in CALL_KINDS:
            for bucket in buckets:
                latency_pipe.lrange(_call_latency_key(bucket, provider_id, kind), 0, -1)
    latency_results = await latency_pipe.execute() if provider_ids else []

    per_provider: dict[str, dict[str, Any]] = {}
    idx = 0
    for provider_id in provider_ids:
        attempt_lists = latency_results[idx : idx + n]
        idx += n
        attempt_samples = [float(v) for lst in attempt_lists for v in lst]

        call_latency: dict[str, Any] = {}
        for kind in CALL_KINDS:
            kind_lists = latency_results[idx : idx + n]
            idx += n
            samples = [float(v) for lst in kind_lists for v in lst]
            key = f"{provider_id}:{kind}"
            counts = call_totals.get(key, {})
            call_latency[kind] = {
                "count": counts.get("success", 0) + counts.get("failure", 0),
                "success": counts.get("success", 0),
                "failure": counts.get("failure", 0),
                "p50_seconds": _percentile(samples, 50),
                "p95_seconds": _percentile(samples, 95),
            }

        counts = attempt_totals[provider_id]
        success = counts.get("success", 0)
        failure = counts.get("failure", 0)
        resolved = success + failure

        per_provider[provider_id] = {
            "submit_count": resolved,
            "success_count": success,
            "failure_count": failure,
            "success_rate": (success / resolved) if resolved else None,
            "errors": error_totals.get(provider_id, {}),
            "submit_to_complete_p50_seconds": _percentile(attempt_samples, 50),
            "submit_to_complete_p95_seconds": _percentile(attempt_samples, 95),
            "calls": call_latency,
        }

    return per_provider
