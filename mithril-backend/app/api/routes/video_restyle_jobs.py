"""Video restyle (style-transfer) API endpoints."""

import logging
import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.models.job import (
    JobError,
    JobStatus,
    JobStatusResponse,
    JobSubmitResponse,
    VideoRestyleJobSubmitRequest,
)
from app.services.firestore import get_job_queue_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/video-restyle-jobs", tags=["video-restyle"])


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_restyle_job(
    request: VideoRestyleJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """
    Submit a single video restyle job.

    Accepts one shot segment URL, calls Seedance reference-to-video,
    and returns a restyled 2D clip stored in S3.
    """
    from app.workers.tasks import process_video_restyle_job

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.create_video_restyle_job(request, user.uid)

    logger.info(
        f"[VIDEO-RESTYLE-API] Job {job.id} submitted by user {user.uid} "
        f"for project {request.project_id} "
        f"shot={request.shot_index} segment={request.segment_index}"
    )

    await process_video_restyle_job.kiq(job.id, request.api_key)

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.post("/submit-batch", response_model=list[JobSubmitResponse])
async def submit_restyle_batch(
    requests: list[VideoRestyleJobSubmitRequest],
    user: AuthenticatedUser,
) -> list[JobSubmitResponse]:
    """
    Submit multiple video restyle jobs.

    Each request is enqueued independently. Returns one JobSubmitResponse
    per item in the same order as the input list.
    """
    from app.workers.tasks import process_video_restyle_job

    job_queue_service = get_job_queue_service()
    responses: list[JobSubmitResponse] = []

    for request in requests:
        job = await job_queue_service.create_video_restyle_job(request, user.uid)

        logger.info(
            f"[VIDEO-RESTYLE-API] Batch job {job.id} submitted by user {user.uid} "
            f"for project {request.project_id} "
            f"shot={request.shot_index} segment={request.segment_index}"
        )

        await process_video_restyle_job.kiq(job.id, request.api_key)

        responses.append(
            JobSubmitResponse(
                job_id=job.id,
                status=job.status,
                created_at=job.created_at,
            )
        )

    return responses


@router.get("/{job_id}/status", response_model=JobStatusResponse)
async def get_restyle_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> JobStatusResponse:
    """Get the current status of a video restyle job."""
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

    return JobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        provider_job_id=job.provider_job_id,
        video_url=job.video_url,
        s3_file_name=job.s3_file_name,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel", response_model=dict)
async def cancel_restyle_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a video restyle job."""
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
        f"[VIDEO-RESTYLE-API] Cancellation requested for job {job_id} by user {user.uid}"
    )
    return {"message": "Cancellation requested"}
