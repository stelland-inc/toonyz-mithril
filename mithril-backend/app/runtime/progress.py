"""Audit P2.2 (PERF-20): every running RC3 job says what it is doing and when it should end.

A handler marks each phase. The phase, when it started, and an ETA go both on the job and on the
stage doc the page already watches (a frame, a clip, a run or a direction), as ``progress``.

The ETA is when the job started plus the median processing time of its job type over the last
24 hours, from the health metrics Redis already keeps. With no history there is no ETA. Everything
fails open: a progress write never fails a job.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

PHASES: dict[str, tuple[str, ...]] = {
    "rc3_script": ("understanding", "writing", "checking"),
    "rc3_direction": ("directing", "staging", "checking"),
    "rc3_frame": ("references", "drawing", "checking"),
    "rc3_clip": ("voicing", "rendering", "syncing", "shipping"),
}

ETA_CACHE_SEC = 300
_eta_cache: dict[str, tuple[float, float | None]] = {}


def _iso(moment: datetime) -> str:
    return moment.isoformat()


def _job_type(job: Any) -> str:
    kind = getattr(job, "type", None)
    return str(getattr(kind, "value", kind) or "")


async def median_seconds(job_type: str) -> float | None:
    """The job type's 24-hour median processing time, cached for five minutes; None without history."""
    cached = _eta_cache.get(job_type)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    value: float | None = None
    try:
        from app.services import health_metrics

        metrics = await health_metrics.get_job_metrics("24h", 1440)
        value = (metrics.get("job_types", {}).get(job_type) or {}).get("processing_p50_seconds")
    except Exception:
        logger.warning("[PROGRESS] could not read the job metrics", exc_info=True)
    _eta_cache[job_type] = (time.monotonic() + ETA_CACHE_SEC, value)
    return value


def record(phase: str, started: datetime, now: datetime, median: float | None) -> dict[str, Any]:
    """The ``progress`` field: the phase, when it began, and the ETA (None without history or once past)."""
    eta = started + timedelta(seconds=median) if median else None
    return {
        "phase": phase,
        "phaseStartedAt": _iso(now),
        "etaAt": _iso(eta) if eta and eta > now else None,
    }


async def mark(
    job: Any, phase: str, write: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
) -> None:
    """Record that ``job`` entered ``phase``: on the job, and through ``write`` on its stage doc."""
    if not get_settings().rc3_progress_enabled:
        return
    now = datetime.now(UTC)
    started = getattr(job, "_progress_started", None)
    if started is None:
        started = now
        try:
            job._progress_started = started
        except Exception:
            pass
    fields = record(phase, started, now, await median_seconds(_job_type(job)))
    try:
        from app.services.firestore import get_job_queue_service

        # update_job skips None, so an unknown ETA is removed: the last phase's ETA must not stay
        # (Phase 2 A4: a rerun's job kept an ETA earlier than its new phase's start).
        await get_job_queue_service().update_job(
            job.id, phase=phase, phase_started_at=fields["phaseStartedAt"], eta_at=fields["etaAt"],
            **({"unset_fields": ["eta_at"]} if fields["etaAt"] is None else {}),
        )
    except Exception:
        logger.warning("[PROGRESS] could not write the phase of %s", getattr(job, "id", "?"), exc_info=True)
    if write is not None:
        try:
            await write({"progress": fields})
        except Exception:
            logger.warning("[PROGRESS] could not write the stage progress of %s", getattr(job, "id", "?"), exc_info=True)
