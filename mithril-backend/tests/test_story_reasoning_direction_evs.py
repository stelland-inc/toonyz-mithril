"""Tests for Pass B (direction) merging EVS scene-tier fields (#686/#690)."""

from app.core.story_reasoning import _apply_direction


def _scene(**over) -> dict:
    base = {"clips": [{"clipIndex": 0}]}
    base.update(over)
    return base


def _direction_item(**over) -> dict:
    base = {
        "scene_index": 0,
        "direction_archetype": "pursuit",
        "direction_style_mood": "handheld urgency",
        "cinematic_approach": "wide tracking shot",
        "clips": [],
    }
    base.update(over)
    return base


def test_valid_evs_fields_merge_onto_scene() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(
        movement="tracking",
        shot_transition="smash_cut",
        sound_cue="distant thunder rumble",
        rhythm="fast_paced",
        directing_intent="인간은 매우 작아 보인다. 용은 거의 움직이지 않는다.",
        emotion="긴장 → 압박 → 경외",
    )])
    assert scenes[0]["movement"] == "tracking"
    assert scenes[0]["shotTransition"] == "smash_cut"
    assert scenes[0]["soundCue"] == "distant thunder rumble"
    assert scenes[0]["rhythm"] == "fast_paced"
    assert scenes[0]["directingIntent"] == "인간은 매우 작아 보인다. 용은 거의 움직이지 않는다."
    assert scenes[0]["emotion"] == "긴장 → 압박 → 경외"


def test_omitted_evs_fields_leave_scene_without_them() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item()])
    assert "movement" not in scenes[0]
    assert "shotTransition" not in scenes[0]
    assert "soundCue" not in scenes[0]
    assert "rhythm" not in scenes[0]
    assert "directingIntent" not in scenes[0]
    assert "emotion" not in scenes[0]


def test_blank_directing_intent_and_emotion_are_skipped() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(directing_intent="  ", emotion="")])
    assert "directingIntent" not in scenes[0]
    assert "emotion" not in scenes[0]


def test_invalid_enum_values_are_skipped() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(movement="warp_speed", shot_transition="teleport", rhythm="chaotic")])
    assert "movement" not in scenes[0]
    assert "shotTransition" not in scenes[0]
    assert "rhythm" not in scenes[0]


def test_blank_sound_cue_is_skipped() -> None:
    scenes = [_scene()]
    _apply_direction(scenes, [_direction_item(sound_cue="   ")])
    assert "soundCue" not in scenes[0]
