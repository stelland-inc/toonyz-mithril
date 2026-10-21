"""#969 child 6: a scene with no goal, pattern or scenePurpose takes its goal from hookType (gated)."""

from unittest.mock import patch

import pytest

from app.core.story_reasoning import _HOOK_TYPE_TO_GOAL, select_direction_pattern
from app.services.datasets.scene_tags import HOOK_TYPE_VALUES
from app.workers.handlers import story_adaptation_generation as handler
from app.workers.handlers.story_adaptation_generation import _to_camel_case_result


def _actions(trace: dict) -> list[str]:
    return [s.get("action") or s["stage"] for s in trace["steps"]]


def test_table_covers_every_hook_type_with_a_known_goal():
    assert set(_HOOK_TYPE_TO_GOAL) == set(HOOK_TYPE_VALUES)
    assert set(_HOOK_TYPE_TO_GOAL.values()) <= {"shock", "tension", "emotion"}


@pytest.mark.parametrize("hook,goal,pattern", [
    ("opening_hook", "shock", "S-01"),
    ("reveal", "shock", "S-01"),
    ("escalation", "tension", "T-01"),
    ("cliffhanger", "tension", "T-01"),
    ("climax", "tension", "T-01"),
    ("resolution", "emotion", "E-01"),
])
def test_goal_and_default_pattern_come_from_hook(hook, goal, pattern):
    got_goal, got_pattern, trace = select_direction_pattern(
        None, None, None, hook_type=hook, goal_from_hook=True,
    )
    assert (got_goal, got_pattern) == (goal, pattern)
    assert trace["steps"] == [
        {"stage": "parse", "action": "goal_from_hook", "hookType": hook, "to": goal},
        {"stage": "parse", "action": "default_filled", "to": pattern},
    ]
    assert trace["final"] == {"goal": goal, "patternId": pattern, "source": "default"}


def test_gate_off_is_unchanged():
    assert select_direction_pattern(None, None, None, hook_type="climax") == select_direction_pattern(None, None, None)
    goal, pattern, trace = select_direction_pattern(None, None, None, hook_type="climax", goal_from_hook=False)
    assert (goal, pattern, trace["steps"]) == (None, None, [])


def test_scene_purpose_wins_over_hook():
    goal, _, trace = select_direction_pattern(None, None, "grief", hook_type="climax", goal_from_hook=True)
    assert goal == "emotion"
    assert _actions(trace) == ["goal_from_purpose", "default_filled"]


def test_model_goal_wins_over_hook():
    goal, pattern, trace = select_direction_pattern("emotion", None, None, hook_type="climax", goal_from_hook=True)
    assert (goal, pattern) == ("emotion", "E-01")
    assert "goal_from_hook" not in _actions(trace)


def test_unknown_or_missing_hook_leaves_goal_empty():
    for hook in (None, "", "bogus"):
        goal, pattern, trace = select_direction_pattern(None, None, None, hook_type=hook, goal_from_hook=True)
        assert (goal, pattern, trace["steps"]) == (None, None, [])


RAW = {"adapted_scenes": [{"scene_title": "a", "hook_type": "climax", "clips": []}]}


@pytest.mark.parametrize("enabled", [False, True])
def test_parser_follows_the_setting_and_leaves_scene_purpose_null(enabled):
    with patch.object(handler.settings, "direction_goal_hook_fallback_enabled", enabled):
        (scene,) = _to_camel_case_result(RAW)["adaptedScenes"]
    assert scene.get("scenePurpose") in (None, "")
    if enabled:
        assert (scene["directionGoal"], scene["directionPatternId"]) == ("tension", "T-01")
        assert _actions(scene["directionSelectionTrace"]) == ["goal_from_hook", "default_filled"]
    else:
        assert scene["directionGoal"] is None and scene["directionPatternId"] is None
