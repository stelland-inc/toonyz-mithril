"""Audit P2.2 (PERF-20): RC3 health. Stuck work alerts, retries by class, one snapshot to read.

Two event families are counted per hour in Redis, kept 48 h:
- the reaper's actions on jobs whose worker stopped (``reaped:requeue``, ``reaped:fail``, …);
- stored retries by their error class (``retry:provider_error``, …).

Every reaped job also raises a health alert, through the same Sentry path as the other health
checks, so stuck work is reported within one reaper pass (one minute).

``snapshot`` gathers what the RC3 health route shows: running jobs with their phase and age, the
counters, the providers' readiness, and the providers' latency percentiles. Everything is fail-open.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

RETENTION_SEC = 48 * 3600
PROVIDERS = ("gemini", "elevenlabs", "ark", "dashscope")


def _bucket(moment: datetime) -> str:
    return moment.strftime("%Y%m%d%H")


def _key(bucket: str) -> str:
    return f"mithril:rc3:health:{bucket}"


def retry_class(reason: str | None) -> str:
    """The class a stored retry is counted under: the reason's leading code, or ``other``."""
    head = str(reason or "").split(":", 1)[0].strip().lower()
    return head if head and head.replace("_", "").isalnum() and len(head) <= 40 else "other"


async def count(event: str, label: str) -> None:
    if not get_settings().rc3_progress_enabled:
        return
    try:
        from app.services.health_metrics import _get_redis

        r = _get_redis()
        key = _key(_bucket(datetime.now(UTC)))
        pipe = r.pipeline(transaction=False)
        pipe.hincrby(key, f"{event}:{label}", 1)
        pipe.expire(key, RETENTION_SEC)
        await pipe.execute()
    except Exception:
        logger.warning("[RC3-HEALTH] could not count %s:%s", event, label, exc_info=True)


async def reaped(job: dict[str, Any], action: str) -> None:
    """A job whose worker stopped: count it and alert (a failure is an error, a re-run a warning)."""
    if not get_settings().rc3_progress_enabled:
        return
    await count("reaped", action)
    try:
        from app.observability import capture_health_alert

        capture_health_alert(
            f"RC3 job {job.get('id')} ({job.get('type')}) was stuck: the reaper chose {action}",
            "error" if action == "fail" else "warning",
            {"alert": "rc3_stuck_job", "job_type": job.get("type"), "action": action, "project_id": job.get("project_id")},
        )
    except Exception:
        logger.warning("[RC3-HEALTH] could not raise the stuck-job alert", exc_info=True)


async def counters(hours: int = 24) -> dict[str, int]:
    now = datetime.now(UTC)
    try:
        from app.services.health_metrics import _get_redis

        r = _get_redis()
        pipe = r.pipeline(transaction=False)
        for h in range(hours):
            pipe.hgetall(_key(_bucket(now - timedelta(hours=h))))
        maps = await pipe.execute()
    except Exception:
        logger.warning("[RC3-HEALTH] could not read the counters", exc_info=True)
        return {}
    out: dict[str, int] = {}
    for field_map in maps:
        for field, value in (field_map or {}).items():
            name = field.decode() if isinstance(field, bytes) else str(field)
            out[name] = out.get(name, 0) + int(value)
    return dict(sorted(out.items()))


def running(jobs: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Active RC3 jobs with their phase, its age, the ETA, and whether the lease has run out."""
    out = []
    for job in jobs:
        if not str(job.get("type") or "").startswith("rc3_"):
            continue
        lease = job.get("lease_until")
        out.append({
            "jobId": job.get("id"), "type": job.get("type"), "status": job.get("status"),
            "phase": job.get("phase"), "phaseStartedAt": job.get("phase_started_at"), "etaAt": job.get("eta_at"),
            "leaseExpired": bool(lease) and str(lease) < now.isoformat(),
        })
    return sorted(out, key=lambda j: str(j.get("phaseStartedAt") or ""))


async def snapshot(hours: int = 24) -> dict[str, Any]:
    from app.runtime.reaper import ACTIVE
    from app.services import provider_metrics, provider_readiness
    from app.services.firestore import get_job_queue_service

    now = datetime.now(UTC)
    try:
        jobs = await get_job_queue_service().list_active_jobs(ACTIVE, limit=300)
    except Exception:
        logger.warning("[RC3-HEALTH] could not list the active jobs", exc_info=True)
        jobs = []
    readiness = {}
    for provider in PROVIDERS:
        try:
            record = await provider_readiness._cached(provider)
            readiness[provider] = {k: (record or {}).get(k) for k in ("status", "reason", "checkedAt")}
        except Exception:
            readiness[provider] = None
    try:
        latency = await provider_metrics.get_provider_metrics(hours * 60)
    except Exception:
        latency = {}
    return {"at": now.isoformat(), "running": running(jobs, now), "counters": await counters(hours),
            "readiness": readiness, "providers": latency}
