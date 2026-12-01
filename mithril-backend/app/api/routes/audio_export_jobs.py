"""Audio export API endpoints — multi-clip TTS + mux + zip (#795)."""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.video_key_access import AudioJobRefused, check_audio_job
from app.models.job import (
    AudioExportJobStatusResponse,
    AudioExportJobSubmitRequest,
    JobError,
    JobStatus,
    JobSubmitResponse,
)
from app.services.firestore import get_job_queue_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/audio-export-jobs", tags=["audio-export"])

# At most this many clips per export, refused before any lookup (as the video ZIP and the Next.js export).
MAX_CLIPS = 200


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_audio_export_job(
    request: AudioExportJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit an audio export job (TTS + mux + zip for a project's clips)."""
    from app.workers.tasks import process_audio_export_job

    if not request.clips:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="clips must be a non-empty array",
        )
    if len(request.clips) > MAX_CLIPS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"At most {MAX_CLIPS} clips per export",
        )

    # SR-12 (Phase 0, P0-4c): the project, and every video the export reads, checked before the job exists.
    try:
        await check_audio_job(user, request.project_id, [clip.videoS3FileName for clip in request.clips])
    except AudioJobRefused:
        logger.warning(f"[AUDIO-EXPORT-API] refused (no access to the project or a file) user={user.uid}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Only the project's owner or an admin can export these files"},
        ) from None

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.create_audio_export_job(request, user.uid)

    logger.info(
        f"[AUDIO-EXPORT-API] Job {job.id} submitted by user {user.uid} "
        f"for project {request.project_id} clip_count={len(request.clips)}"
    )

    await process_audio_export_job.kiq(job.id, request.api_key)

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=AudioExportJobStatusResponse)
async def get_audio_export_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> AudioExportJobStatusResponse:
    """Get the current status of an audio export job."""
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

    return AudioExportJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        audio_export_url=job.audio_export_url,
        clip_count=len(job.audio_export_clips or []),
        completed_count=job.audio_export_completed_count or 0,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel", response_model=dict)
async def cancel_audio_export_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an audio export job."""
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
        f"[AUDIO-EXPORT-API] Cancellation requested for job {job_id} by user {user.uid}"
    )
    return {"message": "Cancellation requested"}
