"""Audio embed API endpoints — single-clip TTS + mux, auto-chained after clip video completes (#801)."""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.video_key_access import AudioJobRefused, check_audio_job
from app.models.job import (
    AudioEmbedJobStatusResponse,
    AudioEmbedJobSubmitRequest,
    JobError,
    JobStatus,
    JobSubmitResponse,
)
from app.services.firestore import get_job_queue_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/audio-embed-jobs", tags=["audio-embed"])


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_audio_embed_job(
    request: AudioEmbedJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit a single-clip audio embed job (TTS + mux directly into a clip's video)."""
    from app.workers.tasks import process_audio_embed_job

    if not request.video_s3_file_name and not request.prewarm_only:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="video_s3_file_name is required",
        )

    # SR-12 (Phase 0, P0-4c): the project, the video and any cached audio the job reads, and the dialogue hash its
    # speech-cache key is built from, checked before the job exists.
    try:
        await check_audio_job(
            user,
            request.project_id,
            [request.video_s3_file_name, request.cached_audio_s3_key],
            dialogue_hash=request.dialogue_hash,
        )
    except AudioJobRefused as refused:
        logger.warning(
            f"[AUDIO-EMBED-API] refused ({'malformed hash' if refused.invalid else 'no access to the project or a file'}) "
            f"user={user.uid}"
        )
        if refused.invalid:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "invalid_dialogue_hash", "message": "The dialogue hash is malformed"},
            ) from None
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Only the project's owner or an admin can embed these files"},
        ) from None

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.create_audio_embed_job(request, user.uid)

    logger.info(
        f"[AUDIO-EMBED-API] Job {job.id} submitted by user {user.uid} "
        f"for project {request.project_id} scene={request.scene_index} "
        f"clip={request.clip_index} variant={request.variant}"
    )

    await process_audio_embed_job.kiq(job.id, request.api_key)

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=AudioEmbedJobStatusResponse)
async def get_audio_embed_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> AudioEmbedJobStatusResponse:
    """Get the current status of an audio embed job."""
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

    return AudioEmbedJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        scene_index=job.audio_embed_scene_index or 0,
        clip_index=job.audio_embed_clip_index or 0,
        variant=job.audio_embed_variant or "A",
        muxed_s3_file_name=job.audio_embed_muxed_s3_file_name,
        dialogue_audio_s3_key=job.audio_embed_result_audio_s3_key,
        dialogue_hash=job.audio_embed_dialogue_hash,
        cache_hit=job.audio_embed_cache_hit,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel", response_model=dict)
async def cancel_audio_embed_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an audio embed job."""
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
        f"[AUDIO-EMBED-API] Cancellation requested for job {job_id} by user {user.uid}"
    )
    return {"message": "Cancellation requested"}
