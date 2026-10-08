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

It also owns the claim reaper (`_reap_once`), which is what makes this lane's delivery
at-least-once: the Taskiq queue is BRPOP with no ack, so a worker killed mid-job takes
the only copy of the message with it and leaves the job doc in a claimed status nothing
else ever reads. Same process because the reaper's job is to put work back where
`_poll_once` will find it, and because that makes "who is responsible for a job that
vanished" answerable in one place.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from pathlib import Path

from app.config import get_settings
from app.observability import init_sentry, install_correlation_log_factory

logger = logging.getLogger(__name__)

# Liveness file, refreshed after every sweep that completes without raising. The poller's
# container healthcheck in docker-compose.gpu.yml shells back into this module
# (`python -m app.workers.gpu_poller --health`) and reads its age, so the path and the
# staleness rule live here rather than being duplicated as a compose one-liner that can
# drift from the poll interval.
HEARTBEAT_PATH = Path(os.environ.get("GPU_POLLER_HEARTBEAT_PATH", "/tmp/gpu_poller_heartbeat"))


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


async def _reap_once() -> dict[str, int]:
    """Return stale claimed gpu_eval jobs to PENDING so the next sweep re-enqueues them.

    The queue has no ack (`ListQueueBroker` is BRPOP), so a worker killed mid-job — CUDA
    OOM on a 32B checkpoint, a deploy restart, SIGKILL — takes the only copy of the
    message with it. The job doc is left in SUBMITTED/GENERATING, which
    `list_pending_gpu_eval_jobs` does not query, so without this pass the work is lost
    permanently and silently: the lane is warn-only, so a missing verdict is
    indistinguishable from a gated-out one.

    Staleness is re-checked inside each reclaim transaction, because a worker may pick the
    job up between the candidate read and the write — see
    `JobQueueService.reclaim_stale_gpu_eval_job`.
    """
    from datetime import datetime, timedelta, timezone

    from app.services.firestore import get_job_queue_service

    settings = get_settings()
    service = get_job_queue_service()

    stale_before = datetime.now(timezone.utc) - timedelta(
        seconds=settings.gpu_eval_reclaim_after_seconds
    )
    max_attempts = settings.gpu_eval_reclaim_max_attempts

    outcomes = {"requeued": 0, "failed": 0}
    for job in await service.list_in_flight_gpu_eval_jobs():
        action = await service.reclaim_stale_gpu_eval_job(job.id, stale_before, max_attempts)
        if action is None:
            continue
        outcomes[action] += 1
        # Logged per job, at warning: every one of these is a GPU-seconds loss with a
        # cause worth chasing (which evaluator, which source job), not routine bookkeeping.
        logger.warning(
            f"[GPU-POLLER] reclaimed stale gpu_eval job {job.id} -> {action} "
            f"evaluator={job.gpu_eval_evaluator} source={job.gpu_eval_source_job_id} "
            f"was={job.status.value if hasattr(job.status, 'value') else job.status}"
        )
    return outcomes


def _touch_heartbeat() -> None:
    """Record that a sweep completed. Never raises — a poller that dies because it could
    not write its own liveness file is a worse outcome than an unreadable healthcheck."""
    try:
        HEARTBEAT_PATH.write_text(str(time.time()))
    except Exception:
        logger.exception(f"[GPU-POLLER] could not write heartbeat to {HEARTBEAT_PATH}")


def heartbeat_age_seconds() -> float | None:
    """Seconds since the last completed sweep, or None if the file is missing/unreadable
    (the poller has not finished a first sweep yet — the healthcheck's `start_period`
    is what covers that window)."""
    try:
        return time.time() - float(HEARTBEAT_PATH.read_text().strip())
    except Exception:
        return None


def _health_exit_code() -> int:
    """0 healthy, 1 not. Read by the container healthcheck, not by the loop.

    Note what this does and does not buy: Compose does not restart an unhealthy
    container (that is Swarm), so this is a signal for `docker ps` and whatever watches
    it — the in-process recovery is `asyncio.wait_for` plus `restart: unless-stopped`.
    """
    settings = get_settings()
    age = heartbeat_age_seconds()
    if age is None:
        print(f"no heartbeat at {HEARTBEAT_PATH}")
        return 1
    limit = settings.gpu_eval_poll_heartbeat_max_age_seconds
    if age > limit:
        print(f"heartbeat stale: {age:.1f}s > {limit:.1f}s")
        return 1
    print(f"heartbeat {age:.1f}s old")
    return 0


async def run_forever() -> None:
    settings = get_settings()
    install_correlation_log_factory()
    # A plain `python -m` process has no handler until one is configured, so every
    # logger.info below — including the only per-sweep "enqueued N job(s)" signal — was
    # silently dropped and just Python warnings reached `docker logs`. The API gets this
    # from main.py and the Taskiq workers from the taskiq CLI; the poller has neither.
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s - %(name)s - %(levelname)s - [cid=%(correlation_id)s] %(message)s",
    )
    init_sentry("gpu-poller")
    interval = settings.gpu_eval_poll_interval_seconds
    sweep_timeout = settings.gpu_eval_poll_sweep_timeout_seconds
    reap_interval = settings.gpu_eval_reclaim_interval_seconds
    logger.info(
        f"[GPU-POLLER] starting, interval={interval}s sweep_timeout={sweep_timeout}s "
        f"reap_interval={reap_interval}s"
    )
    # Reap on the first pass rather than after `reap_interval`: a restart is itself one of
    # the events that strands a claim, so anything already stale wants picking up now.
    last_reap = float("-inf")
    while True:
        try:
            # Timeout, not just try/except: an awaited Firestore read that never returns
            # wedges this single-task loop forever, and a wedged-but-alive process trips
            # no restart policy. Every GPU on the box idles until someone notices.
            n = await asyncio.wait_for(_poll_once(), timeout=sweep_timeout)
            if n:
                logger.info(f"[GPU-POLLER] sweep enqueued {n} job(s)")
            # Heartbeat tracks the ENQUEUE sweep only. Enqueueing is what the lane cannot
            # live without; reclaiming is recovery. A broken reaper must not make a poller
            # that is happily feeding four GPUs report unhealthy.
            _touch_heartbeat()
        except asyncio.TimeoutError:
            logger.error(f"[GPU-POLLER] sweep exceeded {sweep_timeout}s and was abandoned")
        except Exception:
            logger.exception("[GPU-POLLER] sweep failed")

        # Own cadence (the reclaim threshold is in minutes, so sweeping for stale claims
        # every `interval` would be Firestore reads for nothing), own timeout, and its own
        # try block so neither pass can take the other down.
        if time.monotonic() - last_reap >= reap_interval:
            try:
                outcomes = await asyncio.wait_for(_reap_once(), timeout=sweep_timeout)
                if outcomes["requeued"] or outcomes["failed"]:
                    logger.warning(
                        f"[GPU-POLLER] reap requeued={outcomes['requeued']} "
                        f"failed={outcomes['failed']}"
                    )
            except asyncio.TimeoutError:
                logger.error(f"[GPU-POLLER] reap exceeded {sweep_timeout}s and was abandoned")
            except Exception:
                logger.exception("[GPU-POLLER] reap failed")
            # Advanced even on failure: a reaper that throws every time must not retry on
            # the enqueue cadence and bury the log in stack traces every two seconds.
            last_reap = time.monotonic()

        await asyncio.sleep(interval)


if __name__ == "__main__":
    if "--health" in sys.argv:
        sys.exit(_health_exit_code())
    asyncio.run(run_forever())
