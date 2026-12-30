"""Background generation task handler."""

import logging
from datetime import datetime, timezone
from functools import partial

from app.config import get_settings
from app.core.bg_sheet_qa import build_bg_sheet_qa_report
from app.core.qa_reroll import select_reroll_targets
from app.core.errors import (
    ErrorCode,
    VideoJobError,
    classify_exception,
)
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
from app.models.job import JobDocument, JobStatus
from app.providers.image import gemini_image_provider
from app.providers.image.base import ImageGenerateRequest
from app.providers.image.gemini import IMAGE_MODEL_USED
from app.core.person_exclusion import find_person_assoc, person_assoc_message
from app.services import picture_price
from app.services.firestore import get_job_queue_service, get_bg_angle_service
from app.services.s3 import generate_bg_filename, upload_image, download_image
from app.workers.handlers.place_text import place_text
from app.observability import bind_job_context

logger = logging.getLogger(__name__)
settings = get_settings()

# Targeted-reroll opt-in for Gate 8 QA rules (#664). MEASURE-FIRST: stays empty
# until >=1 week of observe-only data shows a rule fires often enough to justify
# the reroll cost. Add a rule's `item` name (e.g. "banned_words") here — and
# supply the per-sheet reroll callbacks to run_targeted_reroll — to enable it.
REROLL_RULES: frozenset[str] = frozenset()


# RC3 place drawings (#1161): the picture stays on the job and the page applies it to the place.
RC3_SOURCE = "rc3"
RC3_PLACE_TASK = "location_image"


def _is_rc3(job: JobDocument) -> bool:
    return job.source == RC3_SOURCE


def _draw_task(job: JobDocument) -> str:
    """The model-routing task that draws this job's picture."""
    return RC3_PLACE_TASK if _is_rc3(job) and job.task == RC3_PLACE_TASK else "background_image"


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
        logger.info(f"Cancellation detected for bg job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


async def process_bg_generation(
    job_id: str,
    worker_id: str = "worker-1",
    custom_api_key: str | None = None,
) -> dict:
    """
    Main background generation pipeline.

    Pipeline stages (simplified - no reference images):
    1. PENDING -> PREPARING: Validate job
    2. PREPARING -> GENERATING: Call Gemini API (text-only)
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

    logger.info(f"[{worker_id}] ========== Starting bg generation for job {job_id} ==========")

    # Fetch job from Firestore
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[BG-GEN] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    logger.info(f"[BG-GEN] Job {job_id} loaded: type={job.type}, project={job.project_id}")
    logger.info(f"[BG-GEN] BG: {job.bg_id}, Angle: {job.bg_angle}, Name: {job.bg_name}")
    logger.info(f"[BG-GEN] Prompt: {job.prompt[:100]}...")
    logger.info(f"[BG-GEN] Aspect ratio: {job.aspect_ratio}")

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

        # === Stage 1: Prepare (validate and fetch reference images) ===
        reference_images = await _stage_prepare(job, state_machine)

        # === CHECKPOINT 2: Before generating ===
        await check_cancellation(job_id)

        # === Stage 2: Generate image ===
        image_bytes = await _stage_generate(job, reference_images, api_key, state_machine)

        # === CHECKPOINT 3: Before upload (CD-102: after the paid output, a failed read is not a cancellation) ===
        await cancel_check(state_machine, lambda: check_cancellation(job_id), job_id=job_id,
                           cancelled=CancellationRequested)

        # === Stage 3: Upload to S3 ===
        result = await _stage_upload(job, image_bytes, state_machine)

        # === Stage 4: Complete ===
        await _stage_complete(job, result, state_machine)

        logger.info(f"[BG-GEN] {job_id} ========== JOB COMPLETED SUCCESSFULLY ==========")
        logger.info(f"[BG-GEN] {job_id} - Image URL: {result['image_url']}")
        logger.info(f"[BG-GEN] {job_id} - S3 File: {result['s3_file_name']}")
        return {
            "job_id": job_id,
            "status": "completed",
            "image_url": result["image_url"],
            "s3_file_name": result["s3_file_name"],
        }

    except CancellationRequested:
        logger.warning(f"[BG-GEN] {job_id} - Job was cancelled")
        await _handle_cancellation(job_id, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        logger.error(f"[BG-GEN] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        return await _handle_error(job, e, state_machine, custom_api_key)

    except Exception as e:
        logger.exception(f"[BG-GEN] {job_id} - Unexpected error: {type(e).__name__}: {str(e)}")
        video_error = classify_exception(e)
        return await _handle_error(job, video_error, state_machine, custom_api_key)


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    """Get API key for background generation.

    Priority:
    1. Custom API key passed through task queue
    2. Fallback to environment variable settings
    """
    if custom_api_key:
        return custom_api_key

    from app.providers.image.openai import draw_provider_id

    if not settings.gemini_api_key and draw_provider_id(task=_draw_task(job)) == "gemini":
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


async def _stage_prepare(
    job: JobDocument,
    state_machine: JobStateMachine,
) -> list[bytes]:
    """Stage 1: Validate job and fetch reference images."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[BG-GEN] {job.id} - Stage 1: PREPARING (validation + reference fetch)")

    state_machine.transition_to(JobStatus.PREPARING)
    await job_queue_service.update_job_status(job.id, JobStatus.PREPARING, progress=0.1)
    logger.debug(f"[BG-GEN] {job.id} - Status updated to PREPARING in Firestore")

    # Validate required fields
    if not job.bg_id:
        raise VideoJobError.invalid_request("Missing bg_id")
    if not job.bg_angle:
        raise VideoJobError.invalid_request("Missing bg_angle")
    if not job.prompt:
        raise VideoJobError.invalid_request("Missing prompt")

    # Fetch reference images if provided
    reference_images: list[bytes] = []
    if _is_rc3(job):
        # #1209: the comic panels first, then the home, then the style picture. A panel or style picture that cannot
        # be loaded fails the job (P2).
        for url in job.panel_urls:
            reference_images.append(await _comic_picture(job, url))
        # The home: the picture of the home the place is part of, or the place it opens onto.
        url = (job.home or {}).get("url")
        if url:
            try:
                reference_images.append(await download_image(url))
            except Exception as e:
                # Drawn without it, as the page route did.
                logger.warning(f"[BG-GEN] {job.id} - home picture not used ({url}): {e}")
        if job.style_url:
            reference_images.append(await _comic_picture(job, job.style_url))
    elif job.reference_urls:
        logger.info(f"[BG-GEN] {job.id} - Fetching {len(job.reference_urls)} reference images from S3")
        for i, url in enumerate(job.reference_urls):
            logger.debug(f"[BG-GEN] {job.id} - Fetching reference {i+1}/{len(job.reference_urls)}: {url}")
            try:
                img_bytes = await download_image(url)
                reference_images.append(img_bytes)
                logger.info(f"[BG-GEN] {job.id} - ✓ Fetched reference {i+1}: {len(img_bytes)} bytes")
            except Exception as e:
                logger.warning(f"[BG-GEN] {job.id} - ✗ Failed to fetch reference image {url}: {e}")
                # Continue without this reference
    else:
        logger.info(f"[BG-GEN] {job.id} - No reference images provided")

    await job_queue_service.update_job(job.id, progress=0.2)
    logger.info(f"[BG-GEN] {job.id} - Stage 1 complete: validation passed, {len(reference_images)} references loaded")
    return reference_images


async def _comic_picture(job: JobDocument, url: str) -> bytes:
    try:
        return await download_image(url)
    except Exception as e:
        logger.error(f"[BG-GEN] {job.id} - comic picture not loaded ({url}): {e}")
        raise VideoJobError.invalid_request("A comic panel or style picture could not be loaded. Nothing was drawn.")


async def _stage_generate(
    job: JobDocument,
    reference_images: list[bytes],
    api_key: str,
    state_machine: JobStateMachine,
) -> bytes:
    """Stage 2: Generate image using Gemini with optional reference images."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[BG-GEN] {job.id} - Stage 2: GENERATING background with Gemini")

    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job.id, JobStatus.GENERATING, progress=0.3)
    logger.debug(f"[BG-GEN] {job.id} - Status updated to GENERATING in Firestore")

    # Person-exclusion guard (PD): the Gemini generate-from-reference path has
    # no negative-prompt channel, so the positive prompt is the only guard. A
    # person-associated word here means the planner leaked one past its own
    # instruction -- fail loud so it is regenerated, not silently rendered.
    person_hit = find_person_assoc(job.prompt)
    if person_hit:
        logger.error(f"[BG-GEN] {job.id} - person-exclusion violation: keyword={person_hit!r}")
        raise VideoJobError.invalid_request(person_assoc_message(person_hit))

    # Build request with reference images for style consistency
    rc3 = _is_rc3(job)
    task = _draw_task(job)
    if rc3:
        # The page route's text (place_text.py): connected places, "Do not include", then the home line.
        # The home picture follows the text bare, as the route sent it: the home line already names it.
        panels, style = len(job.panel_urls), bool(job.style_url)
        prompt = place_text(job.prompt, job.negatives, job.connected_places, job.home,
                            home_used=len(reference_images) > panels + style, panels=panels, style=style)
    else:
        prompt = job.prompt
    request = ImageGenerateRequest(
        prompt=prompt,
        style_prompt=None,  # No style prompt for backgrounds
        reference_images=reference_images,  # Master reference for style consistency
        reference_bare=rc3,
        aspect_ratio=job.aspect_ratio,
        stage="bg_generation",
    )
    logger.info(f"[BG-GEN] {job.id} - Request built: prompt_len={len(job.prompt)}, refs={len(reference_images)}, ratio={job.aspect_ratio}")

    # 12-17 (OpenAI migration): task background_image (``app.core.model_routing``): OpenAI under AI_DEFAULT_PROVIDER=auto with a
    # key, Gemini otherwise (IMAGE_DRAW_PROVIDER "openai"/"gemini" pins it).
    from app.providers.image.openai import draw_provider, draw_provider_id

    # A job that brought its own Gemini key pays Gemini with it: it stays on Gemini.
    own_key = bool(api_key) and api_key != (settings.gemini_api_key or "")
    if own_key:
        drawer = gemini_image_provider
    elif rc3:
        drawer = draw_provider(gemini_image_provider, task=RC3_PLACE_TASK)
    else:
        drawer = draw_provider(gemini_image_provider, task="background_image")
    drawn_by = "gemini" if own_key else draw_provider_id(task=task)
    if rc3:
        job.provider_id = drawn_by  # written to the job on completion (D3): credits and provenance name who drew it

    # Validate
    validation_error = drawer.validate_request(request)
    if validation_error:
        logger.error(f"[BG-GEN] {job.id} - Validation failed: {validation_error}")
        raise VideoJobError.invalid_request(validation_error)
    logger.debug(f"[BG-GEN] {job.id} - Request validation passed")

    # Generate image
    logger.info(f"[BG-GEN] {job.id} - Calling Gemini API...")
    try:
        image_bytes = await drawer.generate_image(request, api_key)
        logger.info(f"[BG-GEN] {job.id} - Image generated successfully: {len(image_bytes)} bytes")
    except Exception as e:
        logger.error(f"[BG-GEN] {job.id} - Gemini API error: {type(e).__name__}: {str(e)}")
        raise classify_exception(e)
    # CD-102: the paid output exists; from here no failure requeues the job (a retry would pay Gemini again).
    mark_paid_output(state_machine, provider=drawn_by, image_bytes=len(image_bytes))

    try:
        import uuid

        from app.services.credits import get_credit_cost, get_credits_service
        from app.workers.handlers.rc3_calls import image_ledger, ledger_scope
        # The provider that drew it (Stream A); its own usage prices the draw when reported (Stream D).
        _cost = get_credit_cost(job.type.value, drawn_by)
        # 12-17 (cost ledger): the draw's own usage when the provider reported it (its real cost, not the flat
        # per-image price); the flat price and a plain record otherwise, as before.
        _ledger = image_ledger(job, drawn_by, task=task, call_key=uuid.uuid4().hex)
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

    logger.info(f"[BG-GEN] {job.id} - Stage 3: UPLOADING to S3")

    state_machine.transition_to(JobStatus.UPLOADING)
    # #1200: the page keeps the model with the picture ("Drawn with").
    model = {"image_model": used} if (used := IMAGE_MODEL_USED.get()) else {}
    await skippable_write(state_machine, lambda: job_queue_service.update_job_status(
        job.id, JobStatus.UPLOADING, progress=0.8, **model), job_id=job.id, what="the uploading status")
    logger.debug(f"[BG-GEN] {job.id} - Status updated to UPLOADING in Firestore")

    # Generate S3 filename for background
    # Format: mithril/{project_id}/backgrounds/{bg_id}/{angle}.png
    s3_file_name = generate_bg_filename(job.project_id, job.bg_id or "", job.bg_angle or "")
    logger.debug(f"[BG-GEN] {job.id} - Generated S3 filename: {s3_file_name}")

    # Upload to S3
    logger.info(f"[BG-GEN] {job.id} - Uploading {len(image_bytes)} bytes to S3...")
    try:
        image_url = await upload_with_retry(lambda: upload_image(image_bytes, s3_file_name, "image/png"),
                                            job_id=job.id, what="the background image")
        logger.info(f"[BG-GEN] {job.id} - Uploaded to S3: {s3_file_name}")
        logger.debug(f"[BG-GEN] {job.id} - Image URL: {image_url}")
    except Exception as e:
        logger.error(f"[BG-GEN] {job.id} - S3 upload failed: {e}")
        raise VideoJobError.internal(f"S3 upload failed: {e}")
    mark_paid_output(state_machine, image_url=image_url, s3_file_name=s3_file_name)

    return {
        "image_url": image_url,
        "s3_file_name": s3_file_name,
    }


async def _stage_complete(
    job: JobDocument,
    result: dict,
    state_machine: JobStateMachine,
) -> None:
    """Stage 4: Update Firestore and mark complete."""
    job_queue_service = get_job_queue_service()
    bg_angle_service = get_bg_angle_service()

    logger.info(f"[BG-GEN] {job.id} - Stage 4: COMPLETING")

    # S-1: COMPLETED in memory only once the write below lands (complete_job).
    output = {"image_url": result["image_url"], "s3_file_name": result["s3_file_name"]}

    # Deterministic rule-check QA harness (#662): non-blocking, observability-only.
    # A single bg job only has its own angle's prompt, so the multi-angle checks
    # (N-3/N-4, N-7/N-8 distinctness, glossary reuse) report not_applicable here
    # — they run at full strength in submit_bg_batch (app/api/routes/bg_jobs.py)
    # where all 9 angle prompts are available together. Any exception here is
    # caught, logged, and results in qa_report=None — it must never fail or
    # gate the bg job.
    qa_report = None
    try:
        qa_report = build_bg_sheet_qa_report(
            job.id,
            job.bg_id or "",
            job.bg_name or "",
            {job.bg_angle or "": job.prompt or ""},
        )
        qa_items = qa_report.get("items", [])
        failed_items = [item["item"] for item in qa_items if item.get("status") == "fail"]
        logger.info(
            "[BG-GEN] %s - QA harness: overall_pass=%s failed_items=%s",
            job.id, qa_report.get("overall_pass"), failed_items,
        )

        # Targeted per-unit reroll (#664). No-op while REROLL_RULES is empty
        # (measure-first): select_reroll_targets returns [] so nothing is
        # re-called. When a rule is opted in, build the per-sheet reroll
        # callbacks and drive run_targeted_reroll here, then rebuild qa_report
        # so any exhausted unit stays surfaced.
        reroll_targets = select_reroll_targets(qa_items, REROLL_RULES)
        if reroll_targets:
            logger.info(
                "[BG-GEN] %s - %d QA rule(s) opted into reroll: %s",
                job.id, len(reroll_targets),
                [t.rule_item for t in reroll_targets],
            )
    except Exception:
        logger.warning(f"[BG-GEN] {job.id} - QA harness failed to build report", exc_info=True)
        qa_report = None

    # The angle as on success, and its failed form carrying the saved image: if the job's write never lands, the angle
    # still shows the result (S1R-M-2).
    record = record_failed = None
    # An RC3 job leaves the place alone (D5): the page applies the picture, and keeps the replaced one in its history.
    if job.bg_id and job.bg_angle and not _is_rc3(job):
        angle = {"project_id": job.project_id, "bg_id": job.bg_id, "angle": job.bg_angle}
        saved = {"imageRef": result["image_url"], "s3FileName": result["s3_file_name"], "jobId": job.id}
        record = partial(bg_angle_service.update_angle_status, **angle, status="completed", **saved)
        record_failed = partial(bg_angle_service.update_angle_status, **angle, status="failed", **saved)
    what = f"background {job.bg_id} angle {job.bg_angle}"

    # Update job queue
    logger.debug(f"[BG-GEN] {job.id} - Updating job_queue status to COMPLETED")
    await complete_job(job.id, state_machine, partial(
        job_queue_service.update_job_status,
        job.id,
        JobStatus.COMPLETED,
        image_url=result["image_url"],
        s3_file_name=result["s3_file_name"],
        progress=1.0,
        qa_report=qa_report,
        **({"provider_id": job.provider_id} if _is_rc3(job) else {}),
    ), output=output, record=record, record_failed=record_failed, record_what=what)
    logger.info(f"[BG-GEN] {job.id} - Job queue updated")

    # Update background angle in project Firestore
    if record is not None:
        logger.debug(f"[BG-GEN] {job.id} - Updating background angle in project/{job.project_id}/bgSheet/backgrounds/{job.bg_id}")
        await write_record(job.id, record, output=output, what=what)
        logger.info(f"[BG-GEN] {job.id} - Background angle updated")
    else:
        logger.info(f"[BG-GEN] {job.id} - No angle record to write (RC3 job or no bg_id/bg_angle), skipping")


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
    from app.workers.tasks import retry_failed_bg_job

    job_queue_service = get_job_queue_service()
    bg_angle_service = get_bg_angle_service()

    logger.error(f"[{job.id}] Error: {error.code.value} - {error.message}")

    # S-1: an error after the job's completed write (keep it completed, mark it), or a completed write that never
    # landed (fail it with its saved output, record as on success): never retried, never raises. CD-102: an error
    # after the paid output fails the job with it (the angle failed), never retried.
    writes_angle = bool(job.bg_id and job.bg_angle) and not _is_rc3(job)  # an RC3 job never touches the place (D5)
    angle = (partial(bg_angle_service.update_angle_status, project_id=job.project_id, bg_id=job.bg_id,
                     angle=job.bg_angle, status="failed") if writes_angle else None)
    settled = await settle_error(job_queue_service, job, error, state_machine, record_failed=angle,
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

        # Update background angle status to show error
        if writes_angle:
            await bg_angle_service.update_angle_status(
                project_id=job.project_id,
                bg_id=job.bg_id,
                angle=job.bg_angle,
                status="retrying",
                error=f"{error.message} (retrying {retry_state.retry_count}/{retry_state.max_retries})",
            )

        # Queue retry task with delay and API key
        await retry_failed_bg_job.kiq(job.id, delay, custom_api_key)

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
        )

        # Move to dead letter queue
        await job_queue_service.move_to_dlq(
            job.id,
            error.code.value,
            error.message,
            retry_state.failure_history,
        )

        # Update background angle status
        if writes_angle:
            await bg_angle_service.update_angle_status(
                project_id=job.project_id,
                bg_id=job.bg_id,
                angle=job.bg_angle,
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
