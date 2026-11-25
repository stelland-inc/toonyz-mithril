"""Job leases and stored retries (audit P0.2; PERF-03/04).

A running RC3 job writes ``lease_until`` and refreshes it every ``HEARTBEAT_SEC``. A worker killed
mid-job stops refreshing, the lease expires, and the reaper puts the job back on the queue. A
transient failure is stored as a retry (``schedule_retry``): the job goes back to ``pending`` with
``next_attempt_at``, and the reaper re-enqueues it when it is due — nothing sleeps in a worker.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

from app.config import get_settings

logger = logging.getLogger(__name__)

LEASE_SEC = 180
HEARTBEAT_SEC = 45
# Retry delays by attempt (1st, 2nd, 3rd ...), seconds.
RETRY_DELAYS = (30, 120, 300)
MAX_RETRIES = 3

WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"


def _iso(moment: datetime) -> str:
    return moment.isoformat()


def lease_until(now: datetime | None = None) -> str:
    return _iso((now or datetime.now(UTC)) + timedelta(seconds=LEASE_SEC))


@contextlib.asynccontextmanager
async def job_lease(job_id: str) -> AsyncIterator[None]:
    """Hold a refreshed lease on ``job_id`` while the handler runs (only with the runtime gate)."""
    if not get_settings().rc3_durable_runtime_enabled:
        yield
        return
    from app.services.firestore import get_job_queue_service

    service = get_job_queue_service()
    stop = asyncio.Event()

    async def write(**fields) -> None:
        try:
            await service.update_job(job_id, **fields)
        except Exception:  # a missed heartbeat only shortens the lease
            logger.warning("[RUNTIME] could not write the lease of %s", job_id, exc_info=True)

    async def heartbeat() -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), HEARTBEAT_SEC)
            except TimeoutError:
                await write(lease_until=lease_until(), lease_worker=WORKER_ID)

    await write(lease_until=lease_until(), lease_worker=WORKER_ID)
    beating = asyncio.create_task(heartbeat())
    try:
        yield
    finally:
        stop.set()
        with contextlib.suppress(Exception):
            await beating
        try:
            await service.update_job(job_id, unset_fields=["lease_until", "lease_worker"])
        except Exception:
            logger.warning("[RUNTIME] could not release the lease of %s", job_id, exc_info=True)


def retry_delay(attempt: int) -> int:
    return RETRY_DELAYS[min(max(attempt, 1), len(RETRY_DELAYS)) - 1]


async def schedule_retry(job_id: str, attempt: int, reason: str) -> bool:
    """Store a retry for a transient failure; False when the job has used its retries.

    ``attempt`` is the retry about to be scheduled (1 for the first). The reaper re-enqueues the job
    once ``next_attempt_at`` has passed.
    """
    if attempt > MAX_RETRIES:
        return False
    from app.models.job import JobStatus
    from app.services.firestore import get_job_queue_service

    due = datetime.now(UTC) + timedelta(seconds=retry_delay(attempt))
    await get_job_queue_service().update_job(
        job_id,
        status=JobStatus.PENDING.value,
        retry_count=attempt,
        next_attempt_at=_iso(due),
        retry_reason=reason[:300],
        unset_fields=["lease_until", "lease_worker"],
    )
    logger.warning("[RUNTIME] %s will retry (%s) at %s: %s", job_id, attempt, _iso(due), reason[:200])
    from app.runtime import health

    await health.count("retry", health.retry_class(reason))  # Audit P2.2: retries by class
    return True
