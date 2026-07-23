"""Tests for #643 scene-env normalization in the story-adaptation camelCase builder."""

from app.workers.handlers.story_adaptation_generation import (
    _normalize_clip_env_overrides,
    _to_camel_environment,
)


def test_to_camel_environment_maps_snake_to_camel() -> None:
    assert _to_camel_environment({"location": "indoor", "time_of_day": "night", "weather": "rain"}) == {
        "location": "indoor",
        "timeOfDay": "night",
        "weather": "rain",
    }


def test_to_camel_environment_all_empty_is_none() -> None:
    assert _to_camel_environment({}) is None
    assert _to_camel_environment(None) is None


def test_clip_axis_repeating_scene_value_is_stripped_to_inherit() -> None:
    clips = [{"location": "indoor", "timeOfDay": "night", "weather": "rain", "envOverrideReason": None}]
    scene_env = {"location": "indoor", "timeOfDay": "night", "weather": "rain"}
    _normalize_clip_env_overrides(clips, scene_env)
    assert clips[0]["location"] is None
    assert clips[0]["timeOfDay"] is None
    assert clips[0]["weather"] is None


def test_genuine_override_axis_is_preserved() -> None:
    clips = [{"location": "outdoor", "timeOfDay": "night", "weather": "rain", "envOverrideReason": "steps outside"}]
    scene_env = {"location": "indoor", "timeOfDay": "night", "weather": "rain"}
    _normalize_clip_env_overrides(clips, scene_env)
    # only the differing axis survives; matching axes collapse to inherit
    assert clips[0]["location"] == "outdoor"
    assert clips[0]["timeOfDay"] is None
    assert clips[0]["weather"] is None
    assert clips[0]["envOverrideReason"] == "steps outside"


def test_reason_cleared_when_no_override_remains() -> None:
    clips = [{"location": "indoor", "timeOfDay": None, "weather": None, "envOverrideReason": "bogus"}]
    scene_env = {"location": "indoor", "timeOfDay": "night", "weather": "rain"}
    _normalize_clip_env_overrides(clips, scene_env)
    assert clips[0]["envOverrideReason"] is None


def test_legacy_no_scene_env_leaves_clips_untouched() -> None:
    clips = [{"location": "vehicle", "timeOfDay": "dusk", "weather": "fog", "envOverrideReason": None}]
    _normalize_clip_env_overrides(clips, None)
    assert clips[0]["location"] == "vehicle"
    assert clips[0]["timeOfDay"] == "dusk"
    assert clips[0]["weather"] == "fog"
