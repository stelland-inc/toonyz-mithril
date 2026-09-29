"""Tests for the shared VLM-questioning logic (`app/core/shot_intent.py`).

These moved here from `test_probe_vlm_accuracy.py` when the logic was lifted out of the
probe for WP5's evaluator to reuse. They belong with the module, not with either caller:
a parser that silently scored a legal answer as unparseable, or a subsampler that handed
two frame-count cells different clip coverage, would produce a confident wrong model pick
in the probe AND a wrong verdict in production.
"""

from __future__ import annotations

from app.core.shot_camera import VALID_CAMERA_MOVEMENTS, VALID_SHOT_TYPES
from app.core.shot_intent import (
    FIELDS,
    SHOT_LADDER,
    compare_to_intent,
    expected_from_label,
    parse_enum,
    parse_int,
    score_answer,
    shot_distance,
    subsample,
)


def test_ladder_is_a_subset_of_the_enum():
    """The ordered ladder is hand-maintained; the enum is the source of truth. If
    `shot_camera.py` renames a shot size, the near-miss metric must not silently stop
    matching it."""
    assert set(SHOT_LADDER) <= set(VALID_SHOT_TYPES)
    # Only the two non-size framings may sit off the ladder.
    assert set(VALID_SHOT_TYPES) - set(SHOT_LADDER) == {"over_shoulder", "pov"}


def test_parse_enum_accepts_the_bare_value_and_common_formattings():
    assert parse_enum("medium_close_up", VALID_SHOT_TYPES) == "medium_close_up"
    assert parse_enum("  Medium-Close-Up  ", VALID_SHOT_TYPES) == "medium_close_up"
    assert parse_enum("zoom in", VALID_CAMERA_MOVEMENTS) == "zoom_in"


def test_parse_enum_recovers_one_value_from_a_sentence():
    assert parse_enum("This is a wide shot.", VALID_SHOT_TYPES) == "wide"


def test_parse_enum_refuses_an_ambiguous_answer():
    """Two legal values named at once is not a prediction. Scoring it as either one
    would invent agreement that the model never claimed."""
    assert parse_enum("either close_up or wide", VALID_SHOT_TYPES) is None
    assert parse_enum("a cinematic establishing shot", VALID_SHOT_TYPES) is None


def test_parse_enum_prefers_the_longest_matching_value():
    """`a medium_wide shot` contains `medium`, `wide` and `medium_wide`. Treating that
    as a three-way ambiguity would throw away a perfectly clear answer."""
    assert parse_enum("a medium_wide shot", VALID_SHOT_TYPES) == "medium_wide"
    assert parse_enum("extreme close up", VALID_SHOT_TYPES) == "extreme_close_up"


def test_parse_int_pulls_the_count_out_of_a_sentence():
    assert parse_int("3") == 3
    assert parse_int("There are 2 people visible.") == 2
    assert parse_int("several") is None


def test_shot_distance_is_ladder_rungs_and_undefined_off_ladder():
    assert shot_distance("medium", "medium_wide") == 1
    assert shot_distance("close_up", "extreme_wide") == 5
    assert shot_distance("medium", "medium") == 0
    assert shot_distance("pov", "medium") is None


def test_subsample_is_stable_and_evenly_spaced():
    frames = [f"f{i}" for i in range(16)]
    assert subsample(frames, 16) == frames
    assert subsample(frames, 32) == frames  # never interpolates up
    assert subsample(frames, 1) == ["f8"]
    eight = subsample(frames, 8)
    assert len(eight) == 8
    assert eight[0] == "f0" and eight[-1] == "f15"


def test_subsample_keeps_cells_comparable():
    """Every frame count must be a subset of the frames the largest cell sees, or the
    frame-count comparison is confounded with different sample points."""
    frames = [f"f{i}" for i in range(16)]
    assert set(subsample(frames, 4)) <= set(subsample(frames, 16))
    assert set(subsample(frames, 8)) <= set(frames)


def test_field_registry_prompts_name_the_enum_they_are_parsed_against():
    """A closed-enum instruction that lists different values from the parser's `allowed`
    would score legal answers as unparseable."""
    for name, spec in FIELDS.items():
        if spec.kind != "enum":
            continue
        rendered = spec.prompt()
        assert spec.enum is not None, name
        for value in spec.enum:
            assert value in rendered, f"{name} prompt omits {value}"


def test_expected_reads_the_prose_label_not_a_spec_enum():
    label = {
        "opening_shot": "extreme_close_up",
        "closing_shot": "close_up",
        "primary_move": "dolly",
    }
    assert expected_from_label(label, [], "shot_type") == "extreme_close_up"
    assert expected_from_label(label, [], "camera_movement") == "dolly"


def test_expected_is_none_when_the_prose_named_no_move():
    """A clip whose prose never mentions the camera is unlabelled for that field. Scoring
    it as "static" would hand free agreement to any model that always guesses static —
    which is what the enums did, since the 5s clamp forces static on every short clip."""
    label = {"opening_shot": "close_up", "primary_move": None}
    assert expected_from_label(label, [], "camera_movement") is None


def test_expected_character_count_is_none_when_no_characters_recorded():
    """`shot_spec.py` design rule 3: absent intent is skipped, never scored as zero —
    otherwise every clip with an unrecorded cast becomes a guaranteed disagreement."""
    assert expected_from_label({}, [], "character_count") is None
    assert expected_from_label({}, ["AREL", "MIRA"], "character_count") == 2


def _fixed_predictor(answers: dict[str, str]):
    """A PredictFn that replies by which field's prompt it was handed."""

    def predict(frame_paths: list[str], prompt: str) -> str:
        for field, answer in answers.items():
            marker = FIELDS[field].prompt().split("\n")[1][:40]
            if marker in prompt:
                return answer
        return ""

    return predict


def test_compare_to_intent_marks_agreement_and_near_miss():
    label = {"opening_shot": "medium", "primary_move": "dolly"}
    results = compare_to_intent(
        ["f0.jpg"],
        label,
        ["AREL"],
        _fixed_predictor({
            "shot_type": "medium_wide",     # one rung off
            "camera_movement": "dolly",     # agrees
            "character_count": "1",         # agrees
        }),
    )
    by_field = {r.field: r for r in results}
    assert not by_field["shot_type"].agreed
    assert by_field["shot_type"].near_miss
    assert by_field["camera_movement"].agreed
    assert by_field["character_count"].agreed


def test_compare_to_intent_reports_unlabelled_rather_than_dropping_it():
    """An unlabelled field must be visible to the caller. Dropping it silently would let a
    verdict be computed over a denominator nobody could explain."""
    results = compare_to_intent(
        ["f0.jpg"],
        {"opening_shot": "close_up", "primary_move": None},
        [],
        _fixed_predictor({"shot_type": "close_up"}),
    )
    by_field = {r.field: r for r in results}
    assert by_field["shot_type"].agreed
    assert by_field["camera_movement"].unlabelled
    assert by_field["character_count"].unlabelled
    # Nothing was asked of the model for an unlabelled field.
    assert by_field["camera_movement"].raw == ""


def test_compare_to_intent_separates_unparseable_from_wrong():
    results = compare_to_intent(
        ["f0.jpg"],
        {"opening_shot": "close_up", "primary_move": "pan"},
        [],
        _fixed_predictor({
            "shot_type": "either close_up or wide",  # ambiguous -> unparseable
            "camera_movement": "tilt",               # parseable, wrong
        }),
    )
    by_field = {r.field: r for r in results}
    assert by_field["shot_type"].unparseable
    assert by_field["shot_type"].predicted is None
    assert not by_field["camera_movement"].unparseable
    assert not by_field["camera_movement"].agreed
    assert by_field["camera_movement"].predicted == "tilt"


# ── Two-stage clips (#893) ───────────────────────────────────────────────────
# 95% of labelled variant-A clips name two framings. The question asks for the shot size
# of the clip as a whole, so the answer is scored against the whole span it travels.

_ECU_TO_MS = {
    "opening_shot": "extreme_close_up",
    "closing_shot": "medium",
    "primary_move": "static",
    "is_multi_stage": True,
}


def test_two_stage_shot_size_agrees_anywhere_inside_the_span():
    for answer in ("extreme_close_up", "close_up", "medium_close_up", "medium"):
        agreed, near = score_answer("shot_type", answer, "extreme_close_up", _ECU_TO_MS)
        assert agreed and not near, answer


def test_two_stage_shot_size_one_rung_outside_the_span_is_a_near_miss():
    """The first observed case: ECU -> MS read as medium_wide. Not a disagreement."""
    agreed, near = score_answer("shot_type", "medium_wide", "extreme_close_up", _ECU_TO_MS)
    assert not agreed and near


def test_two_stage_shot_size_far_outside_the_span_still_disagrees():
    agreed, near = score_answer("shot_type", "extreme_wide", "extreme_close_up", _ECU_TO_MS)
    assert not agreed and not near


def test_two_stage_span_works_when_the_clip_pushes_in():
    push_in = {"opening_shot": "wide", "closing_shot": "close_up", "primary_move": "dolly"}
    assert score_answer("shot_type", "medium", "wide", push_in) == (True, False)
    assert score_answer("shot_type", "extreme_close_up", "wide", push_in) == (False, True)


def test_single_stage_scoring_is_unchanged():
    single = {"opening_shot": "medium", "closing_shot": None}
    assert score_answer("shot_type", "medium", "medium", single) == (True, False)
    assert score_answer("shot_type", "medium_wide", "medium", single) == (False, True)
    assert score_answer("shot_type", "wide", "medium", single) == (False, False)


def test_two_stage_off_ladder_framing_falls_back_to_the_opening():
    """`over_shoulder` has no rung, so there is no span to widen to."""
    label = {"opening_shot": "over_shoulder", "closing_shot": "close_up"}
    assert score_answer("shot_type", "over_shoulder", "over_shoulder", label) == (True, False)
    assert score_answer("shot_type", "close_up", "over_shoulder", label) == (False, False)


def test_two_held_framings_leave_camera_movement_unscored():
    """ECU fixed ... MS fixed is a cut. A cut is not a camera move, and over sampled frames
    it reads as a zoom — scoring it only manufactures false positives."""
    assert expected_from_label(_ECU_TO_MS, [], "camera_movement") is None


def test_a_two_stage_clip_that_moves_is_still_scored_for_movement():
    label = {**_ECU_TO_MS, "primary_move": "dolly"}
    assert expected_from_label(label, [], "camera_movement") == "dolly"


def test_single_stage_static_is_still_scored():
    assert expected_from_label(
        {"opening_shot": "medium", "closing_shot": None, "primary_move": "static"},
        [], "camera_movement",
    ) == "static"


def test_compare_to_intent_carries_the_closing_framing_for_two_stage():
    results = compare_to_intent(
        ["f0.jpg"], _ECU_TO_MS, [], _fixed_predictor({"shot_type": "extreme_wide"})
    )
    shot = {r.field: r for r in results}["shot_type"]
    assert shot.expected == "extreme_close_up"
    assert shot.expected_closing == "medium"


def test_first_observed_case_now_passes():
    """#893's first case, `ef076e8f…`: ECU fixed -> MS fixed, one character. The VLM read
    medium_wide / zoom_in / 1 and the old rule flagged 2 of 3 fields."""
    from app.core.intent_verdict import build_verdict

    results = compare_to_intent(
        ["f0.jpg"],
        _ECU_TO_MS,
        ["C_HAN_GYEO_WOOL_PRESENT"],
        _fixed_predictor({
            "shot_type": "medium_wide",
            "camera_movement": "zoom_in",
            "character_count": "1",
        }),
    )
    verdict = build_verdict(results)
    assert verdict.verdict == "pass"
    assert [c.field for c in verdict.near_misses] == ["shot_type"]
    assert verdict.unlabelled == ["camera_movement"]
