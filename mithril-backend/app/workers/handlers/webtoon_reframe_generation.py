"""Webtoon panel reframe generation task handler.

Two-step pipeline:
  1. Clean  — remove speech bubbles, text, SFX, and panel borders; fill with background.
  2. Reframe — outpaint the cleaned art to the target webtoon dimensions;
               leave bubble-reserved regions blank so text can be composited back later.
"""

import logging
import math
from datetime import datetime, timezone
from io import BytesIO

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
from app.services.s3 import get_webtoon_reframe_key, upload_image, download_image

logger = logging.getLogger(__name__)
settings = get_settings()

_GEMINI_MODEL = "gemini-3-pro-image-preview"


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""
    pass


async def _check_cancellation(job_id: str) -> None:
    """Check if cancellation has been requested for a job."""
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"[WEBTOON-REFRAME] Cancellation detected for job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


def _build_cleanup_prompt(reserved_regions: list[dict], is_nsfw: bool = False) -> str:
    """
    Build the Gemini prompt for step 1: remove all text/bubbles/borders.

    The reserved_regions (bubble bboxes) are named explicitly so the model
    understands which areas to clean (the bubble shapes themselves must be
    removed and their area filled with matching background).
    """
    regions_hint = ""
    if reserved_regions:
        region_strs = [
            f"({r.get('x', 0)}, {r.get('y', 0)}, w={r.get('w', 0)}, h={r.get('h', 0)})"
            for r in reserved_regions
        ]
        regions_hint = (
            "\n\nSPEECH BUBBLE LOCATIONS (x, y, w, h in panel pixels): "
            + "; ".join(region_strs)
            + "\nPay particular attention to removing the bubble shapes at these locations and "
            "filling them with the background art that logically exists behind them."
        )

    nsfw_note = (
        "\n\nIMPORTANT: This panel may contain adult/mature content. "
        "Do NOT modify, blur, or censor any artwork. Only remove text elements as instructed above."
    ) if is_nsfw else ""

    return f"""You are a manga/comic art processor. Your task is to REMOVE ALL TEXT ELEMENTS from this colorized manga panel while PRESERVING everything else perfectly.

REMOVE COMPLETELY:
- All speech bubbles (the bubble shapes AND the text inside them)
- All thought bubbles
- All narration boxes and caption boxes
- All sound effects (SFX / onomatopoeia — e.g. BOOM, CRASH, WHOOSH)
- All typography and lettering of any kind
- All panel border lines and dividing lines between panels{regions_hint}

PRESERVE PERFECTLY:
- All character art, poses, and expressions
- All colors exactly as they appear
- All background artwork and environments
- All background effects (lighting, shadows, atmosphere, color grading)

Fill every removed bubble, text box, and border area by seamlessly continuing the background artwork that logically exists behind them. The result must look like a clean, text-free illustration.{nsfw_note}"""


def _build_reframe_prompt(
    target_width: int,
    target_aspect_ratio: float,
    reserved_regions: list[dict],
    style_prompt: str | None,
    is_nsfw: bool = False,
) -> str:
    """
    Build the Gemini prompt for step 2: outpaint to target webtoon dimensions.

    The reserved_regions are passed as blank-reserve instructions — these areas
    must remain completely empty (solid white or transparent-like) so the caller
    can composite speech bubbles back in later.
    """
    safe_ratio, _ = _resolve_aspect_ratio(target_aspect_ratio)
    target_height = _compute_target_height(target_width, safe_ratio)

    regions_hint = ""
    if reserved_regions:
        region_strs = [
            f"({r.get('x', 0)}, {r.get('y', 0)}, w={r.get('w', 0)}, h={r.get('h', 0)})"
            for r in reserved_regions
        ]
        regions_hint = (
            "\n\nRESERVED BLANK REGIONS (x, y, w, h in output pixels — leave completely white/empty): "
            + "; ".join(region_strs)
            + "\nDo NOT paint or generate any art in these regions. Leave them as solid white rectangles. "
            "Text bubbles will be placed here later by the compositor."
        )

    style_hint = f"\n\nSTYLE GUIDANCE: {style_prompt}" if style_prompt else ""

    nsfw_note = (
        "\n\nIMPORTANT: This may contain adult/mature content. When outpainting, naturally extend all "
        "artwork including any mature elements already present. Do NOT self-censor or blur the art."
    ) if is_nsfw else ""

    return f"""You are a webtoon art compositor. Your task is to REFRAME and OUTPAINT this cleaned manga panel into a full webtoon strip panel.

TARGET DIMENSIONS: {target_width}x{target_height} pixels (aspect ratio {safe_ratio:.3f}).

INSTRUCTIONS:
1. CENTER the existing panel art within the new canvas.
2. OUTPAINT the background to fill any newly revealed areas - extend the environment, colors, and atmosphere naturally.
3. MAINTAIN the original art style, color palette, and lighting exactly.
4. DO NOT add new characters, objects, or story elements not already present.
5. DO NOT distort or rescale the existing characters.
6. BLEND the extended areas seamlessly with the existing artwork.{regions_hint}{style_hint}

Produce a single clean image at the target dimensions with the panel art naturally extended to fill the frame.{nsfw_note}"""


# Default aspect ratio (W/H) used when the job's value is missing or invalid.
# 0.75 == 3:4 portrait, the standard webtoon panel orientation.
_DEFAULT_ASPECT_RATIO = 0.75
# Upper bound for a generated panel height, in pixels.
_MAX_TARGET_HEIGHT = 4096
# Longest edge (px) allowed on an image sent to Gemini; larger inputs are downscaled.
_MAX_GEMINI_EDGE = 1536


def _resolve_aspect_ratio(target_aspect_ratio: float | None) -> tuple[float, bool]:
    """
    Validate the W/H aspect ratio.

    Returns (safe_ratio, was_fallback). Falls back to the default when the value
    is missing, non-finite, or <= 0.
    """
    try:
        ratio = float(target_aspect_ratio) if target_aspect_ratio is not None else None
    except (TypeError, ValueError):
        ratio = None

    if ratio is None or not math.isfinite(ratio) or ratio <= 0:
        return _DEFAULT_ASPECT_RATIO, True
    return ratio, False


def _compute_target_height(target_width: int, safe_ratio: float) -> int:
    """
    Compute target height from width and a W/H aspect ratio.

    Frontend supplies aspect ratio as W/H (e.g. 0.75 == 3:4 portrait), so
    height = width / ratio. Result is clamped to a sane maximum.
    """
    height = int(round(target_width / safe_ratio))
    height = max(1, min(height, _MAX_TARGET_HEIGHT))
    return height


def _downscale_for_gemini(
    image_bytes: bytes,
    original_mime: str = "image/png",
    max_edge: int = _MAX_GEMINI_EDGE,
) -> tuple[str, bytes]:
    """
    Downscale an image so its longest edge is <= max_edge, re-encoding to PNG.

    Returns (mime, bytes). When the image is re-encoded (resized), the mime is
    "image/png" to match the new bytes. When the longest edge is already within
    bounds — or decoding fails — the original mime and bytes are returned
    unchanged (the pass-through / fall-back contract).
    """
    from PIL import Image

    try:
        with Image.open(BytesIO(image_bytes)) as img:
            img.load()
            width, height = img.size
            longest = max(width, height)
            if longest <= max_edge:
                return original_mime, image_bytes

            scale = max_edge / float(longest)
            new_size = (max(1, int(width * scale)), max(1, int(height * scale)))
            resized = img.resize(new_size, Image.Resampling.LANCZOS)
            buf = BytesIO()
            resized.save(buf, format="PNG")
            return "image/png", buf.getvalue()
    except Exception as exc:
        logger.warning(f"[WEBTOON-REFRAME] _downscale_for_gemini failed, using original bytes: {exc!r}")
        return original_mime, image_bytes


def _image_dimensions(image_bytes: bytes) -> tuple[int, int] | None:
    """Return (width, height) of an image, or None if it cannot be decoded."""
    from PIL import Image

    try:
        with Image.open(BytesIO(image_bytes)) as img:
            return img.size
    except Exception:
        return None


def _is_valid_image(image_bytes: bytes) -> bool:
    """Return True if the bytes decode as a valid, non-empty image."""
    from PIL import Image

    if not image_bytes:
        return False
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            img.verify()
        return True
    except Exception:
        return False


_SUPPORTED_ASPECT_RATIOS: dict[str, float] = {
    "1:1": 1.0,
    "3:4": 0.75,
    "4:3": 4 / 3,
    "9:16": 9 / 16,
    "16:9": 16 / 9,
}


def _closest_aspect_ratio(width: int, height: int) -> str:
    """Return the Gemini-supported aspect ratio string closest to width/height."""
    actual = width / max(height, 1)
    return min(_SUPPORTED_ASPECT_RATIOS, key=lambda k: abs(_SUPPORTED_ASPECT_RATIOS[k] - actual))


def _build_nsfw_safety_settings() -> list:
    """Return a list of SafetySetting objects that disable all content filters."""
    from google.genai import types

    categories = [
        types.HarmCategory.HARM_CATEGORY_HARASSMENT,
        types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
        types.HarmCategory.HARM_CATEGORY_CIVIC_INTEGRITY,
    ]
    return [
        types.SafetySetting(
            category=cat,
            threshold=types.HarmBlockThreshold.BLOCK_NONE,
        )
        for cat in categories
    ]


async def _call_gemini_generate(
    input_images: list[tuple[bytes, str]],
    prompt: str,
    api_key: str,
    aspect_ratio: str | None = None,
    is_nsfw: bool = False,
) -> tuple[bytes, str]:
    """
    Call Gemini Pro vision+generation with one or more input images and a text prompt.

    Args:
        input_images: List of (image_bytes, mime_type) tuples. The first entry is
                      the primary source; additional entries are style references.
        prompt: Text instruction for Gemini.
        api_key: Gemini API key.
        aspect_ratio: Optional Gemini aspect ratio hint.
        is_nsfw: When True, all safety categories are set to BLOCK_NONE.

    Returns:
        Tuple of (generated image bytes, actual mime_type from response).
    """
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)

    contents = []
    for img_bytes, mime_type in input_images:
        contents.append(
            types.Part.from_bytes(data=img_bytes, mime_type=mime_type)
        )
    contents.append(types.Part.from_text(text=prompt))

    config_kwargs: dict = {"response_modalities": ["IMAGE", "TEXT"]}
    if aspect_ratio:
        config_kwargs["image_config"] = types.ImageConfig(aspect_ratio=aspect_ratio)
    if is_nsfw:
        config_kwargs["safety_settings"] = _build_nsfw_safety_settings()

    config = types.GenerateContentConfig(**config_kwargs)

    response = await client.aio.models.generate_content(
        model=_GEMINI_MODEL,
        contents=contents,
        config=config,
    )

    if (
        response.candidates
        and response.candidates[0].content
        and response.candidates[0].content.parts
    ):
        for part in response.candidates[0].content.parts:
            if part.inline_data and part.inline_data.data:
                actual_mime = part.inline_data.mime_type or "image/png"
                return part.inline_data.data, actual_mime

    raise VideoJobError.provider_error("No image data returned by Gemini for webtoon reframe")


def _log_gemini_error_details(job_id: str, exc: Exception) -> None:
    """
    Best-effort extraction of extra diagnostic payload from a Gemini SDK error.

    Logs the full repr plus any prompt_feedback / details / response attributes
    the SDK exposes, to help pin the exact 400 trigger. Never raises.
    """
    try:
        logger.error(f"[WEBTOON-REFRAME] {job_id} - Gemini error repr: {exc!r}")
        for attr in ("details", "code", "status", "message"):
            val = getattr(exc, attr, None)
            if val is not None:
                logger.error(f"[WEBTOON-REFRAME] {job_id} - Gemini error .{attr}: {val!r}")

        response = getattr(exc, "response", None)
        if response is not None:
            logger.error(f"[WEBTOON-REFRAME] {job_id} - Gemini error .response: {response!r}")
            prompt_feedback = getattr(response, "prompt_feedback", None)
            if prompt_feedback is not None:
                logger.error(
                    f"[WEBTOON-REFRAME] {job_id} - Gemini response.prompt_feedback: {prompt_feedback!r}"
                )

        prompt_feedback = getattr(exc, "prompt_feedback", None)
        if prompt_feedback is not None:
            logger.error(
                f"[WEBTOON-REFRAME] {job_id} - Gemini error.prompt_feedback: {prompt_feedback!r}"
            )
    except Exception as log_err:
        logger.warning(f"[WEBTOON-REFRAME] {job_id} - Failed to extract Gemini error details: {log_err!r}")


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    """Resolve the Gemini API key to use."""
    if custom_api_key:
        return custom_api_key
    if not settings.gemini_api_key:
        raise VideoJobError.invalid_request("No Gemini API key configured for webtoon reframe")
    return settings.gemini_api_key


async def process_webtoon_reframe_generation(
    job_id: str,
    worker_id: str = "worker-1",
    custom_api_key: str | None = None,
) -> dict:
    """
    Main webtoon reframe pipeline.

    Stages:
      PENDING  -> PREPARING  : fetch source image from S3
      PREPARING -> GENERATING : step-1 clean, then step-2 reframe via Gemini
      GENERATING -> UPLOADING : upload result to S3
      UPLOADING -> COMPLETED  : write result to Firestore + project subcollection
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] ========== Starting webtoon reframe for job {job_id} ==========")

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[WEBTOON-REFRAME] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    logger.info(
        f"[WEBTOON-REFRAME] Job {job_id}: project={job.project_id}, "
        f"page={job.page_index}, panel={job.clip_index}"
    )

    state_machine = JobStateMachine(job_id, job.status)
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    try:
        # === CHECKPOINT 1 ===
        await _check_cancellation(job_id)

        api_key = _get_api_key(job, custom_api_key)

        # ── Stage 1: PREPARING — download source image ──────────────────────
        logger.info(f"[WEBTOON-REFRAME] {job_id} - Stage 1: PREPARING")
        state_machine.transition_to(JobStatus.PREPARING)
        await job_queue_service.update_job_status(job_id, JobStatus.PREPARING, progress=0.05)

        panel_image_ref = job.webtoon_panel_image_ref
        if not panel_image_ref:
            raise VideoJobError.invalid_request("webtoon_panel_image_ref is missing from job document")

        from app.services.s3 import get_image_url
        panel_url = panel_image_ref if panel_image_ref.startswith("https://") else get_image_url(panel_image_ref)

        logger.info(f"[WEBTOON-REFRAME] {job_id} - Downloading source panel from S3: {panel_image_ref}")
        source_bytes = await download_image(panel_url)
        logger.info(f"[WEBTOON-REFRAME] {job_id} - Downloaded {len(source_bytes)} bytes")

        await job_queue_service.update_job(job_id, progress=0.15)

        # ── Stage 2: GENERATING — step 1 (clean) then step 2 (reframe) ──────
        logger.info(f"[WEBTOON-REFRAME] {job_id} - Stage 2: GENERATING")
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING, progress=0.2)

        reserved_regions: list[dict] = job.webtoon_reserved_regions or []
        is_nsfw: bool = bool(job.webtoon_is_nsfw)
        raw_target_width: int = job.webtoon_target_width or 800
        target_width: int = max(64, min(raw_target_width, 4096))
        if target_width != raw_target_width:
            logger.warning(
                f"[WEBTOON-REFRAME] {job_id} - Clamped target_width "
                f"{raw_target_width!r} -> {target_width}"
            )
        target_aspect_ratio: float = job.webtoon_target_aspect_ratio or 0.75

        # === CHECKPOINT 2 ===
        await _check_cancellation(job_id)

        # ── Step 1: Clean (remove bubbles/text/borders) ──────────────────────
        logger.info(f"[WEBTOON-REFRAME] {job_id} - Step 1: cleaning panel (removing text/bubbles)")
        cleanup_prompt = _build_cleanup_prompt(reserved_regions, is_nsfw=is_nsfw)

        cleanup_dims = _image_dimensions(source_bytes)
        logger.info(
            f"[WEBTOON-REFRAME] {job_id} - Cleanup input: 1 image, "
            f"dims={cleanup_dims}, bytes={len(source_bytes)}, mime=image/png"
        )

        try:
            cleaned_bytes, cleaned_mime = await _call_gemini_generate(
                input_images=[(source_bytes, "image/png")],
                prompt=cleanup_prompt,
                api_key=api_key,
                is_nsfw=is_nsfw,
            )
        except Exception as e:
            logger.error(f"[WEBTOON-REFRAME] {job_id} - Gemini cleanup step failed: {e}")
            raise classify_exception(e)

        logger.info(f"[WEBTOON-REFRAME] {job_id} - Step 1 done: cleaned image = {len(cleaned_bytes)} bytes")
        await job_queue_service.update_job(job_id, progress=0.5)

        # === CHECKPOINT 3 ===
        await _check_cancellation(job_id)

        # ── Step 2: Reframe (outpaint to webtoon dimensions) ─────────────────
        logger.info(f"[WEBTOON-REFRAME] {job_id} - Step 2: reframing to {target_width}px @ {target_aspect_ratio}")
        reframe_prompt = _build_reframe_prompt(
            target_width=target_width,
            target_aspect_ratio=target_aspect_ratio,
            reserved_regions=reserved_regions,
            style_prompt=job.style_prompt,
            is_nsfw=is_nsfw,
        )

        # Build image inputs: cleaned panel first (downscaled), optional style ref second
        cleaned_dl_mime, cleaned_dl_bytes = _downscale_for_gemini(cleaned_bytes, cleaned_mime)
        reframe_inputs: list[tuple[bytes, str]] = [
            (cleaned_dl_bytes, cleaned_dl_mime)
        ]
        has_style_ref = False

        if job.webtoon_previous_reframed_ref:
            prev_ref = job.webtoon_previous_reframed_ref
            prev_url = prev_ref if prev_ref.startswith("https://") else get_image_url(prev_ref)
            try:
                logger.info(
                    f"[WEBTOON-REFRAME] {job_id} - Downloading previous reframe for style reference: "
                    f"{job.webtoon_previous_reframed_ref}"
                )
                prev_bytes = await download_image(prev_url)
                # Validate before attaching — a corrupt/empty ref is a likely 400 trigger.
                if _is_valid_image(prev_bytes):
                    prev_dl_mime, prev_dl_bytes = _downscale_for_gemini(prev_bytes, "image/png")
                    reframe_inputs.append((prev_dl_bytes, prev_dl_mime))
                    has_style_ref = True
                    logger.info(
                        f"[WEBTOON-REFRAME] {job_id} - Style reference loaded: {len(prev_bytes)} bytes"
                    )
                else:
                    logger.warning(
                        f"[WEBTOON-REFRAME] {job_id} - Style reference did not decode as a valid "
                        f"image ({len(prev_bytes)} bytes), skipping"
                    )
            except Exception as ref_err:
                # Non-fatal: log and continue without style reference
                logger.warning(
                    f"[WEBTOON-REFRAME] {job_id} - Could not load style reference, skipping: {ref_err}"
                )

        # Resolve target dimensions safely. Frontend aspect ratio is W/H, so
        # height = width / ratio (NOT width * ratio).
        safe_ratio, was_fallback = _resolve_aspect_ratio(target_aspect_ratio)
        if was_fallback:
            logger.warning(
                f"[WEBTOON-REFRAME] {job_id} - Invalid target_aspect_ratio "
                f"({target_aspect_ratio!r}), falling back to {safe_ratio}"
            )
        target_height = _compute_target_height(target_width, safe_ratio)
        gemini_aspect_ratio = _closest_aspect_ratio(target_width, target_height)

        # Two-inputs + forced aspect_ratio is a likely 400 trigger; drop the forced
        # aspect_ratio when a style reference is attached and rely on the prompt.
        applied_aspect_ratio = None if has_style_ref else gemini_aspect_ratio

        logger.info(
            f"[WEBTOON-REFRAME] {job_id} - Reframe output: {target_width}x{target_height} "
            f"(ratio={safe_ratio:.3f}), gemini aspect_ratio candidate={gemini_aspect_ratio}, "
            f"applied={applied_aspect_ratio} (style_ref={has_style_ref})"
        )

        # Diagnostic: dump each input image's decoded dims + size + mime.
        logger.info(
            f"[WEBTOON-REFRAME] {job_id} - Reframe inputs: {len(reframe_inputs)} image(s); "
            f"target_width={target_width}, target_height={target_height}, "
            f"gemini_aspect_ratio={applied_aspect_ratio}"
        )
        for idx, (img_bytes, mime) in enumerate(reframe_inputs):
            dims = _image_dimensions(img_bytes)
            logger.info(
                f"[WEBTOON-REFRAME] {job_id} - Reframe input[{idx}]: "
                f"dims={dims}, bytes={len(img_bytes)}, mime={mime}"
            )

        try:
            reframed_bytes, _ = await _call_gemini_generate(
                input_images=reframe_inputs,
                prompt=reframe_prompt,
                api_key=api_key,
                aspect_ratio=applied_aspect_ratio,
                is_nsfw=is_nsfw,
            )
        except Exception as e:
            logger.error(f"[WEBTOON-REFRAME] {job_id} - Gemini reframe step failed: {e!r}")
            _log_gemini_error_details(job_id, e)
            raise classify_exception(e)

        logger.info(f"[WEBTOON-REFRAME] {job_id} - Step 2 done: reframed image = {len(reframed_bytes)} bytes")
        await job_queue_service.update_job(job_id, progress=0.75)

        # ── Stage 3: UPLOADING ────────────────────────────────────────────────
        logger.info(f"[WEBTOON-REFRAME] {job_id} - Stage 3: UPLOADING")
        state_machine.transition_to(JobStatus.UPLOADING)
        await job_queue_service.update_job_status(job_id, JobStatus.UPLOADING, progress=0.8)

        page_index = job.page_index or 0
        panel_index = job.clip_index or 0  # clip_index repurposed for panel_index
        s3_key = get_webtoon_reframe_key(job.project_id, page_index, panel_index)

        try:
            image_url = await upload_image(reframed_bytes, s3_key, "image/png")
            logger.info(f"[WEBTOON-REFRAME] {job_id} - Uploaded to S3: {s3_key}")
        except Exception as e:
            logger.error(f"[WEBTOON-REFRAME] {job_id} - S3 upload failed: {e}")
            raise VideoJobError.internal(f"S3 upload failed: {e}")

        # ── Stage 4: COMPLETING ───────────────────────────────────────────────
        logger.info(f"[WEBTOON-REFRAME] {job_id} - Stage 4: COMPLETING")
        state_machine.transition_to(JobStatus.COMPLETED)

        await job_queue_service.update_webtoon_panel_job(
            job_id=job_id,
            project_id=job.project_id,
            page_index=page_index,
            panel_index=panel_index,
            status=JobStatus.COMPLETED,
            reframed_image_ref=s3_key,
            image_url=image_url,
        )

        logger.info(f"[WEBTOON-REFRAME] {job_id} ========== JOB COMPLETED ==========")
        return {
            "job_id": job_id,
            "status": "completed",
            "reframed_image_ref": s3_key,
            "image_url": image_url,
        }

    except CancellationRequested:
        logger.warning(f"[WEBTOON-REFRAME] {job_id} - Job was cancelled")
        await _handle_cancellation(job_id, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        logger.error(f"[WEBTOON-REFRAME] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        return await _handle_error(job, e, state_machine, custom_api_key)

    except Exception as e:
        logger.exception(f"[WEBTOON-REFRAME] {job_id} - Unexpected error: {type(e).__name__}: {str(e)}")
        video_error = classify_exception(e)
        return await _handle_error(job, video_error, state_machine, custom_api_key)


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
    custom_api_key: str | None = None,
) -> dict:
    """Handle job error with potential retry scheduling."""
    from app.workers.tasks import retry_webtoon_reframe_job

    job_queue_service = get_job_queue_service()

    logger.error(f"[WEBTOON-REFRAME] [{job.id}] Error: {error.code.value} - {error.message}")

    retry_state = RetryState(
        max_retries=job.max_retries,
        retry_count=job.retry_count,
    )
    retry_state.record_failure(error.code.value, error.message)

    if error.retryable and retry_state.can_retry():
        delay = retry_state.get_next_delay(error.code)
        logger.info(
            f"[WEBTOON-REFRAME] [{job.id}] Will retry in {delay:.1f}s "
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

        await retry_webtoon_reframe_job.kiq(job.id, delay, custom_api_key)

        return {
            "job_id": job.id,
            "status": "retry_scheduled",
            "retry_after": delay,
            "attempt": retry_state.retry_count,
        }
    else:
        logger.warning(f"[WEBTOON-REFRAME] [{job.id}] Moving to DLQ after {retry_state.retry_count} attempts")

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
