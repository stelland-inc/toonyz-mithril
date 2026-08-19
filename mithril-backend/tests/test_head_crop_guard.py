"""Tests for the character-sheet head-crop silhouette guard.

The guard is the only thing standing between an unverified image-to-image edit and a finished
character sheet, so its two thresholds are pinned here: it must accept an edit that left the
silhouette alone, and reject one that ate part of it.
"""

import io

import pytest
from PIL import Image

from app.core.head_crop_guard import SURVIVAL_RATIO, check_silhouette_intact

PAGE = (169, 169, 169)
SHEET = (400, 300)
SIL_BOX = (170, 40, 230, 260)   # a silhouette-shaped black blob, ~11% of the sheet


def _sheet(sil_box: tuple[int, int, int, int] | None = SIL_BOX, extra_black=()) -> bytes:
    img = Image.new("RGB", SHEET, PAGE)
    if sil_box:
        img.paste((0, 0, 0), sil_box)
    for box in extra_black:
        img.paste((0, 0, 0), box)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_accepts_untouched_silhouette():
    sheet = _sheet()
    verdict = check_silhouette_intact(sheet, sheet)
    assert verdict.ok
    assert verdict.ratio == pytest.approx(1.0)


def test_rejects_decapitated_silhouette():
    """Removing the top of the blob is exactly the regression this guard exists for."""
    before = _sheet()
    after = _sheet(sil_box=(170, 100, 230, 260))   # top 60px of 220 gone — a ~27% loss
    verdict = check_silhouette_intact(before, after)
    assert not verdict.ok
    assert verdict.ratio < SURVIVAL_RATIO
    assert "lost" in verdict.reason


def test_ignores_black_removed_elsewhere():
    """The repair legitimately deletes dark hair from eleven body panels.

    A sheet-wide black-pixel count would fail here; scoping to the silhouette's own box is the
    whole reason the guard localises first.
    """
    hair = [(20, 20, 60, 60), (80, 20, 120, 60), (20, 200, 60, 240)]
    before = _sheet(extra_black=hair)
    after = _sheet()   # every hair blob gone, silhouette untouched
    verdict = check_silhouette_intact(before, after)
    assert verdict.ok


def test_rejects_resized_output():
    before = _sheet()
    img = Image.open(io.BytesIO(before)).resize((200, 150))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    verdict = check_silhouette_intact(before, buf.getvalue())
    assert not verdict.ok
    assert "size changed" in verdict.reason


def test_passes_when_no_silhouette_to_protect():
    """Object sheets have no silhouette panel. The guard must not veto what it cannot see."""
    blank = _sheet(sil_box=None)
    verdict = check_silhouette_intact(blank, blank)
    assert verdict.ok
    assert "nothing to protect" in verdict.reason


def test_ignores_small_black_specks():
    """Label text is black too — a few glyphs must not be mistaken for the silhouette."""
    specks = [(10, 10, 14, 16), (16, 10, 20, 16), (22, 10, 26, 16)]
    before = _sheet(sil_box=None, extra_black=specks)
    after = _sheet(sil_box=None)
    verdict = check_silhouette_intact(before, after)
    assert verdict.ok
    assert "nothing to protect" in verdict.reason
