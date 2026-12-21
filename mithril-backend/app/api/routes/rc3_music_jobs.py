"""RC3 music job API endpoints (#1044).

Behind the RC3 kill-switch. The result is the track doc
`.../videoPlans/{planId}/musicTracks/{jobId}`, which the frontend reads through Firestore.
"""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    require_project_access,
    require_series_of_project_access,
)
from app.api.rc3_spend import enforce_spend
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3MusicJobStatusResponse,
    Rc3MusicJobSubmitRequest,
)
from app.services.firestore import Rc3StoryboardRefused, get_job_queue_service
from app.services.rc3_running_guard import create_once, refuse_if_running
from app.workers.tasks import process_rc3_music_job

logger = logging.getLogger(__name__)

# Phase 0 P0C-SW-2: the job submit checks the project's series too (its job reads that series); a link changed after
# the check is the series' shared 403 (P0-4i, SR-30).
router = APIRouter(prefix="/rc3-music-jobs", tags=["rc3-music-jobs"], route_class=SeriesCheckedRoute)


async def _get_owned_job(job_id: str, user: AuthenticatedUser):
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )
    if job.type != JobType.RC3_MUSIC:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 music job",
        )
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )
    return job


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_music_job(
    request: Rc3MusicJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit one RC3 music track for a plan's timeline."""
    logger.info(
        f"[RC3-MUSIC-API] Received job for project: {request.project_id}, "
        f"plan: {request.plan_id}, length: {request.length_sec}, user: {user.uid}"
    )

    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    await require_series_of_project_access(request.project_id, user)  # Phase 0 P0C-SW-2: the job reads its series

    # Handoff P0-2: a second start of work still running is refused (409 already_running), not charged twice.
    await refuse_if_running(request.project_id, "rc3_music", {"rc3_plan_id": request.plan_id})
    await enforce_spend(user.uid, "rc3_music")

    try:
        job = await create_once(
            request.project_id,
            "rc3_music",
            {"rc3_plan_id": request.plan_id},
            lambda: get_job_queue_service().create_rc3_music_job(request, user.uid),
        )
    except Rc3StoryboardRefused as refused:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(refused)
        ) from refused

    await process_rc3_music_job.kiq(job.id)
    logger.info(f"[RC3-MUSIC-API] Job {job.id} queued")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=Rc3MusicJobStatusResponse)
async def get_rc3_music_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3MusicJobStatusResponse:
    """Get the current status of an RC3 music job."""
    job = await _get_owned_job(job_id, user)

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3MusicJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.rc3_run_id or "",
        direction_id=job.rc3_direction_id or "",
        storyboard_id=job.rc3_storyboard_id or "",
        plan_id=job.rc3_plan_id or "",
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_rc3_music_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an RC3 music job."""
    job = await _get_owned_job(job_id, user)

    cancelled = await get_job_queue_service().mark_cancellation_requested(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for RC3 music job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
