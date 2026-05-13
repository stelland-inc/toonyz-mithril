"""Direction Analysis job management API endpoints."""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    DirectionAnalysisJobSubmitRequest,
    DirectionAnalysisJobStatusResponse,
)
from app.services.firestore import get_job_queue_service
from app.workers.tasks import process_direction_analysis_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/direction-analysis-jobs", tags=["direction-analysis-jobs"])


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_direction_analysis_job(
    request: DirectionAnalysisJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """
    Submit a direction analysis job.

    Reads storyboard clips from Firestore, classifies each clip's scene archetype,
    generates Seedance-style dynamic/static descriptions, and writes final
    soraVideoPrompt / veoVideoPrompt back to the clips.
    """
    logger.info(f"[DIRECTION-ANALYSIS-API] Received direction analysis job for project: {request.project_id}")
    logger.info(f"[DIRECTION-ANALYSIS-API] User: {user.uid}, Part: {request.part_index}")

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.create_direction_analysis_job(request, user.uid)
    logger.info(f"[DIRECTION-ANALYSIS-API] Job created: {job.id}")

    await process_direction_analysis_job.kiq(job.id, request.api_key)
    logger.info(f"[DIRECTION-ANALYSIS-API] Job {job.id} queued successfully")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=DirectionAnalysisJobStatusResponse)
async def get_direction_analysis_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> DirectionAnalysisJobStatusResponse:
    """Get the current status of a direction analysis job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.DIRECTION_ANALYSIS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a direction analysis job",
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

    return DirectionAnalysisJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        clips_count=job.direction_analysis_clips_count,
        completed_count=job.direction_analysis_completed_count,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_direction_analysis_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a direction analysis job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.DIRECTION_ANALYSIS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a direction analysis job",
        )

    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )

    cancelled = await job_queue_service.mark_cancellation_requested(job_id)

    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for direction analysis job {job_id} by user {user.uid}")

    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
