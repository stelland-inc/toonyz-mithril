"""#969 child 4: Pass B shot plan — gated template, schema, merge and prompt text."""

import json

import pytest

from app.core.shot_camera import PLANNABLE_CAMERA_MOVEMENTS, VALID_SHOT_TYPES
from app.core.story_reasoning import _apply_direction
from app.prompts.registry import ALL_PROMPT_TEMPLATES
from app.prompts.story_adaptation import (
    ACTIVE_STORY_ADAPTATION_DIRECTION_PROMPT,
    ACTIVE_STORY_ADAPTATION_DIRECTION_SHOT_PLAN_PROMPT,
    DIRECTION_PASS_SCHEMA,
    DIRECTION_SHOT_PLAN_SCHEMA,
    _build_direction_prompt,
    _build_direction_shot_plan_prompt,
)
from app.services.datasets.direction_type import DIRECTION_TYPES


def _scene(direction_type="emotional", n_clips=2):
    scene = {
        "sceneTitle": "t", "hookType": "climax", "scenePurpose": "grief", "narrativeBeat": "b",
        "clips": [
            {"clipIndex": i, "action": f"a{i}", "emotionalBeat": "e", "estimatedDurationSeconds": 8,
             "shotType": "medium", "cameraMovement": "static", "transitionOut": "cut"}
            for i in range(n_clips)
        ],
    }
    if direction_type:
        scene["directionType"] = direction_type
    return scene


def _item(clips, **scene_fields):
    return {"scene_index": 0, "clips": clips, **scene_fields}


def _clip(i, shot="close_up", move="dolly"):
    return {"clip_index": i, "shot_size": shot, "camera_movement": move}


# --- prompt + schema ---------------------------------------------------------------------

def test_template_registered_with_new_id():
    assert ACTIVE_STORY_ADAPTATION_DIRECTION_SHOT_PLAN_PROMPT in ALL_PROMPT_TEMPLATES
    assert ACTIVE_STORY_ADAPTATION_DIRECTION_SHOT_PLAN_PROMPT.id == "story_adaptation_direction_shot_plan"
    assert ACTIVE_STORY_ADAPTATION_DIRECTION_PROMPT.id == "story_adaptation_direction"
    assert ACTIVE_STORY_ADAPTATION_DIRECTION_PROMPT.version == "v2"


def test_rendered_prompt_has_type_shot_preference_and_no_handheld():
    rendered = _build_direction_shot_plan_prompt([_scene("emotional"), _scene("action")])
    for name in ("emotional", "action"):
        assert f"### direction_type = {name}" in rendered
        for row in DIRECTION_TYPES[name]["shot_preference"]:
            assert row in rendered
    assert "handheld" not in rendered.lower()
    assert "핸드헬드" not in rendered
    assert "direction_type: emotional" in rendered


def test_prompt_lists_every_enum_value_the_schema_allows():
    rendered = _build_direction_shot_plan_prompt([_scene()])
    for value in (*VALID_SHOT_TYPES, *PLANNABLE_CAMERA_MOVEMENTS):
        assert value in rendered


def test_prompt_states_the_short_clip_camera_cap():
    # select_shot_and_camera flattens any other move on a <=5s clip to static, so the plan is told first.
    rendered = _build_direction_shot_plan_prompt([_scene()])
    assert "duration이 5초 이하인 클립" in rendered
    assert "camera_movement는 static/pan 중 하나만" in rendered


def test_scene_without_type_still_renders():
    rendered = _build_direction_shot_plan_prompt([_scene(direction_type=None)])
    assert "direction_type: 미지정" in rendered
    assert "연출 타입 규칙" not in rendered


def test_schema_adds_plan_fields_without_handheld_and_leaves_v1_schema_alone():
    scene = DIRECTION_SHOT_PLAN_SCHEMA["properties"]["scenes"]["items"]["properties"]
    clip = scene["clips"]["items"]
    assert clip["properties"]["shot_size"]["enum"] == list(VALID_SHOT_TYPES)
    assert clip["properties"]["camera_movement"]["enum"] == list(PLANNABLE_CAMERA_MOVEMENTS)
    assert "shot_size" in clip["required"] and "camera_movement" in clip["required"]
    assert "handheld" not in scene["movement"]["enum"]
    assert "handheld" not in json.dumps(DIRECTION_SHOT_PLAN_SCHEMA)
    # the gate-off schema is the v1 one, untouched
    v1 = DIRECTION_PASS_SCHEMA["properties"]["scenes"]["items"]["properties"]
    assert "shot_size" not in v1["clips"]["items"]["properties"]
    assert "handheld" not in v1["movement"]["enum"]


def test_gate_off_prompt_is_handheld_free_too():
    rendered = _build_direction_prompt([_scene()])
    assert "handheld" not in rendered.lower().replace("(핸드헬드)", "")


# --- merge -------------------------------------------------------------------------------

def test_gate_off_ignores_plan_fields():
    scenes = [_scene()]
    _apply_direction(scenes, [_item([_clip(0), _clip(1, "wide", "tracking")])])
    for clip in scenes[0]["clips"]:
        assert clip["shotType"] == "medium"
        assert clip["cameraMovement"] == "static"
        assert "shotPlanSource" not in clip


def test_scene_movement_handheld_dropped_with_the_gate_off_or_on():
    item = _item([{"clip_index": 0, "lighting_mood": "dim", "transition_out": "fade"}], movement="handheld")
    off, on = [_scene()], [_scene()]
    _apply_direction(off, [item])
    assert "movement" not in off[0]
    _apply_direction(on, [item], plan_shots=True)
    assert "movement" not in on[0]


def test_gate_on_writes_valid_plan_and_source():
    scenes = [_scene()]
    _apply_direction(
        scenes, [_item([_clip(0, "wide", "tracking"), _clip(1, "close_up", "static")])], plan_shots=True,
    )
    a, b = scenes[0]["clips"]
    assert (a["shotType"], a["cameraMovement"], a["shotPlanSource"]) == ("wide", "tracking", "pass_b")
    assert (b["shotType"], b["cameraMovement"], b["shotPlanSource"]) == ("close_up", "static", "pass_b")


@pytest.mark.parametrize("shot,move", [
    ("close_up", "handheld"), ("giant", "dolly"), ("close_up", None), (None, "dolly"), (3, "dolly"),
])
def test_gate_on_drops_invalid_pair_entirely(shot, move):
    scenes = [_scene(n_clips=1)]
    _apply_direction(
        scenes, [_item([{"clip_index": 0, "shot_size": shot, "camera_movement": move}])], plan_shots=True,
    )
    clip = scenes[0]["clips"][0]
    assert clip["shotType"] == "medium" and clip["cameraMovement"] == "static"
    assert "shotPlanSource" not in clip


def test_gate_on_leaves_split_clip_shot_alone():
    scenes = [_scene(n_clips=1)]
    scenes[0]["clips"][0].update(clipSplit=True, shotType="extreme_close_up")
    _apply_direction(scenes, [_item([_clip(0, "wide", "pan")])], plan_shots=True)
    clip = scenes[0]["clips"][0]
    assert clip["shotType"] == "extreme_close_up"
    assert "shotPlanSource" not in clip


def test_gate_on_ignores_unknown_clip_and_scene():
    scenes = [_scene(n_clips=1)]
    _apply_direction(scenes, [_item([_clip(9)]), {"scene_index": 5, "clips": [_clip(0)]}], plan_shots=True)
    assert "shotPlanSource" not in scenes[0]["clips"][0]
