"""Video inpainting (object insertion) API endpoints."""

import logging
import uuid

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.video_job_access import VideoJobRefused, check_project, check_source, gcs_upload_ok, upload_name_ok
from app.config import get_settings
from app.models.job import (
    JobError,
    JobStatus,
    JobSubmitResponse,
    VideoInpaintJobStatusResponse,
    VideoInpaintSignedUrlRequest,
    VideoInpaintSignedUrlResponse,
    VideoInpaintSubmitRequest,
)
from app.providers import vertex_inpaint
from app.services.firestore import get_job_queue_service
from app.workers.tasks import process_video_inpaint_job

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter(prefix="/video-inpaint-jobs", tags=["video-inpaint"])


@router.post("/signed-upload-url", response_model=VideoInpaintSignedUrlResponse)
async def get_signed_upload_url(
    request: VideoInpaintSignedUrlRequest,
    user: AuthenticatedUser,
) -> VideoInpaintSignedUrlResponse:
    """
    Generate a GCS signed URL for direct video or mask upload from the browser.

    The client uploads the file directly to GCS (PUT request) using the returned
    signed_url, then passes the gcs_uri to /submit.
    """
    if not settings.vertex_service_account_json:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GCS credentials not configured",
        )
    if not settings.gcs_input_bucket:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GCS_INPUT_BUCKET not configured",
        )

    # SR-15 (Phase 0, P0-4d): an upload goes only under a project the user may use, in one segment, so the URI it
    # derives is the only form the submit route accepts for that project.
    try:
        if not upload_name_ok(request.file_name):
            raise VideoJobRefused()
        await check_project(user, request.project_id)
    except VideoJobRefused:
        logger.warning(f"[VIDEO-INPAINT-API] upload refused (no access to the project or a bad name) user={user.uid}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Only the project's owner or an admin can upload here"},
        ) from None

    blob_name = f"video-inpaint/{request.project_id}/{request.file_type}/{uuid.uuid4()}_{request.file_name}"

    try:
        signed_url, gcs_uri = await vertex_inpaint.generate_signed_upload_url(
            bucket_name=settings.gcs_input_bucket,
            blob_name=blob_name,
            content_type=request.content_type,
            service_account_json=settings.vertex_service_account_json,
            project_id=settings.vertex_ai_project_id,
        )
    except Exception as e:
        logger.error(f"Failed to generate signed URL: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate upload URL: {e}",
        )

    return VideoInpaintSignedUrlResponse(signed_url=signed_url, gcs_uri=gcs_uri)


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_inpaint_job(
    request: VideoInpaintSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """
    Submit a video inpainting job.

    Requires mask_gcs_uri from a prior /signed-upload-url call, plus either
    video_gcs_uri (from a prior /signed-upload-url call) or s3_video_url
    (a CloudFront/S3 URL for an existing video — the backend will transfer it to GCS).
    """
    job_queue_service = get_job_queue_service()

    if not request.video_gcs_uri and not request.s3_video_url:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Either video_gcs_uri or s3_video_url must be provided",
        )

    # Validate config
    if not settings.vertex_service_account_json:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Vertex AI credentials not configured",
        )

    # SR-15 (Phase 0, P0-4d): the project, the source video (a key of the project on the videos CDN, or an upload the
    # signed-upload route derived for this project) and the mask (such an upload), checked before the job exists.
    try:
        await check_project(user, request.project_id)
        if request.video_gcs_uri:
            if not gcs_upload_ok(request.video_gcs_uri, request.project_id, "video"):
                raise VideoJobRefused()
        else:
            await check_source(user, request.project_id, request.s3_video_url)
        if not gcs_upload_ok(request.mask_gcs_uri, request.project_id, "mask"):
            raise VideoJobRefused()
    except VideoJobRefused:
        logger.warning(f"[VIDEO-INPAINT-API] refused (no access to the project or a file) user={user.uid}")
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "forbidden", "message": "Only the project's owner or an admin can edit this video"},
        ) from None

    job = await job_queue_service.create_video_inpaint_job(request, user.uid)

    logger.info(
        f"Video inpaint job {job.id} submitted by user {user.uid} "
        f"for project {request.project_id}"
    )

    await process_video_inpaint_job.kiq(job.id)

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


@router.get("/{job_id}/status", response_model=VideoInpaintJobStatusResponse)
async def get_inpaint_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> VideoInpaintJobStatusResponse:
    """Get the current status of a video inpaint job."""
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

    return VideoInpaintJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        video_url=job.video_url,
        s3_file_name=job.s3_file_name,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel", response_model=dict)
async def cancel_inpaint_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of a video inpaint job."""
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
    logger.info(f"Cancellation requested for inpaint job {job_id} by user {user.uid}")
    return {"message": "Cancellation requested"}
