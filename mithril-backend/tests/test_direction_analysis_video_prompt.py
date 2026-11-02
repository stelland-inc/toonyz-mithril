"""Tests for #666: finalShot's legacy parser input stops restating the start frame.

The text is `final_shot._legacy_shot_text`, moved out of `direction_analysis` by #987; it is never sent.
"""

from app.core.final_shot import _legacy_shot_text


def _build_video_prompt(dynamic, lighting_notes, negative_constraints, narrative_action="", shots=None):
    doc = {
        "dynamicDescriptionA": dynamic,
        "lightingNotes": lighting_notes,
        "negativeConstraints": negative_constraints,
    }
    if narrative_action:
        doc["narrativeAction"] = narrative_action
    return _legacy_shot_text(doc, shots)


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


def test_shots_render_as_labeled_blocks():
    prompt = _build_video_prompt(
        dynamic="unused when shots present",
        lighting_notes="",
        negative_constraints="",
        narrative_action="she kicks the door open",
        shots=[
            {"shot_index": 1, "action": "she raises her leg toward the door", "camera": "MS handheld"},
            {"shot_index": 2, "action": "cut to CU, the door bursts open", "camera": "CU fixed"},
        ],
    )
    assert prompt.startswith("Shot 1: she raises her leg toward the door, camera MS handheld.")
    assert "Shot 2: cut to CU, the door bursts open, camera CU fixed." in prompt
    assert "Action:" not in prompt


def test_single_leftover_shot_falls_back_to_ordinary_rendering():
    from app.core.direction_analysis import _clamp_shots
    assert _clamp_shots([{"action": "only one"}]) is None
    assert _clamp_shots(None) is None
    assert _clamp_shots("not a list") is None


def test_three_shots_clamped_to_two():
    from app.core.direction_analysis import _clamp_shots
    shots = [
        {"action": "a", "camera": "x"},
        {"action": "b", "camera": "y"},
        {"action": "c", "camera": "z"},
    ]
    assert len(_clamp_shots(shots)) == 2
