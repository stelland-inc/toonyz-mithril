"""Tests for #648 I2V Pass-2 videoPrompt regen schema + prompt builder + apply logic (pure)."""

from app.prompts.i2v_video_prompt import (
    _apply_i2v_video_prompts,
    _build_i2v_video_prompt_prompt,
    _camera_hint_from_composition,
)


def _fake_scenes():
    return [
        {
            "clips": [
                {
                    "story": "BOB slaps ALICE.",
                    "dialogue": "",
                    "sfx": "짝!",
                    "clipNarrative": "ALICE reels back after the slap, stunned.",
                    "backgroundId": "1-1",
                    "videoPrompt": "generic still of a room",
                },
            ]
        },
    ]


def test_build_prompt_includes_clip_narrative_and_camera_hint() -> None:
    scenes = _fake_scenes()
    prompt = _build_i2v_video_prompt_prompt(scenes)

    assert "reels back after the slap" in prompt
    assert "camera_hint: none" in prompt
    assert "[clip 0]" in prompt


def test_camera_hint_from_composition() -> None:
    assert "none" in _camera_hint_from_composition(None)
    assert "none" in _camera_hint_from_composition({})
    # Real CameraComposition keys: shotSize, angle, impliedMovement (order-stable).
    assert _camera_hint_from_composition({"shotSize": "MS", "angle": "low", "impliedMovement": "push-in"}) == "MS, low, push-in"
    # Unrelated keys (confidence, subjectPlacement) are ignored, not dumped into the hint.
    assert _camera_hint_from_composition({"angle": "low", "confidence": 0.8, "subjectPlacement": ["left"]}) == "low"


def test_apply_overwrites_video_prompt_by_position() -> None:
    scenes = _fake_scenes()
    items = [
        {
            "scene_index": 0,
            "clips": [
                {"clip_index": 0, "video_prompt": "she reels back, stunned, camera fixed, locked-off."},
            ],
        }
    ]

    _apply_i2v_video_prompts(scenes, items)

    assert scenes[0]["clips"][0]["videoPrompt"] == "she reels back, stunned, camera fixed, locked-off."


def test_apply_defensive_skips_bad_indices_and_empty() -> None:
    scenes = _fake_scenes()
    original = scenes[0]["clips"][0]["videoPrompt"]
    items = [
        {"scene_index": "bad", "clips": []},
        {"scene_index": 5, "clips": []},
        {"scene_index": 0, "clips": [{"clip_index": 99, "video_prompt": "x"}]},
        {"scene_index": 0, "clips": [{"clip_index": 0, "video_prompt": "   "}]},
    ]

    _apply_i2v_video_prompts(scenes, items)

    assert scenes[0]["clips"][0]["videoPrompt"] == original
