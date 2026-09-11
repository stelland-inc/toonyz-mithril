"""Firestore -> local-Redis bridge for the GPU eval lane (#868 amendment).

The backend's `redis_url` is Seoul; the GPU box's Redis is local (`gpu_eval_redis_url`,
or `redis_url` when unset — the #868/#879 no-GPU local-`docker compose` path, where
there's only one Redis anyway). The backend never pushes a gpu_eval job onto a Taskiq
queue directly — `create_gpu_eval_job` only writes the Firestore doc, status PENDING.
This poller is what turns that doc into a Taskiq message, and it runs colocated with the
Redis the GPU workers actually consume, so nothing GPU-side ever has to reach across
regions. Firestore is the only channel this crosses region on — the same choice the rest
of this architecture already made (the frontend never polls the backend, for the same
reason: see CLAUDE.md's Request Flow).

Runs as its own process (`python -m app.workers.gpu_poller`), one per deploy — see
`docker-compose.gpu.yml`. Not a Taskiq task: it has nothing to consume yet, it's what
produces the thing other tasks consume.
"""

from __future__ import annotations

import asyncio
import logging

from app.config import get_settings
from app.observability import init_sentry, install_correlation_log_factory

logger = logging.getLogger(__name__)


async def _poll_once() -> int:
    from app.services.firestore import get_job_queue_service
    from app.workers.handlers.gpu_eval_generation import resolve_gpu_task

    service = get_job_queue_service()
    pending = await service.list_pending_gpu_eval_jobs()

    claimed = 0
    for job in pending:
        # Claim first (PENDING -> SUBMITTED, Firestore transaction) so a second poller
        # replica racing the same sweep skips it instead of double-enqueueing.
        if not await service.claim_gpu_eval_job(job.id):
            continue
        task = resolve_gpu_task(job.gpu_eval_evaluator or "")
        await task.kiq(job.id)
        claimed += 1
        logger.info(
            f"[GPU-POLLER] enqueued {job.id} evaluator={job.gpu_eval_evaluator} "
            f"queue={task.broker.queue_name}"
        )
    return claimed


async def run_forever() -> None:
    settings = get_settings()
    install_correlation_log_factory()
    init_sentry("gpu-poller")
    interval = settings.gpu_eval_poll_interval_seconds
    logger.info(f"[GPU-POLLER] starting, interval={interval}s")
    while True:
        try:
            n = await _poll_once()
            if n:
                logger.info(f"[GPU-POLLER] sweep enqueued {n} job(s)")
        except Exception:
            logger.exception("[GPU-POLLER] sweep failed")
        await asyncio.sleep(interval)


if __name__ == "__main__":
    asyncio.run(run_forever())
