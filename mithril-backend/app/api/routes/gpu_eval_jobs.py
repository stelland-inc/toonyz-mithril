"""GPU evaluator job management API endpoints (#868, WP2 of the AWS GPU eval lane).

In normal operation nothing calls `/submit` over HTTP — the pipeline handler that owns a
completed job chains the evaluator server-side by writing a PENDING gpu_eval job doc
(`create_gpu_eval_job`), the same way `/direction-analysis-jobs` is chained internally
rather than called by the frontend. This route exists per the standard job-type contract
so a run is queryable/cancellable, and so PD can trigger an eval manually if a future
workflow needs that.

This does NOT enqueue onto a Taskiq queue itself (#868 amendment) — `gpu_poller.py` does,
running colocated with the Redis the GPU workers actually consume. The backend's own
Redis (Seoul) and the GPU box's Redis (us-east-2, local) are different Redises; pushing a
Taskiq message here would target the wrong one on the real deploy. Firestore is the only
channel that crosses that region boundary, same as everywhere else in this architecture.

Phase 0 P0-4j (SR-32): `/submit` checks the request's project (``require_project_access``'s rule: its owner, or an
admin by ``mithrilUsers``) and then that the source job is a job of that project, before it looks for an earlier
evaluation (the 409 answer), writes the job doc or lets the poller queue it. The worker writes its verdict into the
source job named on that doc, so the source job is checked here. A missing, malformed or another project's source job
gets the same refusal as another user's project.
"""

import logging
import re

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access
from app.models.job import (
    GpuEvalJobStatusResponse,
    GpuEvalJobSubmitRequest,
    JobError,
    JobSubmitResponse,
    JobType,
)
from app.services.firestore import DuplicateGpuEvalJob, get_job_queue_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/gpu-eval-jobs", tags=["gpu-eval-jobs"])

# A job ID as the server makes them: one Firestore path segment.
_JOB_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _forbidden() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={"code": "forbidden", "message": "Only the project's owner or an admin can do this"},
    )


async def _require_source_job_of_project(job_queue_service, source_job_id: str, project_id: str) -> None:
    """Phase 0 P0-4j (SR-32): 403 unless ``source_job_id`` names a stored job of ``project_id`` (already checked)."""
    if not (isinstance(source_job_id, str) and _JOB_ID.fullmatch(source_job_id)):
        raise _forbidden()
    source = await job_queue_service.get_job(source_job_id)
    if source is None or source.project_id != project_id:
        raise _forbidden()


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_gpu_eval_job(
    request: GpuEvalJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Create a PENDING GPU evaluator job doc. `gpu_poller.py` enqueues it."""
    logger.info(
        f"[GPU-EVAL-API] Received gpu_eval job for project {request.project_id}, "
        f"evaluator={request.evaluator}, source_job_id={request.source_job_id}"
    )

    await require_project_access(request.project_id, user)  # Phase 0 P0-4j (SR-32)
    job_queue_service = get_job_queue_service()
    await _require_source_job_of_project(job_queue_service, request.source_job_id, request.project_id)

    try:
        job = await job_queue_service.create_gpu_eval_job(request, user.uid)
    except DuplicateGpuEvalJob as exc:
        # 409, not a silent no-op and not a second job. One (source job, evaluator) pair
        # owns exactly one verdict doc, and a human reviewer's decision joins to it by that
        # pair — so a duplicate would replace a data point rather than add one, and could
        # re-point an existing review at a verdict nobody judged (#870's FP rate). Pass
        # replace_existing to re-evaluate deliberately.
        logger.warning(f"[GPU-EVAL-API] duplicate submit rejected: {exc}")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": str(exc),
                "source_job_id": exc.source_job_id,
                "evaluator": exc.evaluator,
                "existing_jobs": [
                    {"job_id": job_id, "status": job_status}
                    for job_id, job_status in exc.existing
                ],
                "hint": "set replace_existing to re-evaluate; the prior verdict is archived",
            },
        ) from exc

    logger.info(f"[GPU-EVAL-API] Job created: {job.id}, awaiting gpu_poller pickup")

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
