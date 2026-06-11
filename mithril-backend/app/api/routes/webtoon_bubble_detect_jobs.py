"""Webtoon bubble detect job management API endpoints."""

import logging

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.models.job import (
    JobError,
    JobType,
    WebtoonBubbleDetectRequest,
    WebtoonBubbleDetectResponse,
    WebtoonBubbleDetectResult,
    WebtoonBubbleDetectStatusResponse,
    BubbleItem,
)
from app.services.firestore import get_job_queue_service
from app.workers.tasks import process_webtoon_bubble_detect_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webtoon-bubble-detect-jobs", tags=["webtoon-bubble-detect-jobs"])


@router.post("/submit", response_model=WebtoonBubbleDetectResponse)
async def submit_webtoon_bubble_detect_job(
    request: WebtoonBubbleDetectRequest,
    user: AuthenticatedUser,
) -> WebtoonBubbleDetectResponse:
    """
    Submit a webtoon bubble detection job.

    Detects speech/thought bubbles on the full manga page (pre-crop), assigns each
    bubble to one owner panel by max-overlap, crops and uploads each bubble to S3,
    and writes metadata to Firestore.

    Use the returned job_id to poll for status.
    """
    logger.info(
        f"[BUBBLE-DETECT-API] ========== Received bubble detect job =========="
    )
    logger.info(
        f"[BUBBLE-DETECT-API] User: {user.uid}, Project: {request.project_id}, "
        f"Page: {request.page_index}, Panels: {len(request.panel_bboxes)}"
    )

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.create_webtoon_bubble_detect_job(request, user.uid)
    logger.info(f"[BUBBLE-DETECT-API] Job created: {job.id}")

    await process_webtoon_bubble_detect_job.kiq(job.id, request.api_key)
    logger.info(f"[BUBBLE-DETECT-API] Job {job.id} queued successfully")

    return WebtoonBubbleDetectResponse(
        job_id=job.id,
        status=job.status,
    )


@router.get("/{job_id}/status", response_model=WebtoonBubbleDetectStatusResponse)
async def get_webtoon_bubble_detect_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> WebtoonBubbleDetectStatusResponse:
    """Get the current status of a webtoon bubble detect job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.WEBTOON_BUBBLE_DETECT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a webtoon bubble detect job",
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

    result = None
    if job.bubble_detect_result is not None:
        try:
            result = WebtoonBubbleDetectResult(
                bubbles=[BubbleItem(**b) for b in job.bubble_detect_result]
            )
        except Exception:
            logger.warning(
                f"[BUBBLE-DETECT-API] Failed to parse result for job {job_id}",
                exc_info=True,
            )

    return WebtoonBubbleDetectStatusResponse(
        job_id=job.id,
        page_index=job.page_index or 0,
        status=job.status,
        progress=job.progress,
        result=result,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_webtoon_bubble_detect_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a webtoon bubble detect job."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )

    if job.type != JobType.WEBTOON_BUBBLE_DETECT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not a webtoon bubble detect job",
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

    logger.info(
        f"Cancellation requested for bubble detect job {job_id} by user {user.uid}"
    )

    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
