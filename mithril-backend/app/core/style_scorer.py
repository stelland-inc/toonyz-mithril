"""Gemini vision judge for style consistency scoring."""

import asyncio
import json
import logging
from dataclasses import dataclass

from google import genai
from google.genai import types

from app.core.rate_limiter import distributed_rate_limit

logger = logging.getLogger(__name__)

STYLE_PASS_THRESHOLD = 0.75
_SCORING_MODEL = "gemini-3.5-flash-lite"
_SCORING_TIMEOUT = 45.0

# Module-level cache: url → bytes. Anchors rarely change within a worker session,
# so re-downloading them on every prop generation is wasteful. Max 32 entries to
# bound memory (~32 * ~500KB = ~16MB worst case).
_anchor_cache: dict[str, bytes] = {}
_ANCHOR_CACHE_MAX = 32


@dataclass
class StyleScore:
    # None when the image was not measured (audit P2.3, VIS-07); it passes, but is not a 1.00.
    score: float | None
    pass_: bool
    reason: str
    drift_description: str


def not_measured(reason: str, honest: bool) -> StyleScore:
    """A skipped score: ``None`` with ``honest`` (audit P2.3, VIS-07), else the old 1.0."""
    return StyleScore(score=None if honest else 1.0, pass_=True, reason=reason, drift_description="")


async def score_style_consistency(
    generated_image_bytes: bytes,
    anchor_image_urls: list[str],
    style_rules: str,
    api_key: str,
    honest: bool = False,
    anchor_images: list[bytes] | None = None,
) -> StyleScore:
    """Score generated image against style anchors. Fail-open on any error.

    ``anchor_images`` are anchors already fetched (audit P2.3: the style profile's reference).
    """
    if not api_key:
        return not_measured("no_api_key", honest)

    try:
        return await asyncio.wait_for(
            _score(generated_image_bytes, anchor_image_urls, style_rules, api_key, anchor_images),
            timeout=_SCORING_TIMEOUT,
        )
    except asyncio.TimeoutError:
        logger.warning("[STYLE-SCORER] Scoring timed out after %.1fs — skipping", _SCORING_TIMEOUT)
        return not_measured("scoring_skipped", honest)
    except Exception:
        logger.exception("[STYLE-SCORER] Scoring failed — skipping")
        return not_measured("scoring_skipped", honest)


async def _fetch_anchor(url: str) -> bytes:
    """Fetch anchor image bytes, using the module-level cache."""
    if url in _anchor_cache:
        logger.debug("[STYLE-SCORER] Cache hit for anchor %s", url[:60])
        return _anchor_cache[url]

    from app.services.s3 import download_image
    data = await download_image(url)

    if len(_anchor_cache) >= _ANCHOR_CACHE_MAX:
        # Evict the oldest entry
        oldest = next(iter(_anchor_cache))
        del _anchor_cache[oldest]

    _anchor_cache[url] = data
    logger.debug("[STYLE-SCORER] Cached anchor %s (%d bytes)", url[:60], len(data))
    return data


async def _score(
    generated_image_bytes: bytes,
    anchor_image_urls: list[str],
    style_rules: str,
    api_key: str,
    anchor_images: list[bytes] | None = None,
) -> StyleScore:
    client = genai.Client(api_key=api_key)

    # Fetch all anchors concurrently (cache hits are instant)
    anchor_bytes_list = [
        *(await asyncio.gather(*[_fetch_anchor(url) for url in anchor_image_urls])),
        *(anchor_images or []),
    ]

    parts: list[types.Part] = []

    parts.append(types.Part.from_text(text="STYLE ANCHORS — these define the target visual style:"))
    for anchor_bytes in anchor_bytes_list:
        parts.append(types.Part.from_bytes(data=anchor_bytes, mime_type=_detect_mime(anchor_bytes)))

    parts.append(types.Part.from_text(text="GENERATED IMAGE — evaluate this against the style anchors:"))
    parts.append(types.Part.from_bytes(data=generated_image_bytes, mime_type=_detect_mime(generated_image_bytes)))

    if style_rules:
        parts.append(types.Part.from_text(text=f"Style rules to enforce: {style_rules}"))

    parts.append(types.Part.from_text(text=(
        'Rate how consistently the generated image matches the VISUAL STYLE of the anchors. '
        'Focus only on art style attributes: line weight, rendering technique, shading style, '
        'color palette mood, level of detail, and overall artistic approach. '
        'Do NOT penalize differences in character-specific attributes such as hair color, '
        'eye color, hairstyle, outfit, or any character identity details — those are expected to differ. '
        'Return JSON only: {"score": <float 0.0-1.0>, "pass": <bool>, '
        '"reason": "<one short phrase about style only>", '
        '"drift_description": "<one short phrase naming only the style mismatch, e.g. \'flat shading vs painted style\'; empty string if score >= 0.75>"}'
    )))

    # Shares the global Gemini rate slot with image generation — both hit the
    # same project quota and fire together during batch generation.
    async with distributed_rate_limit("gemini"):
        response = await asyncio.to_thread(
            client.models.generate_content,
            model=_SCORING_MODEL,
            contents=parts,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
            ),
        )

    data = json.loads(response.text)
    score = float(data.get("score", 1.0))
    return StyleScore(
        score=score,
        pass_=score >= STYLE_PASS_THRESHOLD,
        reason=str(data.get("reason", "")),
        drift_description=str(data.get("drift_description", "")),
    )


def _detect_mime(image_bytes: bytes) -> str:
    if image_bytes[:8] == b'\x89PNG\r\n\x1a\n':
        return "image/png"
    if image_bytes[:4] == b'RIFF' and image_bytes[8:12] == b'WEBP':
        return "image/webp"
    return "image/jpeg"