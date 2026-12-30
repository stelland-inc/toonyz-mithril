"""Prop design sheet generation task handler."""

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from functools import partial

from app.config import get_settings
from app.core.errors import (
    ErrorCode,
    VideoJobError,
    classify_exception,
)
from app.core.head_crop_guard import check_silhouette_intact
from app.core.judge_sampling import should_sample
from app.core.model_routing import IMAGE_PROVIDERS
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
from app.core.style_scorer import StyleScore, not_measured, score_style_consistency
from app.models.job import JobDocument, JobStatus
from app.providers.image import gemini_image_provider
from app.providers.image.gemini import IMAGE_MODEL_USED
from app.providers.image.openai import TEXT_TO_VIDEO, draw_provider, draw_provider_id
from app.providers.image.base import ImageGenerateRequest
from app.prompts.prop_head_crop import ACTIVE_PROP_HEAD_CROP_PROMPT
from app.prompts.rc3_sheet_edit import ACTIVE_RC3_SHEET_EDIT_PROMPT
from app.services import picture_price
from app.services.firestore import get_job_queue_service, get_prop_design_sheet_service
from app.services.image_processor import make_blank_page
from app.services.s3 import download_image, generate_prop_design_sheet_filename, upload_image
from app.observability import bind_job_context

logger = logging.getLogger(__name__)
settings = get_settings()
# The provider stage 2 draws with (forced; #1003 read the job's own provider for negatives).
GENERATION_PROVIDER = "gemini"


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
        logger.info(f"Cancellation detected for prop design sheet job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


async def process_prop_design_sheet_generation(
    job_id: str,
    worker_id: str = "worker-1",
    custom_api_key: str | None = None,
) -> dict:
    """
    Main prop design sheet generation pipeline.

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

    logger.info(f"[{worker_id}] ========== Starting prop design sheet generation for job {job_id} ==========")

    # Fetch job from Firestore
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[PROP-GEN] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    logger.info(f"[PROP-GEN] Job {job_id} loaded: type={job.type}, project={job.project_id}, prop={job.prop_id}, status={job.status}")
    logger.info(f"[PROP-GEN] Prop name: {job.prop_name}, Category: {job.prop_category}")
    logger.info(f"[PROP-GEN] Prompt: {job.prompt[:100]}...")
    logger.info(f"[PROP-GEN] Reference URLs: {len(job.reference_urls or [])} images")
    logger.info(f"[PROP-GEN] Aspect ratio: {job.aspect_ratio}")

    # Initialize state machine
    state_machine = JobStateMachine(job_id, job.status)

    # Mark job as being processed by this worker
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    # Update prop status to generating
    prop_design_sheet_service = get_prop_design_sheet_service()
    if job.prop_id:
        await prop_design_sheet_service.update_prop_design_sheet(
            project_id=job.project_id,
            prop_id=job.prop_id,
            status="generating",
            jobId=job_id,
        )

    try:
        # === CHECKPOINT 1: Before preparing ===
        await picture_price.use_project_model(job.project_id)
        await check_cancellation(job_id)

        # Get API key
        api_key = _get_api_key(job, custom_api_key)
        if api_key != (settings.gemini_api_key or ""):
            job.draw_flow = None  # the user's own Gemini key pays Gemini with it: the sheet stays on Gemini

        # === Stage 1: Prepare - fetch reference images ===
        anchor_images, identity_anchor_images, reference_images, negative_reference_images, edit_base = (
            await _stage_prepare(job, state_machine)
        )

        # === CHECKPOINT 2: Before generating ===
        await check_cancellation(job_id)

        # === Stage 2: Generate image ===
        image_bytes = await _stage_generate(
            job, anchor_images, identity_anchor_images, reference_images,
            negative_reference_images, api_key, state_machine, edit_base=edit_base,
        )

        # === CHECKPOINT 3: Before upload (CD-102: after the paid output, a failed read is not a cancellation) ===
        await cancel_check(state_machine, lambda: check_cancellation(job_id), job_id=job_id,
                           cancelled=CancellationRequested)

        # === Stage 3: Upload to S3 ===
        result = await _stage_upload(job, image_bytes, state_machine)

        # === Stage 3.5: Score style consistency ===
        try:
            style_score = await _stage_score(job, image_bytes, api_key)
        except Exception:
            # CD-102 fix pass (CDR Medium-4): the sheet is drawn, paid for and saved; a scorer that fails (another
            # model call) is not a reason to lose it. The score is "not measured", as for a job without anchors.
            logger.warning(f"[PROP-GEN] {job_id} - style scorer failed; the sheet is kept, not measured", exc_info=True)
            style_score = not_measured("scorer_failed", settings.rc3_qa_calibration_enabled)

        # === Phase 4: Auto-correction retry ===
        if not style_score.pass_ and job.style_retry_count < job.max_style_retries:
            corrective_prompt = _build_corrective_prompt(job.prompt, style_score.drift_description)
            await _record_style_attempt(job, result, style_score)
            await _queue_style_retry(job, corrective_prompt, style_score, api_key)
            logger.info(
                f"[PROP-GEN] {job_id} - Style retry queued "
                f"(attempt {job.style_attempt + 1}/{job.max_style_retries}, score={_score_text(style_score)})"
            )
            return {
                "job_id": job_id,
                "status": "style_retry_queued",
                "attempt": job.style_attempt + 1,
                "score": style_score.score,
            }

        if not style_score.pass_ and job.style_retry_count >= job.max_style_retries:
            await _record_style_attempt(job, result, style_score)
            raise VideoJobError(
                ErrorCode.STYLE_DRIFT,
                f"Style drift after {job.max_style_retries} retries: {style_score.drift_description}",
            )

        # === Stage 3.6: Head-crop repair pass (opt-in, additive, never destructive) ===
        # Placed after the style branches on purpose: the style scorer is calibrated on sheets
        # WITH heads, and a retry fired on a headless artifact would chase drift that isn't there.
        edited, head_crop_reason = await _stage_head_crop(job, image_bytes, api_key)
        if edited is not None:
            headless_url = await _upload_head_crop(job, edited)
            if headless_url:
                result["headless_image_url"] = headless_url
        elif head_crop_reason not in ("disabled", "not a character sheet"):
            logger.info(f"[PROP-GEN] {job_id} - head crop produced nothing: {head_crop_reason}")

        # === Stage 4: Complete ===
        await _stage_complete(job, result, state_machine, style_score)

        # Gate 7 judge (#674) — warn-only, sampled; never gates this job.
        # Sampled here as well as inside the harness: same deterministic function on the
        # same job_id, so the verdict set is identical, but unsampled jobs never occupy a
        # broker slot. The harness keeps its own check for direct callers.
        try:
            if settings.judge_gate7_enabled and should_sample(job_id, settings.judge_gate7_sample_rate):
                from app.workers.tasks import run_gate7_judge_job
                await run_gate7_judge_job.kiq(job_id)
                logger.info(f"[PROP-GEN] {job_id} - Dispatched Gate 7 judge task")
        except Exception as _judge_exc:
            logger.warning(f"[PROP-GEN] {job_id} - Failed to dispatch Gate 7 judge task: {_judge_exc}")

        logger.info(f"[PROP-GEN] {job_id} ========== JOB COMPLETED SUCCESSFULLY ==========")
        logger.info(f"[PROP-GEN] {job_id} - Image URL: {result['image_url']}")
        logger.info(f"[PROP-GEN] {job_id} - S3 File: {result['s3_file_name']}")
        logger.info(f"[PROP-GEN] {job_id} - Style score: {_score_text(style_score)} (pass={style_score.pass_})")
        return {
            "job_id": job_id,
            "status": "completed",
            "image_url": result["image_url"],
            "s3_file_name": result["s3_file_name"],
        }

    except CancellationRequested:
        logger.warning(f"[PROP-GEN] {job_id} - Job was cancelled")
        await _handle_cancellation(job_id, job, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        logger.error(f"[PROP-GEN] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        return await _handle_error(job, e, state_machine, custom_api_key)

    except Exception as e:
        logger.exception(f"[PROP-GEN] {job_id} - Unexpected error: {type(e).__name__}: {str(e)}")
        video_error = classify_exception(e)
        return await _handle_error(job, video_error, state_machine, custom_api_key)


def _score_text(style_score: StyleScore) -> str:
    """A style score for a log line. ``None`` means the picture was not measured (audit P2.3, VIS-07: a project with no
    style profile), which passes but is not a number; formatting it with ``:.2f`` raised after the job had completed
    (PV-1 finding PV1-D1, 2026-12-06)."""
    return "not measured" if style_score.score is None else f"{style_score.score:.2f}"


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    """Get Gemini API key for image generation (only used when provider is 'gemini').

    Priority:
    1. Custom API key passed through task queue
    2. Fallback to environment variable settings
    """
    # provider_id = job.provider_id or "wavespeed_gpt_image_2"
    provider_id = "gemini"  # Force Gemini temporarily until we switch over from WaveSpeed
    if provider_id != "gemini":
        return ""  # WaveSpeed reads its own key from settings

    if custom_api_key:
        return custom_api_key

    if not settings.gemini_api_key:
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


async def _stage_prepare(
    job: JobDocument,
    state_machine: JobStateMachine,
) -> tuple[list[bytes], list[bytes], list[bytes], list[bytes], bytes | None]:
    """Stage 1: Fetch reference images from S3.

    Returns:
        (anchor_images, identity_anchor_images, prop_reference_images, negative_reference_images, edit_base)
        - anchor_images: style exemplars from the project StyleProfile
        - identity_anchor_images: canonical sheet(s) of this character (variant -> base sheet)
        - prop_reference_images: prop-specific references (mannequin, sketch, etc.)
        - negative_reference_images: outputs from previous failed style attempts (Gemini only)
        - edit_base: the picture an edit job changes (#1071), else None

    Raises:
        VideoJobError: an edit job's picture could not be read. It never falls back to a fresh draw.
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[PROP-GEN] {job.id} - Stage 1: PREPARING (fetching reference images)")

    state_machine.transition_to(JobStatus.PREPARING)
    await job_queue_service.update_job_status(job.id, JobStatus.PREPARING, progress=0.1)

    anchor_urls = set(job.style_anchors_used or [])
    identity_urls = set(job.identity_anchors_used or [])
    all_reference_urls = job.reference_urls or []

    # Split into style anchors vs identity anchors vs prop-specific references. A URL
    # in both anchor sets is treated as a style anchor (style scoring depends on it).
    anchor_image_urls = [u for u in all_reference_urls if u in anchor_urls]
    identity_image_urls = [
        u for u in all_reference_urls if u in identity_urls and u not in anchor_urls
    ]
    prop_reference_urls = [
        u for u in all_reference_urls if u not in anchor_urls and u not in identity_urls
    ]

    logger.info(
        f"[PROP-GEN] {job.id} - References: {len(anchor_image_urls)} anchors, "
        f"{len(identity_image_urls)} identity anchors, {len(prop_reference_urls)} prop refs"
    )

    edit_base: bytes | None = None
    if job.edit_base_url:
        try:
            edit_base = await download_image(job.edit_base_url)
        except Exception as e:
            logger.error(f"[PROP-GEN] {job.id} - ✗ Failed to fetch edit base {job.edit_base_url}: {e}")
            raise VideoJobError.invalid_request("edit base could not be read")

    async def _fetch(url: str, label: str) -> bytes | None:
        try:
            data = await download_image(url)
            logger.info(f"[PROP-GEN] {job.id} - ✓ Fetched {label}: {len(data)} bytes")
            return data
        except Exception as e:
            logger.warning(f"[PROP-GEN] {job.id} - ✗ Failed to fetch {label} {url}: {e}")
            return None

    anchor_results = await asyncio.gather(*[_fetch(u, "anchor") for u in anchor_image_urls])
    anchor_images = [b for b in anchor_results if b is not None]

    identity_results = await asyncio.gather(*[_fetch(u, "identity-anchor") for u in identity_image_urls])
    identity_anchor_images = [b for b in identity_results if b is not None]
    # #1209: a sheet of a comic character is never drawn without one of its panels.
    if job.from_panels is True and len(identity_anchor_images) < len(identity_image_urls):
        raise VideoJobError.invalid_request("a panel picture could not be read")

    prop_results = await asyncio.gather(*[_fetch(u, "prop-ref") for u in prop_reference_urls])
    reference_images = [b for b in prop_results if b is not None]

    # Fetch previous failed attempt outputs as negative references (Gemini path only)
    negative_reference_images: list[bytes] = []
    provider_id = job.provider_id or "wavespeed_gpt_image_2"
    if settings.rc3_qa_calibration_enabled:
        # Audit P2.3 (#1003): stage 2 forces Gemini, so the failed attempts go back as negatives.
        provider_id = GENERATION_PROVIDER
    if provider_id == "gemini" and job.style_attempts:
        failed_urls = [a["output_url"] for a in job.style_attempts if a.get("output_url")]
        if failed_urls:
            logger.info(f"[PROP-GEN] {job.id} - Fetching {len(failed_urls)} negative reference(s) from failed attempts")
            neg_results = await asyncio.gather(*[_fetch(u, "negative-ref") for u in failed_urls])
            negative_reference_images = [b for b in neg_results if b is not None]

    await job_queue_service.update_job(job.id, progress=0.2)
    logger.info(
        f"[PROP-GEN] {job.id} - Stage 1 complete: "
        f"{len(anchor_images)} anchors, {len(identity_anchor_images)} identity anchors, "
        f"{len(reference_images)} prop refs, {len(negative_reference_images)} negative refs"
    )
    return anchor_images, identity_anchor_images, reference_images, negative_reference_images, edit_base


async def _stage_generate(
    job: JobDocument,
    anchor_images: list[bytes],
    identity_anchor_images: list[bytes],
    reference_images: list[bytes],
    negative_reference_images: list[bytes],
    api_key: str,
    state_machine: JobStateMachine,
    edit_base: bytes | None = None,
) -> bytes:
    """Stage 2: Generate image using the job's provider (WaveSpeed or Gemini)."""
    job_queue_service = get_job_queue_service()

    # provider_id = job.provider_id or "wavespeed_gpt_image_2"
    provider_id = GENERATION_PROVIDER  # Force Gemini temporarily until we switch over from WaveSpeed
    logger.info(f"[PROP-GEN] {job.id} - Stage 2: GENERATING design sheet with {provider_id}")

    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job.id, JobStatus.GENERATING, progress=0.3)

    if provider_id == "wavespeed_gpt_image_2":
        image_bytes = await _generate_with_wavespeed(job)
    else:
        image_bytes = await _generate_with_gemini(
            job, anchor_images, identity_anchor_images, reference_images,
            negative_reference_images, api_key, edit_base=edit_base,
        )
    # 12-17: the Gemini path draws with OpenAI for the text-to-video flow's sheets; book it under that name
    if provider_id == "gemini":
        provider_id = draw_provider_id(text_to_video=_text_to_video(job), task=_draw_task(job))
    # CD-102: the paid output exists; from here no failure requeues the job (a retry would pay again).
    mark_paid_output(state_machine, provider=provider_id, image_bytes=len(image_bytes))

    try:
        from app.services import cost_ledger
        from app.services.credits import get_credit_cost, get_credits_service
        from app.workers.handlers.rc3_calls import image_call, image_ledger

        # Audit P2.2 (VIS-24): Gemini draws the sheet with its Pro image model; book that model
        # at its price, not the flat 0.039 of the 2.5 Flash Image entry.
        _drawn = provider_id in IMAGE_PROVIDERS
        _call = image_call() if _drawn else None
        _cost = _call["costUsd"] if _call is not None else get_credit_cost(job.type.value, provider_id)
        # 12-17 (cost ledger): the model and usage of the drawn sheet; a vendor sheet at its flat price.
        # A fresh key per paid draw (a style retry draws again under the same job and prop: a new charge).
        _ctx = cost_ledger.CostContext.from_job(job, task="character_sheet_image",
                                                call_key=f"{getattr(job, 'prop_id', None)}#{uuid.uuid4().hex}")
        _ledger = (image_ledger(job, provider_id, task="character_sheet_image", call=_call, ctx=_ctx) if _drawn
                   else cost_ledger.priced_record(_ctx, provider=provider_id, model=None, cost_usd=_cost,
                                                  estimated=True, task="character_sheet_image",
                                                  cost_source=cost_ledger.FLAT_ESTIMATE, source="flat_image"))
        with cost_ledger.ledger_scope(_ledger):
            await get_credits_service().record_credit(
                user_id=job.user_id, project_id=job.project_id,
                job_id=job.id, job_type=job.type.value,
                provider_id=provider_id, cost_usd=_cost,
            )
    except Exception:
        logger.warning(f"Failed to record credit for job {job.id}", exc_info=True)

    # #1200: the page keeps the model with the picture ("Drawn with").
    model = {"image_model": used} if (used := IMAGE_MODEL_USED.get()) else {}
    await skippable_write(state_machine, lambda: job_queue_service.update_job(job.id, progress=0.7, **model), job_id=job.id,
                          what="the progress")
    return image_bytes


async def _generate_with_wavespeed(job: JobDocument) -> bytes:
    """Generate image using WaveSpeed GPT-Image-2-Edit."""
    if job.edit_base_url:
        # #1071: this path has no edit instruction; drawing from ``job.prompt`` would be a fresh draw.
        raise VideoJobError.invalid_request("Editing a sheet picture needs the Gemini provider")

    from app.providers.wavespeed_gpt_image2 import generate_image as wavespeed_generate

    wavespeed_key = settings.wavespeed_api_key
    if not wavespeed_key:
        raise VideoJobError.invalid_request("WAVESPEED_API_KEY is not configured")

    reference_urls = job.reference_urls or []
    logger.info(f"[PROP-GEN] {job.id} - Calling WaveSpeed API (refs={len(reference_urls)})...")
    try:
        image_bytes = await wavespeed_generate(
            prompt=job.prompt,
            reference_urls=reference_urls,
            aspect_ratio=job.aspect_ratio,
            api_key=wavespeed_key,
        )
        logger.info(f"[PROP-GEN] {job.id} - ✓ WaveSpeed generated: {len(image_bytes)} bytes")
        return image_bytes
    except Exception as e:
        logger.error(f"[PROP-GEN] {job.id} - ✗ WaveSpeed error: {type(e).__name__}: {str(e)}")
        raise classify_exception(e)


# 12-17: OpenAI reads the object prompt's "product sheet ... character design sheet style" as a sheet with people in it
# (both prop sheets of the first OpenAI run showed people beside the object). With OpenAI drawing, an object sheet
# shows the object alone. The Gemini path is unchanged.
# Worded as what to show: the first wording (no hands, no bodies, not even someone holding it) was refused by OpenAI's
# safety system for a sword sheet (moderation_blocked, 12-17).
OBJECT_ONLY = (
    "Show only the object itself on a plain background, like a museum catalogue page: no people or characters "
    "appear anywhere on the sheet."
)


def _draw_task(job: JobDocument) -> str:
    """12-17: the routed picture task of this sheet (``app.core.model_routing``): a character sheet or a prop sheet."""
    return "character_sheet_image" if getattr(job, "prop_category", None) == "character" else "prop_image"


def _text_to_video(job: JobDocument) -> bool:
    """Whether the text-to-video flow asked for this sheet: only those sheets may be drawn by OpenAI (12-17)."""
    return getattr(job, "draw_flow", None) == TEXT_TO_VIDEO


def object_only(prompt: str) -> str:
    """``prompt`` for an object sheet drawn by OpenAI or Seedream: "character design sheet style" becomes "object design sheet
    layout", and the object-only line is added."""
    return f"{prompt.replace('character design sheet style', 'object design sheet layout')} {OBJECT_ONLY}"


async def _generate_with_gemini(
    job: JobDocument,
    anchor_images: list[bytes],
    identity_anchor_images: list[bytes],
    reference_images: list[bytes],
    negative_reference_images: list[bytes],
    api_key: str,
    edit_base: bytes | None = None,
) -> bytes:
    """Generate image using Gemini.

    With ``edit_base`` (#1071) the call edits that picture: the instruction is the sheet edit template, and no
    layout page goes with it because the picture already has the layout. ``job.prompt`` is left alone.
    """
    # Character sheets are the only job type the layout page was measured on, and the only one
    # that lays out many panels on a page — object sheets are a single subject and have no grid
    # to suppress. See app/providers/image/gemini.py for the measurement.
    layout_page = None
    if job.prop_category == "character" and edit_base is None:
        try:
            layout_page = make_blank_page(job.aspect_ratio)
        except ValueError as e:
            logger.warning(f"[PROP-GEN] {job.id} - No layout page, generating without one: {e}")

    prompt, prompt_version = job.prompt, None
    if edit_base is not None:
        prompt = ACTIVE_RC3_SHEET_EDIT_PROMPT.render(
            kind="character" if job.prop_category == "character" else "item",
            before=job.edit_before or "",
            after=job.edit_after or "",
            style=job.style_text or "",
            correction=job.edit_correction or "",
        )
        prompt_version = ACTIVE_RC3_SHEET_EDIT_PROMPT.version
    elif job.prop_category != "character" and draw_provider_id(text_to_video=_text_to_video(job), task=_draw_task(job)) != "gemini":
        prompt = object_only(prompt)

    request = ImageGenerateRequest(
        prompt=prompt,
        prompt_version=prompt_version,
        edit_image=edit_base,
        style_prompt=None,
        anchor_images=anchor_images,
        identity_anchor_images=identity_anchor_images,
        reference_images=reference_images,
        negative_reference_images=negative_reference_images,
        layout_page_image=layout_page,
        aspect_ratio=job.aspect_ratio,
        subject_is_character=job.prop_category == "character",
    )
    validation_error = draw_provider(gemini_image_provider, text_to_video=_text_to_video(job), task=_draw_task(job)).validate_request(request)
    if validation_error:
        raise VideoJobError.invalid_request(validation_error)

    logger.info(f"[PROP-GEN] {job.id} - Calling Gemini API...")
    try:
        image_bytes = await draw_provider(gemini_image_provider, text_to_video=_text_to_video(job), task=_draw_task(job)).generate_image(request, api_key)
        logger.info(f"[PROP-GEN] {job.id} - ✓ Gemini generated: {len(image_bytes)} bytes")
        return image_bytes
    except Exception as e:
        logger.error(f"[PROP-GEN] {job.id} - ✗ Gemini error: {type(e).__name__}: {str(e)}")
        raise classify_exception(e)


async def _stage_head_crop(
    job: JobDocument,
    image_bytes: bytes,
    api_key: str,
) -> tuple[bytes | None, str]:
    """Stage 3.6: second pass that reframes the sheet's body panels from the neck down.

    Additive and fail-open. Returns (edited_bytes | None, reason) — the caller uploads the result
    as a SECOND object and never replaces the original, because this pass is an unverified edit
    over the only copy of a finished sheet.

    Runs once per job rather than once per attempt: it sits after the style-retry branches, so a
    job that retries three times still pays for exactly one head-crop call.
    """
    if not settings.head_crop_pass_enabled:
        return None, "disabled"
    if job.prop_category != "character":
        return None, "not a character sheet"

    logger.info(f"[PROP-GEN] {job.id} - Stage 3.6: HEAD CROP pass ({ACTIVE_PROP_HEAD_CROP_PROMPT.id} {ACTIVE_PROP_HEAD_CROP_PROMPT.version})")
    request = ImageGenerateRequest(
        prompt=ACTIVE_PROP_HEAD_CROP_PROMPT.render(),
        edit_image=image_bytes,
        aspect_ratio=job.aspect_ratio,
        subject_is_character=True,
        stage="prop_head_crop",
    )
    try:
        edited = await draw_provider(gemini_image_provider, text_to_video=_text_to_video(job), task=_draw_task(job)).generate_image(request, api_key)
    except Exception as e:
        # An optional post-process must never fail the job.
        logger.warning(f"[PROP-GEN] {job.id} - head crop pass failed, keeping original: {type(e).__name__}: {e}")
        return None, f"error: {type(e).__name__}"
    try:
        # Audit P2.2 (VIS-24): this second image call was never booked.
        from app.services import cost_ledger
        from app.services.credits import get_credits_service
        from app.workers.handlers.rc3_calls import image_call, image_ledger

        _provider = draw_provider_id(text_to_video=_text_to_video(job), task=_draw_task(job))
        _call = image_call()
        _ledger = image_ledger(job, _provider, task="character_sheet_head_crop", call=_call,
                               call_key=f"{getattr(job, 'prop_id', None)}#{uuid.uuid4().hex}")
        with cost_ledger.ledger_scope(_ledger):
            await get_credits_service().record_credit(
                user_id=job.user_id, project_id=job.project_id, job_id=job.id, job_type=job.type.value,
                provider_id=_provider, cost_usd=_call["costUsd"],
            )
    except Exception:
        logger.warning(f"Failed to record the head crop credit for job {job.id}", exc_info=True)

    verdict = check_silhouette_intact(image_bytes, edited)
    if not verdict.ok:
        logger.warning(f"[PROP-GEN] {job.id} - head crop REJECTED: {verdict.reason}")
        return None, f"rejected: {verdict.reason}"

    logger.info(f"[PROP-GEN] {job.id} - head crop accepted ({verdict.reason}, {len(edited)} bytes)")
    return edited, "ok"


async def _upload_head_crop(job: JobDocument, edited: bytes) -> str | None:
    """Upload the head-cropped sheet alongside the original. Never raises."""
    try:
        name = generate_prop_design_sheet_filename(job.project_id, f"{job.prop_id or job.id}_headless")
        url = await upload_image(edited, name, "image/png")
        logger.info(f"[PROP-GEN] {job.id} - headless sheet uploaded: {name}")
        return url
    except Exception as e:
        logger.warning(f"[PROP-GEN] {job.id} - headless sheet upload failed: {type(e).__name__}: {e}")
        return None


async def _stage_upload(
    job: JobDocument,
    image_bytes: bytes,
    state_machine: JobStateMachine,
) -> dict:
    """Stage 3: Upload generated image to S3."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[PROP-GEN] {job.id} - Stage 3: UPLOADING to S3")

    state_machine.transition_to(JobStatus.UPLOADING)
    await skippable_write(state_machine, lambda: job_queue_service.update_job_status(
        job.id, JobStatus.UPLOADING, progress=0.8), job_id=job.id, what="the uploading status")
    logger.debug(f"[PROP-GEN] {job.id} - Status updated to UPLOADING in Firestore")

    # Generate S3 filename
    s3_file_name = generate_prop_design_sheet_filename(job.project_id, job.prop_id or job.id)
    logger.debug(f"[PROP-GEN] {job.id} - Generated S3 filename: {s3_file_name}")

    # Upload to S3
    logger.info(f"[PROP-GEN] {job.id} - Uploading {len(image_bytes)} bytes to S3...")
    try:
        image_url = await upload_with_retry(lambda: upload_image(image_bytes, s3_file_name, "image/png"),
                                            job_id=job.id, what="the design sheet")
        logger.info(f"[PROP-GEN] {job.id} - ✓ Uploaded to S3: {s3_file_name}")
        logger.debug(f"[PROP-GEN] {job.id} - Image URL: {image_url}")
    except Exception as e:
        logger.error(f"[PROP-GEN] {job.id} - ✗ S3 upload failed: {e}")
        raise VideoJobError.internal(f"S3 upload failed: {e}")
    mark_paid_output(state_machine, image_url=image_url, s3_file_name=s3_file_name)

    return {
        "image_url": image_url,
        "s3_file_name": s3_file_name,
    }


async def _stage_score(
    job: JobDocument,
    image_bytes: bytes,
    api_key: str,
) -> StyleScore:
    """Stage 3.5: Score generated image against style anchors.

    Audit P2.3 (VIS-07): with ``RC3_QA_CALIBRATION_ENABLED`` a job without anchors is scored against
    the project's style profile reference, and a score that was not measured is stored as null with
    its reason, never as 1.00.
    """
    honest = settings.rc3_qa_calibration_enabled
    profile_anchor: list[bytes] = []
    style_rules = job.style_rules or ""
    if not job.style_anchors_used and honest:
        from app.services.firestore import get_rc3_run_service
        from app.services.rc3_identity_assets import style_anchor

        image, record = await style_anchor(get_rc3_run_service(), job.project_id)
        if image:
            profile_anchor = [image]
            style_rules = style_rules or (record or {}).get("styleRules") or ""
    if not job.style_anchors_used and not profile_anchor:
        return not_measured("no_anchors", honest)

    # WaveSpeed jobs don't carry a Gemini key — fall back to settings
    scoring_key = api_key or settings.gemini_api_key or ""
    count = len(job.style_anchors_used) + len(profile_anchor)
    logger.info(f"[PROP-GEN] {job.id} - Stage 3.5: Scoring style consistency ({count} anchors)")
    result = await score_style_consistency(
        image_bytes,
        job.style_anchors_used,
        style_rules,
        scoring_key,
        honest=honest,
        anchor_images=profile_anchor or None,
    )
    shown = "not measured" if result.score is None else f"{result.score:.2f}"
    logger.info(f"[PROP-GEN] {job.id} - Style score: {shown}, pass={result.pass_}, reason={result.reason!r}")
    return result


def _build_corrective_prompt(original_prompt: str, drift_description: str) -> str:
    return original_prompt + (
        f"\n\nSTYLE CORRECTION: Previous attempt drifted — {drift_description}. "
        "Strictly adhere to the style anchors. Do not repeat this drift."
    )


async def _record_style_attempt(
    job: JobDocument,
    result: dict,
    style_score: StyleScore,
) -> None:
    job_queue_service = get_job_queue_service()
    attempt_entry = {
        "attempt_number": job.style_attempt,
        "prompt": job.prompt,
        "output_url": result["image_url"],
        "style_score": style_score.score,
        "style_pass": style_score.pass_,
        "drift_description": style_score.drift_description,
    }
    updated_attempts = list(job.style_attempts or []) + [attempt_entry]
    await job_queue_service.update_job(job.id, style_attempts=updated_attempts)
    logger.info(f"[PROP-GEN] {job.id} - Recorded style attempt {job.style_attempt} (score={_score_text(style_score)})")


async def _queue_style_retry(
    job: JobDocument,
    corrective_prompt: str,
    style_score: StyleScore,
    api_key: str | None,
) -> None:
    from app.workers.tasks import retry_style_prop_design_sheet_job

    job_queue_service = get_job_queue_service()
    # #1071 (S5): an edit job keeps ``prompt``; the drift goes into the next edit instruction.
    correction = (
        {"edit_correction": style_score.drift_description}
        if job.edit_base_url
        else {"prompt": corrective_prompt}
    )
    await job_queue_service.update_job(
        job.id,
        status="pending",
        **correction,
        style_retry_count=job.style_retry_count + 1,
        style_attempt=job.style_attempt + 1,
    )
    logger.info(
        f"[PROP-GEN] {job.id} - Queuing style retry task "
        f"(run_id={job.run_id}, retry={job.style_retry_count + 1}/{job.max_style_retries})"
    )
    await retry_style_prop_design_sheet_job.kiq(job.id, api_key)


async def _stage_complete(
    job: JobDocument,
    result: dict,
    state_machine: JobStateMachine,
    style_score: StyleScore | None = None,
) -> None:
    """Stage 4: Update Firestore and mark complete."""
    job_queue_service = get_job_queue_service()
    prop_design_sheet_service = get_prop_design_sheet_service()

    logger.info(f"[PROP-GEN] {job.id} - Stage 4: COMPLETING")

    # S-1: COMPLETED in memory only once the write below lands (complete_job).
    output = {"image_url": result["image_url"], "s3_file_name": result["s3_file_name"],
              **({"headless_image_url": result["headless_image_url"]} if result.get("headless_image_url") else {})}

    # Build style fields for job update
    style_updates: dict = {}
    if style_score is not None:
        style_updates = {
            "style_score": style_score.score,
            "style_pass": style_score.pass_,
            "style_drift": style_score.drift_description or None,
            "style_reason": style_score.reason,
            "style_attempt": job.style_attempt,
        }

    # The prop as on success, and its failed form carrying the saved sheet: if the job's write never lands, the prop
    # still shows the result (S1R-M-2).
    record = record_failed = None
    if job.prop_id:
        prop = {"project_id": job.project_id, "prop_id": job.prop_id}
        saved = {"designSheetImageRef": result["image_url"], "s3FileName": result["s3_file_name"], "jobId": job.id,
                 "headlessSheetImageRef": result.get("headless_image_url")}
        record = partial(prop_design_sheet_service.update_prop_design_sheet, **prop, status="completed",
                         designSheetPrompt=job.prompt, error=None,  # Clear any previous errors
                         **saved)
        record_failed = partial(prop_design_sheet_service.update_prop_design_sheet, **prop, status="failed", **saved)
    what = f"prop {job.prop_id}"

    # Update job queue
    logger.debug(f"[PROP-GEN] {job.id} - Updating job_queue status to COMPLETED")
    await complete_job(job.id, state_machine, partial(
        job_queue_service.update_job_status,
        job.id,
        JobStatus.COMPLETED,
        image_url=result["image_url"],
        s3_file_name=result["s3_file_name"],
        progress=1.0,
        **({"headless_image_url": result["headless_image_url"]} if result.get("headless_image_url") else {}),
        **style_updates,
    ), output=output, record=record, record_failed=record_failed, record_what=what)
    logger.info(f"[PROP-GEN] {job.id} - ✓ Job queue updated")

    # Update prop design sheet in project Firestore
    if job.prop_id:
        logger.debug(f"[PROP-GEN] {job.id} - Updating prop design sheet in project/{job.project_id}/mithril/propDesignerResult")
        await write_record(job.id, record, output=output, what=what)
        logger.info(f"[PROP-GEN] {job.id} - ✓ Prop design sheet updated")
    else:
        logger.warning(f"[PROP-GEN] {job.id} - No prop_id, skipping prop update")


async def _handle_cancellation(
    job_id: str,
    job: JobDocument,
    state_machine: JobStateMachine,
) -> None:
    """Handle job cancellation."""
    job_queue_service = get_job_queue_service()
    prop_design_sheet_service = get_prop_design_sheet_service()

    logger.info(f"[{job_id}] Handling cancellation")

    state_machine.transition_to(JobStatus.CANCELLED)
    await job_queue_service.update_job_status(
        job_id,
        JobStatus.CANCELLED,
        cancelled_at=datetime.now(timezone.utc).isoformat(),
    )

    # Update prop status
    if job.prop_id:
        await prop_design_sheet_service.update_prop_design_sheet(
            project_id=job.project_id,
            prop_id=job.prop_id,
            status="failed",
            error="Cancelled by user",
        )


async def _handle_error(
    job: JobDocument,
    error: VideoJobError,
    state_machine: JobStateMachine,
    custom_api_key: str | None = None,
) -> dict:
    """Handle job error with potential retry."""
    from app.workers.tasks import retry_failed_prop_design_sheet_job

    job_queue_service = get_job_queue_service()
    prop_design_sheet_service = get_prop_design_sheet_service()

    logger.error(f"[{job.id}] Error: {error.code.value} - {error.message}")

    # S-1: an error after the job's completed write (keep it completed, mark it), or a completed write that never
    # landed (fail it with its saved output, record as on success): never retried, never raises.
    # CD-102: an error after the paid output (a style drift verdict, a failed style-attempt write, ...) fails the job
    # with it (the prop failed, keeping the saved sheet), never retried.
    prop = (partial(prop_design_sheet_service.update_prop_design_sheet, project_id=job.project_id,
                    prop_id=job.prop_id, status="failed") if job.prop_id else None)
    settled = await settle_error(job_queue_service, job, error, state_machine, record_failed=prop,
                                 record_fields={"image_url": "designSheetImageRef", "s3_file_name": "s3FileName"})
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

        # Update prop status to show error (but still generating for retry)
        if job.prop_id:
            await prop_design_sheet_service.update_prop_design_sheet(
                project_id=job.project_id,
                prop_id=job.prop_id,
                status="generating",
                error=f"{error.message} (retrying {retry_state.retry_count}/{retry_state.max_retries})",
            )

        # Queue retry task with delay and API key
        await retry_failed_prop_design_sheet_job.kiq(job.id, delay, custom_api_key)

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

        # Update prop status
        if job.prop_id:
            await prop_design_sheet_service.update_prop_design_sheet(
                project_id=job.project_id,
                prop_id=job.prop_id,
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
