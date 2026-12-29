"""Image generation task handler."""

import logging
from datetime import datetime, timezone
from functools import partial

from app.config import get_settings
from app.core.errors import (
    ErrorCode,
    VideoJobError,
    classify_exception,
)
from app.core.image_size_qa import build_image_size_qa_report, repair_image_to_aspect_ratio
from app.core.qa_reroll import select_reroll_targets
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.workers.completion_guard import (
    cancel_check,
    complete_job,
    mark_paid_output,
    settle_error,
    skippable_write,
    upload_with_retry,
    write_record,
)
from app.core.validators import validate_image_output
from app.models.job import JobDocument, JobStatus
from app.providers.image import gemini_image_provider
from app.providers.image.base import ImageGenerateRequest
from app.services import picture_price
from app.services.firestore import get_job_queue_service, get_image_frame_service
from app.services.s3 import download_image, generate_image_filename, upload_image
from app.observability import bind_job_context

logger = logging.getLogger(__name__)
settings = get_settings()

# Targeted-reroll opt-in for Gate 9 QA rules (#664). MEASURE-FIRST: stays empty
# until >=1 week of observe-only data shows a rule fires often enough to justify
# the reroll cost. Add a rule's `item` name here — and supply the per-image
# reroll callbacks to run_targeted_reroll — to enable it. (Note: the Gate 9 size
# check is already repaired in code; reroll here is for any future rule.)
REROLL_RULES: frozenset[str] = frozenset()


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""
    pass


async def check_cancellation(job_id: str) -> None:
    """
    Check if cancellation has been requested for a job.

    Args:
        job_id: The job ID to check

    Raises:
        CancellationRequested: If cancellation was requested
    """
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"Cancellation detected for image job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


async def process_image_generation(
    job_id: str,
    worker_id: str = "worker-1",
    custom_api_key: str | None = None,
) -> dict:
    """
    Main image generation pipeline.

    Pipeline stages:
    1. PENDING -> PREPARING: Fetch reference images from S3
    2. PREPARING -> GENERATING: Call Gemini API
    3. GENERATING -> UPLOADING: Upload result to S3
    4. UPLOADING -> COMPLETED: Update Firestore

    Args:
        job_id: The job ID to process
        worker_id: ID of the worker processing this job
        custom_api_key: Optional custom API key (passed through task queue)

    Returns:
        dict with status and result information
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] ========== Starting image generation for job {job_id} ==========")

    # Fetch job from Firestore
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[IMAGE-GEN] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    logger.info(f"[IMAGE-GEN] Job {job_id} loaded: type={job.type}, project={job.project_id}, frame={job.frame_id}, status={job.status}")
    logger.info(f"[IMAGE-GEN] Prompt:\n{job.prompt}")
    logger.info(f"[IMAGE-GEN] Reference URLs: {len(job.reference_urls or [])} images")
    logger.info(f"[IMAGE-GEN] Aspect ratio: {job.aspect_ratio}")
    if job.correlation_id:
        logger.info(f"[IMAGE-GEN] correlation_id={job.correlation_id} job_id={job_id} project_id={job.project_id}")

    # Initialize state machine
    state_machine = JobStateMachine(job_id, job.status)

    # Mark job as being processed by this worker
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    try:
        # === CHECKPOINT 1: Before preparing ===
        await check_cancellation(job_id)

        await picture_price.use_project_model(job.project_id)  # before the key check reads who draws

        # Get API key
        api_key = _get_api_key(job, custom_api_key)

        # === Stage 1: Prepare - fetch reference images ===
        reference_images, reference_labels, reference_roles = await _stage_prepare(job, state_machine)

        # === CHECKPOINT 2: Before generating ===
        await check_cancellation(job_id)

        # === Stage 2: Generate image ===
        image_bytes = await _stage_generate(
            job, reference_images, reference_labels, reference_roles, api_key, state_machine)

        # === CHECKPOINT 3: Before upload (CD-102: after the paid output, a failed read is not a cancellation) ===
        await cancel_check(state_machine, lambda: check_cancellation(job_id), job_id=job_id,
                           cancelled=CancellationRequested)

        # === Stage 3: Upload to S3 ===
        result = await _stage_upload(job, image_bytes, state_machine)

        # === Stage 4: Complete ===
        await _stage_complete(job, result, state_machine)

        logger.info(f"[IMAGE-GEN] {job_id} ========== JOB COMPLETED SUCCESSFULLY ==========")
        logger.info(f"[IMAGE-GEN] {job_id} - Image URL: {result['image_url']}")
        logger.info(f"[IMAGE-GEN] {job_id} - S3 File: {result['s3_file_name']}")
        return {
            "job_id": job_id,
            "status": "completed",
            "image_url": result["image_url"],
            "s3_file_name": result["s3_file_name"],
        }

    except CancellationRequested:
        logger.warning(f"[IMAGE-GEN] {job_id} - Job was cancelled")
        await _handle_cancellation(job_id, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        logger.error(f"[IMAGE-GEN] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        return await _handle_error(job, e, state_machine, custom_api_key)

    except Exception as e:
        logger.exception(f"[IMAGE-GEN] {job_id} - Unexpected error: {type(e).__name__}: {str(e)}")
        video_error = classify_exception(e)
        return await _handle_error(job, video_error, state_machine, custom_api_key)


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    """Get API key for image generation.

    Priority:
    1. Custom API key passed through task queue
    2. Fallback to environment variable settings
    """
    if custom_api_key:
        return custom_api_key

    from app.providers.image.openai import draw_provider_id

    if not settings.gemini_api_key and draw_provider_id(task="final_asset_image") == "gemini":
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


async def _stage_prepare(
    job: JobDocument,
    state_machine: JobStateMachine,
) -> tuple[list[bytes], list[str], list[str]]:
    """Stage 1: Fetch reference images from S3.

    Returns the images that loaded with their labels and roles, kept parallel. A failed fetch
    does not fail the job; `reference_loaded` on the job doc records which ones made it (#967).
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[IMAGE-GEN] {job.id} - Stage 1: PREPARING (fetching reference images)")

    state_machine.transition_to(JobStatus.PREPARING)
    await job_queue_service.update_job_status(job.id, JobStatus.PREPARING, progress=0.1)
    logger.debug(f"[IMAGE-GEN] {job.id} - Status updated to PREPARING in Firestore")

    reference_images: list[bytes] = []
    reference_labels: list[str] = []
    reference_roles: list[str] = []
    reference_loaded: list[bool] = []
    labels = job.reference_labels if len(job.reference_labels or []) == len(job.reference_urls or []) else []
    roles = job.reference_roles if len(job.reference_roles or []) == len(job.reference_urls or []) else []

    if job.reference_urls:
        logger.info(f"[IMAGE-GEN] {job.id} - Fetching {len(job.reference_urls)} reference images from S3")
        for i, url in enumerate(job.reference_urls):
            logger.debug(f"[IMAGE-GEN] {job.id} - Fetching reference {i+1}/{len(job.reference_urls)}: {url}")
            try:
                img_bytes = await download_image(url)
                reference_images.append(img_bytes)
                reference_labels.append(labels[i] if labels else "")
                if roles:
                    reference_roles.append(roles[i])
                reference_loaded.append(True)
                logger.info(f"[IMAGE-GEN] {job.id} - ✓ Fetched reference {i+1}: {len(img_bytes)} bytes")
            except Exception as e:
                logger.warning(f"[IMAGE-GEN] {job.id} - ✗ Failed to fetch reference image {url}: {e}")
                # Continue without this reference
                reference_loaded.append(False)
    else:
        logger.info(f"[IMAGE-GEN] {job.id} - No reference images to fetch")

    # update_job drops None but keeps an empty list; only write when there was something to load.
    if reference_loaded:
        await job_queue_service.update_job(job.id, progress=0.2, reference_loaded=reference_loaded)
    else:
        await job_queue_service.update_job(job.id, progress=0.2)
    logger.info(f"[IMAGE-GEN] {job.id} - Stage 1 complete: {len(reference_images)} references loaded")
    return reference_images, reference_labels, reference_roles


async def _stage_generate(
    job: JobDocument,
    reference_images: list[bytes],
    reference_labels: list[str],
    reference_roles: list[str],
    api_key: str,
    state_machine: JobStateMachine,
) -> bytes:
    """Stage 2: Generate image using Gemini."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[IMAGE-GEN] {job.id} - Stage 2: GENERATING image with Gemini")

    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job.id, JobStatus.GENERATING, progress=0.3)
    logger.debug(f"[IMAGE-GEN] {job.id} - Status updated to GENERATING in Firestore")

    # Build request
    request = ImageGenerateRequest(
        prompt=job.prompt,
        style_prompt=job.style_prompt,
        reference_images=reference_images,
        reference_labels=reference_labels,
        reference_roles=reference_roles,
        aspect_ratio=job.aspect_ratio,
    )
    logger.info(f"[IMAGE-GEN] {job.id} - Request built: prompt_len={len(job.prompt)}, style_prompt={bool(job.style_prompt)}, refs={len(reference_images)}, ratio={job.aspect_ratio}")

    # 12-17 (OpenAI migration): task final_asset_image (``app.core.model_routing``): OpenAI under AI_DEFAULT_PROVIDER=auto with a
    # key, Gemini otherwise (IMAGE_DRAW_PROVIDER "openai"/"gemini" pins it).
    from app.providers.image.openai import draw_provider, draw_provider_id

    # A job that brought its own Gemini key pays Gemini with it: it stays on Gemini.
    own_key = bool(api_key) and api_key != (settings.gemini_api_key or "")
    drawer = gemini_image_provider if own_key else draw_provider(gemini_image_provider, task="final_asset_image")
    drawn_by = "gemini" if own_key else draw_provider_id(task="final_asset_image")

    # Validate
    validation_error = drawer.validate_request(request)
    if validation_error:
        logger.error(f"[IMAGE-GEN] {job.id} - Validation failed: {validation_error}")
        raise VideoJobError.invalid_request(validation_error)
    logger.debug(f"[IMAGE-GEN] {job.id} - Request validation passed")

    # Generate image
    logger.info(f"[IMAGE-GEN] {job.id} - Calling Gemini API...")
    try:
        image_bytes = await drawer.generate_image(request, api_key)
        logger.info(f"[IMAGE-GEN] {job.id} - ✓ Image generated successfully: {len(image_bytes)} bytes")
    except Exception as e:
        logger.error(f"[IMAGE-GEN] {job.id} - ✗ Gemini API error: {type(e).__name__}: {str(e)}")
        raise classify_exception(e)

    validate_image_output(image_bytes)  # an empty answer is the provider's: still retried
    # CD-102: the paid output exists; from here no failure requeues the job (a retry would pay again).
    mark_paid_output(state_machine, provider=drawn_by, image_bytes=len(image_bytes))

    try:
        import uuid

        from app.services.credits import get_credit_cost, get_credits_service
        from app.workers.handlers.rc3_calls import image_ledger, ledger_scope
        # The provider that drew it (Stream A); its own usage prices the draw when reported (Stream D).
        _cost = get_credit_cost(job.type.value, drawn_by)
        # 12-17 (cost ledger): the draw's own usage when the provider reported it (its real cost, not the flat
        # per-image price); the flat price and a plain record otherwise, as before.
        _ledger = image_ledger(job, drawn_by, task="final_asset_image", call_key=uuid.uuid4().hex)
        if _ledger is not None and _ledger.actual_cost_usd is not None:
            _cost = _ledger.cost_usd
        else:
            _ledger = None
        with ledger_scope(_ledger):
            await get_credits_service().record_credit(
                user_id=job.user_id, project_id=job.project_id,
                job_id=job.id, job_type=job.type.value,
                provider_id=drawn_by, cost_usd=_cost,
            )
    except Exception:
        logger.warning(f"Failed to record credit for job {job.id}", exc_info=True)

    await skippable_write(state_machine, lambda: job_queue_service.update_job(job.id, progress=0.7), job_id=job.id,
                          what="the progress")
    return image_bytes


async def _stage_upload(
    job: JobDocument,
    image_bytes: bytes,
    state_machine: JobStateMachine,
) -> dict:
    """Stage 3: Upload generated image to S3."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[IMAGE-GEN] {job.id} - Stage 3: UPLOADING to S3")

    state_machine.transition_to(JobStatus.UPLOADING)
    await skippable_write(state_machine, lambda: job_queue_service.update_job_status(
        job.id, JobStatus.UPLOADING, progress=0.8), job_id=job.id, what="the uploading status")
    logger.debug(f"[IMAGE-GEN] {job.id} - Status updated to UPLOADING in Firestore")

    # Generate S3 filename
    s3_file_name = generate_image_filename(job.project_id, job.frame_id or job.id, job.id)
    logger.debug(f"[IMAGE-GEN] {job.id} - Generated S3 filename: {s3_file_name}")

    # Size/aspect-ratio repair (#663, Gate 9): center-crop off-spec output onto
    # the requested aspect ratio BEFORE upload so the corrected bytes are the
    # ones stored. Non-blocking — on any failure the original bytes are kept.
    repaired_records: list[dict] = []
    try:
        repaired_bytes, repair_record = repair_image_to_aspect_ratio(image_bytes, job.aspect_ratio)
        if repair_record is not None:
            image_bytes = repaired_bytes
            repaired_records.append(repair_record)
            logger.info(
                "[IMAGE-GEN] %s - repaired image %s -> %s (center-crop to %s)",
                job.id, repair_record["old"], repair_record["new"], job.aspect_ratio,
            )
    except Exception:
        logger.warning(f"[IMAGE-GEN] {job.id} - aspect-ratio repair failed", exc_info=True)
        repaired_records = []

    # Upload to S3
    logger.info(f"[IMAGE-GEN] {job.id} - Uploading {len(image_bytes)} bytes to S3...")
    try:
        image_url = await upload_with_retry(lambda: upload_image(image_bytes, s3_file_name, "image/png"),
                                            job_id=job.id, what="the image")
        logger.info(f"[IMAGE-GEN] {job.id} - ✓ Uploaded to S3: {s3_file_name}")
        logger.debug(f"[IMAGE-GEN] {job.id} - Image URL: {image_url}")
    except Exception as e:
        logger.error(f"[IMAGE-GEN] {job.id} - ✗ S3 upload failed: {e}")
        raise VideoJobError.internal(f"S3 upload failed: {e}")
    mark_paid_output(state_machine, image_url=image_url, s3_file_name=s3_file_name)

    # Size/aspect-ratio QA (#663, Gate 9): trivial, non-blocking, observability-only.
    # Runs on the post-repair bytes, so a repaired image reports pass. Any
    # exception here is caught, logged, and results in qa_report=None — it must
    # never fail or gate the image job.
    qa_report = None
    try:
        qa_report = build_image_size_qa_report(
            job.id, image_bytes, job.aspect_ratio, repaired=repaired_records,
        )
        qa_items = qa_report.get("items", [])
        failed_items = [item["item"] for item in qa_items if item.get("status") == "fail"]
        logger.info(
            "[IMAGE-GEN] %s - QA harness: overall_pass=%s failed_items=%s",
            job.id, qa_report.get("overall_pass"), failed_items,
        )

        # Targeted per-unit reroll (#664). No-op while REROLL_RULES is empty
        # (measure-first): select_reroll_targets returns [] so nothing is
        # re-called. When a rule is opted in, build the per-image reroll
        # callbacks and drive run_targeted_reroll here, then rebuild qa_report
        # so any exhausted unit stays surfaced.
        reroll_targets = select_reroll_targets(qa_items, REROLL_RULES)
        if reroll_targets:
            logger.info(
                "[IMAGE-GEN] %s - %d QA rule(s) opted into reroll: %s",
                job.id, len(reroll_targets),
                [t.rule_item for t in reroll_targets],
            )
    except Exception:
        logger.warning(f"[IMAGE-GEN] {job.id} - QA harness failed to build report", exc_info=True)
        qa_report = None

    return {
        "image_url": image_url,
        "s3_file_name": s3_file_name,
        "qa_report": qa_report,
    }


async def _stage_complete(
    job: JobDocument,
    result: dict,
    state_machine: JobStateMachine,
) -> None:
    """Stage 4: Update Firestore and mark complete."""
    job_queue_service = get_job_queue_service()
    image_frame_service = get_image_frame_service()

    logger.info(f"[IMAGE-GEN] {job.id} - Stage 4: COMPLETING")

    # S-1: COMPLETED in memory only once the write lands (bounded retry; a write that never lands fails the job, with
    # the saved image's address, and is not retried).
    output = {"image_url": result["image_url"], "s3_file_name": result["s3_file_name"]}

    # The frame as on success, and its failed form carrying the saved image: if the job's write never lands, the frame
    # still shows the result (S1R-M-2).
    record = record_failed = None
    if job.frame_id:
        frame = {"project_id": job.project_id, "frame_id": job.frame_id}
        saved = {"imageRef": result["image_url"], "s3FileName": result["s3_file_name"], "jobId": job.id}
        record = partial(image_frame_service.update_frame_status, **frame, status="completed", **saved,
                         error="")  # Clear any previous errors
        record_failed = partial(image_frame_service.update_frame_status, **frame, status="failed", **saved)
    what = f"image frame {job.frame_id}"

    # Update job queue
    logger.debug(f"[IMAGE-GEN] {job.id} - Updating job_queue status to COMPLETED")
    await complete_job(job.id, state_machine, partial(
        job_queue_service.update_job_status,
        job.id,
        JobStatus.COMPLETED,
        image_url=result["image_url"],
        s3_file_name=result["s3_file_name"],
        progress=1.0,
        qa_report=result.get("qa_report"),
    ), output=output, record=record, record_failed=record_failed, record_what=what)
    logger.info(f"[IMAGE-GEN] {job.id} - ✓ Job queue updated")

    # Update image frame in project Firestore
    if job.frame_id:
        logger.debug(f"[IMAGE-GEN] {job.id} - Updating image frame in project/{job.project_id}/imageGen/frames/{job.frame_id}")
        await write_record(job.id, record, output=output, what=what)
        logger.info(f"[IMAGE-GEN] {job.id} - ✓ Image frame updated")
    else:
        logger.warning(f"[IMAGE-GEN] {job.id} - No frame_id, skipping frame update")


async def _handle_cancellation(
    job_id: str,
    state_machine: JobStateMachine,
) -> None:
    """Handle job cancellation."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[{job_id}] Handling cancellation")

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
    custom_api_key: str | None = None,
) -> dict:
    """Handle job error with potential retry."""
    from app.workers.tasks import retry_failed_image_job

    job_queue_service = get_job_queue_service()
    image_frame_service = get_image_frame_service()

    logger.error(f"[{job.id}] Error: {error.code.value} - {error.message}")

    # S-1: an error after the job's completed write (keep it completed, mark it), or a completed write that never
    # landed (fail it with its saved output, record as on success): never retried, never raises.
    # CD-102: an error after the paid output fails the job with it (the frame failed), never retried.
    frame = (partial(image_frame_service.update_frame_status, project_id=job.project_id, frame_id=job.frame_id,
                     status="failed") if job.frame_id else None)
    settled = await settle_error(job_queue_service, job, error, state_machine, record_failed=frame,
                                 record_fields={"image_url": "imageRef", "s3_file_name": "s3FileName"})
    if settled is not None:
        return settled

    # Create retry state from job
    retry_state = RetryState(
        max_retries=job.max_retries,
        retry_count=job.retry_count,
    )

    # Record this failure
    retry_state.record_failure(error.code.value, error.message)

    # Check if we should retry
    if error.retryable and retry_state.can_retry():
        # Schedule retry
        delay = retry_state.get_next_delay(error.code)
        logger.info(
            f"[{job.id}] Will retry in {delay:.1f}s "
            f"(attempt {retry_state.retry_count}/{retry_state.max_retries})"
        )

        # Update job for retry
        state_machine.transition_to(JobStatus.FAILED)
        await job_queue_service.update_job(
            job.id,
            status=JobStatus.PENDING.value,  # Back to pending for retry
            retry_count=retry_state.retry_count,
            error_code=error.code.value,
            error_message=error.message,
            error_retryable=True,
        )

        # Update image frame status to show error
        if job.frame_id:
            await image_frame_service.update_frame_status(
                project_id=job.project_id,
                frame_id=job.frame_id,
                status="failed",
                error=f"{error.message} (retrying {retry_state.retry_count}/{retry_state.max_retries})",
            )

        # Queue retry task with delay and API key
        await retry_failed_image_job.kiq(job.id, delay, custom_api_key)

        return {
            "job_id": job.id,
            "status": "retry_scheduled",
            "retry_after": delay,
            "attempt": retry_state.retry_count,
        }

    else:
        # Move to DLQ
        logger.warning(f"[{job.id}] Moving to DLQ after {retry_state.retry_count} attempts")

        state_machine.transition_to(JobStatus.FAILED)
        await job_queue_service.update_job_status(
            job.id,
            JobStatus.FAILED,
            error_code=error.code.value,
            error_message=error.message,
            error_retryable=False,
            validation_stage=getattr(error, "_stage", None),
        )

        # Move to dead letter queue
        await job_queue_service.move_to_dlq(
            job.id,
            error.code.value,
            error.message,
            retry_state.failure_history,
        )

        # Update image frame status
        if job.frame_id:
            await image_frame_service.update_frame_status(
                project_id=job.project_id,
                frame_id=job.frame_id,
                status="failed",
                error=error.message,
            )

        return {
            "job_id": job.id,
            "status": "failed",
            "error_code": error.code.value,
            "error_message": error.message,
            "moved_to_dlq": True,
        }
