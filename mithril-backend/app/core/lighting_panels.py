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
from PIL import Image, ImageChops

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
# The whited-out region is the UNION of the three panel boxes. The two axes are handled differently
# because the failure modes differ:
#  - LEFT/RIGHT: pad generously outward. It is all safe white margin (the strip is the rightmost block
#    in row 4) and it closes inter-panel gaps + any backdrop bleeding past an under-detected outer edge.
#  - TOP: small upward pad. The detector is told to start at the thin gradient/header strip, but it
#    under-reports it in practice (NIGHT's blue header bar survived), so a modest pad reclaims it. It
#    stays small because the row above (vowels / any sublabel) must not be clipped — the lighting panels
#    are the last row with clear whitespace above, so a few percent is safe.
#  - BOTTOM: this is where the two earlier bugs collided. A fixed downward pad either left the ground/
#    boots strip behind (residual backdrop) or ate the "DAYLIGHT/BACKLIT/NIGHT" label. The fix is to
#    stop the whiteout a few px ABOVE the detected label box: the whole colored panel — boots strip
#    included — is erased, and the label word is provably never crossed. When no label was detected we
#    fall back to the panel-box bottom (the detector is told to end at the boots strip).
WHITEOUT_PAD_OUTER_FRAC = 0.14   # left of first slot + inter-panel gaps
WHITEOUT_PAD_RIGHT_FRAC = 0.55   # right of last slot — bigger, to catch NIGHT's trailing cape sliver
WHITEOUT_PAD_TOP_FRAC = 0.08     # small upward pad to reclaim the header strip the detector under-reports
WHITEOUT_LABEL_GAP_PX = 4        # keep the whiteout this many px above the topmost label box
FIGURE_BASELINE_GAP_PX = 2       # sit each figure's feet this many px above the label floor
_DETECT_MODEL = "gemini-3.5-flash-lite"
_DETECT_TIMEOUT = 45.0
_REGEN_TIMEOUT = 120.0


Box = tuple[int, int, int, int]  # (x0, y0, x1, y1) in pixels


@dataclass
class Slot:
    panel: Box          # full colored panel rectangle (backdrop to erase)
    label: Box | None   # the DAYLIGHT/BACKLIT/NIGHT word below it — the whiteout stops above this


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
    regen_results, slots = await asyncio.gather(regen_task, slots_task)

    figures: dict[str, Image.Image] = {}
    for light, result in zip(LIGHTS, regen_results):
        if isinstance(result, Exception) or result is None:
            logger.warning("[LIGHTING-FIX] %s figure failed: %r — aborting fix", light, result)
            regen_ok = sum(1 for r in regen_results if isinstance(r, Image.Image))
            return LightingFixResult(sheet_bytes, applied=False, regen_count=regen_ok, reason="regen_failed")
        figures[light] = result

    if len(slots) != len(LIGHTS):
        logger.warning("[LIGHTING-FIX] Expected %d slots, detected %d — aborting fix", len(LIGHTS), len(slots))
        return LightingFixResult(sheet_bytes, applied=False, regen_count=len(figures), reason=f"slots_{len(slots)}")

    repaired = _composite(sheet, slots, figures)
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
    # 12-17: task character_sheet_image (``app.core.model_routing``); no caller in the app today.
    from app.providers.image.openai import draw_provider

    drawer = draw_provider(gemini_image_provider, task="character_sheet_image")
    data = await asyncio.wait_for(drawer.generate_image(request, api_key), timeout=_REGEN_TIMEOUT)
    return Image.open(io.BytesIO(data)).convert("RGB")


async def _detect_slots(sheet_bytes: bytes, w: int, h: int, api_key: str) -> list[Slot]:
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

    slots: list[Slot] = []
    for s in json.loads(response.text):
        # Accept the new panel_box/label_box shape and the legacy box_2d shape.
        panel_raw = s.get("panel_box") or s.get("box_2d")
        if not panel_raw:
            continue
        label_raw = s.get("label_box")
        slots.append(Slot(
            panel=_box_to_px(panel_raw, w, h),
            label=_box_to_px(label_raw, w, h) if label_raw else None,
        ))
    slots.sort(key=lambda s: s.panel[0])  # left-to-right -> daylight, backlit, night
    return slots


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
    slots: list[Slot],
    figures: dict[str, Image.Image],
) -> Image.Image:
    w, h = sheet.size
    out = sheet.copy()
    panels = [s.panel for s in slots]

    # Pass 1: white out the union of the panel boxes, closing inter-panel gaps.
    avg_bw = sum(x1 - x0 for x0, _, x1, _ in panels) / len(panels)
    avg_bh = sum(y1 - y0 for _, y0, _, y1 in panels) / len(panels)
    pad_outer = round(WHITEOUT_PAD_OUTER_FRAC * avg_bw)
    pad_right = round(WHITEOUT_PAD_RIGHT_FRAC * avg_bw)
    pad_top = round(WHITEOUT_PAD_TOP_FRAC * avg_bh)
    ux0 = max(0, min(p[0] for p in panels) - pad_outer)
    uy0 = max(0, min(p[1] for p in panels) - pad_top)
    # Extra right reach: the rightmost (NIGHT) panel is the last block on the row — only white margin to
    # its right — and a flowing cape routinely extends past its detected box, leaving a vertical sliver.
    ux1 = min(w, max(p[2] for p in panels) + pad_right)

    # Bottom edge: stop just above the topmost detected label so the boots strip is erased but the
    # label word survives. Fall back to the panel-box bottom when no label was detected.
    label_tops = [s.label[1] for s in slots if s.label]
    if label_tops:
        uy1 = min(label_tops) - WHITEOUT_LABEL_GAP_PX
    else:
        uy1 = max(p[3] for p in panels)
    uy1 = min(h, max(uy1, uy0 + 1))
    out.paste((255, 255, 255), (ux0, uy0, ux1, uy1))

    # Pass 2: paste each figure at a UNIFORM height, BOTTOM-ALIGNED on a common baseline just above the
    # label. Each figure is first autocropped to its actual pixels (gemini frames every regen with a
    # different amount of white margin — without the crop, contain-fit makes one figure tall and the next
    # tiny). Target height = the cleared slot height, capped so a figure never exceeds its panel width.
    slot_h = max(1, uy1 - uy0)
    cropped = {light: _autocrop_white(figures[light]) for light in LIGHTS}
    target_h = slot_h
    for (x0, _, x1, _), light in zip(panels, LIGHTS):
        bw = x1 - x0
        fig = cropped[light]
        target_h = min(target_h, round(bw * fig.height / fig.width))  # cap by narrowest panel's width fit
    baseline = uy1 - FIGURE_BASELINE_GAP_PX
    for light, (x0, _, x1, _) in zip(LIGHTS, panels):
        bw = x1 - x0
        fig = _scale_to_height(cropped[light], target_h)
        ox = x0 + (bw - fig.width) // 2
        oy = baseline - fig.height
        out.paste(fig, (ox, max(uy0, oy)))
    return out


def _autocrop_white(fig: Image.Image) -> Image.Image:
    """Trim near-white margins so every regen is measured by its actual figure pixels, not its framing."""
    bg = Image.new("RGB", fig.size, (255, 255, 255))
    diff = ImageChops.difference(fig, bg)
    # Threshold so faint off-white/JPEG noise doesn't defeat the crop.
    bbox = diff.point(lambda p: 255 if p > 12 else 0).getbbox()
    return fig.crop(bbox) if bbox else fig


def _scale_to_height(fig: Image.Image, target_h: int) -> Image.Image:
    """Resize fig to exactly target_h, preserving aspect."""
    scale = target_h / fig.height
    return fig.resize((max(1, round(fig.width * scale)), max(1, target_h)), Image.LANCZOS)
