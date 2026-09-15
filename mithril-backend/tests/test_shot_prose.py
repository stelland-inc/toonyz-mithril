"""#875 (WP3) — the prose parser that supplies ground-truth shot labels.

Fixtures are taken from the part_1 corpus that motivated the module (degree notation and
all), so a regression here is a regression against real renders rather than against prose
invented to fit the parser.
"""

import pytest

from app.core.shot_camera import VALID_CAMERA_MOVEMENTS, VALID_SHOT_TYPES
from app.core.shot_prose import parse_shot_prose, shot_from_angle


def test_two_stage_clip_reports_both_framings():
    g = parse_shot_prose(
        "ECU (14°) fixed on a small, pale hand resting on dark fabric, completely still, a "
        "micro shot. The camera then performs a very slow pull-out to a CU (28°), revealing "
        "the context of the scene."
    )
    assert g.opening_shot == "extreme_close_up"
    assert g.closing_shot == "close_up"
    assert g.is_multi_stage
    assert g.primary_move == "dolly"
    assert g.angles_deg == [14.0, 28.0]


def test_holding_clip_has_no_closing_shot():
    g = parse_shot_prose(
        "ECU (16°) fixed on the screen, showing shimmering abstract pixels. The camera holds "
        "as a distorted face briefly resolves."
    )
    assert g.opening_shot == "extreme_close_up"
    assert g.closing_shot is None
    assert not g.is_multi_stage
    assert g.primary_move == "static"


def test_angle_overrides_a_mislabelled_token():
    """`direction_analysis.py:339` fixes the ladder, so a "CU" written at 15° is an ECU. The
    angle is mandated and numeric; the token is the model's own prose."""
    g = parse_shot_prose("CU (15°) on the blade, held.")
    assert g.opening_shot == "extreme_close_up"
    assert g.angle_token_mismatch


def test_token_is_used_when_the_angle_is_missing():
    g = parse_shot_prose("A medium close-up on her face, held throughout.")
    assert g.opening_shot == "medium_close_up"
    assert g.angles_deg == []
    assert not g.angle_token_mismatch


def test_television_static_is_not_a_locked_off_camera():
    """The reason `static` is kept out of the move patterns: clip 9 of the corpus reads
    "dissolves into swirling static", which is picture noise, not camera behaviour."""
    g = parse_shot_prose(
        "The screen dissolves into swirling static, a large, chaotic visual effect, then the "
        "signal drops entirely."
    )
    assert g.camera_moves == []
    assert g.primary_move is None
    assert not g.has_label


def test_multiple_moves_keep_document_order():
    g = parse_shot_prose(
        "ECU (15°) orbit camera moves slowly around fingers gently stroking dark hair. The "
        "camera then tilts up slightly to a CU (25°)."
    )
    assert g.camera_moves == ["tracking", "tilt"]
    assert g.primary_move == "tracking"


def test_sanitized_narrative_action_yields_no_label():
    """#633 strips camera language from `narrativeAction`, so it must come back unlabelled
    rather than defaulting to something scorable."""
    g = parse_shot_prose("The figure smirks while looking at a screen, then calmly speaks.")
    assert not g.has_label
    assert g.opening_shot is None
    assert g.camera_moves == []


def test_overlapping_shot_tokens_do_not_invent_a_shot_change():
    g = parse_shot_prose("A medium close-up on her face, held throughout.")
    assert g.opening_shot == "medium_close_up"
    assert g.closing_shot is None


def test_repeated_opening_framing_is_not_a_closing_framing():
    g = parse_shot_prose("ECU (12°) on the hand. Later, another ECU (12°) on the blade.")
    assert g.opening_shot == "extreme_close_up"
    assert g.closing_shot is None


@pytest.mark.parametrize(
    "degrees,expected",
    [
        (8.0, "extreme_close_up"),
        (17.9, "extreme_close_up"),
        (18.0, "close_up"),
        (28.0, "close_up"),
        (29.0, "medium"),
        (47.0, "wide"),          # the prompt's "LS" band
        (84.0, "extreme_wide"),  # the prompt's "WS" band
        (107.0, "extreme_wide"),
    ],
)
def test_angle_ladder_matches_the_prompt(degrees, expected):
    assert shot_from_angle(degrees) == expected


@pytest.mark.parametrize("text", ["", None, "   "])
def test_empty_prose_is_unlabelled(text):
    assert not parse_shot_prose(text).has_label


def test_labels_stay_inside_the_shot_camera_enums():
    """A parsed label is compared directly against `select_shot_and_camera` output, so both
    sides have to speak the same vocabulary."""
    g = parse_shot_prose("WS (90°) establishing the hall, then a handheld push-in to (50°).")
    assert g.opening_shot in VALID_SHOT_TYPES
    assert g.closing_shot in VALID_SHOT_TYPES
    assert all(m in VALID_CAMERA_MOVEMENTS for m in g.camera_moves)
