"""GPU evaluator job management API endpoints (#868, WP2 of the AWS GPU eval lane).

In normal operation nothing calls `/submit` over HTTP — the pipeline handler that owns a
completed job chains the evaluator server-side (`process_gpu_eval_job.kiq`, mirroring how
the storyboard handler kicks DirectionAnalysis), the same way `/direction-analysis-jobs`
is chained internally rather than called by the frontend. This route exists per the
standard job-type contract so a run is queryable/cancellable, and so PD can trigger an
eval manually if a future workflow needs that.
"""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.models.job import (
    GpuEvalJobStatusResponse,
    GpuEvalJobSubmitRequest,
    JobError,
    JobSubmitResponse,
    JobType,
)
from app.services.firestore import get_job_queue_service
from app.workers.gpu_tasks import process_gpu_eval_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/gpu-eval-jobs", tags=["gpu-eval-jobs"])


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_gpu_eval_job(
    request: GpuEvalJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit a GPU evaluator job onto the "mithril_eval_gpu" queue."""
    logger.info(
        f"[GPU-EVAL-API] Received gpu_eval job for project {request.project_id}, "
        f"evaluator={request.evaluator}, source_job_id={request.source_job_id}"
    )

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.create_gpu_eval_job(request, user.uid)
    logger.info(f"[GPU-EVAL-API] Job created: {job.id}")

    await process_gpu_eval_job.kiq(job.id)
    logger.info(f"[GPU-EVAL-API] Job {job.id} queued successfully")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=GpuEvalJobStatusResponse)
async def get_gpu_eval_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> GpuEvalJobStatusResponse:
    """Get the current status of a GPU evaluator job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.GPU_EVAL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a gpu_eval job",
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

    return GpuEvalJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        verdict=job.gpu_eval_verdict,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_gpu_eval_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a GPU evaluator job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.GPU_EVAL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a gpu_eval job",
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

    logger.info(f"Cancellation requested for gpu_eval job {job_id} by user {user.uid}")

    return {
        "job_id": job_id,
        "message": "Cancellation requested",
    }
