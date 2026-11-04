"""RC3 frame job API endpoints (#982): draw or redraw one shot first frame.

Additive test lane. The result is the frame doc
`.../storyboards/{storyboardId}/frames/{shotId}`, which the frontend reads through Firestore.
"""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3FrameJobStatusResponse,
    Rc3FrameJobSubmitRequest,
)
from app.services.firestore import Rc3StoryboardRefused, get_job_queue_service
from app.workers.tasks import process_rc3_frame_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-frame-jobs", tags=["rc3-frame-jobs"])


async def _get_owned_job(job_id: str, user: AuthenticatedUser):
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )
    if job.type != JobType.RC3_FRAME:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 frame job",
        )
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )
    return job


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_frame_job(
    request: Rc3FrameJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit an RC3 frame job (draw or redraw one shot)."""
    logger.info(
        f"[RC3-FRAME-API] Received job for project: {request.project_id}, "
        f"run: {request.run_id}, storyboard: {request.storyboard_id}, "
        f"shot: {request.shot_id}, user: {user.uid}"
    )

    try:
        job = await get_job_queue_service().create_rc3_frame_job(request, user.uid)
    except Rc3StoryboardRefused as refused:
        code = (
            status.HTTP_409_CONFLICT
            if refused.reason in (
                "storyboard_not_ready",
                "frame_drawing",
                "script_changed",
                "sheets_changed",
                "direction_changed",
            )
            else status.HTTP_404_NOT_FOUND
        )
        raise HTTPException(status_code=code, detail=str(refused)) from refused

    await process_rc3_frame_job.kiq(job.id)
    logger.info(f"[RC3-FRAME-API] Job {job.id} queued")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=Rc3FrameJobStatusResponse)
async def get_rc3_frame_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3FrameJobStatusResponse:
    """Get the current status of an RC3 frame job."""
    job = await _get_owned_job(job_id, user)

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3FrameJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.rc3_run_id or "",
        direction_id=job.rc3_direction_id or "",
        storyboard_id=job.rc3_storyboard_id or "",
        shot_id=job.rc3_shot_id or "",
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_rc3_frame_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an RC3 frame job."""
    job = await _get_owned_job(job_id, user)

    cancelled = await get_job_queue_service().mark_cancellation_requested(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for RC3 frame job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
