"""Job health metrics — Redis, phase 1 of the health monitoring epic (#784/#788).

Emitted from the single terminal-write choke point, `JobQueueService.update_job_status`
(`app/services/firestore.py`). Reads job_type/provider_id/queue-wait/processing-start off
`app.observability.current_job_context()` (populated by `bind_job_context` in every handler)
instead of a Firestore read per terminal write.

Redis, not Firestore: this is high-frequency, low-value-per-point telemetry — counters and
duration samples, not durable history. ~7 day retention via key TTL. If longer retention is
wanted later, ship the hourly buckets outward (e.g. to Cloud Monitoring) rather than swapping
the store.

Read side (`get_job_metrics`, #785) rolls the hourly buckets a range spans back up
into per-job_type completed/failed/cancelled counts, failure rate, and queue-wait /
processing percentiles, plus the global queue depth (live `LLEN`) and DLQ size
(latest stored sample). No Firestore scan — the one Firestore call in this module's
orbit is `JobQueueService.get_oldest_pending_job_age_seconds`, a single capped
equality query the route calls alongside this.
"""

from __future__ import annotations

import logging
import math
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import redis.asyncio as aioredis

from app.config import get_settings

logger = logging.getLogger(__name__)

_RETENTION_SECONDS = 7 * 24 * 3600  # 7 days

# Capped sample list per (job_type, duration_kind) bucket. Enough for p50/p90/p99
# without an unbounded LPUSH.
_DURATION_SAMPLE_CAP = 500

# DLQ size costs one Firestore aggregate-count read. Sampled, not on every
# terminal write, so it stays negligible next to the read budget this epic
# exists to protect (see #784's "no extra Firestore reads" acceptance bar).
_DLQ_SAMPLE_RATE = 0.05

_redis_pool: aioredis.Redis | None = None


def _get_redis() -> aioredis.Redis:
    global _redis_pool
    if _redis_pool is None:
        settings = get_settings()
        _redis_pool = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _redis_pool


def _hour_bucket() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d%H")


def _counter_key(bucket: str) -> str:
    return f"mithril:health:{bucket}:status_count"


def _provider_counter_key(bucket: str) -> str:
    return f"mithril:health:{bucket}:provider_status_count"


def _error_key(bucket: str) -> str:
    return f"mithril:health:{bucket}:error_count"


def _duration_key(bucket: str, job_type: str, kind: str) -> str:
    return f"mithril:health:{bucket}:duration:{job_type}:{kind}"


def _depth_key(bucket: str) -> str:
    return f"mithril:health:{bucket}:depth"


def _dlq_key(bucket: str) -> str:
    return f"mithril:health:{bucket}:dlq_size"


async def record_terminal_job(
    *,
    job_type: str | None,
    status: str,
    error_code: str | None,
    queue_wait_seconds: float | None,
    processing_seconds: float | None,
    provider_id: str | None = None,
) -> None:
    """Record one terminal job status change (completed/failed/cancelled).

    Best-effort: a Redis hiccup must never fail the job status write it rides
    along with, so every call is wrapped and logged, never raised.
    """
    job_type = job_type or "unknown"
    bucket = _hour_bucket()

    try:
        r = _get_redis()
        pipe = r.pipeline(transaction=False)

        pipe.hincrby(_counter_key(bucket), f"{job_type}:{status}", 1)
        pipe.expire(_counter_key(bucket), _RETENTION_SECONDS)

        if provider_id:
            pipe.hincrby(_provider_counter_key(bucket), f"{provider_id}:{status}", 1)
            pipe.expire(_provider_counter_key(bucket), _RETENTION_SECONDS)

        if error_code:
            pipe.hincrby(_error_key(bucket), f"{job_type}:{error_code}", 1)
            pipe.expire(_error_key(bucket), _RETENTION_SECONDS)

        if queue_wait_seconds is not None:
            key = _duration_key(bucket, job_type, "queue_wait")
            pipe.lpush(key, queue_wait_seconds)
            pipe.ltrim(key, 0, _DURATION_SAMPLE_CAP - 1)
            pipe.expire(key, _RETENTION_SECONDS)

        if processing_seconds is not None:
            key = _duration_key(bucket, job_type, "processing")
            pipe.lpush(key, processing_seconds)
            pipe.ltrim(key, 0, _DURATION_SAMPLE_CAP - 1)
            pipe.expire(key, _RETENTION_SECONDS)

        await pipe.execute()
    except Exception:
        logger.warning("[health-metrics] failed to record terminal job", exc_info=True)


async def sample_queue_depth() -> None:
    """Snapshot queue depth (free, Redis LLEN) and, occasionally, DLQ size.

    DLQ size needs a Firestore aggregate-count read, so it's sampled at
    `_DLQ_SAMPLE_RATE` rather than on every terminal write.
    """
    bucket = _hour_bucket()
    try:
        r = _get_redis()
        queue_depth = await r.llen("mithril_jobs")

        pipe = r.pipeline(transaction=False)
        pipe.lpush(_depth_key(bucket), queue_depth)
        pipe.ltrim(_depth_key(bucket), 0, _DURATION_SAMPLE_CAP - 1)
        pipe.expire(_depth_key(bucket), _RETENTION_SECONDS)
        await pipe.execute()

        if random.random() < _DLQ_SAMPLE_RATE:
            from app.services.firestore import get_job_queue_service

            service = get_job_queue_service()
            agg = await service.db.collection(service.DLQ_COLLECTION).count().get()
            dlq_size = agg[0][0].value if agg and agg[0] else 0

            pipe = r.pipeline(transaction=False)
            dlq_key = _dlq_key(bucket)
            pipe.lpush(dlq_key, dlq_size)
            pipe.ltrim(dlq_key, 0, _DURATION_SAMPLE_CAP - 1)
            pipe.expire(dlq_key, _RETENTION_SECONDS)
            await pipe.execute()
    except Exception:
        logger.warning("[health-metrics] failed to sample queue depth", exc_info=True)


def monotonic_seconds_since(start: float | None) -> float | None:
    """`time.monotonic()` elapsed since `start`, or None if `start` is unset."""
    if start is None:
        return None
    return max(0.0, time.monotonic() - start)


# ---------------------------------------------------------------------------
# Read side (#785) — /monitoring/job-metrics
# ---------------------------------------------------------------------------

# DLQ size is sampled at 5%, so a bucket right at the edge of the requested
# range may have no sample. Look back further than the range to find the
# freshest one — this is the one query that intentionally ignores `range`.
_DLQ_LOOKBACK_HOURS = 48


def _buckets_for_range(minutes: int) -> list[str]:
    """Hour buckets from `minutes` ago through now, oldest first."""
    now = datetime.now(timezone.utc)
    start = now - timedelta(minutes=minutes)
    cur = start.replace(minute=0, second=0, microsecond=0)
    buckets = []
    while cur <= now:
        buckets.append(cur.strftime("%Y%m%d%H"))
        cur += timedelta(hours=1)
    return buckets


def _percentile(samples: list[float], p: float) -> float | None:
    """Nearest-rank percentile. None on an empty sample set."""
    if not samples:
        return None
    ordered = sorted(samples)
    idx = max(0, min(len(ordered) - 1, math.ceil(p / 100 * len(ordered)) - 1))
    return ordered[idx]


async def _latest_dlq_size(r: aioredis.Redis) -> int | None:
    now = datetime.now(timezone.utc)
    buckets = [
        (now - timedelta(hours=i)).strftime("%Y%m%d%H") for i in range(_DLQ_LOOKBACK_HOURS)
    ]
    pipe = r.pipeline(transaction=False)
    for bucket in buckets:
        pipe.lindex(_dlq_key(bucket), 0)
    results = await pipe.execute()
    for value in results:
        if value is not None:
            return int(value)
    return None


async def get_job_metrics(range_key: str, minutes: int) -> dict[str, Any]:
    """Roll up the hourly buckets a range spans into per-job_type stats + globals.

    Reads only — the counters and duration samples `record_terminal_job` already
    wrote. No Firestore call in here; `queue_depth` is a live Redis `LLEN`
    (effectively free) and `dlq_size` is the freshest stored sample rather than
    a fresh aggregate-count read.
    """
    buckets = _buckets_for_range(minutes)
    r = _get_redis()

    count_pipe = r.pipeline(transaction=False)
    for bucket in buckets:
        count_pipe.hgetall(_counter_key(bucket))
    for bucket in buckets:
        count_pipe.hgetall(_error_key(bucket))
    count_results = await count_pipe.execute()
    counter_maps = count_results[: len(buckets)]
    error_maps = count_results[len(buckets) :]

    status_totals: dict[str, dict[str, int]] = {}
    for field_map in counter_maps:
        for field, value in field_map.items():
            job_type, status = field.rsplit(":", 1)
            status_totals.setdefault(job_type, {}).setdefault(status, 0)
            status_totals[job_type][status] += int(value)

    error_totals: dict[str, dict[str, int]] = {}
    for field_map in error_maps:
        for field, value in field_map.items():
            job_type, error_code = field.rsplit(":", 1)
            error_totals.setdefault(job_type, {}).setdefault(error_code, 0)
            error_totals[job_type][error_code] += int(value)

    job_types = sorted(status_totals.keys())

    duration_pipe = r.pipeline(transaction=False)
    for job_type in job_types:
        for bucket in buckets:
            duration_pipe.lrange(_duration_key(bucket, job_type, "queue_wait"), 0, -1)
        for bucket in buckets:
            duration_pipe.lrange(_duration_key(bucket, job_type, "processing"), 0, -1)
    duration_results = await duration_pipe.execute() if job_types else []

    per_type: dict[str, Any] = {}
    idx = 0
    for job_type in job_types:
        queue_wait_lists = duration_results[idx : idx + len(buckets)]
        idx += len(buckets)
        processing_lists = duration_results[idx : idx + len(buckets)]
        idx += len(buckets)

        queue_wait_samples = [float(v) for lst in queue_wait_lists for v in lst]
        processing_samples = [float(v) for lst in processing_lists for v in lst]

        counts = status_totals[job_type]
        completed = counts.get("completed", 0)
        failed = counts.get("failed", 0)
        cancelled = counts.get("cancelled", 0)
        resolved = completed + failed + cancelled

        per_type[job_type] = {
            "completed": completed,
            "failed": failed,
            "cancelled": cancelled,
            "failure_rate": (failed / resolved) if resolved else None,
            "processing_p50_seconds": _percentile(processing_samples, 50),
            "processing_p95_seconds": _percentile(processing_samples, 95),
            "queue_wait_p50_seconds": _percentile(queue_wait_samples, 50),
            "queue_wait_p95_seconds": _percentile(queue_wait_samples, 95),
            "errors": error_totals.get(job_type, {}),
        }

    queue_depth = await r.llen("mithril_jobs")
    dlq_size = await _latest_dlq_size(r)

    return {
        "range": range_key,
        "job_types": per_type,
        "queue_depth": queue_depth,
        "dlq_size": dlq_size,
    }


# ---------------------------------------------------------------------------
# Phase 3 helpers (#786) — provider rollup + DLQ growth lookback
# ---------------------------------------------------------------------------


async def get_provider_metrics(minutes: int) -> dict[str, dict[str, int]]:
    """Per-provider completed/failed counts over the window.

    Feeds the provider-success-rate threshold check — sibling of the
    per-job_type rollup in `get_job_metrics`, kept separate since not every
    caller needs both.
    """
    buckets = _buckets_for_range(minutes)
    r = _get_redis()
    pipe = r.pipeline(transaction=False)
    for bucket in buckets:
        pipe.hgetall(_provider_counter_key(bucket))
    results = await pipe.execute()

    totals: dict[str, dict[str, int]] = {}
    for field_map in results:
        for field, value in field_map.items():
            provider, status = field.rsplit(":", 1)
            totals.setdefault(provider, {}).setdefault(status, 0)
            totals[provider][status] += int(value)

    return {
        provider: {"completed": counts.get("completed", 0), "failed": counts.get("failed", 0)}
        for provider, counts in totals.items()
    }


async def dlq_size_hours_ago(r: aioredis.Redis, hours: int) -> int | None:
    """Nearest DLQ sample at or before `hours` ago, or None if nothing that old exists.

    Mirrors `_latest_dlq_size`'s backward scan but anchored `hours` in the past
    instead of now, so DLQ-growth can diff "now" against "then".
    """
    start = datetime.now(timezone.utc) - timedelta(hours=hours)
    buckets = [
        (start - timedelta(hours=i)).strftime("%Y%m%d%H") for i in range(_DLQ_LOOKBACK_HOURS)
    ]
    pipe = r.pipeline(transaction=False)
    for bucket in buckets:
        pipe.lindex(_dlq_key(bucket), 0)
    results = await pipe.execute()
    for value in results:
        if value is not None:
            return int(value)
    return None
