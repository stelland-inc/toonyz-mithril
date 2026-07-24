"""Unit tests for storyboard_qa.py gap-closing additions (#661)."""

import json

from app.core.storyboard_qa import (
    build_storyboard_qa_report,
    evaluate_clip_duration_qa,
    evaluate_trailer_dialogue_verbatim_qa,
    evaluate_trailer_monologue_scene_free_qa,
    evaluate_trailer_no_repetition_qa,
    evaluate_trailer_silent_screens_qa,
    parse_trailer_script_lines,
    repair_clip_durations,
)


def _clip(length: str = "8초", **overrides) -> dict:
    return {"length": length, **overrides}


def _scene(clips: list[dict]) -> dict:
    return {"sceneTitle": "s", "clips": clips}


# ---------------------------------------------------------------------------
# Clip duration grid + Stage 05 drift
# ---------------------------------------------------------------------------


def test_clip_duration_clean_pass() -> None:
    scenes = [_scene([_clip("8초")])]
    adapted = [{"clips": [{"estimatedDurationSeconds": 8}]}]
    item = evaluate_clip_duration_qa(scenes, adapted)
    assert item.status == "pass"
    assert item.metrics["checked_against_stage05"] == 1


def test_clip_duration_off_grid() -> None:
    scenes = [_scene([_clip("4초")])]
    item = evaluate_clip_duration_qa(scenes, None)
    assert item.status == "fail"
    assert item.metrics["off_grid_count"] == 1


def test_clip_duration_unauthorized_drift() -> None:
    scenes = [_scene([_clip("10초")])]
    adapted = [{"clips": [{"estimatedDurationSeconds": 8}]}]
    item = evaluate_clip_duration_qa(scenes, adapted)
    assert item.status == "fail"
    assert item.metrics["unauthorized_change_count"] == 1


def test_clip_duration_mismatched_clip_count_skips_drift_check() -> None:
    scenes = [_scene([_clip("8초"), _clip("10초")])]
    adapted = [{"clips": [{"estimatedDurationSeconds": 8}]}]
    item = evaluate_clip_duration_qa(scenes, adapted)
    assert item.status == "pass"
    assert item.metrics["checked_against_stage05"] == 0


# ---------------------------------------------------------------------------
# Mode-B trailer checks
# ---------------------------------------------------------------------------


def test_parse_trailer_script_lines() -> None:
    assert parse_trailer_script_lines(json.dumps(["a", "b"])) == ["a", "b"]
    assert parse_trailer_script_lines(None) == []
    assert parse_trailer_script_lines("not json") == []
    assert parse_trailer_script_lines(json.dumps({"a": 1})) == []


def test_dialogue_verbatim_not_applicable_outside_trailer_mode() -> None:
    item = evaluate_trailer_dialogue_verbatim_qa(["레온: 안녕"], "레온: 안녕", False)
    assert item.status == "not_applicable"


def test_dialogue_verbatim_pass() -> None:
    lines = ["레온: [울먹이며] 왜 저를 나으셨습니까?"]
    source = "레온이 물었다. 왜 저를 나으셨습니까? 그가 답했다."
    item = evaluate_trailer_dialogue_verbatim_qa(lines, source, True)
    assert item.status == "pass"


def test_dialogue_verbatim_violation() -> None:
    lines = ["레온: [울먹이며] 이 대사는 원본에 없다"]
    source = "전혀 다른 내용의 원본 텍스트입니다."
    item = evaluate_trailer_dialogue_verbatim_qa(lines, source, True)
    assert item.status == "fail"
    assert item.metrics["violation_count"] == 1


def test_dialogue_verbatim_skips_monologue_and_silent_lines() -> None:
    lines = [
        "엘리사(독백): [슬프게] 왜 이렇게 돼 버린걸까?",
        "[무음] 회사로고 기입화면",
    ]
    item = evaluate_trailer_dialogue_verbatim_qa(lines, "", True)
    assert item.status == "not_applicable"
    assert item.metrics["checked"] == 0


def test_monologue_scene_free_pass() -> None:
    lines = ["엘리사(독백): [슬프게] 모든 것이 무너지던 그 날, 나는 살아남았다."]
    item = evaluate_trailer_monologue_scene_free_qa(lines, True)
    assert item.status == "pass"


def test_monologue_scene_free_violation() -> None:
    lines = ["엘리사(독백): [슬프게] 그 순간 성벽이 무너지는 것을 보며 그는 절망했다."]
    item = evaluate_trailer_monologue_scene_free_qa(lines, True)
    assert item.status == "fail"
    assert "을 보며" in item.metrics["violations"][0]["matched_markers"]


def test_no_repetition_pass() -> None:
    lines = [
        "엘리사(독백): [슬프게] 왜 이렇게 돼 버린걸까?",
        "레온: [화나서] 절대 용서하지 않겠다.",
    ]
    item = evaluate_trailer_no_repetition_qa(lines, True)
    assert item.status == "pass"


def test_no_repetition_violation() -> None:
    lines = [
        "엘리사(독백): [슬프게] 모든 것이 무너지던 그 날, 나는 살아남았다.",
        "레온(독백): [슬프게] 모든 것이 무너지던 그 날, 나는 살아남았어.",
    ]
    item = evaluate_trailer_no_repetition_qa(lines, True)
    assert item.status == "fail"
    assert item.metrics["violation_count"] == 1


def test_silent_screens_all_present() -> None:
    lines = [
        "[무음] Revell 회사로고 기입화면",
        "[무음] 원작 작가 크레딧 기입화면",
        "[무음] 작품로고 타이틀 화면",
    ]
    item = evaluate_trailer_silent_screens_qa(lines, True)
    assert item.status == "pass"


def test_silent_screens_missing_one() -> None:
    lines = ["[무음] Revell 회사로고 기입화면", "[무음] 원작 작가 크레딧 기입화면"]
    item = evaluate_trailer_silent_screens_qa(lines, True)
    assert item.status == "fail"
    assert item.metrics["missing"] == ["title"]


def test_silent_screens_not_applicable_outside_trailer_mode() -> None:
    item = evaluate_trailer_silent_screens_qa([], False)
    assert item.status == "not_applicable"


# ---------------------------------------------------------------------------
# Top-level report wiring
# ---------------------------------------------------------------------------


def test_build_report_skips_mode_b_cleanly_outside_trailer_mode() -> None:
    result = {"scenes": [_scene([_clip("8초")])]}
    report = build_storyboard_qa_report("job1", result, None, is_trailer_mode=False)
    mode_b_items = [i for i in report["items"] if i["item"].startswith("trailer_")]
    assert len(mode_b_items) == 4
    assert all(i["status"] == "not_applicable" for i in mode_b_items)


def test_build_report_runs_mode_b_in_trailer_mode() -> None:
    result = {"scenes": [_scene([_clip("8초")])]}
    script = json.dumps([
        "레온: [울먹이며] 반갑다",
        "엘리사(독백): [슬프게] 살아남았다",
        "[무음] Revell 회사로고 기입화면",
        "[무음] 원작 작가 크레딧 기입화면",
        "[무음] 작품로고 타이틀 화면",
    ])
    report = build_storyboard_qa_report(
        "job1", result, None,
        is_trailer_mode=True,
        selected_trailer_script=script,
        source_text="레온이 말했다. 반갑다.",
    )
    silent_item = next(i for i in report["items"] if i["item"] == "trailer_silent_screens")
    assert silent_item["status"] == "pass"


# ---------------------------------------------------------------------------
# Repair-in-code: snap off-grid / Stage-05-drifted clip durations (#661)
# ---------------------------------------------------------------------------


def test_repair_snaps_off_grid_no_anchor() -> None:
    scenes = [_scene([_clip("4초", estimatedDurationSeconds=4)])]
    repaired = repair_clip_durations(scenes)
    assert scenes[0]["clips"][0]["length"] == "5초"
    assert scenes[0]["clips"][0]["estimatedDurationSeconds"] == 5
    assert len(repaired) == 1
    assert repaired[0]["old_seconds"] == 4
    assert repaired[0]["new_seconds"] == 5
    assert repaired[0]["source"] == "grid_snap"


def test_repair_corrects_stage05_drift() -> None:
    scenes = [_scene([_clip("10초")])]
    adapted = [{"clips": [{"estimatedDurationSeconds": 8}]}]
    repaired = repair_clip_durations(scenes, adapted_scenes=adapted)
    assert scenes[0]["clips"][0]["length"] == "8초"
    assert scenes[0]["clips"][0]["estimatedDurationSeconds"] == 8
    assert repaired[0]["source"] == "stage05"
    assert repaired[0]["new_seconds"] == 8


def test_repair_leaves_on_grid_matching_untouched() -> None:
    scenes = [_scene([_clip("8초")])]
    adapted = [{"clips": [{"estimatedDurationSeconds": 8}]}]
    repaired = repair_clip_durations(scenes, adapted_scenes=adapted)
    assert repaired == []
    assert scenes[0]["clips"][0]["length"] == "8초"


def test_repair_skips_mismatched_clip_count_offgrid_only() -> None:
    # 2 output clips vs 1 adapted -> no Stage-05 anchor; only off-grid gets snapped
    scenes = [_scene([_clip("8초"), _clip("11초")])]
    adapted = [{"clips": [{"estimatedDurationSeconds": 5}]}]
    repaired = repair_clip_durations(scenes, adapted_scenes=adapted)
    assert len(repaired) == 1
    assert repaired[0]["clip_index"] == 1
    assert scenes[0]["clips"][1]["length"] == "10초"
    assert scenes[0]["clips"][0]["length"] == "8초"  # on-grid, untouched


def test_repair_then_duration_check_passes() -> None:
    scenes = [_scene([_clip("11초")])]
    adapted = [{"clips": [{"estimatedDurationSeconds": 10}]}]
    repair_clip_durations(scenes, adapted_scenes=adapted)
    item = evaluate_clip_duration_qa(scenes, adapted_scenes=adapted)
    assert item.status == "pass"


def test_repair_skips_unreadable_duration_no_anchor() -> None:
    scenes = [_scene([{"sceneTitle": "x"}])]  # no length, no estimatedDurationSeconds
    repaired = repair_clip_durations(scenes)
    assert repaired == []


def test_build_report_surfaces_repaired_records() -> None:
    result = {"scenes": [_scene([_clip("8초")])]}
    repaired = [{"scene_index": 0, "clip_index": 0, "old_seconds": 11, "new_seconds": 10, "source": "stage05"}]
    report = build_storyboard_qa_report("job1", result, None, repaired=repaired)
    assert report["repaired"] == repaired
