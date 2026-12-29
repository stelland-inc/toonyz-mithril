"""Money already committed to an account's unfinished RC3 jobs (#1053 step 16).

A job is charged when it finishes, so a balance read while other jobs run is too high: two clips
submitted a minute apart both saw $0.86 and together spent $1.22. The spend check subtracts what
this module returns, the estimate of every RC3 job the account has not finished yet.

No release logic: a job stops counting the moment it completes (its real charge is booked) or
fails, or once it has sat unfinished past ``STUCK_AFTER``. Fail-open: any read error counts as
nothing committed, which is the pre-fix behavior.
"""

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from app.services import picture_price
from app.core import credit_limit, direction_test
from app.services.firestore import get_db, get_rc3_run_service

logger = logging.getLogger(__name__)

UNFINISHED = ["pending", "submitted", "polling", "preparing", "generating", "uploading"]

# A job unfinished for longer than this is stuck (a crashed worker never marks it failed); it holds
# no money. The slowest RC3 job, a 15 s clip render, takes minutes.
STUCK_AFTER = timedelta(hours=2)

# Seedance's longest request; a clip whose plan cannot be read is counted at this length.
MAX_CLIP_SEC = 15.0


def _narrative_plan_on() -> bool:
    """12-17: Step 2 makes one more call with the narrative plan on (``credit_limit.NARRATIVE_PLAN_USD``)."""
    from app.config import get_settings

    return bool(get_settings().rc4_narrative_plan_enabled)


def _started(job: dict[str, Any]) -> datetime | None:
    """The job's ``created_at`` as an aware datetime, whether stored as a timestamp or ISO text."""
    value = job.get("created_at")
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def _clip_duration(job: dict[str, Any], plans: dict[str, Any]) -> float:
    """The planned seconds of a clip job's shot, reading each plan once."""
    key = job.get("rc3_plan_id") or ""
    if key not in plans:
        try:
            plans[key] = await get_rc3_run_service().get_video_plan(
                job.get("project_id"),
                job.get("rc3_run_id"),
                job.get("rc3_direction_id"),
                job.get("rc3_storyboard_id"),
                key,
            )
        except Exception:
            logger.warning(f"[RC3-SPEND] plan {key} unreadable; clip counted at {MAX_CLIP_SEC}s", exc_info=True)
            plans[key] = None
    shot = job.get("rc3_shot_id")
    for plan_job in (((plans[key] or {}).get("plan") or {}).get("jobs") or []):
        if shot in (plan_job.get("shot_ids") or [])[:1]:
            return float(plan_job.get("request_duration_sec") or 0.0)
    return MAX_CLIP_SEC


async def _frame_price(project_id: str | None, prices: dict[str | None, float]) -> float:
    """One keyframe of ``project_id`` by who draws it there (#1200), reading each project once."""
    if project_id not in prices:
        try:
            prices[project_id] = await picture_price.project_frame_usd(project_id)
        except Exception:
            logger.warning(f"[RC3-SPEND] the picture model of {project_id} is unreadable", exc_info=True)
            prices[project_id] = credit_limit.FRAME_USD  # the dearest
    return prices[project_id]


async def _chain_pictures(jobs: list[dict[str, Any]]) -> dict[str, int]:
    """Per project, the pictures the live keyframe chains among ``jobs`` will still draw after the ones their own jobs are at. Each
    shot of a storyboard counts once, however many chains reach it. Unreadable: none, as everything here."""
    from app.services import rc3_keyframe_start as keyframes

    boards: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for job in jobs:
        if job.get("type") == "rc3_frame" and job.get("rc3_chain"):
            ids = tuple(str(job.get(k) or "") for k in ("project_id", "rc3_run_id", "rc3_direction_id", "rc3_storyboard_id"))
            boards.setdefault(ids, []).append(job)
    if not boards:
        return {}  # no chain: nothing to read (and no store opened)
    waiting: dict[str, int] = {}
    try:
        runs = get_rc3_run_service()
    except Exception:
        logger.warning("[RC3-SPEND] the keyframe store is unavailable; counting no waiting keyframes", exc_info=True)
        return {}
    for ids, chained in boards.items():
        try:
            direction = (await runs.get_direction(*ids[:3]) or {}).get("direction")
            frames = {f["shotId"]: f for f in await runs.list_frames(*ids)}
        except Exception:
            logger.warning(f"[RC3-SPEND] the keyframes waiting in {ids[-1]} are unreadable; counting none", exc_info=True)
            continue
        ahead = {s for j in chained for s in keyframes.pictures_ahead(
            direction, frames, str(j.get("rc3_shot_id") or ""), bool(j.get("rc3_chain_redraw")))}
        waiting[ids[0]] = waiting.get(ids[0], 0) + len(ahead - {j.get("rc3_shot_id") for j in chained})
    return waiting


async def committed_usd(user_id: str, exclude_job_id: str | None = None) -> float:
    """Sum of the estimates of ``user_id``'s unfinished RC3 jobs, ``exclude_job_id`` left out.

    A storyboard counts its text only: it starts no keyframe. The keyframes a person started that still wait
    their turn have no job yet; they are counted with the job their chain is at. A job that books several calls while it runs (script, video request) is
    counted in full on top of what it already booked, so the check errs on the side of refusing.
    """
    try:
        query = (
            get_db()
            .collection("job_queue")
            .where("user_id", "==", user_id)
            .where("status", "in", UNFINISHED)
        )
        jobs = [(doc.id, doc.to_dict() or {}) async for doc in query.stream()]
    except Exception:
        logger.warning(f"[RC3-SPEND] unfinished jobs unreadable for {user_id}; counting none", exc_info=True)
        return 0.0

    total = 0.0
    plans: dict[str, Any] = {}
    prices: dict[str | None, float] = {}
    counted: list[dict[str, Any]] = []
    cutoff = datetime.now(UTC) - STUCK_AFTER
    for job_id, job in jobs:
        job_type = str(job.get("type") or "")
        is_test = job_type == "video" and job.get("project_id") == direction_test.PROJECT_ID
        if job_id == exclude_job_id or not (job_type.startswith("rc3_") or is_test):
            continue
        started = _started(job)
        if started is not None and started < cutoff:
            continue
        if job_type in credit_limit.UNCHECKED_JOB_TYPES:
            continue
        counted.append(job)
        if is_test:
            total += credit_limit.estimate_usd("direction_test", {"duration_sec": float(job.get("duration") or 0.0)})
        elif job_type == "rc3_clip":
            total += credit_limit.estimate_usd(job_type, {"duration_sec": await _clip_duration(job, plans)})
        elif job_type == "rc3_script":
            total += credit_limit.estimate_usd(job_type, {"narrative_plan": _narrative_plan_on()})
        elif job_type == "rc3_frame":
            total += await _frame_price(job.get("project_id"), prices)
        else:
            total += credit_limit.estimate_usd(job_type)
    for project_id, pictures in (await _chain_pictures(counted)).items():
        if pictures:
            total += await _frame_price(project_id, prices) * pictures
    return round(total, 6)
