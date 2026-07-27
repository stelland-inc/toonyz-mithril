"""Tests for #666: _build_video_prompt stops restating the start frame."""

from app.core.direction_analysis import _build_video_prompt


def test_video_prompt_has_no_setting_or_style_mood_segment():
    prompt = _build_video_prompt(
        dynamic="MS handheld, moderate — she turns toward the door.",
        lighting_notes="Low side-light from frame-left, warm amber, hard shadow across the face.",
        negative_constraints="avoid jitter, avoid bent limbs",
        narrative_action="she kicks the door open and shoves the figure back",
    )
    assert "Setting:" not in prompt
    assert "Style & Mood:" not in prompt


def test_video_prompt_opens_with_action_when_narrative_action_present():
    prompt = _build_video_prompt(
        dynamic="MS handheld, moderate",
        lighting_notes="",
        negative_constraints="",
        narrative_action="she kicks the door open",
    )
    assert prompt.startswith("Action: she kicks the door open")


def test_lighting_omitted_by_default():
    prompt = _build_video_prompt(
        dynamic="MS handheld, moderate",
        lighting_notes="Low side-light from frame-left, warm amber, hard shadow across the face.",
        negative_constraints="",
        narrative_action="she turns",
    )
    assert "Lighting:" not in prompt


def test_lighting_kept_when_it_departs_from_start_frame():
    prompt = _build_video_prompt(
        dynamic="MS handheld, moderate",
        lighting_notes="Warm tungsten shifts to cool blue-white as the door opens.",
        negative_constraints="",
        narrative_action="she turns",
    )
    assert "Lighting: Warm tungsten shifts to cool blue-white as the door opens." in prompt
