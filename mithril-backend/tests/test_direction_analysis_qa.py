"""Unit tests for the DirectionAnalysis deterministic rule-check QA harness (#659)."""

from app.core.direction_analysis_qa import (
    build_direction_analysis_qa_report,
    evaluate_action_motion_hard_rule_qa,
    evaluate_age_blind_qa,
    evaluate_all_micro_qa,
    evaluate_antislop_qa,
    evaluate_archetype_override_qa,
    evaluate_audio_dialogue_leak_qa,
    evaluate_character_name_leak_qa,
    evaluate_shot_size_qa,
)


def _clean_clip() -> dict:
    return {
        "scene_archetype": "pursuit",
        "style_mood": "cold tungsten light fading into blue",
        "narrative_action": "the figure grips the railing and turns",
        "dynamic_description_a": "ECU fixed, micro — fingers tighten on the railing.",
        "dynamic_description_b": "MS handheld, moderate — the figure turns toward the door.",
        "dynamic_description_c": "CU slow push-in, micro — eyes narrow, steady gaze.",
        "dynamic_description_d": "WS pan, moderate — the corridor opens into shadow.",
        "static_description": "a narrow corridor lined with steel doors",
        "lighting_notes": "harsh overhead fluorescents",
        "negative_constraints": "avoid jitter, avoid bent limbs",
        "audio_notes": "",
        "seed_override_reason": "",
    }


def test_age_blind_clean_pass() -> None:
    item = evaluate_age_blind_qa([_clean_clip()])
    assert item.status == "pass"


def test_age_blind_en_violation() -> None:
    clip = _clean_clip()
    clip["static_description"] = "a young boy stands in the corridor"
    item = evaluate_age_blind_qa([clip])
    assert item.status == "fail"
    assert item.metrics["violation_count"] >= 1


def test_age_blind_ko_violation() -> None:
    clip = _clean_clip()
    clip["static_description"] = "소년이 복도에 서 있다"
    item = evaluate_age_blind_qa([clip])
    assert item.status == "fail"


def test_antislop_clean_pass() -> None:
    item = evaluate_antislop_qa([_clean_clip()])
    assert item.status == "pass"


def test_antislop_violation() -> None:
    clip = _clean_clip()
    clip["lighting_notes"] = "an ethereal glow fills the corridor"
    item = evaluate_antislop_qa([clip])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["term"] == "ethereal"


def test_antislop_stillness_exception_allowed() -> None:
    clip = _clean_clip()
    clip["dynamic_description_a"] = (
        "camera holds fixed while fingers tighten in a micro-action, static shot."
    )
    item = evaluate_antislop_qa([clip])
    assert item.status == "pass"


def test_antislop_stillness_without_exception_fails() -> None:
    clip = _clean_clip()
    clip["dynamic_description_a"] = "a static shot of the corridor"
    item = evaluate_antislop_qa([clip])
    assert item.status == "fail"


def test_character_name_leak_not_applicable_without_names() -> None:
    item = evaluate_character_name_leak_qa([_clean_clip()])
    assert item.status == "not_applicable"


def test_character_name_leak_clean_pass() -> None:
    item = evaluate_character_name_leak_qa([_clean_clip()], character_names=["Elisa"])
    assert item.status == "pass"


def test_character_name_leak_violation() -> None:
    clip = _clean_clip()
    clip["narrative_action"] = "Elisa grips the railing and turns"
    item = evaluate_character_name_leak_qa([clip], character_names=["Elisa"])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["name"] == "Elisa"


def test_shot_size_clean_pass() -> None:
    item = evaluate_shot_size_qa([_clean_clip()])
    assert item.status == "pass"


def test_shot_size_missing_token() -> None:
    clip = _clean_clip()
    clip["dynamic_description_a"] = "a fixed camera watches the fingers tighten"
    item = evaluate_shot_size_qa([clip])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["reason"] == "no_valid_shot_size_token"


def test_shot_size_invalid_alias() -> None:
    clip = _clean_clip()
    clip["dynamic_description_a"] = "XCU fixed, micro — fingers tighten on the railing."
    item = evaluate_shot_size_qa([clip])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["reason"] == "invalid_shot_size_token"


def test_all_micro_clean_pass() -> None:
    item = evaluate_all_micro_qa([_clean_clip()])
    assert item.status == "pass"


def test_all_micro_violation() -> None:
    clip = _clean_clip()
    clip["dynamic_description_b"] = "MS handheld, micro — a small breath."
    clip["dynamic_description_d"] = "WS pan, micro — a faint shift in light."
    item = evaluate_all_micro_qa([clip])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["clip_index"] == 0


def test_action_motion_hard_rule_not_applicable_without_story_analyses() -> None:
    item = evaluate_action_motion_hard_rule_qa([_clean_clip()])
    assert item.status == "not_applicable"


def test_action_motion_hard_rule_clean_pass() -> None:
    story = {"attention_b": "attention_action — the figure turns and reaches"}
    item = evaluate_action_motion_hard_rule_qa([_clean_clip()], story_analyses=[story])
    assert item.status == "pass"


def test_action_motion_hard_rule_violation() -> None:
    clip = _clean_clip()
    clip["dynamic_description_b"] = "MS handheld, micro — a small breath."
    story = {"attention_b": "attention_action — the figure turns and reaches"}
    item = evaluate_action_motion_hard_rule_qa([clip], story_analyses=[story])
    assert item.status == "fail"


def test_audio_dialogue_leak_clean_pass() -> None:
    item = evaluate_audio_dialogue_leak_qa([_clean_clip()])
    assert item.status == "pass"


def test_audio_dialogue_leak_quoted_dialogue() -> None:
    clip = _clean_clip()
    clip["narrative_action"] = 'the figure says "get out of here" while turning'
    item = evaluate_audio_dialogue_leak_qa([clip])
    assert item.status == "fail"


def test_audio_dialogue_leak_sfx_marker() -> None:
    clip = _clean_clip()
    clip["audio_notes"] = "SFX: metal clang as the door slams"
    item = evaluate_audio_dialogue_leak_qa([clip])
    assert item.status == "fail"


def test_archetype_override_not_applicable_without_seeds() -> None:
    item = evaluate_archetype_override_qa([_clean_clip()])
    assert item.status == "not_applicable"


def test_archetype_override_clean_pass_matching() -> None:
    item = evaluate_archetype_override_qa([_clean_clip()], seed_archetypes=["pursuit"])
    assert item.status == "pass"


def test_archetype_override_clean_pass_with_reason() -> None:
    clip = _clean_clip()
    clip["scene_archetype"] = "reveal"
    clip["seed_override_reason"] = "imagePrompt clearly contradicts the seeded pursuit archetype"
    item = evaluate_archetype_override_qa([clip], seed_archetypes=["pursuit"])
    assert item.status == "pass"


def test_archetype_override_violation_unexplained_change() -> None:
    clip = _clean_clip()
    clip["scene_archetype"] = "reveal"
    item = evaluate_archetype_override_qa([clip], seed_archetypes=["pursuit"])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["seed_archetype"] == "pursuit"
    assert item.metrics["violations"][0]["actual_archetype"] == "reveal"


def test_build_report_clean_pass() -> None:
    report = build_direction_analysis_qa_report("job-1", [_clean_clip()])
    assert report["overall_pass"] is True
    assert len(report["items"]) == 13
    assert all(item["status"] in ("pass", "not_applicable") for item in report["items"])


def test_build_report_never_raises_on_malformed_input() -> None:
    report = build_direction_analysis_qa_report("job-2", [{}])
    assert isinstance(report, dict)
    assert isinstance(report["overall_pass"], bool)


# --- #969: final-shot variety and approach agreement -------------------------------------

def _shot_doc(scene, opening, approach="", **extra):
    final = {"openingShot": opening} if opening is not None else {"openingShot": None}
    return {"sceneIndex": scene, "finalShot": final, "cinematicApproach": approach, **extra}


def test_scene_shot_variety_warns_on_a_uniform_scene():
    from app.core.direction_analysis_qa import evaluate_scene_shot_variety_qa

    item = evaluate_scene_shot_variety_qa([_shot_doc(0, "medium"), _shot_doc(0, "medium"), _shot_doc(1, "wide"), _shot_doc(1, "close_up")])
    assert item.status == "fail"
    assert item.metrics["uniform_scenes"] == [0]
    assert item.metrics["checked"] == 2


def test_scene_shot_variety_passes_and_skips_undecided_or_single_clip_scenes():
    from app.core.direction_analysis_qa import evaluate_scene_shot_variety_qa

    assert evaluate_scene_shot_variety_qa([_shot_doc(0, "wide"), _shot_doc(0, "close_up")]).status == "pass"
    # One undecided clip, one single-clip scene, and a doc written with the gate off.
    docs = [_shot_doc(0, "medium"), _shot_doc(0, None), _shot_doc(1, "wide"), {"sceneIndex": 2}]
    assert evaluate_scene_shot_variety_qa(docs).status == "not_applicable"


def test_approach_agreement_warns_when_the_opening_shot_is_not_named():
    from app.core.direction_analysis_qa import evaluate_approach_shot_agreement_qa

    docs = [
        _shot_doc(0, "close_up", "Open wide, then a close-up"),
        _shot_doc(0, "extreme_close_up", "Open wide, then a close-up"),
    ]
    item = evaluate_approach_shot_agreement_qa(docs)
    assert item.status == "fail"
    assert item.metrics["disagreement_count"] == 1
    assert item.metrics["disagreements"][0]["clip_index"] == 1


def test_approach_agreement_skips_silent_sides():
    from app.core.direction_analysis_qa import evaluate_approach_shot_agreement_qa

    docs = [_shot_doc(0, None, "wide shot"), _shot_doc(0, "wide", ""), _shot_doc(0, "wide", "a slow reveal")]
    assert evaluate_approach_shot_agreement_qa(docs).status == "not_applicable"


def test_new_items_do_not_change_overall_pass_without_final_shots():
    from app.core.direction_analysis_qa import build_direction_analysis_qa_report

    report = build_direction_analysis_qa_report("job", [], built_docs=[{"sceneIndex": 0, "cinematicApproach": "wide"}])
    by_item = {i["item"]: i["status"] for i in report["items"]}
    assert by_item["scene_shot_variety"] == "not_applicable"
    assert by_item["approach_shot_agreement"] == "not_applicable"
