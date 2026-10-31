"""#923: Direction Analysis timed beats, the beat-format prompt, and its prompt-side plumbing."""

from app.core.camera_choreography import CAMERA_TECHNIQUES, OUTPUT_CAMERA_TECHNIQUES
from app.core.direction_analysis import build_direction_analysis_result
from app.core.video_prompt import assemble_video_prompts
from app.core.direction_beats import (
    ALWAYS_AVOID,
    build_avoid,
    build_beat_prompt,
    check_avoid_translated,
    clip_avoid_rules,
    clip_seconds,
    normalize_beats,
)
from app.prompts.direction_analysis import (
    ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT,
    BEATS_RULE_TEXT,
    VIDEO_DIRECTION_SCHEMA,
    _build_video_prompt_input,
    build_direction_type_lookup,
    build_direction_type_section,
)

BATTLE_BEATS = [
    {"t": 0, "action": "The swordsman plants his back foot and raises the blade."},
    {"t": 1, "action": "He freezes, breath held, eyes on the opponent."},
    {"t": 2, "action": "He lunges and the blade strikes the guard."},
    {"t": 4, "action": "The opponent staggers back across the stone floor."},
    {"t": 6, "action": "Dust settles around the swordsman."},
]


def _da(**over) -> dict:
    base = {
        "archetype_category": "action",
        "scene_archetype": "duel",
        "style_mood": "hard teal light, shallow focus",
        "narrative_action": "the swordsman strikes",
        "dynamic_description_a": "MS fixed, moderate",
        "dynamic_description_b": "MS fixed, moderate",
        "dynamic_description_c": "MS fixed, moderate",
        "dynamic_description_d": "MS fixed, moderate",
        "static_description": "Moonlit castle courtyard",
        "lighting_notes": "Warm lantern key from frame-left, cool blue spill behind.",
        "negative_constraints": "smooth motion",
        "beats": BATTLE_BEATS,
        "camera_move": "fixed low angle, 35mm",
        "camera_technique": "fixed",
        "avoid": ["effects covering the face"],
    }
    base.update(over)
    return base


# --- clip_seconds -----------------------------------------------------------


def test_clip_seconds_prefers_estimated_duration():
    assert clip_seconds({"estimatedDurationSeconds": 8, "length": "5s"}) == 8.0


def test_clip_seconds_parses_length_string_and_handles_missing():
    assert clip_seconds({"length": "10s"}) == 10.0
    assert clip_seconds({"length": "0s"}) is None
    assert clip_seconds({}) is None


# --- normalize_beats --------------------------------------------------------


def test_normalize_keeps_valid_beats_in_order():
    out = normalize_beats(BATTLE_BEATS, 8)
    assert [b["t"] for b in out] == [0, 1, 2, 4, 6]
    assert [b["action"] for b in out] == [b["action"] for b in BATTLE_BEATS]


def test_normalize_sorts_and_forces_first_beat_to_zero():
    out = normalize_beats(
        [{"t": 3, "action": "second"}, {"t": 1, "action": "first"}], 8
    )
    assert [b["action"] for b in out] == ["first", "second"]
    assert out[0]["t"] == 0


def test_normalize_drops_beats_past_the_clip_end():
    out = normalize_beats(
        [{"t": 0, "action": "a"}, {"t": 3, "action": "b"}, {"t": 9, "action": "c"}], 5
    )
    assert [b["action"] for b in out] == ["a", "b"]


def test_normalize_nudges_duplicate_times_so_timestamps_increase():
    out = normalize_beats([{"t": 2, "action": "a"}, {"t": 2, "action": "b"}, {"t": 2, "action": "c"}], 8)
    assert [b["t"] for b in out] == [0, 2.0, 2.5]


def test_normalize_needs_two_valid_beats():
    assert normalize_beats([{"t": 0, "action": "only one"}], 8) == []
    assert normalize_beats([{"t": 0, "action": ""}, {"t": 2, "action": "  "}], 8) == []
    assert normalize_beats("not a list", 8) == []
    assert normalize_beats(None, 8) == []


def test_normalize_skips_malformed_items_and_caps_count():
    raw = [{"t": "x", "action": "bad t"}, "junk"] + [{"t": i, "action": f"b{i}"} for i in range(9)]
    out = normalize_beats(raw, 10)
    assert len(out) <= 6
    assert all(isinstance(b["t"], float) for b in out)


# --- avoid ------------------------------------------------------------------


def test_avoid_always_leads_with_cuts_shake_and_flicker():
    out = build_avoid(["effects covering the face"])
    assert out[: len(ALWAYS_AVOID)] == list(ALWAYS_AVOID)
    assert out[0] == "cuts"
    assert "effects covering the face" in out


def test_avoid_dedupes_case_insensitively_and_accepts_a_string():
    out = build_avoid("Cuts; whip pan, whip pan.")
    assert out.count("cuts") + out.count("Cuts") == 1
    assert sum(1 for x in out if x.lower().startswith("whip pan")) == 1


# --- prompt rendering -------------------------------------------------------


def test_beat_prompt_shape_with_timestamps():
    prompt = build_beat_prompt(
        setting="Moonlit castle courtyard",
        beats=normalize_beats(BATTLE_BEATS, 8),
        camera="fixed low angle, 35mm",
        light="Warm lantern key",
        style="hard teal light",
        avoid=build_avoid(["effects covering the face"]),
        timestamps=True,
    )
    lines = prompt.split("\n")
    assert lines[0] == "Moonlit castle courtyard, one continuous shot."
    assert [l.split("]")[0] for l in lines[1:6]] == ["[0s", "[1s", "[2s", "[4s", "[6s"]
    assert lines[6] == "Camera: fixed low angle, 35mm"
    assert lines[7] == "Light: Warm lantern key"
    assert lines[8] == "Style: hard teal light"
    assert lines[9].startswith("Avoid: cuts, camera shake, flickering light")


def test_beat_prompt_without_timestamps_is_plain_ordered_sentences():
    prompt = build_beat_prompt(
        setting="",
        beats=normalize_beats(BATTLE_BEATS, 8),
        camera="",
        light="",
        style="",
        avoid=["cuts"],
        timestamps=False,
    )
    assert "[" not in prompt
    assert prompt.startswith("One continuous shot.\nThe swordsman plants his back foot")
    assert "Camera:" not in prompt and "Light:" not in prompt
    assert prompt.endswith("Avoid: cuts")


# --- build_direction_analysis_result ---------------------------------------


def test_result_uses_beat_format_for_all_variants():
    built = build_direction_analysis_result(
        _da(), clip_seconds=8, direction_type="action", direction_type_borrowed=True
    )
    prompts = assemble_video_prompts(built["doc"])
    assert prompts["format"] == "beat"
    for v in "BCD":
        assert prompts[v] == prompts["A"]
    assert prompts["A"].startswith("Moonlit castle courtyard, one continuous shot.\n")
    assert "Light: Warm lantern key from frame-left, cool blue spill behind." in prompts["A"]
    doc = built["doc"]
    assert [b["t"] for b in doc["beats"]] == [0, 1, 2, 4, 6]
    assert doc["directionType"] == "action" and doc["directionTypeBorrowed"] is True
    assert doc["cameraTechnique"] == "fixed"
    assert doc["avoid"][0] == "cuts"
    assert doc["beatTimestamps"] is False


def test_result_timestamps_flag_renders_seconds():
    built = build_direction_analysis_result(_da(), clip_seconds=8, beat_timestamps=True)
    assert "[4s] The opponent staggers" in assemble_video_prompts(built["doc"])["A"]
    assert built["doc"]["beatTimestamps"] is True


def test_result_without_beats_keeps_legacy_prompt_and_clears_stale_beats():
    built = build_direction_analysis_result(_da(beats=None), clip_seconds=8)
    prompt = assemble_video_prompts(built["doc"])["A"]
    assert prompt.startswith("Action: the swordsman strikes")
    assert "one continuous shot" not in prompt
    assert built["doc"]["beats"] == []


def test_result_legacy_regeneration_clears_every_beat_field():
    doc = build_direction_analysis_result(_da(beats=None), clip_seconds=8)["doc"]
    assert (doc["beats"], doc["beatTimestamps"], doc["cameraMove"], doc["cameraTechnique"], doc["avoid"]) == (
        [], False, "", "", []
    )


def test_result_beat_prompt_carries_audio_for_dialogue_only():
    dialogue = _da(archetype_category="dialogue", audio_notes="Seol: I told you no.")
    lines = assemble_video_prompts(build_direction_analysis_result(dialogue, clip_seconds=8)["doc"])["A"].split("\n")
    assert lines[-2] == "Audio: Seol: I told you no."
    assert lines[-1].startswith("Avoid:")
    action = _da(audio_notes="grunts")
    assert "Audio:" not in assemble_video_prompts(build_direction_analysis_result(action, clip_seconds=8)["doc"])["A"]


def test_result_multi_shot_clip_is_excluded_from_beat_format():
    shots = [
        {"shot_index": 1, "action": "he draws", "camera": "MS fixed"},
        {"shot_index": 2, "action": "cut to CU, the blade lands", "camera": "CU fixed"},
    ]
    built = build_direction_analysis_result(_da(shots_a=shots), clip_seconds=12)
    assert [s["action"] for s in built["shots_a"]] == ["he draws", "cut to CU, the blade lands"]
    assert built["doc"]["beats"] == []
    assert built["doc"]["shotsA"] == [
        {"action": "he draws", "camera": "MS fixed"},
        {"action": "cut to CU, the blade lands", "camera": "CU fixed"},
    ]
    assert assemble_video_prompts(built["doc"])["format"] == "multi_shot"  # #988


def test_result_ignores_unknown_camera_technique():
    built = build_direction_analysis_result(_da(camera_technique="barrel_roll"), clip_seconds=8)
    assert built["doc"]["cameraTechnique"] == ""  # cleared, not absent: the merge write keeps old values


# --- vocabulary / schema ----------------------------------------------------


def test_camera_vocabulary_has_the_three_new_moves():
    for name in ("slow_orbit", "crane_up", "slow_pan"):
        assert name in CAMERA_TECHNIQUES


def test_schema_exposes_beat_fields_without_requiring_them():
    props = VIDEO_DIRECTION_SCHEMA["items"]["properties"]["video_direction"]
    assert {"beats", "camera_move", "camera_technique", "avoid"} <= set(props["properties"])
    assert not {"beats", "camera_move", "camera_technique", "avoid"} & set(props["required"])
    assert props["properties"]["camera_technique"]["enum"] == list(OUTPUT_CAMERA_TECHNIQUES)
    assert "handheld" not in props["properties"]["camera_technique"]["enum"]


def test_rule_text_lists_the_camera_vocabulary():
    assert "{camera_techniques}" not in BEATS_RULE_TEXT
    assert "slow_orbit" in BEATS_RULE_TEXT


# --- direction type lookup + section ---------------------------------------


def test_lookup_uses_stamped_type_and_flags_borrowing():
    scenes = {0: {"directionType": "action"}, 1: {}}
    lookup = build_direction_type_lookup(scenes, {0, 1, 2}, "romance")
    assert lookup[0] == {"direction_type": "action", "work_direction_type": "emotional", "borrowed": True}
    assert lookup[1] == {"direction_type": "emotional", "work_direction_type": "emotional", "borrowed": False}
    assert lookup[2]["direction_type"] == "emotional"  # no adapted scene at all


def test_lookup_without_genre_falls_back_to_default():
    lookup = build_direction_type_lookup(None, {0}, None)
    assert lookup[0]["direction_type"] == "default"


def test_section_has_scene_type_rules_and_work_type_light():
    section = build_direction_type_section({"action"}, {"emotional"})
    assert "direction_type = action" in section
    assert "work_direction_type = emotional" in section
    assert "마음의 거리" in section  # emotional visual_storytelling_rules, not action's
    assert build_direction_type_section(set(), set()) == ""


def test_video_prompt_input_carries_type_clip_seconds_and_rules():
    clips = [{"__scene_index": 0, "__clip_index": 0, "length": "8s", "imagePrompt": "x"}]
    lookup = build_direction_type_lookup({0: {"directionType": "action"}}, {0}, "romance")
    text = _build_video_prompt_input([], clips, direction_type_lookup=lookup)
    assert '"direction_type": "action"' in text
    assert '"work_direction_type": "emotional"' in text
    assert '"clip_seconds": 8.0' in text
    assert "타임드 비트" in text and "연출 타입 규칙" in text


# --- per-clip avoid rules / hash coverage ------------------------------------


def test_clip_avoid_rules_union_scene_then_work_type():
    rules = clip_avoid_rules("action", "emotional")
    assert rules[0].startswith("한 클립에 여러 동작 연결 금지")  # action first
    assert any(r.startswith("고백·키스 순간을") for r in rules)  # the work's own rules too
    assert not any("흔들리는 카메라" in r or "깜빡이는 조명" in r for r in rules)  # ALWAYS_AVOID covers them
    assert len(rules) == len(set(rules))


def test_clip_avoid_rules_drop_storyboard_field_rules():
    rules = clip_avoid_rules("default", "default")
    assert not any("shotType" in r or "cinematicApproach" in r or "장면 태그" in r for r in rules)
    assert any("원작에 없는 배경" in r for r in rules)
    assert clip_avoid_rules(None, None) == []


def test_work_type_avoid_reaches_a_fully_borrowed_batch():
    clips = [{"__scene_index": 0, "__clip_index": 0, "length": "8s", "imagePrompt": "x"}]
    lookup = build_direction_type_lookup({0: {"directionType": "action"}}, {0}, "romance")
    text = _build_video_prompt_input([], clips, direction_type_lookup=lookup)
    assert "고백·키스 순간을" in text  # emotional avoid rule, though no scene is emotional


def test_check_avoid_translated_counts():
    rules = clip_avoid_rules("action", "action")
    assert check_avoid_translated(rules, ["x"] * len(rules)) is None
    assert "1 item(s)" in check_avoid_translated(rules, ["x"])
    assert check_avoid_translated(rules, None) is not None


def test_rules_json_is_in_the_video_prompt_hash(monkeypatch):
    from app.prompts import direction_analysis as module
    from app.services.datasets import direction_type

    patched = {k: dict(v) for k, v in direction_type.DIRECTION_TYPES.items()}
    patched["action"]["pacing"] = ["changed"]
    monkeypatch.setattr(module, "DIRECTION_TYPES", patched)
    extra = module._direction_type_hash_extra()
    assert extra != tuple(ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT._hash_extra[3:])
