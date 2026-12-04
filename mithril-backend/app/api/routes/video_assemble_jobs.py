"""Video assemble API endpoints — concat + dual audio-route mux."""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.video_job_access import (
    MAX_RESTYLE_JOBS,
    VideoJobRefused,
    check_project,
    check_restyle_job,
    check_source,
    restyle_ids_ok,
)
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

    if not request.restyle_job_ids or len(request.restyle_job_ids) > MAX_RESTYLE_JOBS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"restyle_job_ids must name 1 to {MAX_RESTYLE_JOBS} jobs",
        )

    job_queue_service = get_job_queue_service()

    # SR-13 (Phase 0, P0-4d): the project, every restyle job it names (a video_restyle job on the same project, read
    # server-side) and the audio it fetches (a key of the project on the videos CDN), checked before the job exists.
    try:
        if not restyle_ids_ok(request.restyle_job_ids):
            raise VideoJobRefused()
        await check_project(user, request.project_id)
        for restyle_job_id in dict.fromkeys(request.restyle_job_ids):
            check_restyle_job(await job_queue_service.get_job(restyle_job_id), request.project_id)
        if request.audio_url:
            await check_source(user, request.project_id, request.audio_url)
    except VideoJobRefused:
        logger.warning(f"[VIDEO-ASSEMBLE-API] refused (no access to the project, a job or a file) user={user.uid}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Only the project's owner or an admin can assemble these files"},
        ) from None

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
