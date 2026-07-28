"""Tests for #677 B5a — openQuestionCount / spoilerScore scene telemetry.

The load-bearing property is that the flag-off path is byte-identical to what ships
today: same schema object, same prompt string. Everything else here guards the parse
clamps and the absent-vs-zero distinction the Gate 4 judge depends on.
"""

from app.prompts.story_adaptation import (
    STORY_ADAPTATION_SCHEMA,
    _build_prompt,
    build_story_adaptation_schema,
)
from app.workers.handlers.story_adaptation_generation import (
    _parse_open_question_count,
    _parse_spoiler_score,
    _to_camel_case_result,
)

_SOURCE = "민준은 검을 놓았다. 편지가 도착했다."


def _scene_props(schema: dict) -> dict:
    return schema["properties"]["adapted_scenes"]["items"]["properties"]


# --- schema ---------------------------------------------------------------


def test_flag_off_returns_the_shipped_schema_object_unchanged() -> None:
    assert build_story_adaptation_schema(False) is STORY_ADAPTATION_SCHEMA
    assert build_story_adaptation_schema() is STORY_ADAPTATION_SCHEMA


def test_flag_on_adds_both_scene_properties() -> None:
    props = _scene_props(build_story_adaptation_schema(True))
    assert props["open_question_count"] == {"type": "INTEGER"}
    assert props["spoiler_score"] == {"type": "NUMBER"}


def test_flag_on_does_not_mutate_the_base_schema() -> None:
    build_story_adaptation_schema(True)
    base_props = _scene_props(STORY_ADAPTATION_SCHEMA)
    assert "open_question_count" not in base_props
    assert "spoiler_score" not in base_props


def test_new_fields_are_not_required() -> None:
    items = build_story_adaptation_schema(True)["properties"]["adapted_scenes"]["items"]
    assert "open_question_count" not in items["required"]
    assert "spoiler_score" not in items["required"]


def test_flag_on_preserves_every_existing_scene_property() -> None:
    base = _scene_props(STORY_ADAPTATION_SCHEMA)
    on = _scene_props(build_story_adaptation_schema(True))
    assert set(base).issubset(set(on))
    assert all(on[k] == v for k, v in base.items())


# --- prompt ---------------------------------------------------------------


def test_flag_off_prompt_is_unchanged_and_never_mentions_the_fields() -> None:
    for mode in ("animation", "trailer"):
        off = _build_prompt(_SOURCE, "", "5분", "", adaptation_mode=mode)
        default = _build_prompt(_SOURCE, "", "5분", "", adaptation_mode=mode,
                                open_question_fields_enabled=False)
        assert off == default
        assert "openQuestionCount" not in off
        assert "spoilerScore" not in off


def test_flag_on_injects_the_block_in_both_modes() -> None:
    for mode in ("animation", "trailer"):
        on = _build_prompt(_SOURCE, "", "5분", "", adaptation_mode=mode,
                           open_question_fields_enabled=True)
        assert "openQuestionCount" in on
        assert "spoilerScore" in on
        # Measurement-only framing: the model must not adapt differently to move them.
        assert "관찰용 지표" in on


# --- parsing --------------------------------------------------------------


def test_open_question_count_clamps_and_survives_junk() -> None:
    assert _parse_open_question_count(3) == 3
    assert _parse_open_question_count("4") == 4
    assert _parse_open_question_count(-2) == 0
    assert _parse_open_question_count(None) is None
    assert _parse_open_question_count("many") is None


def test_spoiler_score_clamps_into_unit_range() -> None:
    assert _parse_spoiler_score(0.4) == 0.4
    assert _parse_spoiler_score(1.7) == 1.0
    assert _parse_spoiler_score(-0.3) == 0.0
    assert _parse_spoiler_score(None) is None
    assert _parse_spoiler_score("high") is None


def test_absent_stays_none_and_zero_stays_zero() -> None:
    """The judge and the A/B both need 'not measured' to differ from a real 0."""
    raw = {"adapted_scenes": [
        {"scene_title": "a", "clips": []},
        {"scene_title": "b", "open_question_count": 0, "spoiler_score": 0.0, "clips": []},
    ]}
    scenes = _to_camel_case_result(raw)["adaptedScenes"]
    assert scenes[0]["openQuestionCount"] is None
    assert scenes[0]["spoilerScore"] is None
    assert scenes[1]["openQuestionCount"] == 0
    assert scenes[1]["spoilerScore"] == 0.0


def test_mapped_values_are_clamped_end_to_end() -> None:
    raw = {"adapted_scenes": [
        {"scene_title": "a", "open_question_count": -5, "spoiler_score": 2.5, "clips": []},
    ]}
    scene = _to_camel_case_result(raw)["adaptedScenes"][0]
    assert scene["openQuestionCount"] == 0
    assert scene["spoilerScore"] == 1.0
