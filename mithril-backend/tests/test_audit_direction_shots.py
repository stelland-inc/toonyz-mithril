"""#969: the pure matchers behind the read-only direction-shots audit."""

from __future__ import annotations

from scripts.audit_direction_shots import (
    approach_agrees,
    goal_and_pattern_null,
    is_placeholder,
    prompt_stamp_versions,
    shake_sources,
    uniform_scenes,
)


def test_placeholder_is_the_untouched_pass_a_pair():
    assert is_placeholder({"shotType": "medium", "cameraMovement": "static"})
    assert not is_placeholder({"shotType": "medium", "cameraMovement": "static", "clipSplit": True})
    assert not is_placeholder({"shotType": "close_up", "cameraMovement": "static"})
    assert not is_placeholder({"shotType": "medium", "cameraMovement": "dolly"})


def test_shake_sources_names_each_source_and_skips_the_avoid_line():
    scene = {"directionStyleMood": "Handheld urgency", "cinematicApproach": "slow push-in", "movement": "handheld"}
    sb = {
        "videoPrompt": "Camera: slow push-in. Avoid: cuts, camera shake, flickering light",
        "directionAnalysis": {"styleMood": "tense", "cameraMove": "handheld close", "cameraTechnique": "handheld"},
    }
    assert shake_sources(scene, {}, sb) == [
        "directionStyleMood", "scene.movement", "da.cameraMove", "da.cameraTechnique",
    ]


def test_shake_sources_empty_when_clean():
    assert shake_sources({}, {}, None) == []


def test_approach_agrees_when_any_named_shot_matches():
    assert approach_agrees("close_up", "Open on a wide shot, cut to a close-up, then a medium shot")
    assert approach_agrees("medium", "Open on a wide shot, cut to a close-up, then a medium shot")
    assert approach_agrees("extreme_close_up", "wide shot, close-up") is False


def test_approach_agrees_none_when_either_side_is_silent():
    assert approach_agrees(None, "wide shot") is None
    assert approach_agrees("wide", "") is None
    assert approach_agrees("wide", None) is None


def test_uniform_scenes_counts_only_complete_multi_clip_scenes():
    scenes = {
        "a": ["medium", "medium", "medium"],
        "b": ["medium", "close_up"],
        "c": ["medium"],
        "d": ["medium", None],
    }
    assert uniform_scenes(scenes) == (1, 2)


def test_goal_and_pattern_null():
    assert goal_and_pattern_null({})
    assert goal_and_pattern_null({"directionGoal": None, "directionPatternId": ""})
    assert not goal_and_pattern_null({"directionGoal": "shock"})


def test_prompt_stamp_versions():
    assert prompt_stamp_versions({"promptStamps": ["story_adaptation@v18", "id_converter@v2"]}) == ["v18"]
    assert prompt_stamp_versions({}) == ["(none)"]
