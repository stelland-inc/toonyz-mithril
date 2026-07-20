"""Repair a character sheet's lighting panels by regenerating each figure standalone on white.

The three row-4 lighting panels (DAYLIGHT / BACKLIT / NIGHT) render the character on a dark or colored
backdrop instead of the white page. It is systematic, not prompt-fixable, and NOT repairable by masking
the existing panel — navy coat + black boots on a dark backdrop are dark-on-dark, so any pixel or mask
method dissolves the boots (proven; see the memory note project_night_panel_fix). This never separates
anything: it regenerates each lighting figure as a single subject on white — the one case the model keeps
the background white and the boots visible — then composites the three back into their slots.

Fail-open by contract: any failure (no key, a figure that won't generate, detection that doesn't return
exactly three slots, any exception) returns the original sheet unmodified with applied=False. A missed
repair costs one sheet with dark panels; a raised exception would fail an otherwise-good job.

Pure logic — no Firestore, no credits. The handler records credits for regen_count and owns the flag.
"""

import asyncio
import io
import json
import logging
from dataclasses import dataclass

from google import genai
from google.genai import types
from PIL import Image

from app.core.rate_limiter import distributed_rate_limit
from app.prompts.lighting_panels import (
    DEFAULT_IDENTITY,
    LIGHTING_DESC,
    LIGHTS,
    SLOT_DETECT_PROMPT,
    build_lighting_figure_prompt,
)
from app.providers.image import gemini_image_provider
from app.providers.image.base import ImageGenerateRequest

logger = logging.getLogger(__name__)

# Identity-anchor crop: the front-turnaround figure at the sheet's top-left, as (x0, y0, x1, y1)
# fractions of the sheet W, H. A single clean figure so the regen matches identity, not the layout.
REF_CROP = (0.03, 0.10, 0.16, 0.58)

FIGURE_ASPECT = "9:16"          # portrait, one standing figure
# The whited-out region is the padded UNION of the three slots, so inter-panel gaps never leave a
# sliver. Padding is generous LEFT/RIGHT/BOTTOM — all safe white margin (the strip is the rightmost,
# bottom-most block in row 4) — where detection undershoots and the dark backdrop bleeds past the box.
#
# The TOP gets ZERO pad on purpose. The "STANDING (DAYLIGHT/…)" sublabels sit right above the
# backdrops, and the box top lands either at the backdrop top (labels above it, kept) or above the
# labels (removed) — but any upward pad that lands INSIDE the label band half-cuts the text, which is
# uglier than either keeping or removing it. Zero top pad never lands mid-label; whether the sublabels
# survive then just tracks how tightly the detector boxed that run, and both outcomes look clean.
WHITEOUT_PAD_OUTER_FRAC = 0.14   # left of first + right of last slot
WHITEOUT_PAD_TOP_FRAC = 0.0      # never pad up — an edge inside the label band half-cuts it
WHITEOUT_PAD_BOTTOM_FRAC = 0.06  # down past any backdrop hanging below the box
_DETECT_MODEL = "gemini-2.5-flash"
_DETECT_TIMEOUT = 45.0
_REGEN_TIMEOUT = 120.0


@dataclass
class LightingFixResult:
    image_bytes: bytes   # repaired sheet, or the original on any failure
    applied: bool        # True only if all three figures were regenerated AND composited
    regen_count: int     # figures actually generated (for credit accounting)
    reason: str          # short tag: applied | no_api_key | regen_failed | slots_<n> | error


async def fix_lighting_panels(sheet_bytes: bytes, api_key: str, identity: str | None = None) -> LightingFixResult:
    """Regenerate the three lighting figures on white and composite them into the sheet. Fail-open."""
    if not api_key:
        return LightingFixResult(sheet_bytes, applied=False, regen_count=0, reason="no_api_key")

    try:
        return await _fix(sheet_bytes, api_key, identity or DEFAULT_IDENTITY)
    except asyncio.TimeoutError:
        logger.warning("[LIGHTING-FIX] Timed out — returning original sheet")
        return LightingFixResult(sheet_bytes, applied=False, regen_count=0, reason="timeout")
    except Exception:
        logger.exception("[LIGHTING-FIX] Failed — returning original sheet")
        return LightingFixResult(sheet_bytes, applied=False, regen_count=0, reason="error")


async def _fix(sheet_bytes: bytes, api_key: str, identity: str) -> LightingFixResult:
    sheet = Image.open(io.BytesIO(sheet_bytes)).convert("RGB")
    w, h = sheet.size
    ref_bytes = _make_ref(sheet)

    # Regenerate the three figures and detect the slots concurrently.
    regen_task = asyncio.gather(
        *(_regen_one(ref_bytes, light, identity, api_key) for light in LIGHTS),
        return_exceptions=True,
    )
    slots_task = _detect_slots(sheet_bytes, w, h, api_key)
    regen_results, boxes = await asyncio.gather(regen_task, slots_task)

    figures: dict[str, Image.Image] = {}
    for light, result in zip(LIGHTS, regen_results):
        if isinstance(result, Exception) or result is None:
            logger.warning("[LIGHTING-FIX] %s figure failed: %r — aborting fix", light, result)
            regen_ok = sum(1 for r in regen_results if isinstance(r, Image.Image))
            return LightingFixResult(sheet_bytes, applied=False, regen_count=regen_ok, reason="regen_failed")
        figures[light] = result

    if len(boxes) != len(LIGHTS):
        logger.warning("[LIGHTING-FIX] Expected %d slots, detected %d — aborting fix", len(LIGHTS), len(boxes))
        return LightingFixResult(sheet_bytes, applied=False, regen_count=len(figures), reason=f"slots_{len(boxes)}")

    repaired = _composite(sheet, boxes, figures)
    buf = io.BytesIO()
    repaired.save(buf, format="PNG")
    logger.info("[LIGHTING-FIX] Repaired %d lighting panels", len(LIGHTS))
    return LightingFixResult(buf.getvalue(), applied=True, regen_count=len(figures), reason="applied")


def _make_ref(sheet: Image.Image) -> bytes:
    w, h = sheet.size
    x0, y0, x1, y1 = REF_CROP
    crop = sheet.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h)))
    buf = io.BytesIO()
    crop.save(buf, format="PNG")
    return buf.getvalue()


async def _regen_one(ref_bytes: bytes, light: str, identity: str, api_key: str) -> Image.Image:
    request = ImageGenerateRequest(
        prompt=build_lighting_figure_prompt(identity, LIGHTING_DESC[light]),
        reference_images=[ref_bytes],
        aspect_ratio=FIGURE_ASPECT,
        stage="lighting_panel_fix",
    )
    data = await asyncio.wait_for(gemini_image_provider.generate_image(request, api_key), timeout=_REGEN_TIMEOUT)
    return Image.open(io.BytesIO(data)).convert("RGB")


async def _detect_slots(sheet_bytes: bytes, w: int, h: int, api_key: str) -> list[tuple[int, int, int, int]]:
    client = genai.Client(api_key=api_key)

    def _call():
        return client.models.generate_content(
            model=_DETECT_MODEL,
            contents=types.Content(
                role="user",
                parts=[
                    types.Part.from_text(text=SLOT_DETECT_PROMPT),
                    types.Part.from_bytes(data=sheet_bytes, mime_type="image/png"),
                ],
            ),
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )

    async with distributed_rate_limit("gemini"):
        response = await asyncio.wait_for(asyncio.to_thread(_call), timeout=_DETECT_TIMEOUT)

    slots = json.loads(response.text)
    boxes = [_box_to_px(s["box_2d"], w, h) for s in slots if "box_2d" in s]
    boxes.sort(key=lambda b: b[0])  # left-to-right -> daylight, backlit, night
    return boxes


def _box_to_px(box_2d: list[int], w: int, h: int) -> tuple[int, int, int, int]:
    """box_2d is [ymin, xmin, ymax, xmax] normalized 0-1000 -> (x0, y0, x1, y1) in pixels."""
    ymin, xmin, ymax, xmax = box_2d
    return (
        max(0, round(xmin / 1000 * w)),
        max(0, round(ymin / 1000 * h)),
        min(w, round(xmax / 1000 * w)),
        min(h, round(ymax / 1000 * h)),
    )


def _composite(
    sheet: Image.Image,
    boxes: list[tuple[int, int, int, int]],
    figures: dict[str, Image.Image],
) -> Image.Image:
    w, h = sheet.size
    out = sheet.copy()

    # Pass 1: white out the padded union of all slots in one rectangle — covers inter-panel gaps and
    # any backdrop that bleeds past an under-detected outer edge.
    avg_bw = sum(x1 - x0 for x0, _, x1, _ in boxes) / len(boxes)
    avg_bh = sum(y1 - y0 for _, y0, _, y1 in boxes) / len(boxes)
    pad_outer = round(WHITEOUT_PAD_OUTER_FRAC * avg_bw)
    pad_top = round(WHITEOUT_PAD_TOP_FRAC * avg_bh)
    pad_bottom = round(WHITEOUT_PAD_BOTTOM_FRAC * avg_bh)
    ux0 = max(0, min(b[0] for b in boxes) - pad_outer)
    uy0 = max(0, min(b[1] for b in boxes) - pad_top)
    ux1 = min(w, max(b[2] for b in boxes) + pad_outer)
    uy1 = min(h, max(b[3] for b in boxes) + pad_bottom)
    out.paste((255, 255, 255), (ux0, uy0, ux1, uy1))

    # Pass 2: paste each fitted figure centered in its original (unpadded) slot.
    for light, (x0, y0, x1, y1) in zip(LIGHTS, boxes):
        bw, bh = x1 - x0, y1 - y0
        fig = _fit_into(figures[light], bw, bh)
        ox = x0 + (bw - fig.width) // 2
        oy = y0 + (bh - fig.height) // 2
        out.paste(fig, (ox, oy))
    return out


def _fit_into(fig: Image.Image, bw: int, bh: int) -> Image.Image:
    """Resize fig to fit inside (bw, bh) preserving aspect (contain)."""
    scale = min(bw / fig.width, bh / fig.height)
    return fig.resize((max(1, round(fig.width * scale)), max(1, round(fig.height * scale))), Image.LANCZOS)
