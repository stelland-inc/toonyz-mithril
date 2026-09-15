"""Tests for the probe-only half of #875's accuracy probe.

The probe needs a GPU and a pair set, so it cannot run in CI. What is pure and testable
splits in two: the shared VLM-questioning logic moved to `app/core/shot_intent.py` when
WP5's evaluator needed it (covered by `test_shot_intent.py`), and what stays here — the
manifest wiring and the paired significance test, which only the probe has.
"""

from __future__ import annotations

from scripts.probe_vlm_accuracy import _binomial_two_sided, _expected


def test_expected_character_count_is_none_when_no_characters_recorded():
    """`shot_spec.py` design rule 3: absent intent is skipped, never scored as zero —
    otherwise every clip with an unrecorded cast becomes a guaranteed disagreement."""
    assert _expected({"spec": {"characters": []}}, "character_count") is None
    assert _expected({"spec": {"characters": ["AREL", "MIRA"]}}, "character_count") == 2


def test_expected_reads_the_prose_label_not_the_spec_enums():
    """The `spec` enums are `select_shot_and_camera`'s instruction to the storyboard model,
    which the model overrides — and its override is what the video prompt is built from. The
    label has to be the prose, or the probe measures that override instead of the VLM."""
    pair = {
        "spec": {"shot_type": "wide", "camera_movement": "static"},
        "prose_label": {
            "opening_shot": "extreme_close_up",
            "closing_shot": "close_up",
            "primary_move": "dolly",
        },
    }
    assert _expected(pair, "shot_type") == "extreme_close_up"
    assert _expected(pair, "camera_movement") == "dolly"


def test_expected_is_none_when_the_prose_named_no_move():
    """A clip whose prose never mentions the camera is unlabelled for that field. Scoring it
    as "static" would hand free agreement to any model that always guesses static — which is
    exactly what the enums did, since the 5s clamp forces static on every short clip."""
    pair = {
        "spec": {"shot_type": "wide", "camera_movement": "static"},
        "prose_label": {"opening_shot": "close_up", "primary_move": None},
    }
    assert _expected(pair, "shot_type") == "close_up"
    assert _expected(pair, "camera_movement") is None


def test_binomial_is_none_without_discordant_pairs():
    assert _binomial_two_sided(0, 0) is None


def test_binomial_does_not_separate_a_small_lopsided_split():
    """Five discordant pairs all one way is the best case a tiny set can produce, and it
    still does not clear 0.05. This is why the report prints discordant counts."""
    assert _binomial_two_sided(5, 0) > 0.05


def test_binomial_separates_a_clear_split():
    assert _binomial_two_sided(12, 1) < 0.05
    assert _binomial_two_sided(1, 12) == _binomial_two_sided(12, 1)
