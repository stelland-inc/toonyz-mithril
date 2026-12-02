"""RC3 semantic review job API endpoints (#1059).

Additive test lane behind the RC3 kill-switch and ``rc3_semantic_review_enabled``: with it off a submit is a 404. The
result is ``projects/{projectId}/rc3Runs/{runId}/semanticReviews/{jobId}``, which the frontend reads through Firestore.
Any user who may submit an RC3 script may start a review, and the one who starts it pays (D9).
"""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import rc3_semantic_review as core
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3SemanticReviewJobStatusResponse,
    Rc3SemanticReviewJobSubmitRequest,
)
from app.services.firestore import Rc3SemanticReviewRefused, get_job_queue_service
from app.workers.handlers.rc3_semantic_review_generation import enqueue

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-semantic-review-jobs", tags=["rc3-semantic-review-jobs"])


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_semantic_review_job(
    request: Rc3SemanticReviewJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Start one meaning review of a run's current script."""
    if not get_settings().rc3_semantic_review_enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": core.GATE_OFF, "message": core.MESSAGES[core.GATE_OFF]},
        )
    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)

    await enforce_spend(user.uid, "rc3_semantic_review")

    try:
        job = await get_job_queue_service().create_rc3_semantic_review_job(
            request.project_id, request.run_id, request.script_digest, user.uid, core.MANUAL
        )
    except Rc3SemanticReviewRefused as refused:
        raise HTTPException(
            status_code=(
                status.HTTP_404_NOT_FOUND
                if refused.reason == core.RUN_NOT_FOUND
                else status.HTTP_409_CONFLICT
            ),
            detail={"code": refused.reason, "message": str(refused)},
        ) from refused
    await enqueue(job)
    logger.info(f"[RC3-REVIEW-API] Job {job.id} queued by {user.uid}")

    return JobSubmitResponse(job_id=job.id, status=job.status, created_at=job.created_at)


@router.get("/{job_id}/status", response_model=Rc3SemanticReviewJobStatusResponse)
async def get_rc3_semantic_review_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3SemanticReviewJobStatusResponse:
    """Get the current status of an RC3 semantic review job. Its own user only."""
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job {job_id} not found")
    if job.type != JobType.RC3_SEMANTIC_REVIEW:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 semantic review job",
        )
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="You do not have access to this job"
        )

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3SemanticReviewJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.rc3_run_id or "",
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )
