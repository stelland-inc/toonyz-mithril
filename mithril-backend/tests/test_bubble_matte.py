"""Deterministic pytest for the local bubble alpha-matte builder.

PIL-only, CPU-only, no network and no API calls. Builds SYNTHETIC bubble crops
in memory and asserts the matte behaviour that issue #342 hardened:

  * a dashed-outline bubble on a busy (dark-clutter) background still produces a
    matte that covers the disk interior+ring but does NOT leak out into the
    surrounding art (the morphological-close fix),
  * a solid-outline bubble is a regression guard for the same coverage band,
  * a dark / no-bright-interior crop returns None so the caller keeps its
    opaque rectangular crop (the fallback contract).

Coverage assertions are tolerant BANDS, not exact floats: kernel tuning may
shift the numbers slightly, and the intent (no leak into the corners, but more
than just the text) is what we pin. The issue measured ~0.446 (dashed) and
~0.417 (solid).

Run: python -m pytest tests/test_bubble_matte.py -v   (from mithril-backend/)
"""

import math
import os
import sys

from PIL import Image, ImageDraw

# Match the existing manual script's import style: add the backend root to the
# path and import the handler's private matte builder directly.
_BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _BACKEND_ROOT)

from app.workers.handlers.webtoon_bubble_detect_generation import (  # noqa: E402
    _build_bubble_matte,
)

# Synthetic crop geometry. A generous disk centred in the crop, leaving margin
# for background art (and corner clutter) outside the bubble.
_W = _H = 160
_CX = _CY = 80
_R = 55


def _busy_background() -> Image.Image:
    """Light crop with hard dark clutter outside the bubble ring.

    The corners hold solid black blocks and the top edge has dark hatching, so a
    matte that leaks past the ring would pick up these regions — exactly the
    irregular-bubble failure the close-fix prevents.
    """
    img = Image.new("RGB", (_W, _H), (235, 235, 235))
    d = ImageDraw.Draw(img)
    for x0, y0, x1, y1 in (
        (0, 0, 40, 40),
        (120, 0, _W, 45),
        (0, 120, 45, _H),
        (118, 120, _W, _H),
    ):
        d.rectangle([x0, y0, x1, y1], fill=(20, 20, 20))
    for i in range(0, _W, 20):
        d.line([(i, 0), (i, 12)], fill=(30, 30, 30), width=3)
    return img


def _solid_bubble() -> Image.Image:
    """Bright disk with a continuous dark outline + text, on busy background."""
    img = _busy_background()
    d = ImageDraw.Draw(img)
    d.ellipse(
        [_CX - _R, _CY - _R, _CX + _R, _CY + _R],
        fill=(255, 255, 255),
        outline=(0, 0, 0),
        width=4,
    )
    d.text((_CX - 20, _CY - 6), "HELLO", fill=(0, 0, 0))
    return img


def _dashed_bubble() -> Image.Image:
    """Bright disk with a DASHED dark outline (gaps in the ring), busy background.

    The gaps are the hard case: a naive flood-fill leaks through them into the
    surrounding art. The morphological CLOSE bridges the dashes into a barrier.
    """
    img = _busy_background()
    d = ImageDraw.Draw(img)
    d.ellipse([_CX - _R, _CY - _R, _CX + _R, _CY + _R], fill=(255, 255, 255))
    n = 48
    for i in range(n):
        if i % 2 == 0:
            continue  # leave gaps -> dashed outline
        a0 = 2 * math.pi * i / n
        a1 = a0 + 2 * math.pi / n
        d.arc(
            [_CX - _R, _CY - _R, _CX + _R, _CY + _R],
            math.degrees(a0),
            math.degrees(a1),
            fill=(0, 0, 0),
            width=4,
        )
    d.text((_CX - 20, _CY - 6), "HELLO", fill=(0, 0, 0))
    return img


def _dark_crop() -> Image.Image:
    """Degenerate crop with no bright interior (dark / screentoned bubble).

    The matte builder finds no valid bright seed and must return None so the
    caller keeps the opaque rectangular crop.
    """
    img = Image.new("RGB", (_W, _H), (40, 40, 40))
    d = ImageDraw.Draw(img)
    d.ellipse(
        [_CX - _R, _CY - _R, _CX + _R, _CY + _R],
        outline=(90, 90, 90),
        width=4,
    )
    return img


def _coverage(mask: Image.Image) -> float:
    """Fraction of the mask that is fully kept (value 255)."""
    return mask.histogram()[255] / float(mask.size[0] * mask.size[1])


def _corner_values(mask: Image.Image) -> list[int]:
    """The four crop-corner mask values — must stay 0 (background, not kept)."""
    w, h = mask.size
    return [mask.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]


def _assert_bubble_matte(mask, label: str) -> None:
    """Shared assertions for a well-formed bubble matte (no leak, sane coverage)."""
    assert mask is not None, f"{label}: expected a matte, got None (opaque fallback)"

    cov = _coverage(mask)
    # Floor: clearly more than just the text glyphs (the failure mode flash gives).
    assert cov > 0.2, f"{label}: coverage {cov:.3f} too low — matte barely filled"
    # Ceiling: well below "whole crop". A leak into the surrounding art would
    # push coverage toward 1.0; the disk + ring is only a fraction of the crop.
    assert cov < 0.7, f"{label}: coverage {cov:.3f} too high — matte leaked into art"

    # No-leak intent, pinned directly: the four background corners are NOT kept.
    corners = _corner_values(mask)
    assert corners == [0, 0, 0, 0], (
        f"{label}: background corner(s) leaked into matte: {corners}"
    )


def test_dashed_bubble_on_busy_background_no_leak():
    """Dashed outline + dark clutter: matte fills the disk but never the corners.

    This is the core regression for the morphological-close fix (issue measured
    ~0.446 coverage). We assert a tolerant band and explicit clean corners
    rather than a brittle exact float.
    """
    mask = _build_bubble_matte(_dashed_bubble().convert("RGBA"))
    _assert_bubble_matte(mask, "dashed")


def test_solid_bubble_regression_no_leak():
    """Solid outline regression guard (issue measured ~0.417 coverage)."""
    mask = _build_bubble_matte(_solid_bubble().convert("RGBA"))
    _assert_bubble_matte(mask, "solid")


def test_dark_crop_returns_none_opaque_fallback():
    """No bright interior -> None, preserving the opaque rectangular-crop contract."""
    mask = _build_bubble_matte(_dark_crop().convert("RGBA"))
    assert mask is None, "dark crop should yield None (opaque fallback), got a matte"
