"""Deterministic pytest for webtoon reframe placement consistency.

PIL-only, CPU-only, no network and no API calls. Pins the "contain-in-portrait"
reframe: `_contain_panel_in_portrait_frame` fits the cleaned panel inside a uniform
portrait frame (target column width × portrait height) on a solid white background,
preserving the panel's native aspect (no crop, no stretch) and centering it. The
placement records the centered offset and contained art size so bubble crops map
back consistently downstream.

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
    _compute_target_height,
    _contain_panel_in_portrait_frame,
)

# Default portrait ratio (3:4) used across the suite.
_RATIO = 0.75


def _png_bytes(width: int, height: int, color=(128, 64, 200)) -> bytes:
    """Build a solid-color PNG of the given dimensions."""
    img = Image.new("RGB", (width, height), color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _decode_size(image_bytes: bytes) -> tuple[int, int]:
    with Image.open(BytesIO(image_bytes)) as img:
        return img.size


def _pixel(image_bytes: bytes, x: int, y: int):
    with Image.open(BytesIO(image_bytes)) as img:
        return img.convert("RGB").getpixel((x, y))


def test_output_is_always_the_portrait_frame():
    """Every panel — portrait, landscape, or square — fills the same frame size."""
    target_width = 800
    expected = (target_width, _compute_target_height(target_width, _RATIO))  # (800, 1067)

    for w, h in [(400, 600), (1000, 400), (512, 512)]:
        out_bytes, placement = _contain_panel_in_portrait_frame(
            _png_bytes(w, h), target_width, _RATIO, w, h
        )
        assert _decode_size(out_bytes) == expected
        assert placement["targetWidth"] == expected[0]
        assert placement["targetHeight"] == expected[1]
        # Frame is portrait (taller than wide).
        assert placement["targetHeight"] > placement["targetWidth"]


def test_landscape_is_contained_with_vertical_white_margin():
    """A wide source fits to width and is centered with white top/bottom bars."""
    orig_w, orig_h = 1000, 400  # landscape 2.5:1
    target_width = 800
    target_height = _compute_target_height(target_width, _RATIO)  # 1067

    out_bytes, placement = _contain_panel_in_portrait_frame(
        _png_bytes(orig_w, orig_h), target_width, _RATIO, orig_w, orig_h
    )

    # contain scale = min(800/1000, 1067/400) = 0.8 -> art 800x320, centered.
    assert placement["scaledWidth"] == 800
    assert placement["scaledHeight"] == 320
    assert placement["offsetX"] == 0
    assert placement["offsetY"] == (target_height - 320) // 2

    # Top margin is white; the centered band is the panel color.
    assert _pixel(out_bytes, 400, 10) == (255, 255, 255)
    assert _pixel(out_bytes, 400, target_height // 2) == (128, 64, 200)


def test_tall_panel_is_contained_with_horizontal_white_margin():
    """A very tall source fits to height and is centered with white side bars."""
    orig_w, orig_h = 400, 1000
    target_width = 800
    target_height = _compute_target_height(target_width, _RATIO)  # 1067

    out_bytes, placement = _contain_panel_in_portrait_frame(
        _png_bytes(orig_w, orig_h), target_width, _RATIO, orig_w, orig_h
    )

    # contain scale = min(800/400, 1067/1000) = 1.067 -> binding on height.
    assert placement["scaledHeight"] == target_height
    assert placement["scaledWidth"] < target_width
    assert placement["offsetY"] == 0
    assert placement["offsetX"] > 0

    # Left margin is white; the centered band is the panel color.
    assert _pixel(out_bytes, 5, target_height // 2) == (255, 255, 255)
    assert _pixel(out_bytes, target_width // 2, target_height // 2) == (128, 64, 200)


def test_aspect_is_preserved_no_stretch():
    """Contained art keeps the source aspect ratio (scaleX == scaleY)."""
    orig_w, orig_h = 1000, 400
    target_width = 800

    _, placement = _contain_panel_in_portrait_frame(
        _png_bytes(orig_w, orig_h), target_width, _RATIO, orig_w, orig_h
    )

    scale_x = placement["scaledWidth"] / placement["origWidth"]
    scale_y = placement["scaledHeight"] / placement["origHeight"]
    assert abs(scale_x - scale_y) < 1e-2


def test_landscape_ratio_is_forced_to_portrait():
    """A misconfigured landscape ratio is capped so the frame stays portrait."""
    target_width = 800

    out_bytes, placement = _contain_panel_in_portrait_frame(
        _png_bytes(1000, 400), target_width, 2.0, 1000, 400
    )

    # ratio capped at 1.0 -> square frame (height == width), never landscape.
    assert placement["targetHeight"] >= placement["targetWidth"]
    assert _decode_size(out_bytes) == (target_width, target_width)


def test_unknown_dims_fall_back_to_cleaned_panel_dims():
    """With unknown source dims, the art size is derived from the cleaned panel."""
    target_width = 800
    target_height = _compute_target_height(target_width, _RATIO)

    # Cleaned panel is landscape 1000x400; orig dims unknown (0, 0).
    out_bytes, placement = _contain_panel_in_portrait_frame(
        _png_bytes(1000, 400), target_width, _RATIO, 0, 0
    )

    assert _decode_size(out_bytes) == (target_width, target_height)
    # Contained at the cleaned panel's own aspect.
    assert placement["scaledWidth"] == 800
    assert placement["scaledHeight"] == 320
    assert placement["origWidth"] == 0
    assert placement["origHeight"] == 0


def test_frame_height_clamped_to_max():
    """An extreme target width cannot push the frame height past the clamp."""
    target_width = 8000  # ratio 0.75 -> 10667, clamped to _MAX_TARGET_HEIGHT

    _, placement = _contain_panel_in_portrait_frame(
        _png_bytes(400, 600), target_width, _RATIO, 400, 600
    )

    assert placement["targetHeight"] == _MAX_TARGET_HEIGHT
