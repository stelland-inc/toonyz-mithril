"""Panel colorizer generation task handler.

Colorizes black-and-white manga panels into full-color anime-style images
using Google Gemini with optional character reference sheets for color extraction.
"""

import base64
import io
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


def make_pixelate_swatch(image_bytes: bytes, tile: int = 20) -> bytes:
    """
    Pixelate an image to destroy composition while preserving color distribution.

    Downscales the image to (width//tile, height//tile) and back to original
    dimensions using nearest-neighbour sampling, turning all detail into large
    colour blocks.  The result is returned as PNG bytes.
    """
    from PIL import Image

    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    orig_w, orig_h = img.size
    small_w = max(1, orig_w // tile)
    small_h = max(1, orig_h // tile)
    small = img.resize((small_w, small_h), Image.NEAREST)
    pixelated = small.resize((orig_w, orig_h), Image.NEAREST)
    buf = io.BytesIO()
    pixelated.save(buf, format="PNG")
    return buf.getvalue()


def composite_dark_silhouettes(
    source_bytes: bytes,
    output_bytes: bytes,
    threshold: int = 60,
    open_size: int = 7,
    open_iterations: int = 2,
    feather_radius: float = 2.5,
) -> bytes:
    """Re-apply the source panel's solid-black silhouettes onto the colorized output.

    Strong generative image models reconstruct invented detail (faces, features)
    inside featureless dark masses such as back-lit silhouettes. This guarantees
    those regions stay flat dark by compositing the original (grayscale) pixels
    back over the model output wherever the source is solid black.

    Only LARGE solid dark regions are protected: a morphological opening
    (erode -> dilate) drops thin line art and small dark specks, so legitimately
    colorizable detail (e.g. black hair with internal line work) is left alone.

    Alignment safety: the silhouette mask comes from the source, so if the model
    reframed/cropped the panel the mask would misalign. The caller must only
    invoke this when source and output framing match. The source is resized to
    the output dimensions before compositing.

    Returns PNG bytes. On any failure the caller should fall back to output_bytes.
    """
    from PIL import Image, ImageFilter

    source = Image.open(io.BytesIO(source_bytes)).convert("RGB")
    output = Image.open(io.BytesIO(output_bytes)).convert("RGB")

    # Align source to the output canvas (framing is assumed to match).
    if source.size != output.size:
        source = source.resize(output.size, Image.LANCZOS)

    # Binary mask of near-black source pixels (255 = dark region of interest).
    gray = source.convert("L")
    mask = gray.point(lambda p: 255 if p < threshold else 0).convert("L")

    # Morphological opening: erode then dilate to keep only large solid masses.
    for _ in range(open_iterations):
        mask = mask.filter(ImageFilter.MinFilter(open_size))
    for _ in range(open_iterations):
        mask = mask.filter(ImageFilter.MaxFilter(open_size))

    # If nothing large survived, there is no silhouette to protect.
    if not mask.getbbox():
        buf = io.BytesIO()
        output.save(buf, format="PNG")
        return buf.getvalue()

    # Feather the mask edges so the composite blends with the surrounding color.
    if feather_radius > 0:
        mask = mask.filter(ImageFilter.GaussianBlur(feather_radius))

    # Composite the original (grayscale) silhouette over the colorized output.
    # Using the source's own tones preserves subtle back-lit gradients.
    silhouette = gray.convert("RGB")
    composited = Image.composite(silhouette, output, mask)

    buf = io.BytesIO()
    composited.save(buf, format="PNG")
    return buf.getvalue()


def make_character_swatch(characters: list[dict]) -> bytes:
    """
    Render a grouped colour-block image for all characters.

    Each character gets a labelled row showing 48×48 colour swatches for
    every role (hair, skin, outfit, …).  PIL default font is used — no
    external font file needed.

    Returns PNG bytes.
    """
    from PIL import Image, ImageDraw

    # Layout constants
    SWATCH_SIZE = 48
    LABEL_H = 20        # height of the character name bar
    ROLE_LABEL_H = 16   # height of the role name row below swatches
    H_PADDING = 12      # left/right padding
    V_PADDING = 8       # top/bottom padding per section
    ROW_H = LABEL_H + SWATCH_SIZE + ROLE_LABEL_H + V_PADDING * 2
    MIN_WIDTH = 320

    # Filter to characters that actually have colours
    chars_with_colors = [c for c in characters if c.get("colors")]
    if not chars_with_colors:
        # Return a tiny 1×1 transparent PNG as a safe fallback
        img = Image.new("RGB", (1, 1), (255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    max_swatches = max(len(c.get("colors", [])) for c in chars_with_colors)
    img_width = max(MIN_WIDTH, H_PADDING * 2 + max_swatches * (SWATCH_SIZE + 4))
    img_height = ROW_H * len(chars_with_colors)

    img = Image.new("RGB", (img_width, img_height), (245, 245, 245))
    draw = ImageDraw.Draw(img)

    for row_idx, char in enumerate(chars_with_colors):
        y_top = row_idx * ROW_H + V_PADDING
        name = char.get("name", f"Character {row_idx + 1}").upper()
        colors = char.get("colors", [])

        # Character name bar (dark background)
        draw.rectangle(
            [H_PADDING, y_top, img_width - H_PADDING, y_top + LABEL_H - 2],
            fill=(50, 50, 50),
        )
        draw.text((H_PADDING + 4, y_top + 2), name, fill=(255, 255, 255))

        # Colour swatches + role labels
        swatch_y = y_top + LABEL_H + 4
        for col_idx, color_entry in enumerate(colors):
            hex_val = color_entry.get("hex", "#888888").lstrip("#")
            role = color_entry.get("role", "")
            try:
                r = int(hex_val[0:2], 16)
                g = int(hex_val[2:4], 16)
                b = int(hex_val[4:6], 16)
            except (ValueError, IndexError):
                r, g, b = 128, 128, 128

            x0 = H_PADDING + col_idx * (SWATCH_SIZE + 4)
            x1 = x0 + SWATCH_SIZE
            # Draw swatch block
            draw.rectangle([x0, swatch_y, x1, swatch_y + SWATCH_SIZE], fill=(r, g, b))
            # Draw thin border
            draw.rectangle([x0, swatch_y, x1, swatch_y + SWATCH_SIZE], outline=(180, 180, 180))
            # Role label below swatch (truncate if too long)
            role_label = role[:7] if len(role) > 7 else role
            draw.text((x0 + 2, swatch_y + SWATCH_SIZE + 2), role_label, fill=(60, 60, 60))

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def build_character_palette_text(characters: list[dict]) -> str:
    """
    Build a text block listing hex colour assignments per character.

    Only includes characters that have at least one colour defined.
    Returns an empty string when no characters have colours.
    """
    lines = []
    for char in characters:
        colors = char.get("colors", [])
        if not colors:
            continue
        name = char.get("name", "Unknown")
        description = char.get("description", "")
        color_parts = [
            f"{c.get('role', 'color')}={c.get('hex', '#000000')}"
            for c in colors
            if c.get("hex")
        ]
        if not color_parts:
            continue
        desc_suffix = f" ({description})" if description else ""
        lines.append(f'- "{name}"{desc_suffix}: {", ".join(color_parts)}')

    if not lines:
        return ""

    header = (
        "CHARACTER COLOR ASSIGNMENTS "
        "(apply exactly — use description to identify each character):"
    )
    return header + "\n" + "\n".join(lines)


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
    character_palette_text: str = "",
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

    palette_section = f"\n\n{character_palette_text}" if character_palette_text else ""

    prompt = f"""You are a manga colorist. Your only job is to add flat color to a black-and-white manga panel.

{reference_section}
{lighting_section}
STRICT RULES — FOLLOW EXACTLY:
1. PRESERVE EVERY LINE: Do not move, erase, redraw, or soften any line from the original panel.
2. PRESERVE ALL CONTENT: Keep all text, speech bubbles, sound effects, panel borders, and gutters exactly as they appear.
3. PRESERVE COMPOSITION: Do not crop, expand, outpaint, or change the aspect ratio or framing.
4. COLORIZE ONLY: Fill the white/grey areas between the existing lines with color. The line art itself stays black.
5. PRESERVE SILHOUETTES AND SHADOWS: If a region is drawn as a solid black, fully-shadowed, or featureless silhouette (e.g. a back-lit figure with no internal lines), it MUST stay a flat dark silhouette. Do NOT invent or reconstruct any detail inside it — no faces, eyes, hair strands, clothing folds, or features that are not already drawn as lines. A black shape stays a black shape; only its hue/tone may shift, never its internal detail. Only colorize the interior of a shape when actual line art is present inside it.
6. NO NEW ELEMENTS OR TEXTURES: Do not add characters, objects, or any detail not already drawn in the line art. Never add clouds, sky gradients, foliage, water, or environmental textures to plain/white areas — color them with a flat color only. Ignore all dialogue and text when deciding what to draw; scene context comes from the drawn lines only, not from words. CRITICAL: Do NOT embed or inset the reference images (or any part of them) anywhere in the output — they are invisible to the viewer and exist only as internal color guides.
7. COLOR FIDELITY: Use the reference images as the authoritative color source for each character.{extra}{palette_section}"""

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
    cascade_image_base64: str = "",
    user_characters: list[dict] | None = None,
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
        prompt = await _stage_prepare(
            job, reference_images, state_machine,
            cascade_image_base64=cascade_image_base64,
            user_characters=user_characters or [],
        )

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
        return await _handle_error(
            job, e, state_machine, image_base64, reference_images, custom_api_key,
            inpaint_mask_base64, cascade_image_base64, user_characters or [],
        )

    except Exception as e:
        logger.exception(f"[PANEL-COLORIZER] {job_id} - Unexpected error: {type(e).__name__}: {str(e)}")
        video_error = classify_exception(e)
        return await _handle_error(
            job, video_error, state_machine, image_base64, reference_images, custom_api_key,
            inpaint_mask_base64, cascade_image_base64, user_characters or [],
        )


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
    cascade_image_base64: str = "",
    user_characters: list[dict] | None = None,
) -> str:
    """Stage 1: Build colorization prompt and assemble the final reference list in-place.

    Reference image assembly order (for colorize/remix modes only):
    1. Cascade pixelate swatch (prepended, if cascade_image_base64 is non-empty)
    2. Per-character reference_base64 crops (one per character with a non-empty value)
    3. Character colour swatch image (appended, if any user_characters have colours)
    4. Existing user-uploaded reference sheets (appended last, unchanged)
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[PANEL-COLORIZER] {job.id} - Stage 1: PREPARING")
    state_machine.transition_to(JobStatus.PREPARING)
    await job_queue_service.update_job_status(job.id, JobStatus.PREPARING, progress=0.1)

    chars = user_characters or []

    # Only manipulate reference list for colorize/remix; leave inpaint/cleanup untouched
    if job.colorizer_mode not in ("inpaint", "cleanup"):
        prepend_refs: list[dict] = []
        append_refs: list[dict] = []

        # 1. Cascade swatch — pixelate preceding colorized panel to destroy composition
        if cascade_image_base64:
            try:
                cascade_bytes = base64.b64decode(cascade_image_base64)
                swatch_bytes = make_pixelate_swatch(cascade_bytes)
                swatch_b64 = base64.b64encode(swatch_bytes).decode("ascii")
                prepend_refs.append({"base64": swatch_b64, "mime_type": "image/png"})
                logger.info(f"[PANEL-COLORIZER] {job.id} - Cascade pixelate swatch added")
            except Exception as exc:
                logger.warning(f"[PANEL-COLORIZER] {job.id} - Cascade swatch failed (skipping): {exc}")

        # 2. Per-character reference crops (passed as-is, one image per character)
        for char in chars:
            ref_b64 = char.get("reference_base64", "")
            if ref_b64:
                ref_mime = char.get("reference_mime_type", "image/png")
                append_refs.append({"base64": ref_b64, "mime_type": ref_mime})

        # 3. Character colour swatch image
        if any(c.get("colors") for c in chars):
            try:
                char_swatch_bytes = make_character_swatch(chars)
                char_swatch_b64 = base64.b64encode(char_swatch_bytes).decode("ascii")
                append_refs.append({"base64": char_swatch_b64, "mime_type": "image/png"})
                logger.info(f"[PANEL-COLORIZER] {job.id} - Character swatch image added for {len(chars)} character(s)")
            except Exception as exc:
                logger.warning(f"[PANEL-COLORIZER] {job.id} - Character swatch generation failed (skipping): {exc}")

        # 4. Existing user-uploaded reference sheets stay at the end
        reference_images[:] = prepend_refs + append_refs + reference_images

        logger.info(
            f"[PANEL-COLORIZER] {job.id} - Reference list assembled: "
            f"{len(prepend_refs)} prepend + {len(append_refs)} append + original = {len(reference_images)} total"
        )

    # Build character palette text for prompt injection
    character_palette_text = build_character_palette_text(chars) if chars else ""
    if character_palette_text:
        logger.info(f"[PANEL-COLORIZER] {job.id} - Character palette text will be injected into prompt")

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
            character_palette_text=character_palette_text,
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

    # Silhouette protection: re-apply the source's solid-black masses over the
    # output so the model cannot invent detail (faces, features) inside them.
    # Only for plain colorization, and only when framing was preserved — the
    # mask comes from the source and would misalign on a reframed/cropped panel.
    if (job.colorizer_mode or "colorize") == "colorize" and image_base64:
        try:
            from PIL import Image as _Image
            source_bytes = base64.b64decode(image_base64)
            src_w, src_h = _Image.open(io.BytesIO(source_bytes)).size
            out_w, out_h = _Image.open(io.BytesIO(image_bytes)).size
            src_ar = src_w / src_h if src_h else 0
            out_ar = out_w / out_h if out_h else 0
            if src_ar and out_ar and abs(src_ar - out_ar) / src_ar <= 0.03:
                image_bytes = composite_dark_silhouettes(source_bytes, image_bytes)
                logger.info(f"[PANEL-COLORIZER] {job.id} - Silhouette protection applied")
            else:
                logger.info(
                    f"[PANEL-COLORIZER] {job.id} - Skipping silhouette protection "
                    f"(framing mismatch: source AR {src_ar:.3f} vs output AR {out_ar:.3f})"
                )
        except Exception as exc:
            logger.warning(f"[PANEL-COLORIZER] {job.id} - Silhouette protection failed (skipping): {exc}")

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
    cascade_image_base64: str = "",
    user_characters: list[dict] | None = None,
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
            job.id, delay, image_base64, reference_images or [], custom_api_key,
            inpaint_mask_base64, cascade_image_base64, user_characters or [],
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
