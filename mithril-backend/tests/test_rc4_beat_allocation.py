"""Stream C: beat-weighted shot allocation (rc4_beat_shot_allocation_enabled), the Step 4 request and the Step 6 fit.

Invented stories only; every provider is a fake; $0.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_duration, rc3_video
from app.prompts import rc4_beat_plan
from app.prompts.rc3_shot_budget import BUDGET_REQUEST_DURATIONS_SEC, shot_budget
from app.prompts.rc3_templates import (
    ACTIVE_RC3_DIRECTION_ONE_FRAMING_BUDGET_PROMPT,
    direction_editor_template,
)
from app.services.rc4_continuity import allocation, source, step6, story
from app.services.rc4_narrative.schema import validate_plan
from tests.rc4_continuity_plans import clocktower, lighthouse, orchard, script_for

TARGETS = (30, 60, 90, 120, 180)
GRID_4_10 = list(range(4, 11))


def _plans():
    """(name, plan factory, script scene estimates, beat -> scene mapping or None)."""
    return [
        ("lighthouse", lambda t: lighthouse(), [6, 12, 8, 6], None),
        ("orchard", orchard, [8, 8, 4, 10, 20, 10], None),
        ("clocktower", clocktower, [10, 10, 12, 14, 30, 20], None),
    ]


# --- the invented plans are valid plans ---------------------------------------------------------------------------


@pytest.mark.parametrize("target", TARGETS)
def test_the_invented_plans_pass_the_contract(target):
    assert validate_plan(orchard(target)) == []
    assert validate_plan(clocktower(target)) == []


# --- allocation: totals, clip lengths, shot counts ----------------------------------------------------------------


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("name,make,estimates,_", _plans())
def test_allocation_lands_on_the_target_with_allowed_clip_lengths(name, make, estimates, _, target):
    for durations in (BUDGET_REQUEST_DURATIONS_SEC, rc3_duration.DURATIONS):
        record = allocation.allocate(make(target), script_for(estimates), target, durations)
        lengths = [length for s in record["scenes"] for length in s["shotLengthsSec"]]
        # Every shot is a length the provider takes and both Step 6 paths accept (4-10 s).
        assert all(length in GRID_4_10 for length in lengths), (name, target, lengths)
        # The cut is the clips back to back (hard cuts, 0 s each): the total is the target exactly.
        assert sum(lengths) == record["totalSec"] == target
        assert record["deltaSec"] == 0 and record["verdict"] == "fits"
        assert abs(record["totalSec"] - target) <= rc3_duration.tolerance(target)
        assert record["transition"] == {"kind": "cut", "overheadSec": 0.0, "count": len(lengths) - 1}
        # Shot count stays in the existing budget range and matches the slots.
        low, high = shot_budget(target)
        assert low <= record["shotCount"] <= high
        assert record["shotCount"] == len(record["shots"]) == len(lengths)
        for scene in record["scenes"]:
            assert scene["shots"] == len(scene["shotLengthsSec"]) and scene["seconds"] == sum(scene["shotLengthsSec"])


def test_sixty_second_orchard_matches_the_owners_example():
    record = allocation.allocate(orchard(60), script_for([8, 8, 4, 10, 20, 10]), 60, BUDGET_REQUEST_DURATIONS_SEC,
                                 beat_scenes={f"B00{i}": [f"SC{i}"] for i in range(1, 7)})
    seconds = {s["sceneId"]: s["seconds"] for s in record["scenes"]}
    assert seconds == {"SC1": 8, "SC2": 8, "SC3": 4, "SC4": 10, "SC5": 20, "SC6": 10}
    shots = {s["sceneId"]: s["shotLengthsSec"] for s in record["scenes"]}
    assert shots == {"SC1": [4, 4], "SC2": [4, 4], "SC3": [4], "SC4": [5, 5], "SC5": [5, 5, 5, 5], "SC6": [5, 5]}
    assert record["shotCount"] == 13
    assert record["mappedBy"] == story.MAPPED_BY_STORE
    assert record["climax"]["beatId"] == "B005" and record["climax"]["sceneIds"] == ["SC5"]


@pytest.mark.parametrize("target", TARGETS)
def test_the_climax_gets_the_most_time_when_the_plan_says_so(target):
    for make, estimates in ((orchard, [8, 8, 4, 10, 20, 10]), (clocktower, [10, 10, 12, 14, 30, 20])):
        record = allocation.allocate(make(target), script_for(estimates), target, BUDGET_REQUEST_DURATIONS_SEC)
        climax = next(s for s in record["scenes"] if s["climax"])
        assert climax["seconds"] == max(s["seconds"] for s in record["scenes"])
        assert climax["protected"]
        if climax["seconds"] >= 8:  # room for action and reaction
            assert climax["shots"] >= allocation.CLIMAX_MIN_SHOTS


def test_scene_seconds_follow_the_plan_not_the_script_estimates():
    # The script thinks the minor scene is long and the climax short; the plan decides.
    record = allocation.allocate(orchard(60), script_for([8, 8, 30, 10, 4, 10]), 60, BUDGET_REQUEST_DURATIONS_SEC,
                                 beat_scenes={f"B00{i}": [f"SC{i}"] for i in range(1, 7)})
    by = {s["sceneId"]: s["seconds"] for s in record["scenes"]}
    assert by["SC5"] == 20 and by["SC3"] == 4
    assert record["mappedBy"] == story.MAPPED_BY_STORE


def test_a_plan_scene_id_is_never_read_as_a_script_scene_id():
    # The plan's scene ids are source scenes; "SC5" in the plan says nothing about the script's SC5. Without B's
    # mapping or shared refs the beats are laid out by story order.
    plan = orchard(60)
    beats = story.on_screen_beats(plan, 60)
    assert story.map_beats(plan, beats, script_for([30, 10, 5, 5, 5, 5])) == story.MAPPED_BY_ORDER
    assert [b.scene_ids for b in beats][:2] == [["SC1"], ["SC1"]]


def test_a_scene_no_beat_lands_in_keeps_the_shortest_clip_taken_from_a_minor_scene():
    plan = orchard(60)
    script = script_for([8, 8, 4, 10, 20, 10, 5])  # SC7: a script scene with no plan beat
    record = allocation.allocate(plan, script, 60, BUDGET_REQUEST_DURATIONS_SEC)
    by = {s["sceneId"]: s for s in record["scenes"]}
    assert by["SC7"]["seconds"] == 4 and by["SC7"]["beatIds"] == []
    assert sum(s["seconds"] for s in record["scenes"]) == 60
    # The climax and resolution keep at least what the plan gave them, scaled.
    assert by["SC5"]["seconds"] >= 19 and by["SC6"]["seconds"] >= 9


def test_minor_scenes_give_seconds_first_when_floors_need_them():
    scenes = [
        {"raw": 1.0, "rank": 0, "protected": False},  # minor, below the shortest clip
        {"raw": 9.0, "rank": 0, "protected": False},  # minor
        {"raw": 10.0, "rank": 2, "protected": False},  # major
        {"raw": 10.0, "rank": 3, "protected": True},  # climax
    ]
    allocation._whole_seconds(scenes, 30, 4)
    assert [s["seconds"] for s in scenes] == [4, 6, 10, 10]


def test_mapping_order_store_then_refs_then_story_order():
    plan = orchard(60).model_dump()
    plan["beats"][0]["event_refs"] = ["E3"]  # an additive field Stream B adds; read from the dict form
    beats = story.on_screen_beats(plan, 60)
    story.map_beats(plan, beats, script_for([8] * 6), {"B002": ["SC6"], "B009": ["SC1"]})
    by = {b.beat_id: (b.scene_ids, b.mapped_by) for b in beats}
    assert by["B002"] == (["SC6"], story.MAPPED_BY_STORE)
    assert by["B001"] == (["SC3"], story.MAPPED_BY_REFS)
    # B003's plan scene_id "SC3" is ignored: it follows its story neighbour B002.
    assert by["B003"] == (["SC6"], story.MAPPED_BY_ORDER)
    # No scene ids at all: the plan is laid over the script by order.
    plain = lighthouse()
    laid = story.on_screen_beats(plain, 30)
    assert story.map_beats(plain, laid, script_for([6, 12, 8, 6])) == story.MAPPED_BY_ORDER
    order = [s for b in laid for s in b.scene_ids]
    assert order == sorted(order) and order[0] == "SC1" and order[-1] == "SC4"


def test_no_allocation_without_target_script_or_beats():
    assert allocation.allocate(orchard(), script_for([8]), None) is None
    assert allocation.allocate(orchard(), script_for([8]), 0) is None
    assert allocation.allocate(orchard(), {"scenes": []}, 60) is None


@pytest.mark.parametrize("target", TARGETS)
def test_a_gap_grid_still_gets_allowed_lengths_and_the_target(target):
    record = allocation.allocate(orchard(target), script_for([8, 8, 4, 10, 20, 10]), target, [5, 8, 10])
    lengths = [length for scene in record["scenes"] for length in scene["shotLengthsSec"]]
    assert all(length in (5, 8, 10) for length in lengths)
    # The misses of single scenes are moved onto others: the episode lands on the target or as close as 5/8/10 allow.
    assert sum(lengths) == record["totalSec"]
    assert abs(record["totalSec"] - target) <= 1 and record["verdict"] == "fits"


def test_too_many_scenes_for_the_target_skips_the_allocation_and_says_why():
    record = allocation.allocate(orchard(30), script_for([4] * 8), 30, BUDGET_REQUEST_DURATIONS_SEC)
    assert record == {"version": allocation.VERSION, "skipped": allocation.SKIPPED_TOO_MANY_SCENES, "targetSec": 30,
                      "sceneCount": 8, "minClipSec": 4, "neededSec": 32}
    assert not step6.usable(record)


def test_the_climax_second_shot_stays_within_the_budget_high():
    # 12 scenes for 52 s: the budget's high is 12 shots, so the climax keeps one shot rather than making 13.
    plan = orchard(52)
    record = allocation.allocate(plan, script_for([4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4]), 52,
                                 BUDGET_REQUEST_DURATIONS_SEC)
    assert shot_budget(52) == (8, 12)
    assert record["shotCount"] == 12 and record["withinShotBudget"]
    assert sum(s["seconds"] for s in record["scenes"]) == 52
    # With room, the climax gets its two shots.
    roomy = allocation.allocate(orchard(60), script_for([8, 8, 4, 10, 20, 10]), 60, BUDGET_REQUEST_DURATIONS_SEC)
    assert next(s for s in roomy["scenes"] if s["climax"])["shots"] >= 2


def test_more_scenes_than_the_budget_high_is_recorded_not_hidden():
    record = allocation.allocate(orchard(52), script_for([4] * 13), 52, BUDGET_REQUEST_DURATIONS_SEC)
    assert record["shotCount"] == 13 and record["withinShotBudget"] is False and record["totalSec"] == 52


def test_compressed_members_get_no_phantom_second_and_shots_show_the_compression():
    plan = lighthouse().model_dump()
    # The plan gives the compression's seconds to its first member only.
    for beat in plan["beats"]:
        if beat["beat_id"] == "B001":
            beat["estimated_duration_sec"] = 7.0
        if beat["beat_id"] == "B002":
            beat["estimated_duration_sec"] = 0.0
    beats = {b.beat_id: b for b in story.on_screen_beats(plan, 30)}
    assert beats["B002"].seconds == 0 and beats["B002"].group == ("B001", "B002")
    assert sum(b.seconds for b in beats.values()) == pytest.approx(30)
    record = allocation.allocate(plan, script_for([6, 12, 8, 6]), 30, BUDGET_REQUEST_DURATIONS_SEC,
                                 beat_scenes={"B001": ["SC1"], "B002": ["SC1"], "B003": ["SC2"], "B004": ["SC2"],
                                              "B005": ["SC2"], "B006": ["SC3"], "B007": ["SC4"]})
    opening = [s for s in record["shots"] if s["sceneId"] == "SC1"]
    into = plan["adaptation"]["compressed"][0]["into"]
    assert all(s["now"] == into for s in opening)
    assert all(set(s["beatIds"]) == {"B001", "B002"} for s in opening)  # the members travel together


# --- per-shot context ---------------------------------------------------------------------------------------------


def test_every_shot_knows_before_now_next_and_why():
    record = allocation.allocate(orchard(60), script_for([8, 8, 4, 10, 20, 10]), 60, BUDGET_REQUEST_DURATIONS_SEC)
    shots = record["shots"]
    assert shots[0]["before"] == "the episode opens" and shots[-1]["next"] == "the episode ends"
    for prev, cur in zip(shots, shots[1:]):
        assert cur["before"] == prev["now"] and prev["next"] == cur["now"]
    assert all(s["why"] for s in shots)
    climax = [s for s in shots if s["climax"]]
    assert climax and all(s["sceneId"] == "SC5" for s in climax)
    assert climax[0]["why"].startswith("the climax (decision)")
    assert any("holds on a critical moment" in s["why"] for s in climax[1:])
    inciting = next(s for s in shots if "B002" in s["beatIds"])
    assert "Mira learns: The valley dam will flood the orchard in spring." in inciting["why"]
    resolution = next(s for s in shots if "B006" in s["beatIds"])
    assert "pays off: Oren offers to buy the trees as cuttings." in resolution["why"]


def test_prompt_view_is_the_plan_in_snake_case():
    record = allocation.allocate(orchard(60), script_for([8, 8, 4, 10, 20, 10]), 60, BUDGET_REQUEST_DURATIONS_SEC)
    view = allocation.prompt_view(record)
    assert view["target_duration_sec"] == 60 and view["total_sec"] == 60
    assert view["clip_lengths_sec"] == [4, 10] and view["transition"] == "hard cut, 0 s"
    assert view["climax"]["beat_id"] == "B005"
    climax_scene = next(s for s in view["scenes"] if s["climax"])
    assert climax_scene["importance"] == "critical" and climax_scene["beats"][0]["role"] == "climax"
    assert set(view["shot_slots"][0]) == {"slot", "scene_id", "seconds", "before", "now", "next", "why", "climax"}


# --- templates ----------------------------------------------------------------------------------------------------


def test_blocks_are_appended_last_and_nothing_changes_without_a_field():
    base = ACTIVE_RC3_DIRECTION_ONE_FRAMING_BUDGET_PROMPT
    assert rc4_beat_plan.extend(base, {}) is base
    beats = rc4_beat_plan.extend(base, {"beat_plan": {}})
    assert beats.render() == base.render() + "\n\n" + rc4_beat_plan.RC4_BEAT_PLAN_RULES
    assert beats.id == f"{base.id}_beats" and beats.version == f"{base.version}.beats-v1"
    both = rc4_beat_plan.extend(base, {"beat_plan": {}, "story_continuity": {}})
    assert both.render() == beats.render() + "\n\n" + rc4_beat_plan.RC4_STORY_CONTINUITY_RULES
    assert both.content_hash != beats.content_hash != base.content_hash
    editor = direction_editor_template(True)
    assert rc4_beat_plan.with_beat_plan(editor).render().startswith(editor.render())


# --- Step 6: fill and trim by importance --------------------------------------------------------------------------


def _roles(**ranks):
    return {sid: {"rank": r[0], "protected": r[1], "climax": False, "known": True} for sid, r in ranks.items()}


def test_trim_takes_minor_shots_first_and_never_the_climax_or_resolution():
    lengths = {"A": 8, "B": 8, "C": 8, "D": 8, "E": 8}  # 40 s for a 30 s target
    share = {"A": 5, "B": 5, "C": 6, "D": 8, "E": 6}
    roles = _roles(A=(0, False), B=(2, False), C=(1, False), D=(3, True), E=(3, True))
    out, filled, trimmed, held = step6.fit(lengths, share, roles, 30, GRID_4_10)
    assert sum(out.values()) == 30 and filled == {}
    assert out["D"] == 8 and out["E"] == 8  # climax and resolution untouched
    # Minor gives all it can first (8 -> 4), then supporting (8 -> 4), and only then major (8 -> 6).
    assert out == {"A": 4, "B": 6, "C": 4, "D": 8, "E": 8}
    assert list(trimmed) == ["A", "C", "B"]
    assert held == []


def test_trim_never_goes_below_a_floor_or_the_target():
    lengths = {"A": 8, "B": 8}
    roles = _roles(A=(0, False), B=(0, False))
    out, _, trimmed, _ = step6.fit(lengths, {"A": 4, "B": 4}, roles, 13, GRID_4_10, floors={"A": 7})
    assert out["A"] == 7 and sum(out.values()) == 13
    out, _, _, _ = step6.fit({"A": 8, "B": 8}, {"A": 4, "B": 4}, roles, 15, [5, 8, 10])
    assert sum(out.values()) >= 15  # a gap grid stops above the target rather than under it


def test_protected_shots_over_their_share_are_reported_not_cut():
    out, _, _, held = step6.fit({"A": 10, "B": 4}, {"A": 5, "B": 4}, _roles(A=(3, True), B=(0, False)), 9, GRID_4_10)
    assert out == {"A": 10, "B": 4} and held == ["A"]


def test_fill_goes_to_the_most_important_of_equal_needs():
    out, filled, trimmed, _ = step6.fit({"A": 4, "B": 4}, {"A": 6, "B": 6}, _roles(A=(0, False), B=(3, True)), 9,
                                        GRID_4_10)
    assert sum(out.values()) == 9 and trimmed == {}
    assert out["B"] >= out["A"] and "B" in filled


@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("name,make,estimates,_", _plans())
def test_step6_brings_a_direction_made_with_the_allocation_to_the_target(name, make, estimates, _, target):
    """A direction that took the allocation's shot counts, then Step 6 from its record: exactly the target."""
    script = script_for(estimates)
    record = allocation.allocate(make(target), script, target, BUDGET_REQUEST_DURATIONS_SEC)
    shots = [{"shot_id": f"{s['sceneId']}_SH{i}", "scene_id": s["sceneId"]}
             for s in record["scenes"] for i in range(s["shots"])]
    direction = {"shots": shots}
    shares = step6.shares(script, direction, record, rc3_video.shot_shares(script, direction))
    roles = step6.shot_roles(direction, record)
    lengths = rc3_video.shot_lengths(script, direction, BUDGET_REQUEST_DURATIONS_SEC, shares)
    out, _, _, _ = step6.fit(lengths, shares, roles, target, BUDGET_REQUEST_DURATIONS_SEC)
    assert sum(out.values()) == target
    assert all(v in BUDGET_REQUEST_DURATIONS_SEC for v in out.values())


@pytest.mark.parametrize("target", TARGETS)
def test_step6_with_one_shot_more_or_less_per_scene_still_fits(target):
    script = script_for([8, 8, 4, 10, 20, 10])
    record = allocation.allocate(orchard(target), script, target, BUDGET_REQUEST_DURATIONS_SEC)
    shots = []
    for n, s in enumerate(record["scenes"]):
        count = max(1, s["shots"] + (1 if n % 2 else -1))
        shots += [{"shot_id": f"{s['sceneId']}_SH{i}", "scene_id": s["sceneId"]} for i in range(count)]
    direction = {"shots": shots}
    shares = step6.shares(script, direction, record, {})
    roles = step6.shot_roles(direction, record)
    lengths = rc3_video.shot_lengths(script, direction, BUDGET_REQUEST_DURATIONS_SEC, shares)
    out, _, trimmed, held = step6.fit(lengths, shares, roles, target, BUDGET_REQUEST_DURATIONS_SEC)
    unprotected = [sid for sid, r in roles.items() if not r["protected"]]
    protected = [sid for sid, r in roles.items() if r["protected"]]
    if 4 * len(unprotected) + sum(lengths[sid] for sid in protected) <= target:
        assert sum(out.values()) == target
    else:
        # More shots than the target holds: every unprotected shot is at the shortest clip, the climax and the
        # resolution keep their length, and Step 6 records them as over their share.
        assert all(out[sid] == 4 for sid in unprotected)
        assert sum(out.values()) > target and set(held) <= set(protected)
    assert sum(out.values()) >= target  # Step 6's own check: never short of the target
    assert all(out[sid] >= lengths[sid] for sid in protected)  # never cut


@pytest.mark.parametrize("target", TARGETS)
def test_planner_weights_give_minor_seconds_first_and_keep_the_climax(target):
    script = script_for([8, 8, 4, 10, 20, 10])
    record = allocation.allocate(orchard(target), script, target, rc3_duration.DURATIONS)
    shots = [{"shot_id": f"{s['sceneId']}_SH{i}", "scene_id": s["sceneId"], "primary_beat_ids": []}
             for s in record["scenes"] for i in range(s["shots"])]
    direction = {"shots": shots}
    shares = step6.shares(script, direction, record, {})
    roles = step6.shot_roles(direction, record)
    needs = step6.weigh_needs(rc3_duration.needs(direction, script, None, shares), roles)
    solved = rc3_duration.solve(needs, target)
    assert solved["verdict"] == rc3_duration.FITS and abs(solved["plannedTotalSec"] - target) <= 1
    lengths = rc3_duration.lengths(solved)
    for sid, role in roles.items():
        if role["protected"]:
            assert lengths[sid] >= int(shares[sid])


def test_planner_needs_without_weights_are_solved_exactly_as_before():
    direction = {"shots": [{"shot_id": f"SH{i}", "scene_id": "SC1", "primary_beat_ids": []} for i in range(3)]}
    needs = rc3_duration.needs(direction, script_for([20]), None, {"SH0": 4.0, "SH1": 9.0, "SH2": 7.0})
    assert "weight" not in needs[0] and "floorSec" not in needs[0]
    assert rc3_duration._cost(needs[1], 6) == 3.0
    assert rc3_duration._bounds(needs[0]) == (4, 10)


def test_fit_record_says_what_changed():
    roles = _roles(A=(0, False), B=(3, True))
    rec = step6.fit_record(18, {"A": 4, "B": 10}, 14, {}, {"A": 8}, [], roles)
    assert rec["totalSec"] == 14 and rec["deltaSec"] == 0 and rec["withinTolerance"]
    assert rec["trimmed"] == {"A": 8} and rec["protectedShots"] == ["B"]


# --- the source is fail-open --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_source_without_stream_b_store_is_none(monkeypatch):
    async def missing(name, project_id, run_id):
        return None

    monkeypatch.setattr(source, "_store_call", missing)
    assert await source.load("p", "r") is None


@pytest.mark.asyncio
async def test_source_read_failure_is_none_and_mapping_is_optional(monkeypatch):
    plan = orchard()

    async def broken(name, project_id, run_id):
        raise RuntimeError("store down")

    monkeypatch.setattr(source, "_store_call", broken)
    assert await source.load("p", "r") is None

    async def plan_only(name, project_id, run_id):
        if name == "load_beat_scenes":
            raise RuntimeError("no mapping")
        return plan

    monkeypatch.setattr(source, "_store_call", plan_only)
    assert await source.load("p", "r") == (plan, None)


@pytest.mark.asyncio
async def test_store_call_tolerates_a_missing_store_module(caplog, monkeypatch):
    import sys

    import app.services.rc4_narrative as package

    # Once Stream B's store has been imported (by any earlier test), ``from package import store`` finds it as the
    # package's attribute and never consults sys.modules, so the attribute goes too while the module is "missing".
    monkeypatch.delattr(package, "store", raising=False)
    real = sys.modules.pop("app.services.rc4_narrative.store", None)
    try:
        sys.modules["app.services.rc4_narrative.store"] = None  # import raises ModuleNotFoundError for this name
        with caplog.at_level("WARNING"):
            assert await source._store_call("load_narrative_plan", "p", "r") is None
        assert "rc4_narrative.store is missing" in caplog.text
    finally:
        del sys.modules["app.services.rc4_narrative.store"]
        if real is not None:
            sys.modules["app.services.rc4_narrative.store"] = real


@pytest.mark.asyncio
async def test_a_missing_loader_is_logged_and_another_missing_module_is_not_swallowed(monkeypatch, caplog):
    import sys
    import types

    fake = types.ModuleType(source.STORE_MODULE)
    monkeypatch.setitem(sys.modules, source.STORE_MODULE, fake)
    import app.services.rc4_narrative as package

    monkeypatch.setattr(package, "store", fake, raising=False)
    with caplog.at_level("WARNING"):
        assert await source._store_call("load_beat_scenes", "p", "r") is None
    assert "load_beat_scenes is missing" in caplog.text

    async def broken_import(name, project_id, run_id):
        raise ModuleNotFoundError("No module named 'some_dependency'", name="some_dependency")

    monkeypatch.setattr(source, "_store_call", broken_import)
    caplog.clear()
    with caplog.at_level("WARNING"):
        assert await source.load("p", "r") is None  # load still fails open, but it is logged, not silent
    assert "narrative plan not read" in caplog.text


def test_store_call_reraises_a_missing_dependency_of_the_store():
    import asyncio
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "app.services.rc4_narrative" and args and args[2] and "store" in args[2]:
            raise ModuleNotFoundError("No module named 'some_dependency'", name="some_dependency")
        return real_import(name, *args, **kwargs)

    builtins.__import__ = fake_import
    try:
        with pytest.raises(ModuleNotFoundError):
            asyncio.run(source._store_call("load_narrative_plan", "p", "r"))
    finally:
        builtins.__import__ = real_import


def test_unmeasured_dialogue_is_floored_on_its_estimate():
    script = script_for([10, 10], speaker="MIRA", lines={1: "이 과수원은 봄이 오면 물에 잠기고, 우리는 모든 나무를 옮겨야 해요."})
    direction = {"shots": [
        {"shot_id": "A", "scene_id": "SC1", "primary_beat_ids": ["S01_B01", "S01_B02"]},
        {"shot_id": "B", "scene_id": "SC2", "primary_beat_ids": ["S02_B01"]},
    ]}
    floors = step6.speech_floors({}, GRID_4_10, None, None, direction=direction, script=script)
    assert floors["A"] >= 6 and "B" not in floors
    roles = {"A": {"rank": 0, "protected": False}, "B": {"rank": 0, "protected": False}}
    out, _, _, _ = step6.fit({"A": 10, "B": 10}, {"A": 4, "B": 4}, roles, 8, GRID_4_10, floors)
    assert out["A"] == floors["A"] and out["B"] == 4  # the line keeps its time; the action shot gives
    # Without the direction (the base call) nothing is floored.
    assert step6.speech_floors({}, GRID_4_10, None) == {}


# --- Step 4: the direction handler --------------------------------------------------------------------------------

from tests.test_rc3_direction_handler import _process, direction_reply, env  # noqa: E402,F401


def _with_plan(env, monkeypatch, plan, beat_scenes=None):  # noqa: F811
    from app.workers.handlers import rc3_direction_generation as handler

    async def load(project_id, run_id):
        return plan, beat_scenes

    monkeypatch.setattr(handler.narrative_source, "load", load)
    env.runs.run["brief"] = {**env.runs.run["brief"], "target_duration_sec": 30}
    return handler


@pytest.mark.asyncio
async def test_switch_off_sends_exactly_the_base_request_even_with_a_plan(env, monkeypatch):  # noqa: F811
    handler = _with_plan(env, monkeypatch, lighthouse())
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", False)
    monkeypatch.setattr(handler.settings, "rc4_continuity_checks_enabled", False)
    loads = []
    monkeypatch.setattr(handler.narrative_source, "load", lambda *a: loads.append(a))
    await _process(env, [direction_reply()])
    off = copy.deepcopy(env.provider.calls[0])
    assert loads == []  # nothing is read
    assert "beatAllocation" not in env.runs.doc and "continuity" not in env.runs.doc
    assert "allocatedShots" not in env.runs.doc["shotBudget"]
    # The same request a run with the switch on but no plan sends.
    env.runs.doc = {"assets": env.runs.doc["assets"], "status": "running"}
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_continuity_checks_enabled", True)

    async def no_plan(project_id, run_id):
        return None

    monkeypatch.setattr(handler.narrative_source, "load", no_plan)
    await _process(env, [direction_reply()])
    assert env.provider.calls[0] == off
    assert "beatAllocation" not in env.runs.doc and "continuity" not in env.runs.doc


@pytest.mark.asyncio
async def test_allocation_on_sends_beat_plan_with_its_block_and_records_it(env, monkeypatch):  # noqa: F811
    handler = _with_plan(env, monkeypatch, lighthouse())
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_continuity_checks_enabled", False)
    await _process(env, [direction_reply()])
    assert env.provider.calls[0]["meta"]["prompt_version"].endswith(".beats-v1")
    record = env.runs.doc["beatAllocation"]
    assert record["totalSec"] == 30 and record["version"] == allocation.VERSION
    assert env.runs.doc["shotBudget"]["allocatedShots"] == record["shotCount"]
    uploaded = [v for k, v in env.uploads.items() if k.endswith("03_direction.json")][0]
    assert uploaded["request"]["system"].endswith("\n\n" + rc4_beat_plan.RC4_BEAT_PLAN_RULES)
    assert uploaded["request"]["user"]["beat_plan"] == allocation.prompt_view(record)
    assert "story_continuity" not in uploaded["request"]["user"]
    assert env.runs.doc["status"] == "ready"


@pytest.mark.asyncio
async def test_a_plan_that_breaks_the_allocation_never_costs_the_direction(env, monkeypatch):  # noqa: F811
    handler = _with_plan(env, monkeypatch, lighthouse())
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", True)

    def boom(*a, **k):
        raise ValueError("bad plan")

    monkeypatch.setattr(handler.beat_allocation, "allocate", boom)
    result = await _process(env, [direction_reply()])
    assert result["status"] == "completed"
    uploaded = [v for k, v in env.uploads.items() if k.endswith("03_direction.json")][0]
    assert "beat_plan" not in uploaded["request"]["user"]
    assert "beatAllocation" not in env.runs.doc


# --- off vs base: the recorded base requests (E-02 golden) are unchanged with both switches on and no usable plan


@pytest.mark.asyncio
@pytest.mark.parametrize("plan", [None, {"beats": [], "adaptation": {"kept_beat_ids": []}}], ids=["no-plan", "empty"])
async def test_on_without_a_usable_plan_sends_the_recorded_base_requests(monkeypatch, plan):
    import json as _json

    from app.workers.handlers import rc3_direction_generation as direction_handler
    from tests import rc4_direction_source_cases as cases
    from tests.test_rc4_direction_source_off import GOLDEN_PATH, _key

    async def load(project_id, run_id):
        return None if plan is None else (plan, None)

    monkeypatch.setattr(direction_handler.settings, "rc4_beat_shot_allocation_enabled", True)
    monkeypatch.setattr(direction_handler.settings, "rc4_continuity_checks_enabled", True)
    monkeypatch.setattr(direction_handler.narrative_source, "load", load)
    golden = _json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["requests"]
    name, state = "qa_s1", "reading"
    got = await cases.capture(monkeypatch, name, state, source_on=False)
    digests = {_key(name, state, n): cases.digest(cases.sent(c)) for n, c in enumerate(got.calls)}
    assert digests and digests == {k: v for k, v in golden.items() if k.startswith(f"{name}.{state}.")}
    assert not any("beatAllocation" in w or "continuity" in w for w in got.writes)
