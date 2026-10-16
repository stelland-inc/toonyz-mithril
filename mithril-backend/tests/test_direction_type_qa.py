"""Per-direction-type QA checks (#924, epic #916): camera variety cap, avoid rules, pacing."""

import pytest

from app.core.camera_choreography import (
    CAMERA_TECHNIQUES,
    CAMERA_VARIETY_LIMITS,
    evaluate_camera_distribution,
)
from app.core.direction_analysis_qa import (
    evaluate_type_avoid_rules_qa,
    evaluate_type_camera_variety_qa,
    evaluate_type_pacing_qa,
)
from app.core.storyboard_qa import build_storyboard_qa_report, evaluate_camera_qa
from app.services.datasets.direction_type import DIRECTION_TYPES


def _clips(*techniques: str) -> list[dict]:
    return [{"cameraTechnique": t} for t in techniques]


def _fixed_heavy() -> list[dict]:
    # 70% fixed, 3 distinct techniques
    return _clips(*["fixed"] * 7, "push_in", "push_in", "pull_out")


def test_limits_cover_only_known_types() -> None:
    assert set(CAMERA_VARIETY_LIMITS) <= set(DIRECTION_TYPES)


@pytest.mark.parametrize("direction_type", ["emotional", "psychological"])
def test_fixed_heavy_emotional_or_psychological_is_not_flagged(direction_type: str) -> None:
    dist = evaluate_camera_distribution(_fixed_heavy(), direction_type=direction_type)
    assert dist.max_technique == "fixed"
    assert dist.max_share == pytest.approx(0.7)
    assert dist.is_ok and not dist.exceeds_target


@pytest.mark.parametrize("direction_type", [None, "default", "action"])
def test_fixed_heavy_still_flagged_for_other_types(direction_type: str | None) -> None:
    dist = evaluate_camera_distribution(_fixed_heavy(), direction_type=direction_type)
    assert dist.exceeds_target and not dist.is_ok


def test_loose_types_still_flag_a_near_total_run_of_one_move() -> None:
    dist = evaluate_camera_distribution(_clips(*["fixed"] * 19, "push_in"), direction_type="emotional")
    assert dist.exceeds_target and dist.exceeds_hard_limit and not dist.is_ok


def test_loose_types_still_need_two_distinct_moves() -> None:
    dist = evaluate_camera_distribution(_clips(*["fixed"] * 3), direction_type="psychological")
    assert not dist.has_min_distinct


def test_action_is_stricter_than_today() -> None:
    # 3/10 = 30%: passes the untyped cap (> 30% fails), fails action's 25%.
    clips = _clips("tracking", "tracking", "tracking", "push_in", "push_in", "crane_up", "slow_orbit", "fixed", "pull_out", "slow_pan")
    assert evaluate_camera_distribution(clips).is_ok
    assert not evaluate_camera_distribution(clips, direction_type="action").is_ok


def test_untyped_result_is_unchanged() -> None:
    clips = _clips(*CAMERA_TECHNIQUES)
    dist = evaluate_camera_distribution(clips)
    assert dist.target_max_share == 0.30 and dist.min_distinct == 3 and dist.direction_type == ""


def test_camera_qa_item_reports_the_type() -> None:
    item = evaluate_camera_qa(_fixed_heavy(), clip_types=["emotional"] * 10)
    assert item.status == "pass"
    assert item.metrics["by_direction_type"]["emotional"]["is_ok"] is True
    assert evaluate_camera_qa(_fixed_heavy()).status == "fail"


def test_camera_qa_judges_each_scene_type_with_its_own_limits() -> None:
    # 10 emotional clips mostly fixed (fine) + 6 action clips mostly tracking (too repetitive).
    clips = _fixed_heavy() + _clips("tracking", "tracking", "tracking", "tracking", "push_in", "crane_up")
    item = evaluate_camera_qa(clips, clip_types=["emotional"] * 10 + ["action"] * 6)
    groups = item.metrics["by_direction_type"]
    assert groups["emotional"]["is_ok"] and not groups["action"]["is_ok"]
    assert item.status == "fail"


def test_camera_qa_small_borrowed_group_is_reported_not_judged() -> None:
    clips = _fixed_heavy() + _clips("tracking", "tracking", "tracking")
    item = evaluate_camera_qa(clips, clip_types=["emotional"] * 10 + ["action"] * 3)
    assert item.metrics["by_direction_type"]["action"]["judged"] is False
    assert item.status == "pass"


def test_single_small_group_is_still_judged() -> None:
    assert evaluate_camera_qa(_clips("fixed", "fixed", "fixed")).status == "fail"


def _result(clips: list[dict]) -> dict:
    return {"scenes": [{"clips": clips}]}


def test_storyboard_report_reads_each_scene_type_from_the_adapted_scenes() -> None:
    result = {"scenes": [{"clips": _fixed_heavy()}, {"clips": _clips("tracking", "push_in")}]}
    adapted = [
        {"directionType": "emotional", "directionTypeBorrowed": False},
        {"directionType": "action", "directionTypeBorrowed": True},
    ]
    report = build_storyboard_qa_report("j", result, None, adapted_scenes=adapted)
    camera = next(i for i in report["items"] if i["item"] == "camera_technique_balance")
    assert camera["status"] == "pass"
    assert set(camera["metrics"]["by_direction_type"]) == {"emotional", "action"}


def test_storyboard_report_without_stamp_keeps_default_cap() -> None:
    report = build_storyboard_qa_report("j", _result(_fixed_heavy()), None, adapted_scenes=[{}])
    camera = next(i for i in report["items"] if i["item"] == "camera_technique_balance")
    assert camera["status"] == "fail"


def test_old_camera_purpose_item_is_gone() -> None:
    report = build_storyboard_qa_report("j", _result(_fixed_heavy()), None)
    assert "camera_purpose_adherence" not in {i["item"] for i in report["items"]}


# --- avoid rules ---------------------------------------------------------------------------


def _doc(direction_type: str, **kw) -> dict:
    base = {
        "directionType": direction_type,
        "cameraTechnique": "fixed",
        "cameraMove": "locked-off",
        "lightingNotes": "soft window light",
        "beats": [{"t": 0, "action": "she looks up"}, {"t": 3, "action": "he nods"}],
        "avoid": ["cuts", "camera shake", "flickering light"],
    }
    base.update(kw)
    return base


def test_avoid_rules_clean_clip_passes_and_ignores_the_avoid_list() -> None:
    item = evaluate_type_avoid_rules_qa([_doc("action", cameraTechnique="tracking")])
    assert item.status == "pass"


@pytest.mark.parametrize("direction_type", list(DIRECTION_TYPES))
def test_handheld_technique_is_flagged_in_every_type(direction_type: str) -> None:
    item = evaluate_type_avoid_rules_qa([_doc(direction_type, cameraTechnique="handheld")])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["rule"] == "handheld_technique"


@pytest.mark.parametrize("direction_type", list(DIRECTION_TYPES))
def test_shake_and_flicker_text_is_flagged_in_every_type(direction_type: str) -> None:
    shake = evaluate_type_avoid_rules_qa([_doc(direction_type, cameraMove="handheld shake follows her")])
    flicker = evaluate_type_avoid_rules_qa([_doc(direction_type, lightingNotes="flickering candle light")])
    assert shake.status == flicker.status == "fail"


def test_fast_move_is_flagged_on_an_emotional_peak_only() -> None:
    doc = {"cameraMove": "whip pan to the door"}
    assert evaluate_type_avoid_rules_qa([_doc("emotional", sceneTier="core", **doc)]).status == "fail"
    assert evaluate_type_avoid_rules_qa([_doc("emotional", sceneTier="standard", **doc)]).status == "pass"
    assert evaluate_type_avoid_rules_qa([_doc("action", sceneTier="core", **doc)]).status == "pass"


def test_legacy_clip_dynamic_descriptions_are_scanned() -> None:
    doc = _doc("emotional", beats=[], cameraMove="", cameraTechnique="", dynamicDescriptionB="MS handheld, moderate")
    item = evaluate_type_avoid_rules_qa([doc])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["rule"] == "shake_or_flicker"


def test_beat_clip_ignores_its_archived_dynamic_descriptions() -> None:
    doc = _doc("emotional", dynamicDescriptionA="MS handheld, moderate")
    assert evaluate_type_avoid_rules_qa([doc]).status == "pass"


def test_sudden_zoom_is_flagged_for_psychological_only() -> None:
    doc = {"beats": [{"t": 0, "action": "still room"}, {"t": 4, "action": "sudden zoom onto the door"}]}
    assert evaluate_type_avoid_rules_qa([_doc("psychological", **doc)]).status == "fail"
    assert evaluate_type_avoid_rules_qa([_doc("emotional", **doc)]).status == "pass"


def test_avoid_rules_not_applicable_without_docs() -> None:
    assert evaluate_type_avoid_rules_qa([]).status == "not_applicable"


# --- pacing --------------------------------------------------------------------------------


def _beats(*times: float) -> list[dict]:
    return [{"t": t, "action": f"beat {i}"} for i, t in enumerate(times)]


def test_action_clip_with_wide_gaps_is_flagged() -> None:
    doc = _doc("action", beats=_beats(0, 5), clipSeconds=10)
    item = evaluate_type_pacing_qa([doc])
    assert item.status == "fail"
    assert {v["beat_index"] for v in item.metrics["violations"]} == {0, 1}


def test_action_four_second_cut_is_inside_file_b_range() -> None:
    # File B action pacing: 기본 컷 2~4초.
    assert evaluate_type_pacing_qa([_doc("action", beats=_beats(0, 4), clipSeconds=8)]).status == "pass"


def test_action_clip_with_tight_beats_passes() -> None:
    doc = _doc("action", beats=_beats(0, 2, 4, 6), clipSeconds=8)
    assert evaluate_type_pacing_qa([doc]).status == "pass"


def test_emotional_peak_hold_up_to_eight_seconds_passes() -> None:
    doc = _doc("emotional", beats=_beats(0, 2.5), clipSeconds=10)
    assert evaluate_type_pacing_qa([doc]).status == "pass"


def test_short_final_beat_is_an_end_state_hold_not_a_violation() -> None:
    doc = _doc("emotional", beats=_beats(0, 3, 4.5), clipSeconds=5)
    assert evaluate_type_pacing_qa([doc]).status == "pass"


def test_short_gap_before_the_last_beat_is_flagged() -> None:
    doc = _doc("emotional", beats=_beats(0, 0.5, 4), clipSeconds=6)
    item = evaluate_type_pacing_qa([doc])
    assert item.status == "fail"
    assert item.metrics["violations"][0]["beat_index"] == 0


def test_psychological_and_default_ranges() -> None:
    assert evaluate_type_pacing_qa([_doc("psychological", beats=_beats(0, 4, 6), clipSeconds=8)]).status == "pass"
    assert evaluate_type_pacing_qa([_doc("default", beats=_beats(0, 7), clipSeconds=9)]).status == "fail"


def test_pacing_skips_untyped_and_beatless_clips() -> None:
    docs = [_doc("", beats=_beats(0, 9), clipSeconds=10), _doc("action", beats=[], clipSeconds=8)]
    assert evaluate_type_pacing_qa(docs).status == "not_applicable"


# --- camera variety on the Direction Analysis camera ---------------------------------------


def test_da_variety_uses_the_da_camera_per_type() -> None:
    moves = ["fixed"] * 7 + ["push_in", "push_in", "pull_out"]
    assert evaluate_type_camera_variety_qa([_doc("emotional", cameraTechnique=t) for t in moves]).status == "pass"
    assert evaluate_type_camera_variety_qa([_doc("action", cameraTechnique=t) for t in moves]).status == "fail"


def test_da_variety_skips_legacy_clips_and_core_tier() -> None:
    assert evaluate_type_camera_variety_qa([_doc("action", cameraTechnique="")]).status == "not_applicable"
    core = [_doc("action", cameraTechnique="fixed", sceneTier="core") for _ in range(6)]
    item = evaluate_type_camera_variety_qa(core)
    assert item.metrics["by_direction_type"]["action"]["total"] == 0
    assert item.status == "pass"
