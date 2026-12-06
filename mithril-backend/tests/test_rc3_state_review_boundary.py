"""PV12b-F1 / F2 / F3 in the review replay: a scene staged across a boundary that changed its inherited state carries
``stateBoundary`` on its record; ``replay`` (the K-1 self-check and every owner answer) re-applies exactly that
boundary (``rc3_state_v2.boundary_state`` on the exit it inherits, with the stored same-person map) before evaluating
the scene, and rewrites what was done (``boundaries_of``: read in full or refused, 409 ``boundary_invalid``). Records
that carry none replay exactly as before. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_state_review as rs
from tests.test_rc3_staging_v4_boundary import ITEMS, ON, PEOPLE, S01, S02, S03, stage

XFAIL = pytest.mark.xfail(strict=True, reason="PV12b-F1/F2/F3: not built yet (xfail-first)")

SCRIPT = {"scenes": [S01, S02, S03]}
INPUTS = ("from", "to", "cast", "items")


def check(records):
    return rs.self_check(records, rs.state_chain(SCRIPT, records), rs.script_beats(SCRIPT))


@pytest.mark.asyncio
@XFAIL
async def test_records_without_the_key_read_as_no_boundary_and_replay_as_before():
    out, _ = await stage(people=dict(PEOPLE))
    assert rs.boundaries_of(out) == {"S01": None, "S02": None, "S03": None}
    assert check(out) == []


@pytest.mark.asyncio
@XFAIL
async def test_a_chain_staged_across_boundaries_replays_to_itself():
    out, _ = await stage(people=dict(PEOPLE), **ON)
    marks = rs.boundaries_of(out)
    assert marks["S01"] is None
    assert marks["S02"] == {k: out["S02"]["stateBoundary"][k] for k in INPUTS}
    assert marks["S03"] == {k: out["S03"]["stateBoundary"][k] for k in INPUTS}
    replayed = rs.replay(out, rs.state_chain(SCRIPT, out), rs.script_beats(SCRIPT))["records"]
    assert replayed == out
    assert replayed["S02"]["violations"] == [] and replayed["S03"]["violations"] == []


@pytest.mark.asyncio
@XFAIL
async def test_without_its_mark_a_scene_replays_as_today_and_differs():
    out, _ = await stage(people=dict(PEOPLE), **ON)
    del out["S02"]["stateBoundary"]
    assert "S02" in check(out)


@pytest.mark.asyncio
@XFAIL
async def test_the_report_is_rewritten_from_the_replay():
    out, _ = await stage(people=dict(PEOPLE), **ON)
    stale = copy.deepcopy(out)
    stale["S02"]["stateBoundary"]["left"] = []
    replayed = rs.replay(stale, rs.state_chain(SCRIPT, stale), rs.script_beats(SCRIPT))["records"]
    assert replayed["S02"]["stateBoundary"] == out["S02"]["stateBoundary"]


@pytest.mark.asyncio
@XFAIL
async def test_replay_uses_the_stored_map_for_the_persons_new_id():
    out, _ = await stage(people=dict(PEOPLE), **ON)
    no_map = copy.deepcopy(out)
    for record in no_map.values():
        record.pop("statePeople", None)
    assert check(no_map) == ["S03"]


def _refused(records, scene_id, why):
    with pytest.raises(rs.StateReviewRefusedError) as caught:
        rs.boundaries_of(records)
    assert caught.value.code == rs.BOUNDARY_INVALID and caught.value.status == 409
    assert str(caught.value) == (f"The stored boundary mark of scene {scene_id} cannot be read ({why}); only a "
                                 "re-run clears it")
    assert check(records) and check(records)[0].startswith("boundary_invalid: ")


GOOD = {"from": "L_A", "to": "L_B", "cast": ["C_A"], "items": ["I_A"], "left": ["x"], "released": [],
        "renamed": {"C_O": "C_A"}, "known": []}


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [
    True, None, "mark", [], {}, {**GOOD, "extra": 1}, {k: v for k, v in GOOD.items() if k != "known"},
    {**GOOD, "from": 1}, {**GOOD, "to": []}, {**GOOD, "cast": "C_A"}, {**GOOD, "cast": [1]}, {**GOOD, "items": None},
    {**GOOD, "items": [None]}, {**GOOD, "left": "x"}, {**GOOD, "released": [2]}, {**GOOD, "known": {}},
    {**GOOD, "renamed": []}, {**GOOD, "renamed": {"C_O": 1}}, {**GOOD, "renamed": {1: "C_A"}}],
    ids=["true", "none", "text", "list", "empty", "extra_key", "missing_key", "from_int", "to_list", "cast_text",
         "cast_int", "items_none", "items_none_id", "left_text", "released_int", "known_map", "renamed_list",
         "renamed_int_value", "renamed_int_key"])
@XFAIL
async def test_a_mark_that_is_not_a_boundary_mark_is_refused(bad):
    out, _ = await stage(people=dict(PEOPLE), **ON)
    out["S03"]["stateBoundary"] = copy.deepcopy(bad)
    _refused(out, "S03", "it is not a boundary mark")


@pytest.mark.asyncio
@pytest.mark.parametrize("place", [None, "L_A"], ids=["none", "text"])
@XFAIL
async def test_a_mark_may_name_no_place(place):
    out, _ = await stage(people=dict(PEOPLE), **ON)
    mark = {**GOOD, "from": place, "to": place}
    out["S03"]["stateBoundary"] = mark
    assert rs.boundaries_of(out)["S03"] == {k: mark[k] for k in INPUTS}


@pytest.mark.asyncio
@XFAIL
async def test_a_scene_with_no_staging_result_never_carries_the_mark():
    out, _ = await stage(people=dict(PEOPLE), **ON)
    out["S04"] = {"graph": None, "error": "boom", "stateBoundary": copy.deepcopy(GOOD)}
    _refused(out, "S04", "a scene with no staging result carries it")


@pytest.mark.parametrize("call", [("keep_inherited", "a long enough reason"), ("not_an_answer", ""),
                                  ("accept_staged", "short")])
@XFAIL
def test_an_answer_is_refused_on_an_unreadable_mark_before_the_answer_and_its_reason(call):
    from tests.test_rc3_state_review_facts import answer, open_items, review

    doc, run = review()
    bad = copy.deepcopy(doc)
    staged = next(record for record in bad["sceneGraphs"].values() if record.get("graph"))
    staged["stateBoundary"] = "yes"
    kind, reason = call
    with pytest.raises(rs.StateReviewRefusedError) as caught:
        answer(bad, run, [], open_items(doc)[0], kind, reason=reason)
    assert (caught.value.code, caught.value.status) == (rs.BOUNDARY_INVALID, 409)


@pytest.mark.parametrize("stored", [pytest.param(None, id="none"),
                                    pytest.param({**GOOD, "from": "L_HOME", "to": "L_FOREST"}, id="mark", marks=XFAIL)])
def test_the_m27_evaluation_script_evaluates_the_first_reply_on_the_crossed_state(monkeypatch, stored):
    """As ``stage_scenes`` evaluated it: the inherited exit crossed with the stored mark and map, unchanged without."""
    from types import SimpleNamespace

    from app.core import rc3_state_v2 as v2
    from scripts import rc3_e1d_evaluation as ev

    seen = []

    def fake(scene, inherited, **kw):
        seen.append(inherited)
        return {"violations": [], "findings": []}

    monkeypatch.setattr(v2, "evaluate_scene", fake)
    exit_ = {"characters": {"C_O": {"present": True, "conditions": []}},
             "props": {"x": {"holder": None, "contained_in": None, "zone": "z"}}, "openings": {}, "prov": {}}
    record = {"graph": {"scene": {}}, "stateFacts": None, **({"stateBoundary": stored} if stored else {})}
    run = SimpleNamespace(release=lambda sid: "positions", records={"S03": record}, geo={"S03": None},
                          scenes={"S03": {"beats": []}}, inherited=lambda sid: copy.deepcopy(exit_),
                          reader=lambda sid: {})
    assert ev._m27_first_brief(run, "S03", {"scene": {}}) == ([], [])
    [inherited] = seen
    if stored:
        assert inherited == v2.boundary_state(exit_, {k: stored[k] for k in INPUTS}, None)[0]
        assert inherited["elsewhere"] == {"L_HOME": exit_["props"]} and inherited["props"] == {}
    else:
        assert inherited == exit_


@XFAIL
def test_the_m27_evaluation_script_refuses_a_malformed_mark_as_replay_does(monkeypatch):
    from types import SimpleNamespace

    from app.core import rc3_state_v2 as v2
    from scripts import rc3_e1d_evaluation as ev

    monkeypatch.setattr(v2, "evaluate_scene", lambda *a, **k: pytest.fail("evaluated with a malformed mark"))
    record = {"graph": {"scene": {}}, "stateFacts": None, "stateBoundary": "yes"}
    run = SimpleNamespace(release=lambda sid: "positions", records={"S03": record}, geo={"S03": None},
                          scenes={"S03": {"beats": []}}, inherited=lambda sid: None, reader=lambda sid: {})
    with pytest.raises(rs.StateReviewRefusedError) as caught:
        ev._m27_first_brief(run, "S03", {"scene": {}})
    assert caught.value.code == rs.BOUNDARY_INVALID

