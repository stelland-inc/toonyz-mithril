"""The RC3 reaper (audit P0.2; PERF-03/04, UX-10).

``cleanup_stale_jobs`` logged "cleaned 0" and queried nothing, so a job whose worker died stayed
"generating" and its page loaded forever. The reaper looks at active RC3 jobs every run:

- a stored retry whose ``next_attempt_at`` has passed is put back on the queue;
- a job whose lease expired (or that never got one and has not moved for ``NO_LEASE_GRACE_SEC``)
  is put back on the queue, at most ``MAX_RECLAIMS`` times, then failed as ``lost_worker`` with a
  message the page shows, and its stage document is failed with it.

``decide`` is pure; ``reap`` reads the jobs, re-checks each one in a transaction and enqueues.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

logger = logging.getLogger(__name__)

MAX_RECLAIMS = 3
NO_LEASE_GRACE_SEC = 900
# A job that has not moved for this long is history, not a lost worker: the reaper leaves it alone.
MAX_AGE_SEC = 24 * 3600
ACTIVE = ("pending", "submitted", "polling", "preparing", "generating", "uploading")
RC3_TYPES = ("rc3_script", "rc3_direction", "rc3_storyboard", "rc3_frame", "rc3_video_request", "rc3_clip", "rc3_cut",
             "rc3_semantic_review")

REQUEUE, RETRY, FAIL = "requeue", "retry", "fail"
# A job whose stage doc it already finished, but whose worker stopped before recording it.
CLOSED = "closed"
FINISHED = ("done", "ready", "completed", "review", "superseded")


def _at(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def decide(job: dict[str, Any], now: datetime) -> str | None:
    """What the reaper does with one job doc: ``retry``, ``requeue``, ``fail`` or None."""
    if job.get("type") not in RC3_TYPES or job.get("status") not in ACTIVE:
        return None
    if job.get("cancellation_requested"):
        return None
    due = _at(job.get("next_attempt_at"))
    if job.get("status") == "pending" and due is not None:
        return RETRY if due <= now else None
    lease = _at(job.get("lease_until"))
    if lease is not None:
        # Started under the runtime: its worker held a lease and stopped refreshing it.
        if lease >= now:
            return None
        return FAIL if int(job.get("reclaim_count") or 0) >= MAX_RECLAIMS else REQUEUE
    moved = _at(job.get("updated_at")) or _at(job.get("created_at"))
    if moved is None or moved >= now - timedelta(seconds=NO_LEASE_GRACE_SEC):
        return None
    if moved < now - timedelta(seconds=MAX_AGE_SEC):
        return None  # history: never re-run or rewrite a day-old job by surprise
    if job.get("status") == "pending":
        # Queued and never started (the message was lost before a worker took it): run it now.
        return FAIL if int(job.get("reclaim_count") or 0) >= MAX_RECLAIMS else REQUEUE
    # Started without a lease (before the runtime): whether its provider call is still running is
    # unknown, so it is never re-run, which could pay twice. It is failed, so the page stops loading.
    return FAIL


LOST_MESSAGE = "The worker running this job stopped {n} times; it was not finished. Start it again."


async def reap(now: datetime | None = None) -> dict[str, int]:
    """One pass over active RC3 jobs. Returns counts by action."""
    from app.services.firestore import get_job_queue_service

    now = now or datetime.now(UTC)
    service = get_job_queue_service()
    counts = {RETRY: 0, REQUEUE: 0, FAIL: 0, CLOSED: 0}
    for job in await service.list_active_jobs(ACTIVE, limit=300):
        action = decide(job, now)
        if action is None:
            continue
        finished = False
        if action == FAIL:
            from app.services.firestore import get_rc3_run_service

            finished = await _stage_status(get_rc3_run_service(), job) in FINISHED
        done = await service.reclaim_rc3_job(job["id"], now, action, decide, finished=finished)
        if done is None:
            continue  # it moved between the list and the transaction
        # Audit P2.2 (PERF-20): stuck work is counted and alerted on every pass (one minute).
        from app.runtime import health

        await health.reaped(job, CLOSED if finished else done)
        if finished:
            counts[CLOSED] += 1  # the work is done; only the job's own status was never written
            continue
        counts[done] += 1
        if done in (RETRY, REQUEUE):
            await enqueue(job["type"], job["id"])
        else:
            await fail_stage_doc(job, LOST_MESSAGE.format(n=int(job.get("reclaim_count") or 0)))
    if any(counts.values()):
        logger.warning("[REAPER] %s", counts)
    return counts


async def enqueue(job_type: str, job_id: str) -> None:
    from app.workers import tasks

    task = {
        "rc3_script": tasks.process_rc3_script_job,
        "rc3_direction": tasks.process_rc3_direction_job,
        "rc3_storyboard": tasks.process_rc3_storyboard_job,
        "rc3_frame": tasks.process_rc3_frame_job,
        "rc3_video_request": tasks.process_rc3_video_request_job,
        "rc3_clip": tasks.process_rc3_clip_job,
        "rc3_cut": tasks.process_rc3_cut_job,
        "rc3_semantic_review": tasks.process_rc3_semantic_review_job,
    }[job_type]
    await task.kiq(job_id)


# Stage-doc statuses that mean "still being made": only these are failed with a lost job.
IN_PROGRESS = ("running", "pending", "queued", "drawing", "submitting", "generating", "uploading")


async def _stage_status(runs: Any, job: dict[str, Any]) -> str | None:
    p, r = job.get("project_id"), job.get("rc3_run_id") or job.get("id")
    d, s, plan, shot = job.get("rc3_direction_id"), job.get("rc3_storyboard_id"), job.get("rc3_plan_id"), job.get("rc3_shot_id")
    kind = job.get("type")
    doc = (
        await runs.get_run(p, r) if kind == "rc3_script"
        else await runs.get_direction(p, r, job["id"]) if kind == "rc3_direction"
        else await runs.get_storyboard(p, r, d, job["id"]) if kind == "rc3_storyboard"
        else await runs.get_frame(p, r, d, s, shot) if kind == "rc3_frame"
        else await runs.get_video_plan(p, r, d, s, job["id"]) if kind == "rc3_video_request"
        else await runs.get_clip(p, r, d, s, plan, shot) if kind == "rc3_clip"
        else await runs.get_cut(p, r, d, s, plan, job["id"]) if kind == "rc3_cut"
        else await runs.get_semantic_review(p, r, job["id"]) if kind == "rc3_semantic_review"
        else None
    )
    if doc and kind in ("rc3_frame", "rc3_clip") and doc.get("jobId") not in (None, job["id"]):
        return "another_job"  # a later draw or render owns the doc now
    return (doc or {}).get("status")


async def fail_stage_doc(job: dict[str, Any], message: str, code: str = "lost_worker") -> None:
    """The stage document the page watches, failed with the job (so it stops loading). A doc that
    already finished, failed, or belongs to a later job is left as it is. ``code`` names why (Phase 0 P0-4e: a job
    refused at the worker passes ``invalid_request``)."""
    from app.services.firestore import get_rc3_run_service

    runs = get_rc3_run_service()
    p, r = job.get("project_id"), job.get("rc3_run_id") or job.get("id")
    d, s, plan, shot = job.get("rc3_direction_id"), job.get("rc3_storyboard_id"), job.get("rc3_plan_id"), job.get("rc3_shot_id")
    error = {"code": code, "message": message}
    try:
        if await _stage_status(runs, job) not in IN_PROGRESS:
            return
        kind = job.get("type")
        if kind == "rc3_script":
            await runs.update_run(p, r, {"status": "failed", "error": message})
        elif kind == "rc3_direction":
            await runs.update_direction(p, r, job["id"], {"status": "failed", "error": message})
        elif kind == "rc3_storyboard":
            await runs.update_storyboard(p, r, d, job["id"], {"status": "failed", "error": message})
        elif kind == "rc3_frame":
            await runs.upsert_frame(p, r, d, s, shot, {"status": "failed", "error": message})
        elif kind == "rc3_video_request":
            await runs.update_video_plan(p, r, d, s, job["id"], {"status": "failed", "error": message})
        elif kind == "rc3_clip":
            await runs.upsert_clip(p, r, d, s, plan, shot, {"status": "failed", "error": error})
        elif kind == "rc3_cut":
            await runs.update_cut(p, r, d, s, plan, job["id"], {"status": "failed", "error": error})
        elif kind == "rc3_semantic_review":
            await runs.update_semantic_review(p, r, job["id"], {"status": "failed", "error": {"stage": None, **error}})
    except Exception:
        logger.warning("[REAPER] could not fail the stage doc of %s", job.get("id"), exc_info=True)
