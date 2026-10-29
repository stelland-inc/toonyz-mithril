"""RC3 story-understanding + script job API endpoints (#980).

Additive test lane: nothing here touches Story Adaptation, Storyboard or Direction
Analysis. The result is the run doc `projects/{projectId}/rc3Runs/{jobId}`, which the
frontend reads through Firestore.
"""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3ScriptJobStatusResponse,
    Rc3ScriptJobSubmitRequest,
)
from app.services.firestore import get_job_queue_service
from app.workers.tasks import process_rc3_script_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-script-jobs", tags=["rc3-script-jobs"])


async def _get_owned_job(job_id: str, user: AuthenticatedUser):
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )
    if job.type != JobType.RC3_SCRIPT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 script job",
        )
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )
    return job


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_script_job(
    request: Rc3ScriptJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit an RC3 story-understanding (01) + adaptation-script (02) job."""
    if request.llm_provider == "openai":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="RC3 script supports the gemini and anthropic providers only",
        )
    if not request.text.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No source text provided",
        )
    logger.info(
        f"[RC3-SCRIPT-API] Received job for project: {request.project_id}, "
        f"user: {user.uid}, text length: {len(request.text)} chars"
    )

    job = await get_job_queue_service().create_rc3_script_job(request, user.uid)
    await process_rc3_script_job.kiq(job.id)
    logger.info(f"[RC3-SCRIPT-API] Job {job.id} queued")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=Rc3ScriptJobStatusResponse)
async def get_rc3_script_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3ScriptJobStatusResponse:
    """Get the current status of an RC3 script job."""
    job = await _get_owned_job(job_id, user)

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3ScriptJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.id,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_rc3_script_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an RC3 script job."""
    job = await _get_owned_job(job_id, user)

    cancelled = await get_job_queue_service().mark_cancellation_requested(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for RC3 script job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
