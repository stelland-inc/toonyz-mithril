"""Video Splitter API endpoints."""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.video_job_access import VideoJobRefused, check_source
from app.models.job import (
    JobError,
    JobStatus,
    JobSubmitResponse,
    VideoSplitterJobStatusResponse,
    VideoSplitterJobSubmitRequest,
)
from app.services.firestore import get_job_queue_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/video-splitter-jobs", tags=["video-splitter"])


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_video_splitter_job(
    request: VideoSplitterJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """
    Submit a video splitter job.

    Given an S3 video URL, the job will:
    1. Probe the video with ffprobe
    2. Detect shots via PySceneDetect
    3. Sub-split shots > 10s into ≤ 10s segments (snapped to {5, 8, 10}s)
    4. Extract original audio
    5. Write the shot manifest and audio URL to Firestore
    """
    from app.workers.tasks import process_video_splitter_job

    # SR-14 (Phase 0, P0-4d): the project and the video the job fetches (a key of the project on the videos CDN),
    # checked before the job exists.
    try:
        await check_source(user, request.project_id, request.s3_video_url)
    except VideoJobRefused:
        logger.warning(f"[VIDEO-SPLITTER-API] refused (no access to the project or the file) user={user.uid}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Only the project's owner or an admin can split this video"},
        ) from None

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.create_video_splitter_job(request, user.uid)

    logger.info(
        f"[VIDEO-SPLITTER-API] Job {job.id} submitted by user {user.uid} "
        f"for project {request.project_id}"
    )

    await process_video_splitter_job.kiq(job.id, request.s3_video_url, request.api_key)

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=VideoSplitterJobStatusResponse)
async def get_video_splitter_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> VideoSplitterJobStatusResponse:
    """Get the current status of a video splitter job."""
    from app.models.job import ShotSegment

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

    shots = None
    if job.shot_manifest:
        try:
            shots = [ShotSegment(**seg) for seg in job.shot_manifest]
        except Exception:
            logger.warning(f"[VIDEO-SPLITTER-API] Failed to parse shot_manifest for job {job_id}")

    return VideoSplitterJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        shots=shots,
        audio_url=job.audio_url,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel", response_model=dict)
async def cancel_video_splitter_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a video splitter job."""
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
        f"[VIDEO-SPLITTER-API] Cancellation requested for job {job_id} by user {user.uid}"
    )
    return {"message": "Cancellation requested"}
