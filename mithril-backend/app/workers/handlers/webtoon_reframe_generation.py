"""Webtoon panel reframe generation task handler.

Two-step pipeline:
  1. Clean — remove speech bubbles, text, and panel borders (SFX/onomatopoeia is
             preserved); fill removed areas with background. (Gemini)
  2. Contain-in-portrait — scale the cleaned panel to FIT inside a uniform
             portrait frame (target column width × portrait height), centered on a
             solid white background, preserving the panel's native aspect (no crop,
             no stretch). This normalizes every panel — landscape, square, or tall
             — to the same portrait orientation. The white margin is inert: there
             is no blank region for a generative outpaint to invent into, so the
             hallucination, content clipping, and portrait<->landscape flips of the
             old forced-outpaint pass cannot recur. The placement transform records
             the centered offset and contained art size so masked bubble crops can
             be composited back over the clean background later.
"""

import logging
import math
from datetime import datetime, timezone
from io import BytesIO
from functools import partial

from app.config import get_settings
from app.core.errors import (
    VideoJobError,
    classify_exception,
)
from app.core.image_models import GEMINI_IMAGE_FLASH_MODEL
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.workers.completion_guard import (
    cancel_check,
    complete_job,
    mark_paid_output,
    settle_error,
    skippable_write,
    upload_with_retry,
)
from app.models.job import JobDocument, JobStatus
from app.prompts.webtoon_reframe import ACTIVE_WEBTOON_REFRAME_CLEANUP_PROMPT
from app.providers.llm.gemini import log_ai_call
from app.services.credits import get_credits_service, get_credit_cost
from app.services.firestore import get_job_queue_service
from app.services.s3 import get_webtoon_reframe_key, upload_image, download_image
from app.observability import bind_job_context

logger = logging.getLogger(__name__)
settings = get_settings()

_GEMINI_MODEL = GEMINI_IMAGE_FLASH_MODEL  # image-model audit IM-2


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
    """Build the Gemini prompt for step 1: remove all text/bubbles/borders (moved
    to app/prompts/webtoon_reframe.py, #717)."""
    return ACTIVE_WEBTOON_REFRAME_CLEANUP_PROMPT.render(
        reserved_regions=reserved_regions, is_nsfw=is_nsfw
    )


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


def _contain_panel_in_portrait_frame(
    panel_bytes: bytes,
    target_width: int,
    target_ratio: float,
    orig_width: int,
    orig_height: int,
) -> tuple[bytes, dict]:
    """
    Contain the cleaned panel inside a fixed PORTRAIT frame on a white background.

    Every panel — landscape, square, or tall — is normalized to the SAME portrait
    canvas so the WebtoonComposer stacks uniform-orientation tiles. The panel art
    is never cropped and never stretched: it is scaled to fit ("contain") inside
    the `target_width × target_height` frame, preserving its native aspect ratio,
    and centered. Any leftover margin (top/bottom for a landscape panel,
    left/right for a very tall panel) is filled with solid white — no blur, no
    generative outpaint, so there is nothing for a model to hallucinate.

    The frame height comes from `target_ratio` (W/H), clamped so the frame is
    always at least square (portrait guaranteed even if a stray landscape ratio is
    configured). The placement records the centered offset and the contained art
    size, so the downstream bubble-compositing math
    (`offset + bbox * scaled/orig`) maps bubbles onto the art exactly.

    Args:
        panel_bytes: PNG bytes of the (cleaned) panel.
        target_width: Webtoon column width in pixels (the frame width).
        target_ratio: Target frame aspect ratio as W/H (e.g. 0.75 == 3:4 portrait).
        orig_width: Width of the ORIGINAL source panel, in pixels (0 if unknown).
        orig_height: Height of the ORIGINAL source panel, in pixels (0 if unknown).

    Returns:
        (image_bytes, placement). On any decode/resize failure, falls back to the
        original bytes with a sane full-frame placement.
    """
    from PIL import Image

    safe_ratio, _ = _resolve_aspect_ratio(target_ratio)
    # Guarantee a portrait (or at worst square) frame regardless of the configured
    # ratio: cap W/H at 1.0 so the height is never shorter than the width.
    safe_ratio = min(safe_ratio, 1.0)
    target_height = _compute_target_height(target_width, safe_ratio)

    # Derive the contained art size from the panel's native aspect. Prefer the
    # original source dims (so bubble bboxes, which are in original-panel pixels,
    # map cleanly); fall back to the cleaned panel's own dims when unknown.
    art_w, art_h = orig_width, orig_height
    if art_w <= 0 or art_h <= 0:
        cleaned_dims = _image_dimensions(panel_bytes)
        art_w, art_h = cleaned_dims if cleaned_dims else (target_width, target_height)

    # "contain": scale by the binding dimension so the whole panel fits in-frame.
    scale = min(target_width / art_w, target_height / art_h)
    scaled_width = max(1, int(round(art_w * scale)))
    scaled_height = max(1, int(round(art_h * scale)))
    offset_x = (target_width - scaled_width) // 2
    offset_y = (target_height - scaled_height) // 2

    placement: dict = {
        "targetWidth": target_width,
        "targetHeight": target_height,
        "offsetX": offset_x,
        "offsetY": offset_y,
        "scaledWidth": scaled_width,
        "scaledHeight": scaled_height,
        "origWidth": orig_width,
        "origHeight": orig_height,
    }

    try:
        with Image.open(BytesIO(panel_bytes)) as img:
            panel = img.convert("RGB")
            resized = panel.resize((scaled_width, scaled_height), Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", (target_width, target_height), (255, 255, 255))
            canvas.paste(resized, (offset_x, offset_y))
            buf = BytesIO()
            canvas.save(buf, format="PNG")
            return buf.getvalue(), placement
    except Exception as exc:
        # Graceful degradation only: on a PIL decode/resize failure (very rare for
        # a PNG we just produced) the returned bytes keep their original size. The
        # composer still maps bubbles proportionally via the placement, so
        # alignment stays consistent.
        logger.warning(f"[WEBTOON-REFRAME] _contain_panel_in_portrait_frame failed, using original bytes: {exc!r}")
        return panel_bytes, placement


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
    job_id: str = "?",
    step: str = "?",
) -> tuple[bytes, str]:
    """
    Call Gemini Pro vision+generation with one or more input images and a text prompt.

    Args:
        input_images: List of (image_bytes, mime_type) tuples. The first entry is
                      the primary source; additional entries are style references.
        prompt: Text instruction for Gemini.
        api_key: Gemini API key.
        aspect_ratio: Optional Gemini aspect ratio hint (unused by the current
                      single caller — the cleanup step sends none).
        is_nsfw: When True, all safety categories are set to BLOCK_NONE.
        job_id: Job id, for log correlation.
        step: Pipeline step name (currently only "cleanup"), for log correlation.

    Returns:
        Tuple of (generated image bytes, actual mime_type from response).
    """
    from google import genai
    from google.genai import types

    # Request-shape diagnostics — emitted before every Gemini call so an
    # intermittent 400 can be correlated with payload size / image dims in one grep.
    total_image_bytes = sum(len(b) for b, _ in input_images)
    image_shapes = [
        f"[{idx}] dims={_image_dimensions(b)}, bytes={len(b)}, mime={m}"
        for idx, (b, m) in enumerate(input_images)
    ]
    logger.info(
        f"[WEBTOON-REFRAME] {job_id} - Gemini request ({step}): "
        f"model={_GEMINI_MODEL}, images={len(input_images)}, "
        f"total_image_bytes={total_image_bytes}, prompt_chars={len(prompt)}, "
        f"aspect_ratio={aspect_ratio}, is_nsfw={is_nsfw}; "
        + "; ".join(image_shapes)
    )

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

    import time as _time
    _started = _time.monotonic()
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
                # #717 — prompt_version reaches a structured log line, same
                # convention as app/providers/image/gemini.py. Only the
                # "cleanup" step renders from a registered PromptTemplate.
                if step == "cleanup":
                    log_ai_call(
                        stage=ACTIVE_WEBTOON_REFRAME_CLEANUP_PROMPT.id,
                        prompt_version=ACTIVE_WEBTOON_REFRAME_CLEANUP_PROMPT.version,
                        model=_GEMINI_MODEL,
                        latency_ms=(_time.monotonic() - _started) * 1000,
                        status="success",
                    )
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

    bind_job_context(job)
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

        # ── Stage 2: GENERATING — step 1 (clean) then step 2 (scale-to-width) ──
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

        # Record original source dimensions here — the scale step derives the
        # output height from this native aspect, and the placement maps bubble
        # bboxes from original-panel-local pixels into output pixels.
        source_dims = _image_dimensions(source_bytes)
        orig_w, orig_h = source_dims if source_dims else (0, 0)

        cleanup_dims = _image_dimensions(source_bytes)
        logger.info(
            f"[WEBTOON-REFRAME] {job_id} - Cleanup input (raw): 1 image, "
            f"dims={cleanup_dims}, bytes={len(source_bytes)}, mime=image/png"
        )

        # Downscale the source to <=_MAX_GEMINI_EDGE before sending. An oversized
        # panel payload is a likely intermittent 400 trigger; the reframe step
        # already does this for its inputs, so mirror it here.
        cleanup_dl_mime, cleanup_dl_bytes = _downscale_for_gemini(source_bytes, "image/png")

        try:
            cleaned_bytes, _ = await _call_gemini_generate(
                input_images=[(cleanup_dl_bytes, cleanup_dl_mime)],
                prompt=cleanup_prompt,
                api_key=api_key,
                is_nsfw=is_nsfw,
                job_id=job_id,
                step="cleanup",
            )
        except Exception as e:
            logger.error(f"[WEBTOON-REFRAME] {job_id} - Gemini cleanup step failed: {e!r}")
            _log_gemini_error_details(job_id, e)
            raise classify_exception(e)

        logger.info(f"[WEBTOON-REFRAME] {job_id} - Step 1 done: cleaned image = {len(cleaned_bytes)} bytes")
        if _image_dimensions(cleaned_bytes) is None:  # CD-102 fix pass (CDR Low-3): an unreadable answer is retried
            raise VideoJobError.provider_error("The cleaned panel from Gemini is not a readable image")
        # CD-102: the paid output exists; from here no failure requeues the job (a retry would pay Gemini again).
        mark_paid_output(state_machine, provider="gemini_flash", image_bytes=len(cleaned_bytes))
        try:  # CD-102: fail-open, as every other handler's booking (a failed booking re-ran and re-booked the cleanup)
            await get_credits_service().record_credit(
                user_id=job.user_id, project_id=job.project_id, job_id=job_id,
                job_type=job.type.value, provider_id="gemini_flash",
                cost_usd=get_credit_cost(job.type.value, "gemini_flash"),
            )
        except Exception:
            logger.warning(f"[WEBTOON-REFRAME] {job_id} - Failed to record credit", exc_info=True)

        # Gemini cleanup does not preserve the input aspect ratio, but no separate
        # normalization is needed: _scale_panel_to_width below resizes the cleaned
        # panel straight to the target width at the ORIGINAL panel's aspect, which
        # both undoes any cleanup drift and produces an isotropic placement in a
        # single resample.

        await skippable_write(state_machine, lambda: job_queue_service.update_job(job_id, progress=0.5),
                              job_id=job_id, what="the progress")

        # === CHECKPOINT 3 === (CD-102: after the paid output, a failed read is not a cancellation)
        await cancel_check(state_machine, lambda: _check_cancellation(job_id), job_id=job_id,
                           cancelled=CancellationRequested)

        # ── Step 2: Contain into a uniform PORTRAIT frame (white fill) ────────
        # Every panel is normalized to the same portrait canvas: the cleaned panel
        # is scaled to FIT ("contain") inside a `target_width × target_height`
        # frame at its native aspect, centered, with any leftover margin filled
        # solid white. Nothing is cropped, nothing is stretched, and there is no
        # blank region for a generative outpaint to invent — so the hallucination,
        # content clipping, and portrait<->landscape flips of the old forced
        # outpaint pass cannot recur. The frame height comes from
        # target_aspect_ratio (W/H), capped to portrait. job.style_prompt and
        # job.webtoon_previous_reframed_ref remain unused — both only mattered to
        # the removed outpaint pass.
        logger.info(
            f"[WEBTOON-REFRAME] {job_id} - Step 2: containing into portrait frame "
            f"(width={target_width}px, ratio={target_aspect_ratio}, white fill); orig={orig_w}x{orig_h}"
        )

        reframed_bytes, placement = _contain_panel_in_portrait_frame(
            cleaned_bytes, target_width, target_aspect_ratio, orig_w, orig_h
        )
        logger.info(
            f"[WEBTOON-REFRAME] {job_id} - Scaled placement: "
            f"offset=({placement['offsetX']}, {placement['offsetY']}), "
            f"scaled=({placement['scaledWidth']}x{placement['scaledHeight']}), "
            f"orig=({placement['origWidth']}x{placement['origHeight']}), "
            f"target=({placement['targetWidth']}x{placement['targetHeight']})"
        )

        await skippable_write(state_machine, lambda: job_queue_service.update_job(job_id, progress=0.75),
                              job_id=job_id, what="the progress")

        # ── Stage 3: UPLOADING ────────────────────────────────────────────────
        logger.info(f"[WEBTOON-REFRAME] {job_id} - Stage 3: UPLOADING")
        state_machine.transition_to(JobStatus.UPLOADING)
        await skippable_write(state_machine, lambda: job_queue_service.update_job_status(
            job_id, JobStatus.UPLOADING, progress=0.8), job_id=job_id, what="the uploading status")

        page_index = job.page_index or 0
        panel_index = job.clip_index or 0  # clip_index repurposed for panel_index
        s3_key = get_webtoon_reframe_key(job.project_id, page_index, panel_index, job_id)

        try:
            image_url = await upload_with_retry(lambda: upload_image(reframed_bytes, s3_key, "image/png"),
                                                job_id=job_id, what="the reframed panel")
            logger.info(f"[WEBTOON-REFRAME] {job_id} - Uploaded to S3: {s3_key}")
        except Exception as e:
            logger.error(f"[WEBTOON-REFRAME] {job_id} - S3 upload failed: {e}")
            raise VideoJobError.internal(f"S3 upload failed: {e}")

        # ── Stage 4: COMPLETING ───────────────────────────────────────────────
        logger.info(f"[WEBTOON-REFRAME] {job_id} - Stage 4: COMPLETING")
        # S-1: COMPLETED in memory only once the write (job + the panel's document) lands (complete_job).
        await complete_job(job_id, state_machine, partial(
            job_queue_service.update_webtoon_panel_job,
            job_id=job_id,
            project_id=job.project_id,
            page_index=page_index,
            panel_index=panel_index,
            status=JobStatus.COMPLETED,
            reframed_image_ref=s3_key,
            image_url=image_url,
            placement=placement,
        ), output={"image_url": image_url, "reframed_image_ref": s3_key})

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

    # S-1: an error after the job's completed write (keep it completed, mark it), or a completed write that never
    # landed (fail it with its saved output, record as on success): never retried, never raises.
    settled = await settle_error(job_queue_service, job, error, state_machine)
    if settled is not None:
        return settled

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
