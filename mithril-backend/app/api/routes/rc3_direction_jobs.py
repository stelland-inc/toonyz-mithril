"""RC3 direction (03) job API endpoints (#981).

Additive test lane: nothing here touches Story Adaptation, Storyboard or Direction
Analysis. The result is the direction doc
`projects/{projectId}/rc3Runs/{runId}/directions/{jobId}`, which the frontend reads
through Firestore.
"""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3DirectionJobStatusResponse,
    Rc3DirectionJobSubmitRequest,
)
from app.services.firestore import Rc3DirectionRefused, get_job_queue_service
from app.workers.tasks import process_rc3_direction_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-direction-jobs", tags=["rc3-direction-jobs"])


async def _get_owned_job(job_id: str, user: AuthenticatedUser):
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )
    if job.type != JobType.RC3_DIRECTION:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 direction job",
        )
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )
    return job


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_direction_job(
    request: Rc3DirectionJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit an RC3 direction (03) job on a run whose script is approved."""
    logger.info(
        f"[RC3-DIRECTION-API] Received job for project: {request.project_id}, "
        f"run: {request.run_id}, user: {user.uid}"
    )

    try:
        job = await get_job_queue_service().create_rc3_direction_job(request, user.uid)
    except Rc3DirectionRefused as refused:
        code = (
            status.HTTP_404_NOT_FOUND
            if refused.reason == "run_not_found"
            else status.HTTP_409_CONFLICT
        )
        raise HTTPException(status_code=code, detail=str(refused)) from refused

    await process_rc3_direction_job.kiq(job.id)
    logger.info(f"[RC3-DIRECTION-API] Job {job.id} queued")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=Rc3DirectionJobStatusResponse)
async def get_rc3_direction_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3DirectionJobStatusResponse:
    """Get the current status of an RC3 direction job."""
    job = await _get_owned_job(job_id, user)

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3DirectionJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.rc3_run_id or "",
        direction_id=job.id,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_rc3_direction_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an RC3 direction job."""
    job = await _get_owned_job(job_id, user)

    cancelled = await get_job_queue_service().mark_cancellation_requested(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for RC3 direction job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
