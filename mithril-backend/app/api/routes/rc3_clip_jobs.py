"""RC3 clip job API endpoints (#983).

Additive test lane: nothing here touches A's video job. The result is the clip doc
`.../videoPlans/{planId}/clips/{shotId}`, which the frontend reads through Firestore.
"""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    require_project_access,
    require_series_of_project_access,
)
from app.api.rc3_spend import clip_ctx, enforce_spend
from app.config import get_settings
from app.core import rc3_auto_start, rc3_video, rc4_approved_clip
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3ClipJobStatusResponse,
    Rc3ClipJobSubmitRequest,
)
from app.services import provider_readiness, rc4_step3_staleness
from app.services.firestore import Rc3StoryboardRefused, get_job_queue_service, get_rc3_run_service
from app.services.rc3_running_guard import create_once, refuse_if_running
from app.workers.tasks import process_rc3_clip_job

logger = logging.getLogger(__name__)

# Phase 0 P0C-SW-2: the job submit checks the project's series too (its job reads that series); a link changed after
# the check is the series' shared 403 (P0-4i, SR-30).
router = APIRouter(prefix="/rc3-clip-jobs", tags=["rc3-clip-jobs"], route_class=SeriesCheckedRoute)


async def _get_owned_job(job_id: str, user: AuthenticatedUser):
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )
    if job.type != JobType.RC3_CLIP:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 clip job",
        )
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )
    return job


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_clip_job(
    request: Rc3ClipJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit an RC3 clip job (Generate or Redo)."""
    logger.info(
        f"[RC3-CLIP-API] Received job for project: {request.project_id}, "
        f"plan: {request.plan_id}, shot: {request.shot_id}, user: {user.uid}"
    )

    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    await require_series_of_project_access(request.project_id, user)  # Phase 0 P0C-SW-2: the job reads its series

    if get_settings().rc3_provider_readiness_enabled and not request.lane:
        await _require_ready_providers(request, user.uid)
    # Handoff P0-2: a second start of work still running is refused (409 already_running), not charged twice.
    await refuse_if_running(
        request.project_id, "rc3_clip", {"rc3_plan_id": request.plan_id, "rc3_shot_id": request.shot_id}
    )
    await enforce_spend(user.uid, "rc3_clip", clip_ctx(request))

    try:
        job = await create_once(
            request.project_id,
            "rc3_clip",
            {"rc3_plan_id": request.plan_id, "rc3_shot_id": request.shot_id},
            lambda: get_job_queue_service().create_rc3_clip_job(request, user.uid),
        )
    except Rc3StoryboardRefused as refused:
        code = (
            status.HTTP_409_CONFLICT
            if refused.reason in (
                "storyboard_not_approved",
                "frame_text_changed",
                "shot_input_changed",
                "plan_not_ready",
                "clip_generating",
                "script_changed",
                "sheets_changed",
                "step3_changed",  # CC-3
                "staging_not_approved",  # stage 2F
                rc4_approved_clip.REFUSED,  # stage 6
                "direction_changed",
            )
            else status.HTTP_404_NOT_FOUND
        )
        # Phase A review M-3: CC-3's refusal as {code, message}, every other as before.
        detail = rc4_step3_staleness.http_detail(refused.reason, str(refused))
        if refused.reason == "storyboard_not_approved" and rc3_video._warn_gate():  # #1120
            detail = rc3_auto_start.refusal_detail(
                refused.reason, str(refused), None,
                {"notReady": refused.not_ready or [], "review": refused.review or []})
        if refused.reason == rc4_approved_clip.REFUSED:
            detail = {"code": rc4_approved_clip.PICTURE_FIRST, "message": str(refused)}
        raise HTTPException(status_code=code, detail=detail) from refused

    await process_rc3_clip_job.kiq(job.id)
    logger.info(f"[RC3-CLIP-API] Job {job.id} queued")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=Rc3ClipJobStatusResponse)
async def get_rc3_clip_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3ClipJobStatusResponse:
    """Get the current status of an RC3 clip job."""
    job = await _get_owned_job(job_id, user)

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3ClipJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.rc3_run_id or "",
        direction_id=job.rc3_direction_id or "",
        storyboard_id=job.rc3_storyboard_id or "",
        plan_id=job.rc3_plan_id or "",
        shot_id=job.rc3_shot_id or "",
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_rc3_clip_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an RC3 clip job."""
    job = await _get_owned_job(job_id, user)

    cancelled = await get_job_queue_service().mark_cancellation_requested(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for RC3 clip job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }


async def _require_ready_providers(request: Rc3ClipJobSubmitRequest, user_id: str) -> None:
    """Audit P0.1 (VOX-01): refuse before anything is queued or paid when a provider this
    Generate, Redo or Re-voice needs has a missing, refused or exhausted key. A silent draft is
    the PD's explicit choice and is recorded on the plan."""
    runs = get_rc3_run_service()
    ids = (request.project_id, request.run_id, request.direction_id, request.storyboard_id)
    plan_doc = await runs.get_video_plan(*ids, request.plan_id)
    if not plan_doc:
        return  # create_rc3_clip_job refuses it with its own reason
    direction_doc = await runs.get_direction(request.project_id, request.run_id, request.direction_id)
    run_doc = await runs.get_run(request.project_id, request.run_id) or {}
    shot_order = [sid for job in (plan_doc.get("plan") or {}).get("jobs") or [] for sid in job.get("shot_ids") or []]
    if request.chain and request.shot_id in shot_order:
        shot_ids = set(shot_order[shot_order.index(request.shot_id):])
    else:
        shot_ids = {request.shot_id}
    problem = await provider_readiness.plan_problem(
        plan_doc, direction_doc, run_doc.get("script"), shot_ids=shot_ids,
        audio_mode=request.audio_mode, revoice=request.revoice,
    )
    if problem:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=problem)
    if request.audio_mode and request.audio_mode != plan_doc.get("audioMode"):
        await runs.update_video_plan(*ids, request.plan_id, {
            "audioMode": request.audio_mode,
            "audioModeBy": user_id,
            "audioModeAt": datetime.now(UTC).isoformat(),
        })
