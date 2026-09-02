"""Tests for #813 3/3: persisting the direction rule trace (directionRuleIds) and
resolving the scene_archetype precedence conflict between stage 05 and the beat rules."""

from app.prompts.direction_analysis import STORY_MASTER_SYSTEM_PROMPT
from app.workers.handlers.storyboard_generation import _attach_direction_rule_trace


def _scene(*, direction_pattern_id: str | None, clips: list[dict]) -> dict:
    return {"directionPatternId": direction_pattern_id, "clips": clips}


def _result_scene(clips: list[dict]) -> dict:
    return {"clips": clips}


def test_tagged_clip_gets_direction_rule_ids() -> None:
    adapted_scenes = [_scene(direction_pattern_id="S-04", clips=[{}])]
    result = {"scenes": [_result_scene([{"patternBeat": "consequence_shown_first"}])]}

    _attach_direction_rule_trace(result, adapted_scenes)

    assert result["scenes"][0]["clips"][0]["directionRuleIds"] == ["S-04"]


def test_untagged_clip_in_patterned_scene_is_unchanged() -> None:
    adapted_scenes = [_scene(direction_pattern_id="S-04", clips=[{}])]
    result = {"scenes": [_result_scene([{}])]}

    _attach_direction_rule_trace(result, adapted_scenes)

    assert "directionRuleIds" not in result["scenes"][0]["clips"][0]


def test_clip_with_no_pattern_is_unchanged_end_to_end() -> None:
    adapted_scenes = [_scene(direction_pattern_id=None, clips=[{}])]
    result = {"scenes": [_result_scene([{"patternBeat": "consequence_shown_first"}])]}

    _attach_direction_rule_trace(result, adapted_scenes)

    assert "directionRuleIds" not in result["scenes"][0]["clips"][0]


def test_unknown_pattern_id_is_unchanged() -> None:
    adapted_scenes = [_scene(direction_pattern_id="bogus-pattern", clips=[{}])]
    result = {"scenes": [_result_scene([{"patternBeat": "whatever"}])]}

    _attach_direction_rule_trace(result, adapted_scenes)

    assert "directionRuleIds" not in result["scenes"][0]["clips"][0]


def test_extra_result_scene_skips_the_whole_trace() -> None:
    # Scene axes diverged, so position no longer identifies a scene. Stamping scene 0
    # and skipping scene 1 would be a guess; a wrong rule id is worse than a missing
    # one, so nothing is stamped at all.
    adapted_scenes = [_scene(direction_pattern_id="S-04", clips=[{}])]
    result = {"scenes": [
        _result_scene([{"patternBeat": "consequence_shown_first"}]),
        _result_scene([{"patternBeat": "consequence_shown_first"}]),
    ]}

    _attach_direction_rule_trace(result, adapted_scenes)

    assert "directionRuleIds" not in result["scenes"][0]["clips"][0]
    assert "directionRuleIds" not in result["scenes"][1]["clips"][0]


def test_dropped_result_scene_skips_the_whole_trace() -> None:
    # The dangerous direction: the model merges scenes 0-1, so result scene 1 is really
    # adapted scene 2. Without the guard it would be stamped with scene 1's pattern.
    adapted_scenes = [
        _scene(direction_pattern_id="S-04", clips=[{}]),
        _scene(direction_pattern_id="S-06", clips=[{}]),
        _scene(direction_pattern_id="S-04", clips=[{}]),
    ]
    result = {"scenes": [
        _result_scene([{"patternBeat": "consequence_shown_first"}]),
        _result_scene([{"patternBeat": "consequence_shown_first"}]),
    ]}

    _attach_direction_rule_trace(result, adapted_scenes)

    for scene in result["scenes"]:
        assert "directionRuleIds" not in scene["clips"][0]


def test_empty_result_scenes_is_safe() -> None:
    result: dict = {"scenes": []}

    _attach_direction_rule_trace(result, [])

    assert result["scenes"] == []


def test_multiple_patterned_scenes_each_get_their_own_rule_id() -> None:
    adapted_scenes = [
        _scene(direction_pattern_id="S-04", clips=[{}]),
        _scene(direction_pattern_id="S-06", clips=[{}]),
    ]
    result = {"scenes": [
        _result_scene([{"patternBeat": "consequence_shown_first"}]),
        _result_scene([{"patternBeat": "some_beat"}]),
    ]}

    _attach_direction_rule_trace(result, adapted_scenes)

    assert result["scenes"][0]["clips"][0]["directionRuleIds"] == ["S-04"]
    assert result["scenes"][1]["clips"][0]["directionRuleIds"] == ["S-06"]


def test_prompt_no_longer_forces_scene_archetype_from_consequence_beat() -> None:
    # Step A of #813: the beat rule must write constraint_notes only, never reclassify
    # scene_archetype — stage 05's directionArchetype wins (the shot is already baked).
    assert "reveal 또는 atmosphere 중 선택" not in STORY_MASTER_SYSTEM_PROMPT
    assert "pursuit / duel / impact 금지" not in STORY_MASTER_SYSTEM_PROMPT


def test_prompt_still_carries_the_suppression_constraint_note() -> None:
    assert "suppress cause context, result framing only" in STORY_MASTER_SYSTEM_PROMPT


def test_prompt_no_longer_pins_bookend_archetype_to_first_clip() -> None:
    assert "scene_archetype`은 첫 번째 클립과 동일하게 유지" not in STORY_MASTER_SYSTEM_PROMPT
