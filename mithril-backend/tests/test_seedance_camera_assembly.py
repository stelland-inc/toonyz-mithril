"""Regression tests for #292 — camera-work dropped after style&mood phrase.

PD feedback 1.3 / Request 1: in the videoPrompt assembly, the camera-work
command was sometimes omitted after the `style & mood` phrase, leaving the
final Seedance prompt with no camera instruction. These tests reproduce the
original drop and assert the camera segment survives assembly.

Pure Python — no async, no network.
"""

import pytest
from app.workers.handlers.storyboard_generation import (
    _VARIANT_CAMERA_PATTERN,
    _ensure_seedance_video_prompt,
    _ensure_variant_camera,
    _postprocess_storyboard_result,
)


class TestEnsureVariantCamera:
    """videoPromptA/B/C/D must always retain their mandatory camera phrase."""

    @pytest.mark.parametrize(
        "variant,phrase",
        [
            ("A", "camera slow push-in"),
            ("B", "camera tracking shot"),
            ("C", "camera fixed, locked-off"),
            ("D", "camera slow pull-out"),
        ],
    )
    def test_camera_preserved_when_present(self, variant, phrase):
        prompt = f"AGENT crouches in a dim hall, {phrase}, high-quality anime."
        result = _ensure_variant_camera(prompt, variant)
        assert _VARIANT_CAMERA_PATTERN[variant].search(result)
        # Already-present phrase should not be duplicated.
        assert result == prompt

    @pytest.mark.parametrize("variant", ["A", "B", "C", "D"])
    def test_camera_reinjected_when_dropped(self, variant):
        # The original bug: camera-work omitted after the style & mood phrase.
        dropped = (
            "AGENT crouches behind a steel desk scanning shadows, "
            "tense-claustrophobic mood, high-quality anime."
        )
        assert not _VARIANT_CAMERA_PATTERN[variant].search(dropped)

        result = _ensure_variant_camera(dropped, variant)

        # Camera segment survives assembly.
        assert _VARIANT_CAMERA_PATTERN[variant].search(result)

    def test_blank_prompt_left_blank(self):
        assert _ensure_variant_camera("", "A") == ""
        assert _ensure_variant_camera("   ", "B") == ""


class TestEnsureSeedanceVideoPrompt:
    """The default videoPrompt baseline must carry a camera instruction that
    matches the clip's cameraTechnique when one is missing."""

    def test_uses_technique_specific_phrase_when_camera_missing(self):
        prompt = "AGENT stares into the rain, neon-lit, high-quality anime."
        result = _ensure_seedance_video_prompt(prompt, "tracking")
        assert "tracking" in result.lower()

    def test_falls_back_to_fixed_for_unknown_technique(self):
        prompt = "AGENT stares into the rain, neon-lit, high-quality anime."
        result = _ensure_seedance_video_prompt(prompt, None)
        assert "fixed" in result.lower() or "locked-off" in result.lower()

    def test_existing_camera_is_kept(self):
        prompt = "AGENT runs down the alley, camera handheld, dramatic rim light."
        result = _ensure_seedance_video_prompt(prompt, "push_in")
        # Existing camera language must not be overwritten with the technique phrase.
        assert "handheld" in result.lower()


class TestPostprocessRegression:
    """End-to-end through _postprocess_storyboard_result: a storyboard whose
    variant prompts had their camera-work dropped must come out with the camera
    segment restored on every variant."""

    def test_dropped_camera_restored_across_variants(self):
        result = {
            "scenes": [
                {
                    "sceneTitle": "Scene 1",
                    "clips": [
                        {
                            "story": "s",
                            "imagePrompt": "AGENT in a dim hall",
                            # videoPrompt with no camera instruction at all.
                            "videoPrompt": "AGENT waits in the dark, cold mood, high-quality anime.",
                            "cameraTechnique": "push_in",
                            # Variants missing their mandatory camera phrase.
                            "videoPromptA": "AGENT waits, cold mood, high-quality anime.",
                            "videoPromptB": "AGENT waits, cold mood, high-quality anime.",
                            "videoPromptC": "AGENT waits, cold mood, high-quality anime.",
                            "videoPromptD": "AGENT waits, cold mood, high-quality anime.",
                        }
                    ],
                }
            ]
        }

        _postprocess_storyboard_result(result)

        clip = result["scenes"][0]["clips"][0]
        for letter in ("A", "B", "C", "D"):
            assert _VARIANT_CAMERA_PATTERN[letter].search(clip[f"videoPrompt{letter}"]), (
                f"videoPrompt{letter} lost its camera phrase after assembly"
            )

        # The default baseline also picks up the technique-specific camera phrase.
        assert "push-in" in clip["videoPrompt"].lower()
