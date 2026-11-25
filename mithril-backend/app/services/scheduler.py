"""In-process periodic task scheduler (#786).

No dedicated `taskiq scheduler` container. At the current single API
replica an asyncio loop in the FastAPI lifespan is simpler and needs no
`docker-compose.yml` change; both loops below are cheap/idempotent enough
that running them on every replica costs nothing if the API scales out.
Revisit with `taskiq scheduler` + `LabelScheduleSource` if that changes.

Two independent loops, started from `app.main`'s lifespan:

* `cleanup_stale_jobs` — `app/workers/tasks.py:1653` existed with nothing
  invoking it. Runs unconditionally, every `stale_job_cleanup_interval_seconds`.
* threshold checker (`app.services.health_alerts.evaluate_thresholds`) — runs
  only when `health_alerting_enabled` is set, every `health_check_interval_seconds`.

Each loop enqueues/evaluates, sleeps, and repeats; a raised exception is
logged and swallowed so one bad tick doesn't kill the loop.
"""

from __future__ import annotations

import asyncio
import logging

from app.config import get_settings

logger = logging.getLogger(__name__)


async def _cleanup_loop(interval_seconds: int) -> None:
    from app.workers.tasks import cleanup_stale_jobs

    while True:
        try:
            await cleanup_stale_jobs.kiq()
            logger.info("[scheduler] enqueued cleanup_stale_jobs")
        except Exception:
            logger.warning("[scheduler] failed to enqueue cleanup_stale_jobs", exc_info=True)
        await asyncio.sleep(interval_seconds)


async def _health_check_loop(interval_seconds: int) -> None:
    from app.services.health_alerts import evaluate_thresholds

    while True:
        try:
            await evaluate_thresholds()
        except Exception:
            logger.warning("[scheduler] health threshold check failed", exc_info=True)
        await asyncio.sleep(interval_seconds)


def start_background_tasks() -> list[asyncio.Task]:
    """Start every enabled loop. Call once from the FastAPI lifespan on startup."""
    settings = get_settings()
    tasks = [
        asyncio.create_task(
            # Audit P0.2: with the durable runtime the loop is the RC3 reaper, every minute.
            _cleanup_loop(
                settings.rc3_reaper_interval_seconds
                if settings.rc3_durable_runtime_enabled
                else settings.stale_job_cleanup_interval_seconds
            ),
            name="cleanup-stale-jobs-loop",
        )
    ]
    if settings.health_alerting_enabled:
        tasks.append(
            asyncio.create_task(
                _health_check_loop(settings.health_check_interval_seconds),
                name="health-check-loop",
            )
        )
    else:
        logger.info("[scheduler] health alerting disabled (health_alerting_enabled=False)")
    return tasks


async def stop_background_tasks(tasks: list[asyncio.Task]) -> None:
    """Cancel every loop and await its cancellation. Call from the lifespan on shutdown."""
    for task in tasks:
        task.cancel()
    for task in tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass
