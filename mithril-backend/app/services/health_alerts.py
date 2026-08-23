"""Threshold alerting — health monitoring phase 3 (#786).

Evaluates the phase 1/2 Redis counters (`app.services.health_metrics`)
against configurable thresholds and reports breaches through
`observability.capture_health_alert`, which calls Sentry `capture_message`
at warning/error with `job_type`/`provider` tags. Existing Sentry alert
rules route it — no new notification vendor.

Every threshold in `app.config.Settings` is a placeholder. Do not tune
without a week of real #784/#785 traffic to calibrate against — an alert
nobody trusts is worse than no alert. Same measure-first discipline as the
grid retry gate / BG depth gate probes.

Each check is independently deduped: a breach fires once, then is
suppressed for `health_alert_cooldown_seconds` per (alert, scope) pair, so
a sustained breach doesn't spam one Sentry event per evaluation tick.
"""

from __future__ import annotations

import logging
import time

from app.config import get_settings
from app.observability import capture_health_alert
from app.services import health_metrics, provider_metrics
from app.services.health_metrics import _get_redis  # same-package reuse, see monitoring.py route

logger = logging.getLogger(__name__)

_QUEUE_DEPTH_SINCE_KEY = "mithril:health:alert:queue_depth_since"


def _cooldown_key(alert: str, scope: str) -> str:
    return f"mithril:health:alert:cooldown:{alert}:{scope}"


async def _should_fire(r, alert: str, scope: str, cooldown_seconds: int) -> bool:
    """True at most once per `cooldown_seconds` for a given (alert, scope) pair."""
    acquired = await r.set(_cooldown_key(alert, scope), "1", nx=True, ex=cooldown_seconds)
    return bool(acquired)


async def _check_queue_depth(r, settings) -> None:
    depth = await r.llen("mithril_jobs")
    if depth <= settings.health_queue_depth_threshold:
        await r.delete(_QUEUE_DEPTH_SINCE_KEY)
        return

    since = await r.get(_QUEUE_DEPTH_SINCE_KEY)
    now = time.time()
    if since is None:
        # First tick over threshold — start the sustained-breach clock, don't fire yet.
        await r.set(_QUEUE_DEPTH_SINCE_KEY, str(now), ex=3600)
        return

    breached_for = now - float(since)
    if breached_for < settings.health_queue_depth_sustained_seconds:
        return

    if await _should_fire(r, "queue_depth", "global", settings.health_alert_cooldown_seconds):
        capture_health_alert(
            f"Queue depth {depth} > {settings.health_queue_depth_threshold} "
            f"sustained {int(breached_for)}s",
            level="error",
            tags={"alert": "queue_depth", "queue_depth": depth},
        )


async def _check_failure_rate(r, settings) -> None:
    result = await health_metrics.get_job_metrics(
        "alert_window", settings.health_failure_rate_window_minutes
    )
    for job_type, stats in result["job_types"].items():
        rate = stats["failure_rate"]
        resolved = stats["completed"] + stats["failed"] + stats["cancelled"]
        if rate is None or resolved < settings.health_failure_rate_min_sample:
            continue
        if rate <= settings.health_failure_rate_threshold:
            continue
        if await _should_fire(r, "failure_rate", job_type, settings.health_alert_cooldown_seconds):
            capture_health_alert(
                f"{job_type} failure rate {rate:.0%} over last "
                f"{settings.health_failure_rate_window_minutes}m ({resolved} resolved)",
                level="error",
                tags={"alert": "failure_rate", "job_type": job_type},
            )


async def _check_dlq_growth(r, settings) -> None:
    current = await health_metrics._latest_dlq_size(r)
    baseline = await health_metrics.dlq_size_hours_ago(r, settings.health_dlq_growth_window_hours)
    if current is None or baseline is None:
        return

    growth = current - baseline
    if growth <= settings.health_dlq_growth_threshold:
        return

    if await _should_fire(r, "dlq_growth", "global", settings.health_alert_cooldown_seconds):
        capture_health_alert(
            f"DLQ grew {growth} over {settings.health_dlq_growth_window_hours}h "
            f"(now {current})",
            level="error",
            tags={"alert": "dlq_growth", "dlq_size": current},
        )


async def _check_provider_success_rate(r, settings) -> None:
    """Sourced from phase 4's per-attempt provider rollup (#787), not phase
    1's job-terminal counters — a provider attempt is one submit-to-terminal
    sequence, which is what "provider is noisy" actually means; job-level
    retries each count as their own attempt (see provider_metrics.py).
    """
    providers = await provider_metrics.get_provider_metrics(
        settings.health_provider_success_rate_window_minutes
    )
    for provider, stats in providers.items():
        resolved = stats["submit_count"]
        success_rate = stats["success_rate"]
        if success_rate is None or resolved < settings.health_provider_success_rate_min_sample:
            continue
        if success_rate >= settings.health_provider_success_rate_threshold:
            continue
        if await _should_fire(
            r, "provider_success_rate", provider, settings.health_alert_cooldown_seconds
        ):
            capture_health_alert(
                f"{provider} success rate {success_rate:.0%} over last "
                f"{settings.health_provider_success_rate_window_minutes}m ({resolved} resolved)",
                level="warning",
                tags={"alert": "provider_success_rate", "provider": provider},
            )


async def evaluate_thresholds() -> None:
    """One evaluation pass over every configured threshold.

    Logs the pass regardless of outcome (acceptance: "checker runs on a
    schedule and is observable"); a healthy system logs the pass but calls
    `capture_health_alert` for none of the four checks.
    """
    settings = get_settings()
    r = _get_redis()

    logger.info("[health-alert] evaluating thresholds")
    await _check_queue_depth(r, settings)
    await _check_failure_rate(r, settings)
    await _check_dlq_growth(r, settings)
    await _check_provider_success_rate(r, settings)
