"""Webtoon panel reframe generation task handler.

Two-step pipeline:
  1. Clean — remove speech bubbles via a MASKED inpaint: only the reserved bubble
             regions are rasterized into a mask and regenerated (Gemini), leaving
             the rest of the panel untouched so characters do not drift. When the
             job has no reserved regions, this step is skipped entirely and the
             original panel bytes flow straight to step 2.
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

from app.config import get_settings
from app.core.errors import (
    VideoJobError,
    classify_exception,
)
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.models.job import JobDocument, JobStatus
from app.services.credits import get_credits_service, get_credit_cost
from app.services.firestore import get_job_queue_service
from app.services.s3 import get_webtoon_reframe_key, upload_image, download_image

logger = logging.getLogger(__name__)
settings = get_settings()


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


# Default aspect ratio (W/H) used when the job's value is missing or invalid.
# 0.75 == 3:4 portrait, the standard webtoon panel orientation.
_DEFAULT_ASPECT_RATIO = 0.75
# Upper bound for a generated panel height, in pixels.
_MAX_TARGET_HEIGHT = 4096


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


def _rasterize_reserved_regions_mask(
    reserved_regions: list[dict],
    orig_width: int,
    orig_height: int,
    pad: int = 8,
):
    """
    Rasterize the reserved (speech-bubble) regions into an L-mode PIL mask.

    White (255) marks the areas to regenerate; black (0) is kept untouched. Each
    region is a {x, y, w, h} dict in ORIGINAL-panel pixels; a few px of padding
    dilates the mask so the inpaint blends at the bubble edges. Returned as a PIL
    image so the same mask can drive both the Gemini call (encoded) and the
    post-generation composite (as an alpha channel).
    """
    from PIL import Image, ImageDraw

    mask = Image.new("L", (orig_width, orig_height), 0)
    draw = ImageDraw.Draw(mask)
    for r in reserved_regions:
        x, y, w, h = r.get("x", 0), r.get("y", 0), r.get("w", 0), r.get("h", 0)
        draw.rectangle([x - pad, y - pad, x + w + pad, y + h + pad], fill=255)
    return mask


def _build_reserved_regions_mask(
    reserved_regions: list[dict],
    orig_width: int,
    orig_height: int,
    pad: int = 8,
) -> str:
    """Encode the rasterized reserved-regions mask as a base64 PNG for Gemini."""
    import base64

    mask = _rasterize_reserved_regions_mask(reserved_regions, orig_width, orig_height, pad)
    buf = BytesIO()
    mask.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _composite_masked_region(
    original_bytes: bytes,
    generated_bytes: bytes,
    mask,
    feather: int = 6,
) -> bytes:
    """
    Keep only the masked (bubble) region of the Gemini output; restore the original
    everywhere else.

    Gemini's image model does not honor the mask at the pixel level — it regenerates
    the WHOLE frame, drifting characters and inventing background. This makes the
    edit a TRUE masked inpaint: the generated pixels are used only inside the (padded,
    feathered) bubble mask, and every pixel outside it comes from the untouched
    original. Feathering the mask blurs the seam so the fill blends into the kept art.

    Gemini frequently returns a different resolution than the source, so the output is
    resized back onto the original canvas before compositing. `mask` is an L-mode PIL
    image at original-panel dimensions (white = use generated, black = keep original).

    Returns PNG bytes. On any decode/resize failure, falls back to the generated bytes
    (previous behavior) rather than raising.
    """
    from PIL import Image, ImageFilter

    try:
        with Image.open(BytesIO(original_bytes)) as orig_img, \
                Image.open(BytesIO(generated_bytes)) as gen_img:
            original = orig_img.convert("RGB")
            generated = gen_img.convert("RGB")

            # Align the (often resized) Gemini output to the original canvas so the
            # mask, which is in original-panel pixels, lines up exactly.
            if generated.size != original.size:
                generated = generated.resize(original.size, Image.Resampling.LANCZOS)

            alpha = mask
            if alpha.size != original.size:
                alpha = alpha.resize(original.size, Image.Resampling.NEAREST)
            if feather > 0:
                alpha = alpha.filter(ImageFilter.GaussianBlur(feather))

            composited = Image.composite(generated, original, alpha)
            buf = BytesIO()
            composited.save(buf, format="PNG")
            return buf.getvalue()
    except Exception as exc:
        logger.warning(
            f"[WEBTOON-REFRAME] _composite_masked_region failed, using generated bytes: {exc!r}"
        )
        return generated_bytes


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

        # ── Stage 2: GENERATING — step 1 (clean) then step 2 (scale-to-width) ──
        logger.info(f"[WEBTOON-REFRAME] {job_id} - Stage 2: GENERATING")
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING, progress=0.2)

        reserved_regions: list[dict] = job.webtoon_reserved_regions or []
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

        # ── Step 1: Clean (remove bubbles) via MASKED inpaint ─────────────────
        # Record original source dimensions here — the scale step derives the
        # output height from this native aspect, and the placement maps bubble
        # bboxes from original-panel-local pixels into output pixels.
        source_dims = _image_dimensions(source_bytes)
        orig_w, orig_h = source_dims if source_dims else (0, 0)

        if not reserved_regions:
            # No bubbles to remove: skip Gemini entirely and pass the original
            # panel straight through. Sending the whole frame to an image-to-image
            # model repaints untouched art and drifts characters, so avoid it when
            # there is nothing to clean.
            logger.info(
                f"[WEBTOON-REFRAME] {job_id} - Step 1: no reserved regions, "
                f"skipping cleanup (original panel = {len(source_bytes)} bytes)"
            )
            cleaned_bytes = source_bytes
        elif orig_w <= 0 or orig_h <= 0:
            # Can't rasterize a mask without valid source dims; skip cleanup rather
            # than repaint the whole frame.
            logger.warning(
                f"[WEBTOON-REFRAME] {job_id} - Step 1: source dims unknown "
                f"({orig_w}x{orig_h}), skipping masked cleanup"
            )
            cleaned_bytes = source_bytes
        else:
            logger.info(
                f"[WEBTOON-REFRAME] {job_id} - Step 1: masked inpaint of "
                f"{len(reserved_regions)} reserved region(s) on {orig_w}x{orig_h} panel"
            )
            import base64 as _b64

            mask_img = _rasterize_reserved_regions_mask(reserved_regions, orig_w, orig_h)
            _mask_buf = BytesIO()
            mask_img.save(_mask_buf, format="PNG")
            mask_b64 = _b64.b64encode(_mask_buf.getvalue()).decode()
            inpaint_prompt = (
                "Fill masked speech bubble areas with manga background art, "
                "matching surrounding line art style and colors"
            )

            try:
                from app.providers.image.inpaint import generate_inpaint_panel

                generated_bytes = await generate_inpaint_panel(
                    source_url=panel_url,
                    mask_base64=mask_b64,
                    prompt=inpaint_prompt,
                    api_key=api_key,
                )
            except Exception as e:
                logger.error(f"[WEBTOON-REFRAME] {job_id} - Masked inpaint step failed: {e!r}")
                _log_gemini_error_details(job_id, e)
                raise classify_exception(e)

            # Gemini regenerates the whole frame and does NOT respect the mask at the
            # pixel level, so it drifts characters and invents background. Composite:
            # keep Gemini's fill only inside the (feathered) bubble mask and restore
            # every original pixel elsewhere — a true masked inpaint. This is what
            # keeps characters/background identical while still erasing bubbles.
            cleaned_bytes = _composite_masked_region(source_bytes, generated_bytes, mask_img)

            logger.info(
                f"[WEBTOON-REFRAME] {job_id} - Step 1 done: composited masked inpaint "
                f"(gemini={len(generated_bytes)} bytes -> composited={len(cleaned_bytes)} bytes)"
            )
            await get_credits_service().record_credit(
                user_id=job.user_id, project_id=job.project_id, job_id=job_id,
                job_type=job.type.value, provider_id="gemini_flash",
                cost_usd=get_credit_cost(job.type.value, "gemini_flash"),
            )

        await job_queue_service.update_job(job_id, progress=0.5)

        # === CHECKPOINT 3 ===
        await _check_cancellation(job_id)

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

        await job_queue_service.update_job(job_id, progress=0.75)

        # ── Stage 3: UPLOADING ────────────────────────────────────────────────
        logger.info(f"[WEBTOON-REFRAME] {job_id} - Stage 3: UPLOADING")
        state_machine.transition_to(JobStatus.UPLOADING)
        await job_queue_service.update_job_status(job_id, JobStatus.UPLOADING, progress=0.8)

        page_index = job.page_index or 0
        panel_index = job.clip_index or 0  # clip_index repurposed for panel_index
        s3_key = get_webtoon_reframe_key(job.project_id, page_index, panel_index, job_id)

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
            placement=placement,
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
