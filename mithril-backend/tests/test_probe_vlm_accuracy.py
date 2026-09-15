"""Tests for the pure half of #875's accuracy probe.

The probe itself needs a GPU and a pair set, so it cannot run in CI. Everything that
decides whether its numbers *mean* anything — answer parsing, framing-ladder adjacency,
frame subsampling, the paired significance test — is pure, and that is what is covered
here. A parser that silently scored a legal answer as unparseable, or a subsampler that
handed two frame-count cells different clip coverage, would produce a confident wrong
model pick, which is the failure #870 exists to prevent one level up.
"""

from __future__ import annotations

from scripts.probe_vlm_accuracy import (
    _SHOT_LADDER,
    _binomial_two_sided,
    _expected,
    _parse_enum,
    _parse_int,
    _shot_distance,
    _subsample,
)

from app.core.shot_camera import VALID_CAMERA_MOVEMENTS, VALID_SHOT_TYPES


def test_ladder_is_a_subset_of_the_enum():
    """The ordered ladder is hand-maintained; the enum is the source of truth. If
    `shot_camera.py` renames a shot size, the near-miss metric must not silently stop
    matching it."""
    assert set(_SHOT_LADDER) <= set(VALID_SHOT_TYPES)
    # Only the two non-size framings may sit off the ladder.
    assert set(VALID_SHOT_TYPES) - set(_SHOT_LADDER) == {"over_shoulder", "pov"}


def test_parse_enum_accepts_the_bare_value_and_common_formattings():
    assert _parse_enum("medium_close_up", VALID_SHOT_TYPES) == "medium_close_up"
    assert _parse_enum("  Medium-Close-Up  ", VALID_SHOT_TYPES) == "medium_close_up"
    assert _parse_enum("zoom in", VALID_CAMERA_MOVEMENTS) == "zoom_in"


def test_parse_enum_recovers_one_value_from_a_sentence():
    assert _parse_enum("This is a wide shot.", VALID_SHOT_TYPES) == "wide"


def test_parse_enum_refuses_an_ambiguous_answer():
    """Two legal values named at once is not a prediction. Scoring it as either one
    would invent agreement that the model never claimed."""
    assert _parse_enum("either close_up or wide", VALID_SHOT_TYPES) is None
    assert _parse_enum("a cinematic establishing shot", VALID_SHOT_TYPES) is None


def test_parse_int_pulls_the_count_out_of_a_sentence():
    assert _parse_int("3") == 3
    assert _parse_int("There are 2 people visible.") == 2
    assert _parse_int("several") is None


def test_shot_distance_is_ladder_rungs_and_undefined_off_ladder():
    assert _shot_distance("medium", "medium_wide") == 1
    assert _shot_distance("close_up", "extreme_wide") == 5
    assert _shot_distance("medium", "medium") == 0
    assert _shot_distance("pov", "medium") is None


def test_subsample_is_stable_and_evenly_spaced():
    frames = [f"f{i}" for i in range(16)]
    assert _subsample(frames, 16) == frames
    assert _subsample(frames, 32) == frames  # never interpolates up
    assert _subsample(frames, 1) == ["f8"]
    eight = _subsample(frames, 8)
    assert len(eight) == 8
    assert eight[0] == "f0" and eight[-1] == "f15"


def test_subsample_keeps_cells_comparable():
    """Every frame count must be a subset of the frames the largest cell sees, or the
    frame-count comparison is confounded with different sample points."""
    frames = [f"f{i}" for i in range(16)]
    assert set(_subsample(frames, 4)) <= set(_subsample(frames, 16))
    assert set(_subsample(frames, 8)) <= set(frames)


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


def test_parse_enum_prefers_the_longest_matching_value():
    """`a medium_wide shot` contains `medium`, `wide` and `medium_wide`. Treating that
    as a three-way ambiguity would throw away a perfectly clear answer."""
    assert _parse_enum("a medium_wide shot", VALID_SHOT_TYPES) == "medium_wide"
    assert _parse_enum("extreme close up", VALID_SHOT_TYPES) == "extreme_close_up"
