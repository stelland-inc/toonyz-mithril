"""Tests for #942 — scene time_frame / time_label schema, prompt rules, and parsing."""

from app.prompts.story_adaptation import (
    ACTIVE_STORY_ADAPTATION_PROMPT,
    STORY_ADAPTATION_SCHEMA,
    TIME_FRAME_VALUES,
)
from app.workers.handlers.story_adaptation_generation import (
    _parse_time_frame,
    _parse_time_label,
)

_SCENE_PROPS = STORY_ADAPTATION_SCHEMA["properties"]["adapted_scenes"]["items"]


def _render(mode: str) -> str:
    return ACTIVE_STORY_ADAPTATION_PROMPT.render(
        source_text="원문", genre_hint="", target_duration="30s",
        custom_instruction="", adaptation_mode=mode,
    )


def test_schema_has_optional_time_fields() -> None:
    props = _SCENE_PROPS["properties"]
    assert props["time_frame"]["enum"] == TIME_FRAME_VALUES
    assert props["time_label"] == {"type": "STRING"}
    assert "time_frame" not in _SCENE_PROPS["required"]
    assert "time_label" not in _SCENE_PROPS["required"]


def test_future_is_a_valid_time_frame() -> None:
    assert {"present", "earlier", "flashback", "dream", "future", "imagined"} == set(TIME_FRAME_VALUES)


def test_parse_time_frame_keeps_known_values_and_never_defaults() -> None:
    assert _parse_time_frame("earlier") == "earlier"
    assert _parse_time_frame("present") == "present"
    assert _parse_time_frame(None) is None
    assert _parse_time_frame("") is None
    assert _parse_time_frame("someday") is None
    assert _parse_time_frame(3) is None


def test_parse_time_label_trims_and_absent_stays_none() -> None:
    assert _parse_time_label("  5개월 전 ") == "5개월 전"
    assert _parse_time_label("") is None
    assert _parse_time_label("   ") is None
    assert _parse_time_label(None) is None
    assert _parse_time_label(5) is None


def test_both_modes_ask_for_time_markers_and_keep_source_time_cards() -> None:
    for mode in ("animation", "trailer"):
        text = _render(mode)
        assert "timeFrame" in text and "timeLabel" in text
        assert "N개월 전" in text


def test_only_animation_requires_rewind_after_moved_hook() -> None:
    assert "오프닝 훅 전치 직후 되감기" in _render("animation")
    assert "오프닝 훅 전치 직후 되감기" not in _render("trailer")


def test_rewind_rule_never_suggests_an_invented_time() -> None:
    from app.prompts.story_adaptation import _TIME_FRAME_REWIND_RULE

    # "그 전날" asserts "the day before"; with nothing in the source it is a guess.
    assert "그 전날" not in _TIME_FRAME_REWIND_RULE
    assert '"그 전", "이전"' in _TIME_FRAME_REWIND_RULE


def test_animation_example_marks_the_rewind_after_the_hook() -> None:
    text = _render("animation")
    assert "씬2 [escalation, compress, timeFrame=earlier" in text
    assert "(6) 전치한 훅 바로 다음 씬에는 timeFrame=earlier" in text
