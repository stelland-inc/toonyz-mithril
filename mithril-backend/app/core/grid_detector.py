"""Gemini vision judge that flags drawn panel grids on character design sheets.

NOT WIRED INTO GENERATION. A retry gate built on this judge was measured (probe run 20260720_095447,
arm A6) and pulled: flash false-positived ~10 of 12 rerolls, and the real grids stuck through every
reroll rather than clearing. The gate cost 1.8x image generations to move the grid rate from 3/20 to
2/20 — inside the noise. Kept as standalone evidence and in case the base grid rate ever climbs high
enough to justify a gate with a stronger judge; see the memory note project_grid_retry_gate.

The layout probe (mithril-backend/scripts/probe_character_sheet_layout.py, 80 runs) cut the rate of
drawn panel grids from ~65% to ~30% by pairing a reworded prompt with a blank layout page. The
remaining ~30% is stochastic — the same request rerolls clean most of the time — so the intended
follow-up was a retry gate that regenerates when a grid slips through. This is the judge for that
gate.

The rubric is the one rejudge_character_sheet_layout.py settled on: judge the CHARACTER PANELS'
separation only. Three defects the first rubric conflated with a grid are explicitly NOT grids here:
a NIGHT panel's dark backdrop, a rule under the title, and duplicate labels. Only drawn lines or
boxes between panels count. The night-backdrop defect in particular is unfixed and rerolling will not
help it, so folding it into the gate would burn retries on a defect the gate cannot clear.

Fail-open: any error, timeout, or missing key returns has_grid=False so a judge outage never blocks a
generation. A false clean costs one gridded sheet; a false grid would burn a paid regeneration.
"""

import asyncio
import json
import logging
from dataclasses import dataclass

from google import genai
from google.genai import types

from app.core.rate_limiter import distributed_rate_limit

logger = logging.getLogger(__name__)

_JUDGE_MODEL = "gemini-3.5-flash-lite"
_JUDGE_TIMEOUT = 45.0

# Verbatim from rejudge_character_sheet_layout.py — the rubric that separated a real panel grid from
# the defects the first pass conflated with it. Only panel_separation drives the gate.
_SCHEMA = {
    "type": "object",
    "properties": {
        "separation_evidence": {
            "type": "string",
            "description": "Describe ONLY how panels are separated. Name any drawn line/box/frame and where it is. If nothing separates them but empty space, say so.",
        },
        "panel_separation": {
            "type": "string",
            "enum": ["whitespace_only", "drawn_lines", "boxes_or_frames"],
            "description": "How CHARACTER PANELS are separated from each other.",
        },
    },
    "required": ["separation_evidence", "panel_separation"],
}

_PROMPT = (
    "This is a generated anime character reference sheet. Report only what is visually present.\n\n"
    "panel_separation is about the CHARACTER PANELS only. Choose boxes_or_frames if panels are "
    "enclosed by rectangles or frames. Choose drawn_lines if lines run between panels. Choose "
    "whitespace_only if panels sit directly on the shared page with nothing but empty space between "
    "them.\n\n"
    "These do NOT count as panel separation:\n"
    "- a dark or colored backdrop behind a NIGHT or BACKLIT panel\n"
    "- a rule under the title\n"
    "- text labels of any kind -> never a border"
)


@dataclass
class GridVerdict:
    has_grid: bool
    separation: str  # whitespace_only | drawn_lines | boxes_or_frames | skipped
    evidence: str


async def detect_panel_grid(image_bytes: bytes, api_key: str) -> GridVerdict:
    """True when character panels are separated by drawn lines/boxes rather than whitespace.

    Fail-open: returns has_grid=False on any error, timeout, or missing key.
    """
    if not api_key:
        return GridVerdict(has_grid=False, separation="skipped", evidence="no_api_key")

    try:
        return await asyncio.wait_for(_detect(image_bytes, api_key), timeout=_JUDGE_TIMEOUT)
    except asyncio.TimeoutError:
        logger.warning("[GRID-DETECTOR] Judge timed out after %.1fs — treating as clean", _JUDGE_TIMEOUT)
        return GridVerdict(has_grid=False, separation="skipped", evidence="judge_timeout")
    except Exception:
        logger.exception("[GRID-DETECTOR] Judge failed — treating as clean")
        return GridVerdict(has_grid=False, separation="skipped", evidence="judge_failed")


async def _detect(image_bytes: bytes, api_key: str) -> GridVerdict:
    client = genai.Client(api_key=api_key)

    parts = [
        types.Part.from_text(text=_PROMPT),
        types.Part.from_bytes(data=image_bytes, mime_type=_detect_mime(image_bytes)),
    ]

    # Shares the global Gemini rate slot with image generation — same project quota.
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
    separation = str(data.get("panel_separation", "whitespace_only"))
    return GridVerdict(
        has_grid=separation in ("drawn_lines", "boxes_or_frames"),
        separation=separation,
        evidence=str(data.get("separation_evidence", "")),
    )


def _detect_mime(image_bytes: bytes) -> str:
    if image_bytes[:8] == b'\x89PNG\r\n\x1a\n':
        return "image/png"
    if image_bytes[:4] == b'RIFF' and image_bytes[8:12] == b'WEBP':
        return "image/webp"
    return "image/jpeg"
