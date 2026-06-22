"""Webtoon bubble detect generation task handler.

Detects speech/thought bubbles on a full manga page, assigns each bubble to its
owner panel by max-overlap, OCR-transcribes the text, crops each bubble, and
uploads crops to S3.
"""

import io
import json
import logging
import uuid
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
from app.services.credits import get_credits_service, get_text_cost
from app.services.firestore import get_job_queue_service
from app.services.s3 import (
    download_image,
    get_bubble_crop_key,
    get_image_url,
    upload_image,
)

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
        logger.info(f"Cancellation detected for bubble detect job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def _bbox_area(bbox: dict) -> int:
    """Return the pixel area of a {x,y,w,h} bounding box."""
    return max(0, bbox.get("w", 0)) * max(0, bbox.get("h", 0))


def _intersection_area(a: dict, b: dict) -> int:
    """Return the pixel area of intersection between two {x,y,w,h} bounding boxes."""
    ax1, ay1 = a["x"], a["y"]
    ax2, ay2 = ax1 + a["w"], ay1 + a["h"]
    bx1, by1 = b["x"], b["y"]
    bx2, by2 = bx1 + b["w"], by1 + b["h"]

    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)

    return max(0, ix2 - ix1) * max(0, iy2 - iy1)


def assign_owner_panel(bubble_bbox: dict, panel_bboxes: list[dict]) -> int:
    """
    Return the index of the panel with the greatest overlap area with the bubble.

    Tie-break: top-to-bottom, left-to-right panel centroid order (reading order).
    If no overlap is found, returns the closest panel by centroid distance.
    """
    best_idx = 0
    best_area = -1

    for idx, panel in enumerate(panel_bboxes):
        area = _intersection_area(bubble_bbox, panel)
        if area > best_area:
            best_area = area
            best_idx = idx

    if best_area > 0:
        return best_idx

    # Fallback: closest panel centroid
    bx = bubble_bbox["x"] + bubble_bbox["w"] / 2
    by = bubble_bbox["y"] + bubble_bbox["h"] / 2
    best_dist = float("inf")
    for idx, panel in enumerate(panel_bboxes):
        px = panel["x"] + panel["w"] / 2
        py = panel["y"] + panel["h"] / 2
        dist = (bx - px) ** 2 + (by - py) ** 2
        if dist < best_dist:
            best_dist = dist
            best_idx = idx

    return best_idx


def bbox_to_panel_local(bubble_bbox: dict, panel_bbox: dict) -> dict:
    """Translate a page-space bbox to panel-local coordinates."""
    return {
        "x": max(0, bubble_bbox["x"] - panel_bbox["x"]),
        "y": max(0, bubble_bbox["y"] - panel_bbox["y"]),
        "w": bubble_bbox["w"],
        "h": bubble_bbox["h"],
    }


# ---------------------------------------------------------------------------
# Gemini vision detection
# ---------------------------------------------------------------------------

# Detection returns box_2d + OCR text + kind only. Inline base64 segmentation masks
# were dropped: a single mask is tens of KB, so on a real page the masks overflow the
# model's max output tokens and truncate the JSON mid-string (parse fails -> 0 bubbles).
# Soft mattes are now generated LOCALLY at crop time (flood-fill on the bubble interior;
# see _build_bubble_matte), not inline from the model.
#
# Model: Pro, not flash. Flash routinely under-boxes to the text glyphs despite the
# prompt's "enclose the ENTIRE bubble" instruction, which clips the outline/tail off the
# crop. This mirrors the working panel_splitter detector (gemini-3.1-pro-preview).
_DETECT_MODEL = "gemini-3.1-pro-preview"

# Crop padding: expand each detected box by this fraction of its own size before cropping,
# so a slightly-tight detection still keeps the full bubble outline + tail. The padded box
# becomes the geometry of record (crop and stored bbox stay consistent for compositing).
_CROP_PAD_PCT = 0.08

# Local alpha-matte tuning (speech/thought bubbles AND narration boxes). Seed the
# flood-fill only on bright fill pixels, fill connected near-fill pixels, fill enclosed
# text holes, then dilate to swallow the dark outline / tail / box border. Heuristic;
# falls back to an opaque rectangular crop on any failure.
_MATTE_FILL_MIN = 180      # min grayscale value for a valid flood-fill seed
_MATTE_FLOOD_THRESH = 50   # flood-fill connectivity threshold
_MATTE_DILATE = 5          # MaxFilter kernel (odd) to grow the mask over the outline
_MATTE_MIN_COVERAGE = 0.05 # discard a matte covering less than this fraction (failed fill)
_MATTE_OUTLINE_MAX = 128   # pixels darker than this are treated as outline/text candidates
_MATTE_CLOSE = 7           # MaxFilter→MinFilter kernel (odd) to bridge dashed/dotted gaps

_DETECT_PROMPT = """Detect EVERY speech bubble, thought bubble, and narration/caption box in this manga/comic page.

For each detection, return:
- "box_2d": its bounding box as [ymin, xmin, ymax, xmax] on a 0-1000 normalized scale.
- "text": the verbatim text inside it (empty string if there is none).
- "kind": exactly one of "speech", "thought", or "narration".

Bounding box rules (CRITICAL):
- The box MUST enclose the ENTIRE bubble shape — its full outline and whole filled
  interior (white / colored / screentoned), INCLUDING the pointing tail — NOT just
  the text. The text is almost always smaller than the bubble; never box only the
  text glyphs, or the bubble will be clipped.
- If a bubble is partially cut off by a panel border or the page edge, still box its
  full visible extent up to that edge.
- Give each distinct bubble its own box. Do NOT merge two touching or overlapping
  bubbles into one box, and do NOT split a single bubble into several boxes.

Kinds:
- "speech": a tailed, rounded/oval speech bubble.
- "thought": a cloud-shaped or dotted-tail thought bubble.
- "narration": a rectangular narration/caption box with no tail.

Detection rules:
- Include EVERY bubble, even if it is small, faint, low-contrast, off-white / grey /
  screentoned, borderless (text with no drawn outline), or overlaps artwork or a
  panel border.
- Do NOT include sound effects (SFX / onomatopoeia) drawn directly on the art,
  outside any bubble.
- Do NOT emit a detection for empty regions or plain artwork."""

_DETECT_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "bubbles": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "box_2d": {
                        "type": "ARRAY",
                        "items": {"type": "INTEGER"},
                        "description": "[ymin, xmin, ymax, xmax] in 0-1000 scale",
                    },
                    "text": {
                        "type": "STRING",
                        "description": "Verbatim OCR text inside the bubble; empty if none",
                    },
                    "kind": {
                        "type": "STRING",
                        "description": (
                            "Region kind, exactly one of: 'speech' (tailed rounded "
                            "bubble), 'thought' (cloud/dotted-tail bubble), or "
                            "'narration' (rectangular caption/narration box, no tail)"
                        ),
                    },
                },
                "required": ["box_2d", "kind"],
            },
        }
    },
    "required": ["bubbles"],
}


def _box2d_to_pixel_bbox(box_2d: list, width: int, height: int) -> dict | None:
    """
    Convert a Gemini [ymin, xmin, ymax, xmax] 0-1000 box to a pixel {x,y,w,h}.

    Returns None if the box is malformed or degenerate. Coordinates are clamped
    to the image bounds.
    """
    if not (isinstance(box_2d, list) and len(box_2d) == 4):
        return None
    try:
        ymin, xmin, ymax, xmax = (float(v) for v in box_2d)
    except (TypeError, ValueError):
        return None

    left = int(round(min(xmin, xmax) * width / 1000))
    top = int(round(min(ymin, ymax) * height / 1000))
    right = int(round(max(xmin, xmax) * width / 1000))
    bottom = int(round(max(ymin, ymax) * height / 1000))

    left = max(0, min(left, width - 1))
    top = max(0, min(top, height - 1))
    right = max(left + 1, min(right, width))
    bottom = max(top + 1, min(bottom, height))

    return {"x": left, "y": top, "w": right - left, "h": bottom - top}


async def _detect_bubbles_gemini(
    image_bytes: bytes,
    api_key: str,
) -> tuple[list[dict], object]:
    """
    Call Gemini vision to detect bubbles on the page.

    Returns a tuple of:
    - the raw list of {"box_2d": [ymin,xmin,ymax,xmax], "text": str, "kind": str}
      dicts (normalized 0-1000 coords — caller converts to pixels using the page size).
    - the response usage_metadata (for credit recording by the caller).
    """
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)

    response = await client.aio.models.generate_content(
        model=_DETECT_MODEL,
        contents=[
            types.Part.from_bytes(data=image_bytes, mime_type="image/png"),
            types.Part.from_text(text="Detect all speech bubbles, thought bubbles, and narration/caption boxes in this page."),
        ],
        config=types.GenerateContentConfig(
            system_instruction=_DETECT_PROMPT,
            response_mime_type="application/json",
            response_schema=_DETECT_RESPONSE_SCHEMA,
        ),
    )

    usage = response.usage_metadata

    raw_text = response.text.strip() if response.text else ""
    if not raw_text:
        logger.warning("[BUBBLE-DETECT] Gemini returned empty response")
        return [], usage

    try:
        result = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        logger.error(f"[BUBBLE-DETECT] Failed to parse Gemini response: {exc}\n{raw_text[:500]}")
        return [], usage

    bubbles = result.get("bubbles", []) if isinstance(result, dict) else []
    if not isinstance(bubbles, list):
        logger.warning("[BUBBLE-DETECT] Gemini 'bubbles' is not an array")
        return [], usage
    return bubbles, usage


# ---------------------------------------------------------------------------
# Image cropping (PIL-free fallback using stdlib struct/bytes)
# ---------------------------------------------------------------------------

def _page_dimensions(image_bytes: bytes) -> tuple[int, int]:
    """Return (width, height) of the page image; falls back to (1000, 1000)."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(image_bytes)) as img:
            return img.size
    except Exception as exc:
        logger.warning(f"[BUBBLE-DETECT] Could not read page dimensions ({exc!r}); assuming 1000x1000")
        return (1000, 1000)


def _pad_bbox(bbox: dict, width: int, height: int, pct: float = _CROP_PAD_PCT) -> dict:
    """
    Expand a {x,y,w,h} box by `pct` of its own size on every side, clamped to the
    page bounds. Guards against tight detections shaving the bubble outline/tail.
    """
    pad_x = int(round(bbox["w"] * pct))
    pad_y = int(round(bbox["h"] * pct))
    x = max(0, bbox["x"] - pad_x)
    y = max(0, bbox["y"] - pad_y)
    right = min(width, bbox["x"] + bbox["w"] + pad_x)
    bottom = min(height, bbox["y"] + bbox["h"] + pad_y)
    return {"x": x, "y": y, "w": max(1, right - x), "h": max(1, bottom - y)}


def _build_bubble_matte(cropped):  # type: ignore[no-untyped-def]
    """
    Build an alpha matte for a bubble / narration-box crop so it composites cleanly
    over reframed art instead of pasting a rectangle of original background.

    Heuristic, PIL-only:
      0. CLOSE the dark outline (dilate→erode) to bridge dashed/dotted/cloud gaps
         into a continuous barrier, painted onto the flood canvas so the interior
         fill can't leak out into the surrounding art,
      1. flood-fill the bright interior fill from several inner seed points,
      2. fill enclosed dark holes (text glyphs) so multi-line text stays opaque,
      3. re-attach the bubble's own outline (ring pixels adjacent to the interior),
      4. dilate to swallow any remaining thin outline / tail / box border.
    Returns an 'L' mask (255 = keep), or None if the fill failed / covered too little
    (caller then keeps the opaque rectangular crop — the previous behaviour).
    """
    try:
        from PIL import Image, ImageChops, ImageDraw, ImageFilter

        gray = cropped.convert("L")
        w, h = gray.size
        if w < 8 or h < 8:
            return None

        # Bridge a dashed / dotted / cloud outline into a continuous barrier. Build a
        # dark-pixel mask (outline + text), then morphologically CLOSE it (dilate then
        # erode) so the gaps between dashes connect into a solid ring. Without this,
        # the interior flood-fill leaks through the gaps into the surrounding art and
        # the matte swallows background (the irregular-bubble failure case).
        dark = gray.point(lambda p: 255 if p < _MATTE_OUTLINE_MAX else 0)
        closed = dark.filter(ImageFilter.MaxFilter(_MATTE_CLOSE)).filter(
            ImageFilter.MinFilter(_MATTE_CLOSE)
        )

        # Grayscale-as-RGB canvas so we can flood-fill with a sentinel colour
        # (magenta) that can't occur in a grayscale image (where R==G==B). Paint the
        # closed outline as a hard black barrier: it can't match a bright seed under
        # _MATTE_FLOOD_THRESH, so the fill stops at the bridged ring.
        rgb = Image.merge("RGB", (gray, gray, gray))
        rgb.paste(Image.new("RGB", rgb.size, (0, 0, 0)), (0, 0), closed)
        seeded = False
        for fx in (0.5, 0.35, 0.65):
            for fy in (0.5, 0.35, 0.65):
                sx, sy = int(w * fx), int(h * fy)
                # Seed only on a bright interior pixel that is NOT on the closed ring.
                if gray.getpixel((sx, sy)) >= _MATTE_FILL_MIN and closed.getpixel((sx, sy)) == 0:
                    ImageDraw.floodfill(rgb, (sx, sy), (255, 0, 255), thresh=_MATTE_FLOOD_THRESH)
                    seeded = True
        if not seeded:
            return None  # no bright fill found (dark/screentoned bubble) — opaque fallback

        # Sentinel pixels (exactly magenta) become the matte; everything else transparent.
        diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, (255, 0, 255))).convert("L")
        mask = diff.point(lambda p: 255 if p < 8 else 0)

        # Fill enclosed holes (dark text glyphs inside the fill) so dense multi-line
        # captions/dialogue stay fully opaque instead of showing the reframed art
        # through the letters. Flood the EXTERIOR (surrounding art) inward from the
        # crop border on the inverse mask; any 0-region the flood can't reach is an
        # interior hole, so we OR it back into the matte. Strictly additive — this can
        # only grow the matte, never shrink it, so it can't regress clean bubbles.
        outside = mask.point(lambda p: 0 if p == 255 else 255)  # 255 = holes + exterior
        for seed in (
            (0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
            (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2),
        ):
            if outside.getpixel(seed) == 255:
                ImageDraw.floodfill(outside, seed, 128)
        enclosed = outside.point(lambda p: 255 if p == 255 else 0)
        mask = ImageChops.lighter(mask, enclosed)

        # Re-attach the bubble's own (closed) outline so the dashed/dotted border is
        # composited too, not just its interior. Keep ONLY ring pixels adjacent to the
        # filled interior (closed ∩ grown-interior), so unrelated dark blobs in the
        # crop corners are not pulled in.
        grown = mask.filter(ImageFilter.MaxFilter(_MATTE_CLOSE))
        ring = ImageChops.multiply(closed, grown)
        mask = ImageChops.lighter(mask, ring)

        # Dilate to cover any remaining thin outline / tail / box border.
        mask = mask.filter(ImageFilter.MaxFilter(_MATTE_DILATE))

        if mask.getbbox() is None:
            return None
        coverage = mask.histogram()[255] / float(w * h)
        if coverage < _MATTE_MIN_COVERAGE:
            return None  # fill leaked nothing useful — opaque fallback

        return mask
    except Exception as exc:
        logger.warning(f"[BUBBLE-DETECT] matte build failed: {exc}; using opaque crop")
        return None


def _crop_png(image_bytes: bytes, bbox: dict, kind: str = "speech") -> bytes:
    """
    Crop a region from image bytes and apply a local alpha matte so the crop
    composites cleanly over reframed art. Applies to speech/thought bubbles AND
    narration/caption boxes — all three sit on artwork and need their surrounding
    art masked off. The matte degrades to an opaque rectangle on any failure.

    Tries Pillow first; falls back to returning the full image if unavailable.
    """
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
        x, y, w, h = int(bbox["x"]), int(bbox["y"]), int(bbox["w"]), int(bbox["h"])
        # Clamp to image dimensions
        x = max(0, x)
        y = max(0, y)
        x2 = min(img.width, x + w)
        y2 = min(img.height, y + h)
        if x2 <= x or y2 <= y:
            return image_bytes  # degenerate crop — return full image
        cropped = img.crop((x, y, x2, y2))

        if kind in ("speech", "thought", "narration"):
            matte = _build_bubble_matte(cropped)
            if matte is not None:
                cropped.putalpha(matte)

        buf = io.BytesIO()
        cropped.save(buf, format="PNG")
        return buf.getvalue()
    except ImportError:
        logger.warning("[BUBBLE-DETECT] Pillow not available; uploading full page as bubble crop")
        return image_bytes
    except Exception as exc:
        logger.warning(f"[BUBBLE-DETECT] Crop failed: {exc}; uploading full page")
        return image_bytes


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

async def process_webtoon_bubble_detect(
    job_id: str,
    api_key: str | None = None,
    worker_id: str = "worker-1",
) -> dict:
    """
    Main webtoon bubble detect pipeline.

    Stages:
    1. PENDING -> PREPARING  : Download full page image
    2. PREPARING -> GENERATING : Call Gemini vision to detect bubbles + OCR
    3. GENERATING -> UPLOADING : Crop each bubble and upload to S3
    4. UPLOADING -> COMPLETED  : Write result to Firestore
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] ========== Starting bubble detect for job {job_id} ==========")

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[BUBBLE-DETECT] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    logger.info(
        f"[BUBBLE-DETECT] Job {job_id}: project={job.project_id}, page={job.page_index}, "
        f"panels={len(job.bubble_panel_bboxes or [])}"
    )

    state_machine = JobStateMachine(job_id, job.status)
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    try:
        # === CHECKPOINT 1: Before preparing ===
        await check_cancellation(job_id)

        effective_api_key = api_key or settings.gemini_api_key
        if not effective_api_key:
            raise VideoJobError.invalid_request("No Gemini API key configured for bubble detect")

        # === Stage 1: Download page image ===
        image_bytes = await _stage_prepare(job, state_machine)

        # === CHECKPOINT 2: Before generating ===
        await check_cancellation(job_id)

        # === Stage 2: Detect bubbles via Gemini ===
        raw_bubbles = await _stage_generate(job, image_bytes, effective_api_key, state_machine)

        # === CHECKPOINT 3: Before uploading ===
        await check_cancellation(job_id)

        # === Stage 3: Assign panels, crop, upload ===
        bubble_items = await _stage_upload(job, image_bytes, raw_bubbles, state_machine)

        # === Stage 4: Complete ===
        await _stage_complete(job, bubble_items, state_machine)

        logger.info(f"[BUBBLE-DETECT] {job_id} ========== JOB COMPLETED ({len(bubble_items)} bubbles) ==========")
        return {
            "job_id": job_id,
            "status": "completed",
            "bubble_count": len(bubble_items),
        }

    except CancellationRequested:
        logger.warning(f"[BUBBLE-DETECT] {job_id} - Job was cancelled")
        await _handle_cancellation(job_id, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        logger.error(f"[BUBBLE-DETECT] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        return await _handle_error(job, e, state_machine, api_key)

    except Exception as e:
        logger.exception(f"[BUBBLE-DETECT] {job_id} - Unexpected error: {type(e).__name__}: {str(e)}")
        video_error = classify_exception(e)
        return await _handle_error(job, video_error, state_machine, api_key)


async def _stage_prepare(
    job: JobDocument,
    state_machine: JobStateMachine,
) -> bytes:
    """Stage 1: Download the full manga page image from S3."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[BUBBLE-DETECT] {job.id} - Stage 1: PREPARING (downloading page image)")
    state_machine.transition_to(JobStatus.PREPARING)
    await job_queue_service.update_job_status(job.id, JobStatus.PREPARING, progress=0.05)

    page_ref = job.bubble_page_image_ref
    if not page_ref:
        raise VideoJobError.invalid_request("Job is missing bubble_page_image_ref")

    try:
        image_bytes = await download_image(page_ref)
        logger.info(f"[BUBBLE-DETECT] {job.id} - Downloaded page image: {len(image_bytes)} bytes")
    except Exception as e:
        logger.error(f"[BUBBLE-DETECT] {job.id} - Failed to download page image: {e}")
        raise VideoJobError.internal(f"Failed to download page image: {e}")

    await job_queue_service.update_job(job.id, progress=0.15)
    return image_bytes


async def _stage_generate(
    job: JobDocument,
    image_bytes: bytes,
    api_key: str,
    state_machine: JobStateMachine,
) -> list[dict]:
    """Stage 2: Call Gemini Pro vision to detect speech bubbles + OCR text."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[BUBBLE-DETECT] {job.id} - Stage 2: GENERATING (Gemini vision)")
    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job.id, JobStatus.GENERATING, progress=0.2)

    try:
        raw_bubbles, _usage = await _detect_bubbles_gemini(image_bytes, api_key)
        logger.info(f"[BUBBLE-DETECT] {job.id} - Gemini detected {len(raw_bubbles)} bubble(s)")
        await get_credits_service().record_credit(
            user_id=job.user_id, project_id=job.project_id, job_id=job.id,
            job_type=job.type.value, provider_id="gemini_text",
            cost_usd=get_text_cost(_DETECT_MODEL, _usage.prompt_token_count or 0, _usage.candidates_token_count or 0),
        )
    except Exception as e:
        logger.error(f"[BUBBLE-DETECT] {job.id} - Gemini detection failed: {type(e).__name__}: {e}")
        raise classify_exception(e)

    # Convert normalized 0-1000 box_2d coords -> page pixel {x,y,w,h}, matching the
    # panel bboxes (which are in page pixel space). The page size is read from the
    # actual image bytes.
    width, height = _page_dimensions(image_bytes)
    logger.info(f"[BUBBLE-DETECT] {job.id} - Page dimensions: {width}x{height} px")

    bubbles: list[dict] = []
    for raw in raw_bubbles:
        box_2d = raw.get("box_2d", [])
        bbox = _box2d_to_pixel_bbox(box_2d, width, height)
        if bbox is None:
            logger.warning(f"[BUBBLE-DETECT] {job.id} - Dropping bubble with bad box_2d={box_2d!r}")
            continue
        text = raw.get("text", "") or ""
        kind = (raw.get("kind") or "speech").strip().lower()
        if kind not in ("speech", "thought", "narration"):
            kind = "speech"
        logger.info(
            f"[BUBBLE-DETECT] {job.id} - bubble box_2d={box_2d} -> px={bbox}, "
            f"kind={kind}, text={text[:40]!r}"
        )
        bubbles.append({"bbox": bbox, "text": text, "kind": kind})

    await job_queue_service.update_job(job.id, progress=0.55)
    return bubbles


async def _stage_upload(
    job: JobDocument,
    image_bytes: bytes,
    raw_bubbles: list[dict],
    state_machine: JobStateMachine,
) -> list[dict]:
    """
    Stage 3: For each detected bubble:
      - Assign to owner panel (max-overlap)
      - Compute bbox_on_panel
      - Crop from page image
      - Upload crop to S3
    Returns list of serialized BubbleItem dicts.
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[BUBBLE-DETECT] {job.id} - Stage 3: UPLOADING crops to S3")
    state_machine.transition_to(JobStatus.UPLOADING)
    await job_queue_service.update_job_status(job.id, JobStatus.UPLOADING, progress=0.6)

    panel_bboxes = job.bubble_panel_bboxes or []
    page_w, page_h = _page_dimensions(image_bytes)
    bubble_items: list[dict] = []

    for raw in raw_bubbles:
        bubble_bbox = raw.get("bbox", {})
        text = raw.get("text", "")
        kind = raw.get("kind", "speech")

        # Normalise bbox keys
        if not all(k in bubble_bbox for k in ("x", "y", "w", "h")):
            logger.warning(f"[BUBBLE-DETECT] {job.id} - Skipping malformed bubble bbox: {bubble_bbox}")
            continue

        bubble_id = str(uuid.uuid4())

        # Pad the detected box so a slightly-tight detection still keeps the full
        # bubble outline + tail. The padded box is the geometry of record — crop and
        # stored bbox stay consistent so the frontend can re-composite accurately.
        padded_bbox = _pad_bbox(bubble_bbox, page_w, page_h)

        if panel_bboxes:
            owner_idx = assign_owner_panel(padded_bbox, panel_bboxes)
            owner_panel_bbox = panel_bboxes[owner_idx]
            local_bbox = bbox_to_panel_local(padded_bbox, owner_panel_bbox)
        else:
            owner_idx = 0
            local_bbox = dict(padded_bbox)

        # Crop and upload. Store the CloudFront URL (not the raw S3 key) so the
        # frontend loads bubble crops through the same allowlisted CDN/proxy path
        # as reframed panels — a raw bucket URL hits the proxy's private-S3 SDK
        # branch and fails.
        s3_key = get_bubble_crop_key(job.project_id, job.page_index or 0, bubble_id)
        image_ref = ""
        try:
            crop_bytes = _crop_png(image_bytes, padded_bbox, kind)
            await upload_image(crop_bytes, s3_key, "image/png")
            image_ref = get_image_url(s3_key)
            logger.debug(f"[BUBBLE-DETECT] {job.id} - Uploaded bubble {bubble_id} to {s3_key}")
        except Exception as e:
            logger.warning(f"[BUBBLE-DETECT] {job.id} - Failed to upload bubble {bubble_id}: {e}")
            image_ref = ""

        bubble_items.append({
            "id": bubble_id,
            "owner_panel_index": owner_idx,
            "bbox_on_page": padded_bbox,
            "bbox_on_panel": local_bbox,
            "text": text,
            "kind": kind,
            "image_ref": image_ref,
        })

    logger.info(f"[BUBBLE-DETECT] {job.id} - Uploaded {len(bubble_items)} bubble crops")
    await job_queue_service.update_job(job.id, progress=0.9)
    return bubble_items


async def _stage_complete(
    job: JobDocument,
    bubble_items: list[dict],
    state_machine: JobStateMachine,
) -> None:
    """Stage 4: Write result to Firestore and mark job completed."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[BUBBLE-DETECT] {job.id} - Stage 4: COMPLETING")
    state_machine.transition_to(JobStatus.COMPLETED)

    await job_queue_service.update_webtoon_bubble_detect_job(
        job_id=job.id,
        project_id=job.project_id,
        page_index=job.page_index or 0,
        status=JobStatus.COMPLETED,
        bubble_items=bubble_items,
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
    api_key: str | None = None,
) -> dict:
    """Handle job error with potential retry."""
    from app.workers.tasks import retry_webtoon_bubble_detect_job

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

        await retry_webtoon_bubble_detect_job.kiq(job.id, delay, api_key)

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
