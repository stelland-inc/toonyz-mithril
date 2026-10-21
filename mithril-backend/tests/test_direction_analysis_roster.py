"""#965: Direction Analysis receives the clip's character roster and may write `{C_ID}` placeholders."""

from app.core.reference_binding import (
    clip_roster,
    is_withheld_reveal,
    placeholders_outside_beats,
    unknown_placeholder_ids,
)
from app.prompts.direction_analysis import (
    ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT,
    ROSTER_RULE_TEXT,
    _build_video_prompt_input,
    build_roster_lookup,
)


def _clip(scene=0, clip=0, **extra):
    return {"__scene_index": scene, "__clip_index": clip, "imagePrompt": "x", **extra}


def _scene(*adapted_clips):
    return {"clips": list(adapted_clips)}


def test_clip_roster_keeps_glossary_ids_and_skips_plain_names():
    roster = clip_roster({
        "charactersFeatured": ["C_HANGYEOUL_PRESENT", "한결", " C_MINA ", "C_MINA"],
        "focusCharacter": "C_MINA",
    })
    assert roster == {"characters": ["C_HANGYEOUL_PRESENT", "C_MINA"], "focus": "C_MINA"}


def test_clip_roster_drops_focus_outside_the_roster():
    roster = clip_roster({"charactersFeatured": ["C_A"], "focusCharacter": "C_B"})
    assert roster == {"characters": ["C_A"]}


def test_clip_roster_none_without_usable_ids():
    assert clip_roster({"charactersFeatured": ["한결"]}) is None
    assert clip_roster({}) is None


def test_roster_lookup_joins_by_scene_ordinal_and_respects_count_guard():
    scenes = {
        0: _scene({"charactersFeatured": ["C_A"]}, {"charactersFeatured": ["C_B"]}),
        1: _scene({"charactersFeatured": ["C_C"]}),
    }
    lookup = build_roster_lookup(scenes, {0: 2, 1: 2})  # scene 1 forced to 2 clips: skipped
    assert lookup == {(0, 0): {"characters": ["C_A"]}, (0, 1): {"characters": ["C_B"]}}


def test_roster_reaches_the_rendered_prompt_input():
    lookup = {(0, 0): {"characters": ["C_A", "C_B"], "focus": "C_A"}}
    prompt = _build_video_prompt_input([], [_clip()], roster_lookup=lookup)
    assert '"character_roster": [\n      "C_A",\n      "C_B"\n    ]' in prompt
    assert '"focus_character": "C_A"' in prompt
    assert ROSTER_RULE_TEXT in prompt


def test_no_roster_means_no_rule_text_and_no_fields():
    prompt = _build_video_prompt_input([], [_clip()])
    assert "character_roster" not in prompt
    assert ROSTER_RULE_TEXT not in prompt


def test_withheld_reveal_clip_gets_no_roster():
    lookup = {(0, 0): {"characters": ["C_A"]}}
    prompt = _build_video_prompt_input(
        [], [_clip(patternBeat="threat_communicated_without_face")], roster_lookup=lookup
    )
    assert "character_roster" not in prompt
    assert ROSTER_RULE_TEXT not in prompt


def test_ordinary_pattern_beat_keeps_the_roster():
    lookup = {(0, 0): {"characters": ["C_A"]}}
    prompt = _build_video_prompt_input([], [_clip(patternBeat="consequence_shown_first")], roster_lookup=lookup)
    assert "character_roster" in prompt


def test_withheld_markers():
    assert is_withheld_reveal("victim_face_withheld")
    assert not is_withheld_reveal("consequence_shown_first")
    assert not is_withheld_reveal(None)


def test_face_and_identity_suppression_withholds():
    for beat in ("identity_suppressed", "identity_suppressed_entirely", "identity_of_threat_suppressed", "pursuit_face_suppressed"):
        assert is_withheld_reveal(beat), beat


def test_emotional_suppression_keeps_the_roster():
    for beat in (
        "suppressed_grief", "suppressed_tears", "long_suppressed_grief", "grief_suppressed_not_released",
        "contrast_temperature_suppressed_grief", "impact_suppressed",
    ):
        assert not is_withheld_reveal(beat), beat


def test_placeholders_outside_beats_flags_only_non_beat_fields():
    da = {
        "beats": [{"action": "the woman {C_A} turns"}],
        "narrative_action": "she {C_A} turns",
        "static_description": "a room, {C_A} and {C_B}, {C_A}",
        "dynamic_description_a": "camera pushes in",
    }
    assert placeholders_outside_beats(da) == {"narrative_action": ["C_A"], "static_description": ["C_A", "C_B"]}
    assert placeholders_outside_beats({"beats": [{"action": "{C_A}"}]}) == {}


def test_unknown_placeholder_ids_flags_only_ids_outside_the_roster():
    texts = ["the woman {C_A} turns", "the man {C_X} nods; {C_X} again", "no placeholder here"]
    assert unknown_placeholder_ids(texts, ["C_A"]) == ["C_X"]
    assert unknown_placeholder_ids(texts, []) == ["C_A", "C_X"]


def test_prompt_version_is_v5():
    assert ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT.version == "v5"
