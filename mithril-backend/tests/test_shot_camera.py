"""Tests for #655/SAS-3 shot_camera.py, incl. #687/#690 declared-override follow-up."""

from app.core.shot_camera import select_shot_and_camera


def test_archetype_baseline_used_when_nothing_declared():
    clip = {"estimatedDurationSeconds": 10}
    scene = {"directionArchetype": "atmosphere"}
    shot_type, camera_movement = select_shot_and_camera(clip, scene, 0, 1)
    assert shot_type == "extreme_wide"
    assert camera_movement == "static"


def test_split_clip_declared_shot_type_overrides_archetype():
    clip = {"estimatedDurationSeconds": 10, "clipSplit": True, "shotType": "Close-up"}
    scene = {"directionArchetype": "atmosphere"}
    shot_type, _ = select_shot_and_camera(clip, scene, 1, 2)
    assert shot_type == "close_up"


def test_unsplit_clip_shot_type_ignored_even_if_present():
    clip = {"estimatedDurationSeconds": 10, "shotType": "Close-up"}
    scene = {"directionArchetype": "atmosphere"}
    shot_type, _ = select_shot_and_camera(clip, scene, 0, 1)
    assert shot_type == "extreme_wide"


def test_unrecognized_declared_shot_type_falls_back_to_archetype():
    clip = {"estimatedDurationSeconds": 10, "clipSplit": True, "shotType": "not a real size"}
    scene = {"directionArchetype": "atmosphere"}
    shot_type, _ = select_shot_and_camera(clip, scene, 0, 1)
    assert shot_type == "extreme_wide"


def test_scene_movement_overrides_archetype_camera_baseline():
    clip = {"estimatedDurationSeconds": 10}
    scene = {"directionArchetype": "atmosphere", "movement": "tracking"}
    _, camera_movement = select_shot_and_camera(clip, scene, 0, 1)
    assert camera_movement == "tracking"


def test_clip_camera_movement_wins_over_scene_movement():
    clip = {"estimatedDurationSeconds": 10, "cameraMovement": "handheld"}
    scene = {"directionArchetype": "atmosphere", "movement": "tracking"}
    _, camera_movement = select_shot_and_camera(clip, scene, 0, 1)
    assert camera_movement == "handheld"


def test_invalid_scene_movement_falls_back_to_archetype():
    clip = {"estimatedDurationSeconds": 10}
    scene = {"directionArchetype": "atmosphere", "movement": "not-a-real-movement"}
    _, camera_movement = select_shot_and_camera(clip, scene, 0, 1)
    assert camera_movement == "static"


def test_declared_camera_movement_still_capped_static_on_short_clip():
    clip = {"estimatedDurationSeconds": 5, "cameraMovement": "tracking"}
    scene = {"directionArchetype": "atmosphere"}
    _, camera_movement = select_shot_and_camera(clip, scene, 0, 1)
    assert camera_movement == "static"


def test_hook_framing_still_applies_over_declared_shot_type():
    # Visual Hook is a clip-position rule, not an archetype fallback — it still forces
    # close_up on a core-hook opening clip even when a declared shotType set the baseline
    # to something outside _HOOK_FRAMING_SHOTS.
    clip = {"estimatedDurationSeconds": 10, "clipSplit": True, "shotType": "Wide"}
    scene = {"directionArchetype": "atmosphere", "hookType": "opening_hook"}
    shot_type, _ = select_shot_and_camera(clip, scene, 0, 2)
    assert shot_type == "close_up"
