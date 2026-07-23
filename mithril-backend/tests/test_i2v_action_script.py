"""Tests for #646 I2V action-script schema + prompt builder + apply logic (pure)."""

from app.prompts.i2v_action_script import (
    _apply_i2v_action_script,
    _build_i2v_action_script_prompt,
    _extract_primary_actor,
)


def _fake_scenes():
    return [
        {
            "clips": [
                {"story": "ALICE walks into the room.", "dialogue": "", "sfx": ""},
                {"story": "ALICE sees BOB and gasps.", "dialogue": "[놀람] 어떻게 여기에!", "sfx": "쿵"},
            ]
        },
        {
            "clips": [
                {"story": "BOB turns away.", "dialogue": "", "sfx": ""},
            ]
        },
    ]


def test_build_prompt_no_error_and_indices_align() -> None:
    scenes = _fake_scenes()
    prompt = _build_i2v_action_script_prompt(scenes)

    assert "씬 0:" in prompt
    assert "씬 1:" in prompt
    assert "[clip 0]" in prompt
    assert "[clip 1]" in prompt
    assert "ALICE" in prompt
    assert "transition_out" not in prompt


def test_extract_primary_actor_falls_back_when_no_match() -> None:
    assert _extract_primary_actor("") == "인물"
    assert _extract_primary_actor("no uppercase token here") == "인물"
    assert _extract_primary_actor("ALICE walks in") == "ALICE"


def test_apply_action_script_matches_by_enumerate_position() -> None:
    scenes = _fake_scenes()
    items = [
        {
            "scene_index": 0,
            "action_script": "ALICE enters, then spots BOB and gasps.",
            "clips": [
                {"clip_index": 0, "clip_narrative": "ALICE walks into the room, scanning it."},
                {"clip_index": 1, "clip_narrative": "ALICE spots BOB and gasps in shock."},
            ],
        },
        {
            "scene_index": 1,
            "action_script": "BOB turns away.",
            "clips": [
                {"clip_index": 0, "clip_narrative": "BOB turns away from ALICE."},
            ],
        },
    ]

    _apply_i2v_action_script(scenes, items)

    assert scenes[0]["actionScript"] == "ALICE enters, then spots BOB and gasps."
    assert scenes[0]["clips"][0]["clipNarrative"] == "ALICE walks into the room, scanning it."
    assert scenes[0]["clips"][1]["clipNarrative"] == "ALICE spots BOB and gasps in shock."
    assert scenes[1]["actionScript"] == "BOB turns away."
    assert scenes[1]["clips"][0]["clipNarrative"] == "BOB turns away from ALICE."


def test_apply_action_script_defensive_on_bad_indices() -> None:
    scenes = _fake_scenes()
    items = [
        {"scene_index": "not-an-int", "action_script": "x", "clips": []},
        {"scene_index": 5, "action_script": "x", "clips": []},
        {
            "scene_index": 0,
            "action_script": "",
            "clips": [
                {"clip_index": 99, "clip_narrative": "out of range"},
                {"clip_index": "bad", "clip_narrative": "bad type"},
                {"clip_index": 0, "clip_narrative": "   "},
            ],
        },
    ]

    _apply_i2v_action_script(scenes, items)

    assert "actionScript" not in scenes[0]
    assert "clipNarrative" not in scenes[0]["clips"][0]
