"""Panel colorizer generation task handler.

Colorizes black-and-white manga panels into full-color anime-style images
using Google Gemini with optional character reference sheets for color extraction.
"""

import base64
import logging
from datetime import datetime, timezone

from app.config import get_settings
from app.core.errors import (
    ErrorCode,
    VideoJobError,
    classify_exception,
)
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.models.job import JobDocument, JobStatus
from app.services.firestore import get_job_queue_service
from app.services.s3 import generate_panel_colorizer_filename, upload_image

logger = logging.getLogger(__name__)
settings = get_settings()


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""
    pass


async def check_cancellation(job_id: str) -> None:
    """Check if cancellation has been requested for a job."""
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"Cancellation detected for panel colorizer job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


_LIGHTING_PRESETS = {
    "Morning": "LIGHTING: Morning (Cool, blueish tint, soft shadows, fresh atmosphere).",
    "Daylight": "LIGHTING: Daylight (Neutral, bright, high contrast, clear visibility).",
    "Evening": "LIGHTING: Evening (Golden hour, warm orange/purple tint, long shadows, dramatic sunset).",
    "Night": "LIGHTING: Night (Dark, blue/purple ambient, strong contrast, moonlight or artificial lights).",
}


def build_cleanup_prompt() -> str:
    """Build prompt for removing text/bubbles from a colorized panel."""
    return """You are a manga/comic art processor. Your task is to REMOVE ALL TEXT ELEMENTS from this colorized manga panel while PRESERVING everything else perfectly.

REMOVE COMPLETELY:
- All speech bubbles (the bubble shapes AND the text inside them)
- All thought bubbles
- All narration boxes and caption boxes
- All sound effects (SFX / onomatopoeia — e.g. BOOM, CRASH, WHOOSH)
- All typography and lettering of any kind
- All panel border lines and dividing lines between panels

PRESERVE PERFECTLY:
- All character art, poses, and expressions
- All colors exactly as they appear
- All background artwork and environments
- All background effects (lighting, shadows, atmosphere, color grading)

Fill every removed bubble, text box, and border area by seamlessly continuing the background artwork that logically exists behind them."""


def build_colorizer_prompt(
    global_prompt: str,
    has_references: bool,
    reference_count: int,
    mode: str = "colorize",
    time_of_day: str | None = None,
) -> str:
    """
    Build the prompt for manga panel colorization.

    Args:
        mode: "colorize" applies flat colorization to the line art;
              "remix" uses raw global_prompt as the sole user instruction.
        time_of_day: Optional lighting preset that tints the applied colors.
    """
    if mode == "remix":
        return global_prompt or "Refine this image."

    if has_references:
        reference_section = f"""INPUT:
- IMAGES 1–{reference_count}: COLOR REFERENCE IMAGES (character sheets / color guides).
- IMAGE {reference_count + 1}: TARGET MANGA PANEL (black-and-white line art).

COLOR EXTRACTION:
- Extract Hair Color, Eye Color, Skin Tone, and Clothing Colors from the REFERENCE IMAGES.
- Apply those exact colors to the matching elements in the TARGET MANGA PANEL.
- The reference images are COLOR GUIDES ONLY. They must NEVER appear in the output in any form — do not embed, render, inset, or copy any visual element from them into the output image."""
    else:
        reference_section = """INPUT:
- IMAGE 1: TARGET MANGA PANEL (black-and-white line art)."""

    lighting_section = ""
    if time_of_day:
        lighting_text = _LIGHTING_PRESETS.get(time_of_day, f"LIGHTING: {time_of_day}.")
        lighting_section = f"""
LIGHTING:
{lighting_text}
Apply this lighting as a color tint over the scene while keeping all line art intact.
"""

    extra = f"\nADDITIONAL INSTRUCTIONS: {global_prompt}" if global_prompt else ""

    prompt = f"""You are a manga colorist. Your only job is to add flat color to a black-and-white manga panel.

{reference_section}
{lighting_section}
STRICT RULES — FOLLOW EXACTLY:
1. PRESERVE EVERY LINE: Do not move, erase, redraw, or soften any line from the original panel.
2. PRESERVE ALL CONTENT: Keep all text, speech bubbles, sound effects, panel borders, and gutters exactly as they appear.
3. PRESERVE COMPOSITION: Do not crop, expand, outpaint, or change the aspect ratio or framing.
4. COLORIZE ONLY: Fill the white/grey areas between the existing lines with color. The line art itself stays black.
5. NO NEW ELEMENTS OR TEXTURES: Do not add characters, objects, or any detail not already drawn in the line art. Never add clouds, sky gradients, foliage, water, or environmental textures to plain/white areas — color them with a flat color only. Ignore all dialogue and text when deciding what to draw; scene context comes from the drawn lines only, not from words. CRITICAL: Do NOT embed or inset the reference images (or any part of them) anywhere in the output — they are invisible to the viewer and exist only as internal color guides.
6. COLOR FIDELITY: Use the reference images as the authoritative color source for each character.{extra}"""

    return prompt


async def _generate_colorized_image_flux_klein(
    image_base64: str,
    mime_type: str,
    prompt: str,
    reference_images: list[dict],
    api_key: str,
) -> bytes:
    """Generate colorized panel image using ModelsLab flux-klein (img2img)."""
    from app.workers.handlers.modelslab_style_converter_generation import (
        _upload_source_to_s3,
        _submit_task,
        _poll_for_result,
        _download_image,
    )

    source_url = await _upload_source_to_s3(image_base64, mime_type)
    init_images: list[str] = [source_url]

    for ref in reference_images:
        ref_base64 = ref.get("base64")
        if not ref_base64:
            continue
        ref_mime_type = ref.get("mime_type", "image/png")
        ref_url = await _upload_source_to_s3(ref_base64, ref_mime_type)
        init_images.append(ref_url)

    logger.info(f"[PANEL-COLORIZER] Flux Klein init_image count: {len(init_images)}")

    image_url, fetch_url = await _submit_task(api_key, init_images, prompt)
    if fetch_url:
        import asyncio
        # reuse a dummy job_id sentinel — cancellation is handled at the colorizer level
        image_url = await _poll_for_result(fetch_url, api_key, "_colorizer_")
    return await _download_image(image_url)  # type: ignore[arg-type]


async def _generate_colorized_image_gemini(
    image_base64: str,
    mime_type: str,
    prompt: str,
    reference_images: list[dict],
    api_key: str,
    aspect_ratio: str = "16:9",
    model: str = "gemini-3-pro-image-preview",
) -> bytes:
    """Generate colorized panel image using Gemini API (supports reference images)."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)

    contents = []

    # Add reference images first (color references)
    for ref in reference_images:
        contents.append(
            types.Part.from_bytes(
                data=base64.b64decode(ref["base64"]),
                mime_type=ref.get("mime_type", "image/png"),
            )
        )

    # Add target manga panel
    contents.append(
        types.Part.from_bytes(
            data=base64.b64decode(image_base64),
            mime_type=mime_type,
        )
    )

    # Add text prompt
    contents.append(types.Part.from_text(text=prompt))

    use_aspect_ratio = aspect_ratio and aspect_ratio != "original"
    generate_config = types.GenerateContentConfig(
        response_modalities=["IMAGE", "TEXT"],
        **({"image_config": types.ImageConfig(aspect_ratio=aspect_ratio)} if use_aspect_ratio else {}),
    )

    response = await client.aio.models.generate_content(
        model=model,
        contents=contents,
        config=generate_config,
    )

    if response.candidates and response.candidates[0].content and response.candidates[0].content.parts:
        for part in response.candidates[0].content.parts:
            if part.inline_data and part.inline_data.data:
                return part.inline_data.data

    raise VideoJobError.provider_error("No image data found in Gemini response")


async def generate_colorized_image_for_provider(
    provider_id: str,
    image_base64: str,
    mime_type: str,
    prompt: str,
    aspect_ratio: str,
    reference_images: list[dict],
    api_key: str,
) -> bytes:
    """Dispatch colorized panel image generation to the appropriate provider."""
    if provider_id == "gemini":
        return await _generate_colorized_image_gemini(
            image_base64, mime_type, prompt, reference_images, api_key, aspect_ratio,
            model="gemini-3-pro-image-preview",
        )
    if provider_id == "gemini_flash":
        return await _generate_colorized_image_gemini(
            image_base64, mime_type, prompt, reference_images, api_key, aspect_ratio,
            model="gemini-3.1-flash-image-preview",
        )
    if provider_id == "flux_klein":
        return await _generate_colorized_image_flux_klein(
            image_base64, mime_type, prompt, reference_images, api_key,
        )
    if provider_id == "flux2_dev":
        from app.providers.image.flux2_dev import generate_flux2_dev_panel
        import time, base64 as _b64
        from app.services.s3 import upload_image as _upload
        source_bytes = _b64.b64decode(image_base64)
        ext_map = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
        ext = ext_map.get(mime_type, "png")
        source_url = await _upload(source_bytes, f"mithril/temp/flux2-dev-source/{int(time.time()*1000)}.{ext}", mime_type)
        diffusion_prompt = "flat color manga colorization, preserve all line art and composition exactly, no new objects"
        return await generate_flux2_dev_panel(source_url=source_url, prompt=diffusion_prompt, aspect_ratio=aspect_ratio, api_key=api_key)
    # Fallback: route through generic panel generation dispatch
    from app.workers.handlers.panel_generation import generate_panel_image_for_provider
    return await generate_panel_image_for_provider(
        provider_id=provider_id,
        image_base64=image_base64,
        mime_type=mime_type,
        prompt=prompt,
        aspect_ratio=aspect_ratio,
        api_key=api_key,
    )


async def process_panel_colorizer_generation(
    job_id: str,
    image_base64: str,
    reference_images: list[dict],
    worker_id: str = "worker-1",
    custom_api_key: str | None = None,
    inpaint_mask_base64: str = "",
) -> dict:
    """
    Main panel colorizer generation pipeline.

    Pipeline stages:
    1. PENDING -> PREPARING: Build colorization prompt
    2. PREPARING -> GENERATING: Call Gemini API with references + manga panel
    3. GENERATING -> UPLOADING: Upload result to S3
    4. UPLOADING -> COMPLETED: Update Firestore
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] ========== Starting panel colorizer for job {job_id} ==========")

    # Fetch job from Firestore
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[PANEL-COLORIZER] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    logger.info(f"[PANEL-COLORIZER] Job {job_id}: session={job.session_id}, panel={job.panel_id}")
    logger.info(f"[PANEL-COLORIZER] Aspect ratio: {job.aspect_ratio}, References: {len(reference_images)}")

    state_machine = JobStateMachine(job_id, job.status)
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    try:
        # === CHECKPOINT 1: Before preparing ===
        await check_cancellation(job_id)

        api_key = _get_api_key(job, custom_api_key)

        # === Stage 1: Prepare - build prompt ===
        prompt = await _stage_prepare(job, reference_images, state_machine)

        # === CHECKPOINT 2: Before generating ===
        await check_cancellation(job_id)

        # === Stage 2: Generate colorized image ===
        image_bytes = await _stage_generate(
            job, image_base64, prompt, reference_images, api_key, state_machine, inpaint_mask_base64
        )

        # === CHECKPOINT 3: Before upload ===
        await check_cancellation(job_id)

        # === Stage 3: Upload to S3 ===
        result = await _stage_upload(job, image_bytes, state_machine)

        # === Stage 4: Complete ===
        await _stage_complete(job, result, state_machine)

        logger.info(f"[PANEL-COLORIZER] {job_id} ========== JOB COMPLETED ==========")
        return {
            "job_id": job_id,
            "status": "completed",
            "image_url": result["image_url"],
            "s3_file_name": result["s3_file_name"],
        }

    except CancellationRequested:
        logger.warning(f"[PANEL-COLORIZER] {job_id} - Job was cancelled")
        await _handle_cancellation(job_id, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        logger.error(f"[PANEL-COLORIZER] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        return await _handle_error(job, e, state_machine, image_base64, reference_images, custom_api_key, inpaint_mask_base64)

    except Exception as e:
        logger.exception(f"[PANEL-COLORIZER] {job_id} - Unexpected error: {type(e).__name__}: {str(e)}")
        video_error = classify_exception(e)
        return await _handle_error(job, video_error, state_machine, image_base64, reference_images, custom_api_key, inpaint_mask_base64)


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    """Get API key for panel colorizer based on provider."""
    if custom_api_key:
        return custom_api_key

    if job.provider_id == "grok":
        if not settings.xai_api_key:
            raise VideoJobError.invalid_request("No xAI API key configured for Grok provider")
        return settings.xai_api_key

    if job.provider_id in ("flux_klein", "z_image_turbo", "flux2_dev"):
        if not settings.modelslab_api_key:
            raise VideoJobError.invalid_request(f"No ModelsLab API key configured for {job.provider_id} provider")
        return settings.modelslab_api_key

    if not settings.gemini_api_key:
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


async def _stage_prepare(
    job: JobDocument,
    reference_images: list[dict],
    state_machine: JobStateMachine,
) -> str:
    """Stage 1: Build colorization prompt."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[PANEL-COLORIZER] {job.id} - Stage 1: PREPARING")
    state_machine.transition_to(JobStatus.PREPARING)
    await job_queue_service.update_job_status(job.id, JobStatus.PREPARING, progress=0.1)

    if job.colorizer_mode == "inpaint":
        prompt = job.inpaint_prompt or ""
    elif job.colorizer_mode == "cleanup":
        prompt = build_cleanup_prompt()
    else:
        prompt = build_colorizer_prompt(
            global_prompt=job.global_prompt or "",
            has_references=len(reference_images) > 0,
            reference_count=len(reference_images),
            mode=job.colorizer_mode or "colorize",
            time_of_day=job.time_of_day,
        )

    await job_queue_service.update_job(job.id, progress=0.2)
    logger.info(f"[PANEL-COLORIZER] {job.id} - Stage 1 complete: prompt built")
    return prompt


async def _stage_generate(
    job: JobDocument,
    image_base64: str,
    prompt: str,
    reference_images: list[dict],
    api_key: str,
    state_machine: JobStateMachine,
    inpaint_mask_base64: str = "",
) -> bytes:
    """Stage 2: Generate colorized image using the selected provider."""
    job_queue_service = get_job_queue_service()

    provider_id = job.provider_id or "flux_klein"
    logger.info(f"[PANEL-COLORIZER] {job.id} - Stage 2: GENERATING with {provider_id}")
    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job.id, JobStatus.GENERATING, progress=0.3)

    logger.info(f"[PANEL-COLORIZER] {job.id} - Calling {provider_id} API (mode={job.colorizer_mode})...")
    try:
        if job.colorizer_mode == "inpaint":
            if not job.inpaint_source_url:
                raise VideoJobError.invalid_request("Inpaint job missing inpaint_source_url")
            if not inpaint_mask_base64:
                raise VideoJobError.invalid_request("Inpaint job missing mask base64")
            from app.providers.image.inpaint import generate_inpaint_panel
            image_bytes = await generate_inpaint_panel(
                source_url=job.inpaint_source_url,
                mask_base64=inpaint_mask_base64,
                prompt=prompt,
                api_key=api_key,
            )
        else:
            if not image_base64:
                raise VideoJobError.invalid_request("No source image provided")
            image_bytes = await generate_colorized_image_for_provider(
                provider_id=provider_id,
                image_base64=image_base64,
                mime_type=job.source_mime_type or "image/jpeg",
                prompt=prompt,
                aspect_ratio=job.aspect_ratio,
                reference_images=reference_images,
                api_key=api_key,
            )
        logger.info(f"[PANEL-COLORIZER] {job.id} - Image generated: {len(image_bytes)} bytes")
    except Exception as e:
        logger.error(f"[PANEL-COLORIZER] {job.id} - {provider_id} API error: {type(e).__name__}: {str(e)}")
        raise classify_exception(e)

    try:
        from app.services.credits import get_credit_cost, get_credits_service
        _cost = get_credit_cost(job.type.value, provider_id)
        await get_credits_service().record_credit(
            user_id=job.user_id, project_id=job.project_id,
            job_id=job.id, job_type=job.type.value,
            provider_id=provider_id, cost_usd=_cost,
        )
    except Exception:
        logger.warning(f"Failed to record credit for job {job.id}", exc_info=True)

    await job_queue_service.update_job(job.id, progress=0.7)
    return image_bytes


async def _stage_upload(
    job: JobDocument,
    image_bytes: bytes,
    state_machine: JobStateMachine,
) -> dict:
    """Stage 3: Upload colorized image to S3."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[PANEL-COLORIZER] {job.id} - Stage 3: UPLOADING")
    state_machine.transition_to(JobStatus.UPLOADING)
    await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING, progress=0.8)

    s3_file_name = generate_panel_colorizer_filename(
        project_id=job.project_id,
        panel_id=job.panel_id or job.id,
        job_id=job.id,
    )

    try:
        image_url = await upload_image(image_bytes, s3_file_name, "image/png")
        logger.info(f"[PANEL-COLORIZER] {job.id} - Uploaded to S3: {s3_file_name}")
    except Exception as e:
        logger.error(f"[PANEL-COLORIZER] {job.id} - S3 upload failed: {e}")
        raise VideoJobError.internal(f"S3 upload failed: {e}")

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

    logger.info(f"[PANEL-COLORIZER] {job.id} - Stage 4: COMPLETING")
    state_machine.transition_to(JobStatus.COMPLETED)

    await job_queue_service.update_job_status(
        job.id,
        JobStatus.COMPLETED,
        image_url=result["image_url"],
        s3_file_name=result["s3_file_name"],
        progress=1.0,
    )


async def _handle_cancellation(
    job_id: str,
    state_machine: JobStateMachine,
) -> None:
    """Handle job cancellation."""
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
    image_base64: str = "",
    reference_images: list[dict] | None = None,
    custom_api_key: str | None = None,
    inpaint_mask_base64: str = "",
) -> dict:
    """Handle job error with potential retry."""
    from app.workers.tasks import retry_failed_panel_colorizer_job

    job_queue_service = get_job_queue_service()

    logger.error(f"[{job.id}] Error: {error.code.value} - {error.message}")

    retry_state = RetryState(
        max_retries=job.max_retries,
        retry_count=job.retry_count,
    )
    retry_state.record_failure(error.code.value, error.message)

    if error.retryable and retry_state.can_retry():
        delay = retry_state.get_next_delay(error.code)
        logger.info(
            f"[{job.id}] Will retry in {delay:.1f}s "
            f"(attempt {retry_state.retry_count}/{retry_state.max_retries})"
        )

        state_machine.transition_to(JobStatus.FAILED)
        await job_queue_service.update_job(
            job.id,
            status=JobStatus.PENDING.value,
            retry_count=retry_state.retry_count,
            error_code=error.code.value,
            error_message=error.message,
            error_retryable=True,
        )

        await retry_failed_panel_colorizer_job.kiq(
            job.id, delay, image_base64, reference_images or [], custom_api_key, inpaint_mask_base64
        )

        return {
            "job_id": job.id,
            "status": "retry_scheduled",
            "retry_after": delay,
            "attempt": retry_state.retry_count,
        }
    else:
        logger.warning(f"[{job.id}] Moving to DLQ after {retry_state.retry_count} attempts")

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
