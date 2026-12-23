"""One run of a paid RC3 job per target at a time (UI/UX handoff P0-2, server side).

The page asks before every paid start and holds a second press, and the idempotency middleware refuses a replayed
request. Neither stops a second, *different* request for work that is already running: a second tab, a reload while a
script is being written, two people on one project. Each would be charged in full for the same result.

``refuse_if_running`` refuses such a submit with 409 ``already_running`` and the running job's id, so the page can say
"this is already running" and show it. A job counts while it is unfinished (the statuses ``rc3_inflight`` counts) and
younger than ``rc3_inflight.STUCK_AFTER``: a crashed worker never marks its job failed, and a stuck job must never
block the step for good. Fail-open: a read error lets the submit through, which is the behaviour before this guard.

Two starts sent at the same moment could both pass that check before either job exists. ``create_once`` closes it: the
submit first takes a claim record for its target (created only if none exists, so one of two wins), looks for a running
job again while holding it, creates the job, and drops the claim. A claim left behind by a crashed process is taken
over after ``CLAIM_STALE_AFTER``. Fail-open as above: a claim that cannot be written lets the submit through.
"""

import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol, TypeVar

from fastapi import HTTPException, status

from app.core.firestore_contention import settle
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
    "rc3_finished_video": ("rc3_direction_id",),
    # Step 3 character and item sheets (and the older prop designer): one drawing of a sheet at a time.
    "prop_design_sheet": ("prop_id",),
    # Step 3 place sheets (#1161): one drawing of a place at a time.
    "background": ("bg_id", "bg_angle"),
}

Finder = Callable[[str, str], Awaitable[list[dict[str, Any]]]]
T = TypeVar("T")

CLAIMS_COLLECTION = "rc3_start_claims"
# A claim is held for one job creation (seconds); one older than this was left by a process that stopped.
CLAIM_STALE_AFTER = timedelta(minutes=2)
# A claim left by a crashed request is taken over after CLAIM_STALE_AFTER; the record itself is deleted a day later
# by the expiry sweep (app/services/expiry_sweep.py) or a Firestore TTL policy on ``expireAt``.
CLAIM_EXPIRE_AFTER = timedelta(days=1)


class Claims(Protocol):
    async def claim(self, key: str) -> bool: ...

    async def release(self, key: str) -> None: ...


def claim_key(project_id: str, job_type: str, target: dict[str, Any]) -> str:
    """One key per project, job type and target; a hash, so ids with slashes make a valid document id."""
    fields = {field: target.get(field) for field in TARGET_FIELDS[job_type]}
    raw = json.dumps([project_id, job_type, fields], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


class FirestoreClaims:
    """Claims as documents of ``rc3_start_claims``, written by the backend only (the admin client)."""

    async def claim(self, key: str) -> bool:
        return await settle(lambda: self._claim_once(key))

    async def _claim_once(self, key: str) -> bool:
        from google.api_core.exceptions import AlreadyExists, FailedPrecondition, NotFound

        from app.services.firestore import get_db

        db = get_db()
        ref = db.collection(CLAIMS_COLLECTION).document(key)
        now = datetime.now(UTC)
        try:
            await ref.create({"claimedAt": now, "expireAt": now + CLAIM_EXPIRE_AFTER})
            return True
        except AlreadyExists:
            pass
        snapshot = await ref.get()
        if not snapshot.exists:
            # Dropped between the two calls: one more try, which only one of two requests can win.
            try:
                await ref.create({"claimedAt": now, "expireAt": now + CLAIM_EXPIRE_AFTER})
                return True
            except AlreadyExists:
                return False
        claimed_at = (snapshot.to_dict() or {}).get("claimedAt")
        if isinstance(claimed_at, datetime) and now - claimed_at < CLAIM_STALE_AFTER:
            return False
        # Left by a process that stopped: taken over only if nobody changed it since it was read.
        try:
            await ref.update({"claimedAt": now, "expireAt": now + CLAIM_EXPIRE_AFTER}, option=db.write_option(last_update_time=snapshot.update_time))
            return True
        except (FailedPrecondition, NotFound):
            return False

    async def release(self, key: str) -> None:
        from app.services.firestore import get_db

        async def drop() -> bool:
            await get_db().collection(CLAIMS_COLLECTION).document(key).delete()
            return True

        # A start refused at this very moment can hold the document's lock: a claim left behind would refuse the next
        # start until it is stale, so the delete is tried again too.
        if not await settle(drop):
            logger.warning(f"[RC3-RUNNING] claim {key} still contended; it lapses after {CLAIM_STALE_AFTER}")


_claims: Claims = FirestoreClaims()


def _refusal(job_id: str | None) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": ALREADY_RUNNING,
            "message": "This is already running. The result will show here when it finishes.",
            "jobId": job_id,
        },
    )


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


# A job still ``pending`` this long after it was queued was never picked up (its worker message was lost): it no longer
# holds the step. A worker picks a job up in seconds; a backlog this long would be visible everywhere.
LOST_PENDING_AFTER = timedelta(minutes=30)


def _last_moved(job: dict[str, Any]) -> datetime | None:
    """When the job last changed (``updated_at``, else ``created_at``), as an aware datetime."""
    moved = _started({"created_at": job.get("updated_at")}) or _started(job)
    return moved


def running_match(
    jobs: list[dict[str, Any]], job_type: str, target: dict[str, Any], now: datetime | None = None
) -> dict[str, Any] | None:
    """The first job among ``jobs`` that still holds ``target``, or None.

    A job holds it while it is unfinished, nobody asked to stop it (Stop sets ``cancellation_requested``; the worker
    may take a while to see it), it moved within ``STUCK_AFTER`` (a crashed worker never marks its job failed) and,
    while still ``pending``, it was queued within ``LOST_PENDING_AFTER``.
    """
    fields = TARGET_FIELDS[job_type]
    moment = now or datetime.now(UTC)
    for job in jobs:
        if job.get("status") not in UNFINISHED or job.get("cancellation_requested"):
            continue
        moved = _last_moved(job)
        if moved is not None and moment - moved > STUCK_AFTER:
            continue
        queued = _started(job)
        if job.get("status") == "pending" and queued is not None and moment - queued > LOST_PENDING_AFTER:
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
    raise _refusal(job.get("id"))


async def create_once(
    project_id: str,
    job_type: str,
    target: dict[str, Any],
    create: Callable[[], Awaitable[T]],
    *,
    finder: Finder | None = None,
    claims: Claims | None = None,
) -> T:
    """Create the job only if no other start of the same work runs or is being created right now (409 otherwise)."""
    store = claims or _claims
    key = claim_key(project_id, job_type, target)
    try:
        claimed = await store.claim(key)
    except Exception:
        logger.warning(f"[RC3-RUNNING] claim for {job_type} {target} not written; submit let through", exc_info=True)
        claimed = None
    if claimed is False:
        logger.info(f"[RC3-RUNNING] {job_type} for {target} is being started by another request; refused")
        raise _refusal(None)
    try:
        await refuse_if_running(project_id, job_type, target, finder=finder)  # again, now that the claim is held
        return await create()
    finally:
        if claimed:
            try:
                await store.release(key)
            except Exception:
                logger.warning(f"[RC3-RUNNING] claim {key} not dropped; it lapses after {CLAIM_STALE_AFTER}", exc_info=True)
