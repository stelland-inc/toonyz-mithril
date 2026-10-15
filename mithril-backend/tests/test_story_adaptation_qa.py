"""Unit tests for the StoryAdaptation deterministic rule-check QA harness (#660)."""

from app.core.story_adaptation_qa import (
    build_story_adaptation_qa_report,
    evaluate_adaptation_action_qa,
    evaluate_camera_technique_distribution_qa,
    evaluate_clip_duration_qa,
    evaluate_clips_per_scene_qa,
    evaluate_content_density_qa,
    evaluate_language_match_qa,
    evaluate_no_camera_terms_qa,
    evaluate_scene_tier_qa,
    repair_clip_durations,
)


def _clip(index: int, duration: int = 8, narrative: str = "He grips the railing.") -> dict:
    return {
        "clipIndex": index,
        "action": narrative,
        "dialogue": "",
        "clipNarrative": narrative,
        "estimatedDurationSeconds": duration,
    }


def _clean_scene() -> dict:
    return {
        "adaptationAction": "keep",
        "sceneTier": "standard",
        "actionScript": "He grips the railing and turns toward the door.",
        "clips": [_clip(0, 5), _clip(1, 8, "He turns toward the door.")],
    }


def test_adaptation_action_clean_pass() -> None:
    item = evaluate_adaptation_action_qa([_clean_scene()])
    assert item.status == "pass"


def test_adaptation_action_violation() -> None:
    scene = _clean_scene()
    scene["adaptationAction"] = "delete"
    item = evaluate_adaptation_action_qa([scene])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["adaptationAction"] == "delete"


def test_scene_tier_clean_pass_standard() -> None:
    item = evaluate_scene_tier_qa([_clean_scene()])
    assert item.status == "pass"


def test_scene_tier_core_allowed() -> None:
    scene = _clean_scene()
    scene["sceneTier"] = "core"
    item = evaluate_scene_tier_qa([scene])
    assert item.status == "pass"


def test_scene_tier_absent_allowed() -> None:
    scene = _clean_scene()
    scene["sceneTier"] = None
    item = evaluate_scene_tier_qa([scene])
    assert item.status == "pass"


def test_scene_tier_violation() -> None:
    scene = _clean_scene()
    scene["sceneTier"] = "epic"
    item = evaluate_scene_tier_qa([scene])
    assert item.status == "fail"


def test_clips_per_scene_clean_pass() -> None:
    item = evaluate_clips_per_scene_qa([_clean_scene()])
    assert item.status == "pass"


def test_clips_per_scene_one_clip_passes() -> None:
    # #943: the opening hook is one clip, and a short target's clip budget forces others.
    scene = _clean_scene()
    scene["clips"] = [_clip(0)]
    assert evaluate_clips_per_scene_qa([scene]).status == "pass"


def test_clips_per_scene_too_few() -> None:
    scene = _clean_scene()
    scene["clips"] = []
    item = evaluate_clips_per_scene_qa([scene])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["clip_count"] == 0


def test_clips_per_scene_too_many() -> None:
    scene = _clean_scene()
    scene["clips"] = [_clip(i) for i in range(9)]
    item = evaluate_clips_per_scene_qa([scene])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["clip_count"] == 9


def test_clip_duration_clean_pass() -> None:
    item = evaluate_clip_duration_qa([_clean_scene()])
    assert item.status == "pass"


def test_clip_duration_off_grid() -> None:
    scene = _clean_scene()
    scene["clips"][0]["estimatedDurationSeconds"] = 7
    item = evaluate_clip_duration_qa([scene])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["estimatedDurationSeconds"] == 7


def test_content_density_clean_pass_never_fails() -> None:
    item = evaluate_content_density_qa([_clean_scene()])
    assert item.status in ("pass", "not_applicable")
    assert item.metrics["provisional"] is True


def test_content_density_flags_but_never_fails() -> None:
    scene = _clean_scene()
    scene["clips"][0]["estimatedDurationSeconds"] = 5
    scene["clips"][0]["clipNarrative"] = "He turns. He runs. He jumps. He falls."
    item = evaluate_content_density_qa([scene])
    assert item.status == "pass"
    assert item.metrics["flagged_count"] >= 1


def test_camera_technique_distribution_not_applicable_when_field_absent() -> None:
    item = evaluate_camera_technique_distribution_qa([_clean_scene()])
    assert item.status == "not_applicable"


def test_camera_technique_distribution_violation() -> None:
    scene = _clean_scene()
    for clip in scene["clips"]:
        clip["cameraTechnique"] = "fixed"
    scene["clips"].extend(
        {**_clip(i, 8), "cameraTechnique": "fixed"} for i in range(2, 6)
    )
    item = evaluate_camera_technique_distribution_qa([scene])
    assert item.status == "fail"
    assert item.metrics["max_technique"] == "fixed"


def test_camera_technique_distribution_balanced_pass() -> None:
    scene = _clean_scene()
    techniques = ["fixed", "handheld", "tracking", "push_in", "pull_out", "dutch_angle"]
    scene["clips"] = [
        {**_clip(i, 8), "cameraTechnique": tech} for i, tech in enumerate(techniques)
    ]
    item = evaluate_camera_technique_distribution_qa([scene])
    assert item.status == "pass"


def test_no_camera_terms_clean_pass() -> None:
    item = evaluate_no_camera_terms_qa([_clean_scene()])
    assert item.status == "pass"


def test_no_camera_terms_violation_in_action_script() -> None:
    scene = _clean_scene()
    scene["actionScript"] = "ECU push-in on his hand gripping the railing."
    item = evaluate_no_camera_terms_qa([scene])
    assert item.status == "fail"


def test_no_camera_terms_violation_in_clip_narrative() -> None:
    scene = _clean_scene()
    scene["clips"][0]["clipNarrative"] = "A tracking shot follows him to the door."
    item = evaluate_no_camera_terms_qa([scene])
    assert item.status == "fail"


def test_no_camera_terms_korean_violation_in_clip_narrative() -> None:
    scene = _clean_scene()
    scene["clips"][0]["clipNarrative"] = "클로즈업으로 그의 손을 잡는다."
    item = evaluate_no_camera_terms_qa([scene])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["term"] == "클로즈업"


def test_no_camera_terms_korean_violation_in_action_script() -> None:
    scene = _clean_scene()
    scene["actionScript"] = "카메라가 천천히 밀고 들어간다."
    item = evaluate_no_camera_terms_qa([scene])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["field"] == "actionScript"


def test_no_camera_terms_korean_reports_longest_match() -> None:
    """`더치앵글` must be reported whole, not as the `앵글` nested inside it."""
    scene = _clean_scene()
    scene["clips"][0]["clipNarrative"] = "더치앵글로 기울어진 복도."
    item = evaluate_no_camera_terms_qa([scene])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["term"] == "더치앵글"


def test_no_camera_terms_korean_prose_clean_pass() -> None:
    """Ordinary Korean narrative prose must not trip the rule."""
    scene = _clean_scene()
    scene["actionScript"] = "그는 난간을 붙잡고 문 쪽으로 몸을 돌린다."
    scene["clips"][0]["clipNarrative"] = "그는 난간을 붙잡는다."
    scene["clips"][1]["clipNarrative"] = "그는 문 쪽으로 몸을 돌린다."
    item = evaluate_no_camera_terms_qa([scene])
    assert item.status == "pass"


def test_no_camera_terms_korean_no_false_positive_on_bare_collisions() -> None:
    """The bare forms excluded from `_CAMERA_TERMS_KO` must stay unmatched:
    the -아/어 줌 nominalizer, 팬티/팬클럽, and the verb 달리다."""
    scene = _clean_scene()
    scene["clips"][0]["clipNarrative"] = "그녀가 손을 내밀어 도와줌. 팬티를 움켜쥔 채 달리다 넘어진다."
    scene["clips"][1]["clipNarrative"] = "팬클럽 회원들이 달리 생각한다."
    item = evaluate_no_camera_terms_qa([scene])
    assert item.status == "pass", item.metrics["violations"]


def test_no_camera_terms_mixed_language_scene() -> None:
    scene = _clean_scene()
    scene["actionScript"] = "ECU push-in on his hand."
    scene["clips"][0]["clipNarrative"] = "틸트로 위를 훑는다."
    item = evaluate_no_camera_terms_qa([scene])
    assert item.status == "fail"
    terms = {v["term"] for v in item.metrics["violations"]}
    assert "틸트" in terms
    assert terms & {"ECU", "push-in"}


def test_language_match_clean_pass() -> None:
    item = evaluate_language_match_qa([_clean_scene()])
    assert item.status in ("pass", "not_applicable")
    assert item.metrics["provisional"] is True


def test_language_match_flags_translation_but_never_fails() -> None:
    scene = _clean_scene()
    scene["clips"][0]["action"] = "그는 난간을 움켜쥔다."
    scene["clips"][0]["dialogue"] = ""
    scene["clips"][0]["clipNarrative"] = "He grips the railing."
    item = evaluate_language_match_qa([scene])
    assert item.status == "pass"
    assert item.metrics["flagged_count"] >= 1


def test_build_report_clean_pass() -> None:
    report = build_story_adaptation_qa_report("job-1", [_clean_scene()])
    assert report["overall_pass"] is True
    assert len(report["items"]) == 8
    assert all(item["status"] in ("pass", "not_applicable") for item in report["items"])


def test_warn_does_not_move_overall_pass() -> None:
    """#830: `warn` is flag-don't-block, so the rollup must treat it as passing.

    No evaluator emits `warn` yet -- the canon-consistency one that will is blocked on
    a PD-defined threshold. The rollup is written and tested first so that evaluator
    lands as a pure add, and so a later `!= "fail"` rewrite of the allowlist has a
    test to break.
    """
    import app.core.story_adaptation_qa as qa

    def _warn(_scenes: list[dict]) -> qa.QARubricItem:
        return qa.QARubricItem(item="scene_tier", label="Scene tier", status="warn")

    def _fail(_scenes: list[dict]) -> qa.QARubricItem:
        return qa.QARubricItem(item="scene_tier", label="Scene tier", status="fail")

    original = qa.evaluate_scene_tier_qa
    try:
        qa.evaluate_scene_tier_qa = _warn
        report = qa.build_story_adaptation_qa_report("job-warn", [_clean_scene()])
        assert report["overall_pass"] is True
        assert any(i["status"] == "warn" for i in report["items"])

        # The same item as `fail` must block, or `warn` is not a distinct state.
        qa.evaluate_scene_tier_qa = _fail
        assert qa.build_story_adaptation_qa_report("job-fail", [_clean_scene()])["overall_pass"] is False
    finally:
        qa.evaluate_scene_tier_qa = original


def test_build_report_never_raises_on_malformed_input() -> None:
    report = build_story_adaptation_qa_report("job-2", [{"clips": "not-a-list"}])
    assert isinstance(report, dict)
    assert isinstance(report["overall_pass"], bool)


def test_build_report_empty_scenes() -> None:
    report = build_story_adaptation_qa_report("job-3", [])
    assert isinstance(report, dict)


# ---------------------------------------------------------------------------
# Repair-in-code: snap off-grid clip durations (#660)
# ---------------------------------------------------------------------------


def test_repair_snaps_off_grid_durations() -> None:
    scene = _clean_scene()
    scene["clips"][0]["estimatedDurationSeconds"] = 7   # -> 8
    scene["clips"][1]["estimatedDurationSeconds"] = 11  # -> 10
    repaired = repair_clip_durations([scene])

    assert scene["clips"][0]["estimatedDurationSeconds"] == 8
    assert scene["clips"][1]["estimatedDurationSeconds"] == 10
    assert len(repaired) == 2
    assert repaired[0]["old_duration"] == 7
    assert repaired[0]["new_duration"] == 8


def test_repair_leaves_on_grid_untouched() -> None:
    scene = _clean_scene()  # durations 5 and 8, both on grid
    repaired = repair_clip_durations([scene])
    assert repaired == []


def test_repair_skips_non_numeric_duration() -> None:
    scene = _clean_scene()
    scene["clips"][0]["estimatedDurationSeconds"] = None
    repaired = repair_clip_durations([scene])
    assert repaired == []
    assert scene["clips"][0]["estimatedDurationSeconds"] is None


def test_repair_then_duration_check_passes() -> None:
    scene = _clean_scene()
    scene["clips"][0]["estimatedDurationSeconds"] = 7
    repair_clip_durations([scene])
    item = evaluate_clip_duration_qa([scene])
    assert item.status == "pass"


def test_build_report_surfaces_repaired_records() -> None:
    repaired = [{"scene_index": 0, "clip_index": 0, "old_duration": 7, "new_duration": 8}]
    report = build_story_adaptation_qa_report("job-4", [_clean_scene()], repaired=repaired)
    assert report["repaired"] == repaired
