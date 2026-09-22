"""Tests for #867 (WP1) shot_spec.py.

Fixtures carry only fields that a real document actually has. Each one cites where its
shape is fixed, because the first cut of these tests passed green against a hand-written
clip that had `shotType`, `cameraMovement` and `directionAnalysis.shots` on it — none of
which any writer produces — so every assertion held against the fixture and none against
production. If you add a field here, point at the writer or the schema that emits it.
"""
import json

import pytest

from app.core.shot_spec import build_shot_spec


def _clip_document():
    """Storyboard `ClipDocument`. Keys limited to the response schema at
    `storyboard_generation.py:118-155` plus the stage-05 provenance ids (#807,
    `types.ts:1244`) and the `directionAnalysis` sub-doc written by
    `build_direction_analysis_result` (`direction_analysis.py:78-89`).

    Note what is absent and cannot be added: shotType, cameraMovement, characterInfo.
    """
    return {
        "clipUid": "clip-abc123",
        "sceneUid": "scene-xyz789",
        "story": "Elena confronts Marcus.",
        "imagePrompt": "Close-up of Elena, hard side light.",
        "length": "8초",
        "accumulatedTime": "00:24",
        "backgroundId": "bg-004",
        "directionAnalysis": {
            "archetypeCategory": "dialogue",
            "sceneArchetype": "confrontation",
            "styleMood": "tense, cold light",
            "narrativeAction": "Elena steps forward, jaw clenched.",
            "dynamicDescriptionA": "Elena moves toward camera.",
            "dynamicDescriptionB": "Camera pushes past Marcus's shoulder.",
            "dynamicDescriptionC": "",
            "dynamicDescriptionD": "",
            "staticDescription": "Elena in foreground, Marcus blurred behind.",
            "lightingNotes": "Hard side light, blue-tinted shadows.",
            "negativeConstraints": "no smiling, no direct eye contact with camera",
        },
    }


def _adapted_clip():
    """Stage-05 `AdaptedClip` (`types.ts:246-275`)."""
    return {
        "clipUid": "clip-abc123",
        "clipIndex": 0,
        "action": "Elena closes the distance.",
        "emotionalBeat": "resolve hardening",
        "charactersFeatured": ["Elena", "Marcus"],
        "characterEmotions": {"Elena": "determined", "Marcus": "wary"},
        "estimatedDurationSeconds": 8,
    }


def _adapted_scene():
    """Stage-05 `AdaptedScene` (`types.ts:360-378`)."""
    return {
        "sceneUid": "scene-xyz789",
        "hookType": "escalation",
        "directionArchetype": "confrontation",
        "scenePurpose": "revenge",
    }


def _build(**overrides):
    kwargs = {
        "adapted_clip": _adapted_clip(),
        "scene": _adapted_scene(),
        "clip_index": 0,
        "clip_count": 3,
    }
    kwargs.update(overrides)
    clip = kwargs.pop("clip", None) or _clip_document()
    return build_shot_spec(clip, **kwargs)


def test_projection_over_a_completed_clip():
    spec = _build()

    assert spec.clip_uid == "clip-abc123"
    assert spec.scene_uid == "scene-xyz789"
    assert spec.duration_seconds == 8
    assert spec.archetype == "confrontation"
    assert spec.style_mood == "tense, cold light"
    assert spec.action == "Elena steps forward, jaw clenched."
    assert spec.static_description == "Elena in foreground, Marcus blurred behind."
    assert spec.lighting_notes == "Hard side light, blue-tinted shadows."
    assert spec.negative_constraints == "no smiling, no direct eye contact with camera"
    assert spec.background_id == "bg-004"
    assert spec.characters == ["Elena", "Marcus"]


def test_shot_grammar_is_rederived_not_read_off_the_clip():
    """`ClipDocument` has no shotType/cameraMovement — `storyboard_generation.py:500`
    derives them into prompt text and never persists them. The `confrontation` archetype
    baseline in `shot_camera._ARCHETYPE_BASE` is ("medium", "static")."""
    spec = _build()
    assert spec.shot_type == "medium"
    assert spec.camera_movement == "static"

    # And the derivation is live: a scene-declared movement wins over the baseline.
    scene = _adapted_scene()
    scene["movement"] = "tracking"
    adapted = _adapted_clip()
    adapted["estimatedDurationSeconds"] = 10  # 5s clips are clamped back to static
    assert _build(scene=scene, adapted_clip=adapted).camera_movement == "tracking"


def test_visual_hook_rule_applies_at_the_clip_position():
    """A core-hook scene's opening clip frames tight (`shot_camera.py:110`). Position is
    an input, so the spec cannot be built from the clip document alone."""
    scene = _adapted_scene()
    scene["hookType"] = "reveal"
    assert _build(scene=scene, clip_index=0).shot_type == "close_up"
    assert _build(scene=scene, clip_index=1).shot_type == "medium"


def test_shot_grammar_is_unknown_without_the_stage_05_join():
    """Design rule 3: no adapted clip/scene means no recoverable intent. Must be None,
    never the ("medium", "static") default the archetype table would hand back."""
    spec = _build(adapted_clip=None, scene=None)
    assert spec.shot_type is None
    assert spec.camera_movement is None
    assert spec.characters == []
    # Everything sourced from the clip document itself still resolves.
    assert spec.duration_seconds == 8
    assert spec.archetype == "confrontation"
    assert spec.background_id == "bg-004"


def test_action_falls_back_to_the_variant_dynamic_description():
    clip = _clip_document()
    del clip["directionAnalysis"]["narrativeAction"]
    assert _build(clip=clip).action == "Elena moves toward camera."
    assert _build(clip=clip, variant="b").action == "Camera pushes past Marcus's shoulder."


def test_narrative_action_is_variant_independent():
    """#633's sanitized motion is one field for the whole clip, unlike dynamicDescription."""
    assert _build(variant="b").action == "Elena steps forward, jaw clenched."


def test_empty_variant_description_is_absent_not_empty_string():
    clip = _clip_document()
    del clip["directionAnalysis"]["narrativeAction"]
    assert _build(clip=clip, variant="c").action is None


def test_unknown_variant_is_rejected():
    with pytest.raises(ValueError):
        _build(variant="e")


def test_missing_direction_analysis_narrows_the_spec():
    clip = _clip_document()
    del clip["directionAnalysis"]
    spec = _build(clip=clip)

    assert spec.archetype is None
    assert spec.style_mood is None
    assert spec.action is None
    assert spec.static_description is None
    assert spec.lighting_notes is None
    assert spec.negative_constraints is None
    # The direction job is optional; the rest of the clip is still checkable.
    assert spec.duration_seconds == 8
    assert spec.shot_type == "medium"
    assert spec.characters == ["Elena", "Marcus"]


def test_length_parses_the_korean_suffix_form():
    """`storyboard_generation.py:1219` writes `f"{snapped}초"`."""
    clip = _clip_document()
    clip["length"] = "10초"
    assert _build(clip=clip).duration_seconds == 10


def test_unparseable_length_is_unknown_not_zero():
    """0 would read to the WP6 technical QC gate as a duration violation."""
    for bad in ("", None, "미정", "약 8초"):
        clip = _clip_document()
        clip["length"] = bad
        assert _build(clip=clip).duration_seconds is None, bad


def test_legacy_clip_without_stage_05_provenance_ids():
    """`clipUid`/`sceneUid` are absent on clips written before #806/#807."""
    clip = _clip_document()
    del clip["clipUid"]
    del clip["sceneUid"]
    spec = _build(clip=clip)
    assert spec.clip_uid is None
    assert spec.scene_uid is None


def test_characters_come_from_the_adapted_clip_not_character_info():
    """`characterInfo` is free text the backend never emits, and its documented shape
    ("AREL=Protagonist's son, 19-year-old") has commas inside one entry."""
    clip = _clip_document()
    clip["characterInfo"] = "AREL=Protagonist's son, 19-year-old"
    adapted = _adapted_clip()
    adapted["charactersFeatured"] = ["AREL"]
    assert _build(clip=clip, adapted_clip=adapted).characters == ["AREL"]


def test_malformed_characters_featured_is_dropped():
    adapted = _adapted_clip()
    adapted["charactersFeatured"] = ["Elena", "", "   ", None, 7]
    assert _build(adapted_clip=adapted).characters == ["Elena"]


def test_round_trips_to_json():
    payload = json.loads(_build().model_dump_json())
    assert payload["clip_uid"] == "clip-abc123"
    assert payload["duration_seconds"] == 8
    assert payload["shot_type"] == "medium"
    assert payload["characters"] == ["Elena", "Marcus"]
