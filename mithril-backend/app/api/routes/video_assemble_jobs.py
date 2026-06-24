"""Video assemble API endpoints — concat + dual audio-route mux."""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.models.job import (
    JobError,
    JobStatus,
    JobSubmitResponse,
    VideoAssembleJobStatusResponse,
    VideoAssembleJobSubmitRequest,
)
from app.services.firestore import get_job_queue_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/video-assemble-jobs", tags=["video-assemble"])


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_assemble_job(
    request: VideoAssembleJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit a video assemble job (concat restyled segments + audio mux)."""
    from app.workers.tasks import process_video_assemble_job

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.create_video_assemble_job(request, user.uid)

    logger.info(
        f"[VIDEO-ASSEMBLE-API] Job {job.id} submitted by user {user.uid} "
        f"for project {request.project_id} restyle_count={len(request.restyle_job_ids)}"
    )

    await process_video_assemble_job.kiq(job.id)

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=VideoAssembleJobStatusResponse)
async def get_assemble_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> VideoAssembleJobStatusResponse:
    """Get the current status of a video assemble job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return VideoAssembleJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        assembled_video_url=job.assembled_video_url,
        restyle_job_ids=job.restyle_job_ids or [],
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel", response_model=dict)
async def cancel_assemble_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a video assemble job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )

    terminal_statuses = {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
    if job.status in terminal_statuses:
        return {"message": f"Job is already in terminal state: {job.status.value}"}

    await job_queue_service.mark_cancellation_requested(job_id)
    logger.info(
        f"[VIDEO-ASSEMBLE-API] Cancellation requested for job {job_id} by user {user.uid}"
    )
    return {"message": "Cancellation requested"}
