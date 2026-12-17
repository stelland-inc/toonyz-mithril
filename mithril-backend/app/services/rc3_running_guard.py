"""One run of a paid RC3 job per target at a time (UI/UX handoff P0-2, server side).

The page asks before every paid start and holds a second press, and the idempotency middleware refuses a replayed
request. Neither stops a second, *different* request for work that is already running: a second tab, a reload while a
script is being written, two people on one project. Each would be charged in full for the same result.

``refuse_if_running`` refuses such a submit with 409 ``already_running`` and the running job's id, so the page can say
"this is already running" and show it. A job counts while it is unfinished (the statuses ``rc3_inflight`` counts) and
younger than ``rc3_inflight.STUCK_AFTER``: a crashed worker never marks its job failed, and a stuck job must never
block the step for good. Fail-open: a read error lets the submit through, which is the behaviour before this guard.
"""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status

from app.services.rc3_inflight import STUCK_AFTER, UNFINISHED, _started

logger = logging.getLogger(__name__)

ALREADY_RUNNING = "already_running"

# The fields that name what a job works on, per job type. Two jobs of a type with the same values make the same thing.
TARGET_FIELDS: dict[str, tuple[str, ...]] = {
    "rc3_script": ("part_index",),
    "rc3_semantic_review": ("rc3_run_id", "rc3_script_digest"),
    "rc3_direction": ("rc3_run_id",),
    "rc3_storyboard": ("rc3_direction_id",),
    "rc3_video_request": ("rc3_storyboard_id",),
    "rc3_clip": ("rc3_plan_id", "rc3_shot_id"),
    "rc3_music": ("rc3_plan_id",),
}

Finder = Callable[[str, str], Awaitable[list[dict[str, Any]]]]


async def _unfinished_jobs(project_id: str, job_type: str) -> list[dict[str, Any]]:
    """The project's unfinished jobs of one type, each with its id."""
    from app.services.firestore import get_db

    query = (
        get_db()
        .collection("job_queue")
        .where("project_id", "==", project_id)
        .where("type", "==", job_type)
        .where("status", "in", UNFINISHED)
    )
    return [{**(doc.to_dict() or {}), "id": doc.id} async for doc in query.stream()]


def running_match(
    jobs: list[dict[str, Any]], job_type: str, target: dict[str, Any], now: datetime | None = None
) -> dict[str, Any] | None:
    """The first unfinished, not stuck job among ``jobs`` that works on ``target``, or None."""
    fields = TARGET_FIELDS[job_type]
    moment = now or datetime.now(UTC)
    for job in jobs:
        if job.get("status") not in UNFINISHED:
            continue
        started = _started(job)
        if started is not None and moment - started > STUCK_AFTER:
            continue
        if all(job.get(field) == target.get(field) for field in fields):
            return job
    return None


async def refuse_if_running(
    project_id: str, job_type: str, target: dict[str, Any], *, finder: Finder | None = None
) -> None:
    """Raise 409 ``already_running`` when a job of ``job_type`` for the same target is still running."""
    try:
        jobs = await (finder or _unfinished_jobs)(project_id, job_type)
    except Exception:
        logger.warning(f"[RC3-RUNNING] {job_type} jobs of {project_id} unreadable; submit let through", exc_info=True)
        return
    job = running_match(jobs, job_type, target)
    if job is None:
        return
    logger.info(f"[RC3-RUNNING] {job_type} for {target} already running as {job.get('id')}; second submit refused")
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": ALREADY_RUNNING,
            "message": "This is already running. The result will show here when it finishes.",
            "jobId": job.get("id"),
        },
    )
