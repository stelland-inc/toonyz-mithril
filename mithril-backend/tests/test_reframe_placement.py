"""Deterministic pytest for webtoon reframe placement consistency.

PIL-only, CPU-only, no network and no API calls. Pins the fix for the reframe
placement anisotropy: Gemini's cleanup pass does not preserve the input aspect
ratio, so the cleaned panel can come back at a different aspect than the source.
`_compose_reframe_canvas` stores the ORIGINAL dims in the placement while scaling
the CLEANED panel, so an aspect-drifted cleaned panel yields a placement where
scaleX (scaledWidth/origWidth) != scaleY (scaledHeight/origHeight) — which
stretches bubble crops into ellipses downstream.

`_normalize_cleaned_to_orig` resizes the cleaned panel back to the original dims
before composition, restoring scaleX == scaleY.

Run: python -m pytest tests/test_reframe_placement.py -v   (from mithril-backend/)
"""

import os
import sys
from io import BytesIO

from PIL import Image

# Match the existing test's import style: add the backend root to the path and
# import the handler's private helpers directly.
_BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _BACKEND_ROOT)

from app.workers.handlers.webtoon_reframe_generation import (  # noqa: E402
    _compose_reframe_canvas,
    _normalize_cleaned_to_orig,
)


def _png_bytes(width: int, height: int) -> bytes:
    """Build a solid-color PNG of the given dimensions."""
    img = Image.new("RGB", (width, height), (128, 64, 200))
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _decode_size(image_bytes: bytes) -> tuple[int, int]:
    with Image.open(BytesIO(image_bytes)) as img:
        return img.size


def test_normalize_resizes_drifted_aspect_to_orig():
    """A cleaned panel whose aspect differs from the original is resized back."""
    orig_w, orig_h = 400, 600
    cleaned = _png_bytes(512, 512)  # square — different aspect than 400x600

    normalized = _normalize_cleaned_to_orig(cleaned, orig_w, orig_h)

    assert _decode_size(normalized) == (orig_w, orig_h)


def test_normalize_unknown_dims_returns_unchanged():
    """Unknown source dims (0,0) preserve the existing fallback — bytes unchanged."""
    cleaned = _png_bytes(512, 512)

    result = _normalize_cleaned_to_orig(cleaned, 0, 0)

    assert result is cleaned


def test_normalize_matching_dims_returns_unchanged():
    """Cleaned panel already at original dims is returned unchanged (no re-encode)."""
    cleaned = _png_bytes(400, 600)

    result = _normalize_cleaned_to_orig(cleaned, 400, 600)

    assert result is cleaned


def test_placement_isotropic_after_normalization():
    """Normalized cleaned bytes yield a placement with scaleX == scaleY."""
    orig_w, orig_h = 400, 600
    target_width, target_height = 800, 1200
    cleaned = _png_bytes(512, 512)  # aspect-drifted

    normalized = _normalize_cleaned_to_orig(cleaned, orig_w, orig_h)
    _, placement = _compose_reframe_canvas(
        normalized, target_width, target_height, orig_w, orig_h
    )

    scale_x = placement["scaledWidth"] / placement["origWidth"]
    scale_y = placement["scaledHeight"] / placement["origHeight"]
    # Within int-rounding tolerance — the anisotropy is gone.
    assert abs(scale_x - scale_y) < 1e-3


def test_placement_anisotropic_without_normalization():
    """Contrast guard: feeding the raw drifted cleaned bytes is anisotropic.

    Documents exactly what the normalization prevents — mixing cleaned-panel
    scale (from 512x512) with original-panel size (400x600) makes scaleX != scaleY.
    """
    orig_w, orig_h = 400, 600
    target_width, target_height = 800, 1200
    cleaned = _png_bytes(512, 512)  # aspect-drifted, fed UNMODIFIED

    _, placement = _compose_reframe_canvas(
        cleaned, target_width, target_height, orig_w, orig_h
    )

    scale_x = placement["scaledWidth"] / placement["origWidth"]
    scale_y = placement["scaledHeight"] / placement["origHeight"]
    assert abs(scale_x - scale_y) > 1e-2
