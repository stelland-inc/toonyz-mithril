"""Video inpainting (object insertion) job handler using Vertex AI Veo 2."""

import asyncio
import logging
from datetime import datetime, timezone
from functools import partial

from app.api.deps import CurrentUser
from app.api.video_job_access import VideoJobRefused, check_project, check_source, gcs_upload_ok
from app.config import get_settings
from app.core.errors import ErrorCode, VideoJobError, classify_exception
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.workers.completion_guard import (
    cancel_check,
    complete_job,
    fetch_with_retry,
    mark_paid_output,
    provider_failure,
    resend_if_left_out,
    settle_error,
    skippable_write,
    upload_with_retry,
)
from app.models.job import JobDocument, JobStatus
from app.providers import vertex_inpaint
from app.services.firestore import get_job_queue_service
from app.services.s3 import generate_video_filename, upload_video
from app.observability import bind_job_context

logger = logging.getLogger(__name__)
settings = get_settings()

PROVIDER_ID = "vertex_inpaint"
SUBMITTED = "the submitted status"  # CD-102: the skippable write that carries the provider's operation


class CancellationRequested(Exception):
    pass


async def _check_cancellation(job_id: str) -> None:
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if job and job.cancellation_requested:
        raise CancellationRequested(f"Job {job_id} was cancelled")


async def process_video_inpaint_generation(
    job_id: str,
    worker_id: str = "worker-1",
) -> dict:
    """
    Video inpainting pipeline (4 stages):

    1. PENDING → SUBMITTED: Submit to Vertex AI predictLongRunning
    2. SUBMITTED → POLLING: Poll fetchPredictOperation for completion
    3. POLLING → UPLOADING: Download MP4 from GCS output URI
    4. UPLOADING → COMPLETED: Upload to S3, update Firestore
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] Starting video inpaint for job {job_id}")

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"Job {job_id} not found")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    state_machine = JobStateMachine(job_id, job.status)
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    try:
        await _check_cancellation(job_id)

        # === Stage 1: Submit to Vertex AI ===
        operation_name = await _stage_submit(job, state_machine)

        # CD-102: after the paid submit, a failed read is not a cancellation
        await cancel_check(state_machine, lambda: _check_cancellation(job_id), job_id=job_id,
                           cancelled=CancellationRequested)

        # === Stage 2: Poll for completion ===
        output_gcs_uri = await _stage_poll(job_id, operation_name, state_machine)

        await cancel_check(state_machine, lambda: _check_cancellation(job_id), job_id=job_id,
                           cancelled=CancellationRequested)

        # === Stage 3: Download + upload to S3 ===
        result = await _stage_upload(job, output_gcs_uri, state_machine)

        # === Stage 4: Mark complete ===
        await _stage_complete(job, result, state_machine)

        logger.info(f"[{worker_id}] Job {job_id} completed: {result['video_url']}")
        return {
            "job_id": job_id,
            "status": "completed",
            "video_url": result["video_url"],
            "s3_file_name": result["s3_file_name"],
        }

    except CancellationRequested:
        await _handle_cancellation(job_id, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        return await _handle_error(job, e, state_machine)

    except Exception as e:
        logger.exception(f"Unexpected error processing inpaint job {job_id}")
        video_error = classify_exception(e)
        return await _handle_error(job, video_error, state_machine)


async def _stage_submit(
    job: JobDocument,
    state_machine: JobStateMachine,
) -> str:
    """Stage 1: Submit to Vertex AI. Returns the operation name."""
    job_queue_service = get_job_queue_service()

    if not job.video_gcs_uri and not job.s3_video_url:
        raise VideoJobError.invalid_request("Missing video_gcs_uri or s3_video_url")
    if not job.mask_gcs_uri:
        raise VideoJobError.invalid_request("Missing mask_gcs_uri")

    if not settings.vertex_service_account_json:
        raise VideoJobError.invalid_request("VERTEX_SERVICE_ACCOUNT_JSON not configured")
    if not settings.vertex_ai_project_id:
        raise VideoJobError.invalid_request("VERTEX_AI_PROJECT_ID not configured")
    if not settings.gcs_output_bucket:
        raise VideoJobError.invalid_request("GCS_OUTPUT_BUCKET not configured")

    # SR-15 (P0-4d): the job's user must still be allowed the project; the source video must be an upload derived for
    # this project or a key of the project on the videos CDN (fetched from the address built from that key), and the
    # mask such an upload, before any read or provider call. A refusal is final (lesson P4c-R2-L1).
    source_url: str | None = None
    try:
        user = CurrentUser(uid=job.user_id or "")
        await check_project(user, job.project_id)
        if job.video_gcs_uri:
            if not gcs_upload_ok(job.video_gcs_uri, job.project_id, "video"):
                raise VideoJobRefused()
        else:
            source_url = await check_source(user, job.project_id, job.s3_video_url)
        if not gcs_upload_ok(job.mask_gcs_uri, job.project_id, "mask"):
            raise VideoJobRefused()
    except VideoJobRefused as refused:
        raise VideoJobError.invalid_request(str(refused)) from None

    # If the source video is an S3/CloudFront URL, download it and upload to GCS first
    video_gcs_uri = job.video_gcs_uri
    if not video_gcs_uri:
        if not settings.gcs_input_bucket:
            raise VideoJobError.invalid_request("GCS_INPUT_BUCKET not configured")
        try:
            video_bytes = await vertex_inpaint.download_video_from_url(source_url)  # type: ignore[arg-type]
        except Exception as e:
            raise classify_exception(e)
        blob_name = f"video-inpaint/{job.project_id}/video/{job.id}_source.mp4"
        try:
            video_gcs_uri = await vertex_inpaint.upload_bytes_to_gcs(
                data=video_bytes,
                bucket=settings.gcs_input_bucket,
                blob_name=blob_name,
                content_type="video/mp4",
                service_account_json=settings.vertex_service_account_json,
            )
        except Exception as e:
            raise VideoJobError.internal(f"GCS source video upload failed: {e}")
        logger.info(f"[{job.id}] Transferred source video from S3 to GCS: {video_gcs_uri}")

    try:
        operation_name = await vertex_inpaint.submit_inpaint_job(
            project_id=settings.vertex_ai_project_id,
            location=settings.vertex_ai_location,
            service_account_json=settings.vertex_service_account_json,
            output_bucket=settings.gcs_output_bucket,
            job_id=job.id,
            video_gcs_uri=video_gcs_uri,
            mask_gcs_uri=job.mask_gcs_uri,
            prompt=job.prompt,
            aspect_ratio=job.aspect_ratio,
            negative_prompt=job.negative_prompt,
        )
    except Exception as e:
        raise classify_exception(e)
    # CD-102: Vertex took the paid render; from here only a provider failure is retried (a retry submits again).
    mark_paid_output(state_machine, provider=PROVIDER_ID, provider_job_id=operation_name)

    state_machine.transition_to(JobStatus.SUBMITTED)
    # CD-102: a write that never lands is left out (the render goes on); spot-check FP-Medium-2: the operation then
    # goes with the POLLING and UPLOADING writes (resend_if_left_out), and is in the saved output of any failure.
    await skippable_write(state_machine, lambda: job_queue_service.update_job_status(
        job.id,
        JobStatus.SUBMITTED,
        provider_job_id=operation_name,
    ), job_id=job.id, what=SUBMITTED)

    logger.info(f"[{job.id}] Stage 1 complete. Operation: {operation_name}")
    return operation_name


async def _stage_poll(
    job_id: str,
    operation_name: str,
    state_machine: JobStateMachine,
) -> str:
    """Stage 2: Poll for completion. Returns the GCS URI of the output video."""
    job_queue_service = get_job_queue_service()

    state_machine.transition_to(JobStatus.POLLING)
    await skippable_write(state_machine, lambda: job_queue_service.update_job_status(
        job_id, JobStatus.POLLING, **resend_if_left_out(state_machine, SUBMITTED, "provider_job_id")),
        job_id=job_id, what="the polling status")

    for attempt in range(vertex_inpaint.POLL_MAX_ATTEMPTS):
        if attempt > 0 and attempt % 5 == 0:
            await cancel_check(state_machine, lambda: _check_cancellation(job_id), job_id=job_id,
                               cancelled=CancellationRequested)

        try:
            poll_result = await vertex_inpaint.poll_inpaint_job(
                project_id=settings.vertex_ai_project_id,
                location=settings.vertex_ai_location,
                service_account_json=settings.vertex_service_account_json,
                operation_name=operation_name,
            )
        except Exception as e:  # CD-102: the provider's own failure is retried as before
            raise provider_failure(classify_exception(e))

        progress = min(0.1 + (attempt / vertex_inpaint.POLL_MAX_ATTEMPTS) * 0.6, 0.7)
        await skippable_write(state_machine, lambda: job_queue_service.update_job(job_id, progress=progress),
                              job_id=job_id, what="the progress")

        logger.debug(f"[{job_id}] Poll {attempt + 1}/{vertex_inpaint.POLL_MAX_ATTEMPTS}: done={poll_result['done']}")

        if poll_result["done"]:
            if poll_result["error"]:
                raise provider_failure(VideoJobError.provider_error(poll_result["error"]))

            videos = poll_result.get("videos", [])
            if not videos:
                raise provider_failure(VideoJobError.provider_error("No videos in Vertex AI response"))

            output_uri = videos[0].get("gcsUri")
            if not output_uri:
                raise provider_failure(VideoJobError.provider_error("Missing gcsUri in Vertex AI response"))

            mark_paid_output(state_machine, output_gcs_uri=output_uri)
            logger.info(f"[{job_id}] Stage 2 complete. Output: {output_uri}")
            return output_uri

        await asyncio.sleep(vertex_inpaint.POLL_INTERVAL_SECONDS)

    raise provider_failure(VideoJobError.timeout(
        f"Polling timed out after {vertex_inpaint.POLL_MAX_ATTEMPTS} attempts"
    ))


async def _stage_upload(
    job: JobDocument,
    output_gcs_uri: str,
    state_machine: JobStateMachine,
) -> dict:
    """Stage 3: Download from GCS and upload to S3."""
    job_queue_service = get_job_queue_service()

    state_machine.transition_to(JobStatus.UPLOADING)
    await skippable_write(state_machine, lambda: job_queue_service.update_job_status(
        job.id, JobStatus.UPLOADING, progress=0.8, **resend_if_left_out(state_machine, SUBMITTED, "provider_job_id")),
        job_id=job.id, what="the uploading status")

    try:  # CD-102: the finished, paid render is fetched again, never made again
        video_bytes = await fetch_with_retry(lambda: vertex_inpaint.download_video_from_gcs(
            gcs_uri=output_gcs_uri,
            service_account_json=settings.vertex_service_account_json,
            project_id=settings.vertex_ai_project_id,
        ), job_id=job.id, what="the finished video")
    except Exception as e:
        raise classify_exception(e)

    s3_file_name = generate_video_filename(PROVIDER_ID, job.id)

    try:
        video_url = await upload_with_retry(lambda: upload_video(video_bytes, s3_file_name), job_id=job.id,
                                            what="the video")
    except Exception as e:
        raise VideoJobError.internal(f"S3 upload failed: {e}")
    mark_paid_output(state_machine, video_url=video_url, s3_file_name=s3_file_name)

    logger.info(f"[{job.id}] Stage 3 complete. S3: {s3_file_name}")
    return {"video_url": video_url, "s3_file_name": s3_file_name}


async def _stage_complete(
    job: JobDocument,
    result: dict,
    state_machine: JobStateMachine,
) -> None:
    """Stage 4: Update Firestore and mark complete."""
    job_queue_service = get_job_queue_service()

    # S-1: COMPLETED in memory only once the write lands (complete_job).
    await complete_job(job.id, state_machine, partial(
        job_queue_service.update_job_status,
        job.id,
        JobStatus.COMPLETED,
        video_url=result["video_url"],
        s3_file_name=result["s3_file_name"],
        progress=1.0,
    ), output={"video_url": result["video_url"], "s3_file_name": result["s3_file_name"]})


async def _handle_cancellation(
    job_id: str,
    state_machine: JobStateMachine,
) -> None:
    job_queue_service = get_job_queue_service()
    state_machine.transition_to(JobStatus.CANCELLED)
    await job_queue_service.update_job_status(
        job_id,
        JobStatus.CANCELLED,
        cancelled_at=datetime.now(timezone.utc).isoformat(),
    )


async def _handle_error(
    job: JobDocument,
    error: VideoJobError,
    state_machine: JobStateMachine,
) -> dict:
    """Handle job error — retry once if retryable, otherwise fail permanently."""
    from app.workers.tasks import retry_failed_video_inpaint_job

    job_queue_service = get_job_queue_service()
    logger.error(f"[{job.id}] Error: {error.code.value} - {error.message}")

    # S-1: an error after the job's completed write (keep it completed, mark it), or a completed write that never
    # landed (fail it with its saved output, record as on success): never retried, never raises.
    settled = await settle_error(job_queue_service, job, error, state_machine)
    if settled is not None:
        return settled

    retry_state = RetryState(max_retries=job.max_retries, retry_count=job.retry_count)
    retry_state.record_failure(error.code.value, error.message)

    if error.retryable and retry_state.can_retry():
        delay = retry_state.get_next_delay(error.code)
        logger.info(f"[{job.id}] Retrying in {delay:.1f}s")

        state_machine.transition_to(JobStatus.FAILED)
        await job_queue_service.update_job(
            job.id,
            status=JobStatus.PENDING.value,
            retry_count=retry_state.retry_count,
            error_code=error.code.value,
            error_message=error.message,
            error_retryable=True,
        )
        await retry_failed_video_inpaint_job.kiq(job.id, delay)

        return {
            "job_id": job.id,
            "status": "retry_scheduled",
            "retry_after": delay,
        }

    state_machine.transition_to(JobStatus.FAILED)
    await job_queue_service.update_job_status(
        job.id,
        JobStatus.FAILED,
        error_code=error.code.value,
        error_message=error.message,
        error_retryable=False,
    )
    await job_queue_service.move_to_dlq(
        job.id,
        error.code.value,
        error.message,
        retry_state.failure_history,
    )

    return {
        "job_id": job.id,
        "status": "failed",
        "error_code": error.code.value,
        "error_message": error.message,
        "moved_to_dlq": True,
    }
