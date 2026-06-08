"""Webtoon panel reframe job management API endpoints."""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.models.job import (
    JobError,
    JobStatus,
    JobType,
    WebtoonPanelRequest,
    WebtoonPanelResponse,
    WebtoonPanelStatusResponse,
)
from app.services.firestore import get_job_queue_service
from app.workers.tasks import process_webtoon_reframe_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webtoon-reframe-jobs", tags=["webtoon-reframe-jobs"])


@router.post("/submit", response_model=WebtoonPanelResponse)
async def submit_webtoon_reframe_job(
    request: WebtoonPanelRequest,
    user: AuthenticatedUser,
) -> WebtoonPanelResponse:
    """
    Submit a webtoon panel reframe job.

    Two-step pipeline: clean (remove bubbles/text/borders) then reframe
    (outpaint to target webtoon dimensions with reserved bubble regions).
    Use the returned job_id to poll for status.
    """
    logger.info("[WEBTOON-REFRAME-API] ========== Received webtoon reframe job ==========")
    logger.info(f"[WEBTOON-REFRAME-API] User: {user.uid}, Project: {request.project_id}")
    logger.info(
        f"[WEBTOON-REFRAME-API] Page: {request.page_index}, Panel: {request.panel_index}"
    )
    logger.info(
        f"[WEBTOON-REFRAME-API] Target: {request.target_width}px @ {request.target_aspect_ratio:.2f} ratio"
    )
    logger.info(
        f"[WEBTOON-REFRAME-API] Reserved regions: {len(request.reserved_regions)}, "
        f"has previous ref: {bool(request.previous_reframed_ref)}"
    )

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.create_webtoon_panel_job(request, user.uid)
    logger.info(f"[WEBTOON-REFRAME-API] Job created: {job.id}")

    await process_webtoon_reframe_job.kiq(job.id, request.api_key)
    logger.info(f"[WEBTOON-REFRAME-API] Job {job.id} queued successfully")

    return WebtoonPanelResponse(
        job_id=job.id,
        status=job.status,
    )


@router.get("/{job_id}/status", response_model=WebtoonPanelStatusResponse)
async def get_webtoon_reframe_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> WebtoonPanelStatusResponse:
    """Get the current status of a webtoon panel reframe job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.WEBTOON_PANEL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a webtoon reframe job",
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

    return WebtoonPanelStatusResponse(
        job_id=job.id,
        page_index=job.page_index or 0,
        panel_index=job.clip_index or 0,  # clip_index repurposed to hold panel_index
        status=job.status,
        progress=job.progress,
        reframed_image_ref=job.webtoon_reframed_image_ref,
        image_url=job.image_url,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_webtoon_reframe_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a webtoon panel reframe job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.WEBTOON_PANEL:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a webtoon reframe job",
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

    logger.info(f"Cancellation requested for webtoon reframe job {job_id} by user {user.uid}")

    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
