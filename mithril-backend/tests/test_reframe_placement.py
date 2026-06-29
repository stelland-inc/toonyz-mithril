"""Deterministic pytest for webtoon reframe placement consistency.

PIL-only, CPU-only, no network and no API calls. Pins the "don't force" reframe:
`_scale_panel_to_width` resizes the cleaned panel to the target column width with
its height taken from the ORIGINAL panel's aspect ratio. The result is full-bleed
(no margins) and the placement is isotropic by construction — scaleX (scaledWidth/
origWidth) == scaleY (scaledHeight/origHeight) — so bubble crops map back without
stretching downstream.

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
    _MAX_TARGET_HEIGHT,
    _scale_panel_to_width,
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


def test_height_follows_native_aspect():
    """Output height is target_width * origH / origW (native orientation kept)."""
    orig_w, orig_h = 400, 600  # portrait 2:3
    target_width = 800

    out_bytes, placement = _scale_panel_to_width(
        _png_bytes(orig_w, orig_h), target_width, orig_w, orig_h
    )

    assert _decode_size(out_bytes) == (800, 1200)
    assert placement["targetWidth"] == 800
    assert placement["targetHeight"] == 1200


def test_landscape_stays_landscape():
    """A wide source produces a wide (short) output — no forced portrait flip."""
    orig_w, orig_h = 1000, 400  # landscape 2.5:1
    target_width = 800

    out_bytes, placement = _scale_panel_to_width(
        _png_bytes(orig_w, orig_h), target_width, orig_w, orig_h
    )

    assert _decode_size(out_bytes) == (800, 320)
    assert placement["targetHeight"] < placement["targetWidth"]


def test_placement_is_full_bleed_and_isotropic():
    """Placement has zero offset, scaled == target, and scaleX == scaleY."""
    orig_w, orig_h = 400, 600
    target_width = 800

    _, placement = _scale_panel_to_width(
        _png_bytes(orig_w, orig_h), target_width, orig_w, orig_h
    )

    assert placement["offsetX"] == 0
    assert placement["offsetY"] == 0
    assert placement["scaledWidth"] == placement["targetWidth"]
    assert placement["scaledHeight"] == placement["targetHeight"]

    scale_x = placement["scaledWidth"] / placement["origWidth"]
    scale_y = placement["scaledHeight"] / placement["origHeight"]
    assert abs(scale_x - scale_y) < 1e-3


def test_cleanup_drift_is_resized_to_native_aspect():
    """A cleaned panel at a drifted aspect is conformed to the native aspect."""
    orig_w, orig_h = 400, 600
    target_width = 800
    drifted = _png_bytes(512, 512)  # square — different aspect than 2:3

    out_bytes, _ = _scale_panel_to_width(drifted, target_width, orig_w, orig_h)

    # Output follows the ORIGINAL aspect, not the drifted square.
    assert _decode_size(out_bytes) == (800, 1200)


def test_unknown_dims_fall_back_to_ratio():
    """With unknown source dims, height comes from the fallback W/H ratio."""
    target_width = 800

    out_bytes, placement = _scale_panel_to_width(
        _png_bytes(400, 600), target_width, 0, 0, fallback_ratio=0.5
    )

    # ratio 0.5 (W/H) -> height = width / 0.5 = 1600
    assert _decode_size(out_bytes) == (800, 1600)
    assert placement["targetHeight"] == 1600


def test_height_clamped_to_max():
    """An extreme aspect cannot produce a height past the clamp."""
    orig_w, orig_h = 100, 5000  # very tall
    target_width = 800

    out_bytes, placement = _scale_panel_to_width(
        _png_bytes(orig_w, orig_h), target_width, orig_w, orig_h
    )

    _, out_h = _decode_size(out_bytes)
    assert out_h == _MAX_TARGET_HEIGHT
    assert placement["targetHeight"] == _MAX_TARGET_HEIGHT
