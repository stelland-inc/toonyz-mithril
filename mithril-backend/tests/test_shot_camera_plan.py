"""#969 child 4: select_shot_and_camera / effective_camera_movement with honor_plan."""

from app.core.production_context import build_production_context, effective_camera_movement
from app.core.shot_camera import select_shot_and_camera

_PLANNED = {
    "estimatedDurationSeconds": 10, "shotType": "medium_wide", "cameraMovement": "dolly",
    "shotPlanSource": "pass_b",
}


def test_plan_ignored_when_flag_off():
    scene = {"directionArchetype": "atmosphere"}
    assert select_shot_and_camera(_PLANNED, scene, 0, 1) == ("extreme_wide", "dolly")


def test_planned_clip_declares_shot_and_camera():
    scene = {"directionArchetype": "atmosphere", "movement": "pan"}
    assert select_shot_and_camera(_PLANNED, scene, 0, 1, honor_plan=True) == ("medium_wide", "dolly")


def test_planned_clip_skips_visual_hook_and_double_contrast():
    scene = {"directionArchetype": "confrontation", "hookType": "cliffhanger"}
    first, _ = select_shot_and_camera(_PLANNED, scene, 0, 3, honor_plan=True)
    last, _ = select_shot_and_camera(_PLANNED, scene, 2, 3, honor_plan=True)
    assert first == last == "medium_wide"
    # Off, the same clip still gets both overrides.
    assert select_shot_and_camera(_PLANNED, scene, 0, 3)[0] == "close_up"
    assert select_shot_and_camera(_PLANNED, scene, 2, 3)[0] == "wide"


def test_placeholder_static_no_longer_masks_scene_movement():
    clip = {"estimatedDurationSeconds": 10, "shotType": "medium", "cameraMovement": "static"}
    scene = {"directionArchetype": "atmosphere", "movement": "pan"}
    assert select_shot_and_camera(clip, scene, 0, 1, honor_plan=True)[1] == "pan"
    # Flag off: today's behavior, the placeholder wins.
    assert select_shot_and_camera(clip, scene, 0, 1)[1] == "static"


def test_placeholder_static_falls_back_to_archetype_without_scene_movement():
    clip = {"estimatedDurationSeconds": 10, "shotType": "medium", "cameraMovement": "static"}
    scene = {"directionArchetype": "reveal"}
    assert select_shot_and_camera(clip, scene, 0, 1, honor_plan=True)[1] == "dolly"


def test_planned_static_is_a_declared_move():
    clip = {**_PLANNED, "cameraMovement": "static"}
    scene = {"directionArchetype": "reveal", "movement": "pan"}
    assert select_shot_and_camera(clip, scene, 0, 1, honor_plan=True)[1] == "static"


def test_planned_clip_with_unrecognized_shot_falls_back_to_archetype():
    clip = {**_PLANNED, "shotType": "bogus"}
    scene = {"directionArchetype": "atmosphere"}
    assert select_shot_and_camera(clip, scene, 0, 1, honor_plan=True)[0] == "extreme_wide"


def test_split_clip_still_honored_with_flag_on():
    clip = {"estimatedDurationSeconds": 10, "clipSplit": True, "shotType": "Close-up"}
    scene = {"directionArchetype": "atmosphere"}
    assert select_shot_and_camera(clip, scene, 1, 2, honor_plan=True)[0] == "close_up"


def test_effective_camera_movement_placeholder_rule():
    scene = {"movement": "tracking"}
    clip = {"cameraMovement": "static"}
    assert effective_camera_movement(clip, scene, honor_plan=True) == "tracking"
    assert effective_camera_movement(clip, scene) == "static"
    planned = {"cameraMovement": "static", "shotPlanSource": "pass_b"}
    assert effective_camera_movement(planned, scene, honor_plan=True) == "static"


def test_production_context_camera_agrees_with_shot_hint():
    clip = {"estimatedDurationSeconds": 10, "shotType": "medium", "cameraMovement": "static"}
    scene = {"directionArchetype": "atmosphere", "movement": "pan"}
    for honor_plan in (False, True):
        ctx = build_production_context(clip, scene, honor_plan=honor_plan)
        _, hint_move = select_shot_and_camera(clip, scene, 0, 1, honor_plan=honor_plan)
        assert ctx["visualHints"]["cameraFocus"]["cameraMovement"] == hint_move


def test_planned_move_on_short_clip_is_flattened():
    # The cap the shot-plan prompt states: a <=5s clip keeps only static/pan.
    clip = {**_PLANNED, "estimatedDurationSeconds": 5}
    assert select_shot_and_camera(clip, {}, 0, 1, honor_plan=True)[1] == "static"
    assert select_shot_and_camera({**clip, "cameraMovement": "pan"}, {}, 0, 1, honor_plan=True)[1] == "pan"
