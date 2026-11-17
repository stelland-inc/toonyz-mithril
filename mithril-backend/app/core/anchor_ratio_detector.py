"""Gemini anchor-object frame-height ratio check for a generated BG angle (#629).

NOT WIRED INTO GENERATION YET -- probe first, same rule as copy_detector.py: measure
detection reliability on real slots before this gates a paid regeneration.

Detects the dominant/anchor object with native box_2d [ymin, xmin, ymax, xmax] on a
0-1000 scale + response_schema (gotcha: never ask Gemini for raw pixel coords), then
converts to the object's frame-height fraction and compares against the slot's target
band from bg_depth_bands.py.

Fail-open: any error, timeout, missing key, or "no object" detection returns
in_band=True so a judge outage or a legitimately object-less far/macro slot never
blocks a generation.
"""

import asyncio
import json
import logging
from dataclasses import dataclass

from google import genai
from google.genai import types

from app.core.bg_depth_bands import ANCHOR_RATIO_TOLERANCE, DepthBand
from app.core.rate_limiter import distributed_rate_limit

logger = logging.getLogger(__name__)

_JUDGE_MODEL = "gemini-3.5-flash-lite"
_JUDGE_TIMEOUT = 30.0

_PROMPT = (
    "This is a 2D anime background image. Find the single most visually dominant "
    "foreground object or architectural anchor in the frame (the object the composition "
    "is built around). If no single object dominates the frame (e.g. a wide establishing "
    "shot with no close subject), set has_anchor to false.\n\n"
    "Return its bounding box as box_2d: [ymin, xmin, ymax, xmax] on a 0-1000 normalized scale."
)

_SCHEMA = {
    "type": "object",
    "properties": {
        "has_anchor": {"type": "boolean"},
        "box_2d": {
            "type": "array",
            "items": {"type": "integer"},
            "description": "[ymin, xmin, ymax, xmax] in 0-1000 scale, omitted/ignored if has_anchor is false",
        },
    },
    "required": ["has_anchor"],
}


@dataclass
class AnchorRatioVerdict:
    in_band: bool
    measured_ratio: float | None
    target_ratio: float | None
    evidence: str


async def check_anchor_ratio(image_bytes: bytes, band: DepthBand, api_key: str) -> AnchorRatioVerdict:
    if band.ratio is None:
        # Slot has no dominant-object mandate (far/macro) -- nothing to verify.
        return AnchorRatioVerdict(in_band=True, measured_ratio=None, target_ratio=None, evidence="no_target_ratio")
    if not api_key:
        return AnchorRatioVerdict(in_band=True, measured_ratio=None, target_ratio=band.ratio, evidence="no_api_key")

    try:
        return await asyncio.wait_for(_detect(image_bytes, band, api_key), timeout=_JUDGE_TIMEOUT)
    except asyncio.TimeoutError:
        logger.warning("[ANCHOR-RATIO] Judge timed out after %.1fs — treating as in-band", _JUDGE_TIMEOUT)
        return AnchorRatioVerdict(in_band=True, measured_ratio=None, target_ratio=band.ratio, evidence="judge_timeout")
    except Exception:
        logger.exception("[ANCHOR-RATIO] Judge failed — treating as in-band")
        return AnchorRatioVerdict(in_band=True, measured_ratio=None, target_ratio=band.ratio, evidence="judge_failed")


async def _detect(image_bytes: bytes, band: DepthBand, api_key: str) -> AnchorRatioVerdict:
    client = genai.Client(api_key=api_key)

    parts = [
        types.Part.from_text(text=_PROMPT),
        types.Part.from_bytes(data=image_bytes, mime_type=_detect_mime(image_bytes)),
    ]

    async with distributed_rate_limit("gemini"):
        response = await asyncio.to_thread(
            client.models.generate_content,
            model=_JUDGE_MODEL,
            contents=parts,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=_SCHEMA,
            ),
        )

    data = json.loads(response.text)
    if not data.get("has_anchor"):
        return AnchorRatioVerdict(in_band=True, measured_ratio=None, target_ratio=band.ratio, evidence="no_anchor_detected")

    box_2d = data.get("box_2d")
    if not (isinstance(box_2d, list) and len(box_2d) == 4):
        return AnchorRatioVerdict(in_band=True, measured_ratio=None, target_ratio=band.ratio, evidence="malformed_box")

    ymin, _xmin, ymax, _xmax = (float(v) for v in box_2d)
    measured_ratio = max(0.0, min(1.0, (max(ymin, ymax) - min(ymin, ymax)) / 1000.0))

    in_band = abs(measured_ratio - band.ratio) <= ANCHOR_RATIO_TOLERANCE
    return AnchorRatioVerdict(
        in_band=in_band,
        measured_ratio=measured_ratio,
        target_ratio=band.ratio,
        evidence=f"box_2d={box_2d}",
    )


def _detect_mime(image_bytes: bytes) -> str:
    if image_bytes[:8] == b'\x89PNG\r\n\x1a\n':
        return "image/png"
    if image_bytes[:4] == b'RIFF' and image_bytes[8:12] == b'WEBP':
        return "image/webp"
    return "image/jpeg"
