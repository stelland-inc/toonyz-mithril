"""PV12-F2b in the review replay: a scene staged with refinements carries ``stateRefinements: {"mentions": ...}`` on its
record; ``replay`` (the K-1 self-check and every owner answer) evaluates exactly those scenes with those mentions
(``refinements_of``: read in full or refused, 409 ``refinements_invalid``). Records that carry none replay exactly as
before (no keyword). Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_state_review as rs
from tests.test_rc3_staging_v4_refinement import ON, PEOPLE, S02, S03, SHOWN_MENTIONS, stage

SCRIPT = {"scenes": [S02, S03]}


def check(records):
    return rs.self_check(records, rs.state_chain(SCRIPT, records), rs.script_beats(SCRIPT))


@pytest.mark.asyncio
async def test_records_without_the_key_read_as_no_refinements_and_replay_as_before():
    out, _ = await stage(people=dict(PEOPLE))
    assert rs.refinements_of(out) == {"S02": None, "S03": None}
    assert check(out) == []


@pytest.mark.asyncio
async def test_a_scene_staged_with_refinements_replays_with_them():
    out, _ = await stage(people=dict(PEOPLE), **ON)
    assert rs.refinements_of(out) == {"S02": None, "S03": SHOWN_MENTIONS}
    replayed = rs.replay(out, rs.state_chain(SCRIPT, out), rs.script_beats(SCRIPT))["records"]
    assert replayed == out and [v["code"] for v in replayed["S03"]["violations"]] == ["CONDITION_REFINED"]


@pytest.mark.asyncio
async def test_a_changed_stored_mention_is_seen_as_a_mismatch():
    out, _ = await stage(people=dict(PEOPLE), **ON)
    out["S03"]["stateRefinements"] = {"mentions": {}}
    assert check(out) == ["S03"]


def _refused(records, scene_id, why):
    with pytest.raises(rs.StateReviewRefusedError) as caught:
        rs.refinements_of(records)
    assert caught.value.code == rs.REFINEMENTS_INVALID and caught.value.status == 409
    assert str(caught.value) == (f"The stored refinement mark of scene {scene_id} cannot be read ({why}); only a "
                                 "re-run clears it")
    assert check(records) and check(records)[0].startswith("refinements_invalid: ")


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [True, False, None, 1, "true", [], {}, {"mentions": []}, {"mentions": {"C_A": "P1"}},
                                 {"mentions": {"C_A": [1]}}, {"mentions": {1: ["P1"]}}, {"mentions": {}, "x": 1}],
                         ids=["true", "false", "none", "one", "text", "list", "empty", "list_map", "text_refs",
                              "int_ref", "int_id", "extra_key"])
async def test_a_mark_that_is_not_a_mentions_map_is_refused(bad):
    out, _ = await stage(people=dict(PEOPLE), **ON)
    out["S03"]["stateRefinements"] = copy.deepcopy(bad)
    _refused(out, "S03", "it is not a map of script IDs to paragraph IDs")


@pytest.mark.asyncio
async def test_a_scene_with_no_staging_result_never_carries_the_mark():
    out, _ = await stage(people=dict(PEOPLE), **ON)
    out["S04"] = {"graph": None, "error": "boom", "stateRefinements": {"mentions": {}}}
    _refused(out, "S04", "a scene with no staging result carries it")


@pytest.mark.asyncio
@pytest.mark.parametrize("refine", [pytest.param(False, id="off"), pytest.param(True, id="on")])
async def test_replay_passes_the_keyword_only_for_a_scene_that_carries_the_mark(monkeypatch, refine):
    from app.core import rc3_continuity_calibration as cal

    out, _ = await stage(people=dict(PEOPLE), **(ON if refine else {}))
    seen = []
    real = cal.enforce

    def spy(evaluate, scene, inherited, **kw):
        seen.append((scene["sceneId"], kw.get("refinements", "absent")))
        return real(evaluate, scene, inherited, **kw)

    monkeypatch.setattr(cal, "enforce", spy)
    assert check(out) == []
    assert seen == [("S02", "absent"), ("S03", SHOWN_MENTIONS if refine else "absent")]


@pytest.mark.parametrize("call", [("keep_inherited", "a long enough reason"), ("not_an_answer", ""),
                                  ("accept_staged", "short")])
def test_an_answer_is_refused_on_an_unreadable_mark_before_the_answer_and_its_reason(call):
    from tests.test_rc3_state_review_facts import answer, open_items, review

    doc, run = review()
    bad = copy.deepcopy(doc)
    staged = next(record for record in bad["sceneGraphs"].values() if record.get("graph"))
    staged["stateRefinements"] = "yes"
    kind, reason = call
    with pytest.raises(rs.StateReviewRefusedError) as caught:
        answer(bad, run, [], open_items(doc)[0], kind, reason=reason)
    assert (caught.value.code, caught.value.status) == (rs.REFINEMENTS_INVALID, 409)


@pytest.mark.parametrize("stored", [None, {"mentions": {"C_A": ["P1"]}}], ids=["none", "mentions"])
def test_the_m27_evaluation_script_evaluates_the_first_reply_with_the_stored_mentions(monkeypatch, stored):
    """As ``stage_scenes`` evaluated it: the record's mentions as ``refinements``, no keyword otherwise."""
    from types import SimpleNamespace

    from app.core import rc3_state_v2 as v2
    from scripts import rc3_e1d_evaluation as ev

    seen = []

    def fake(scene, inherited, **kw):
        seen.append(kw)
        return {"violations": [], "findings": []}

    monkeypatch.setattr(v2, "evaluate_scene", fake)
    record = {"graph": {"scene": {}}, "stateFacts": None, **({"stateRefinements": stored} if stored else {})}
    run = SimpleNamespace(release=lambda sid: "positions", records={"S03": record}, geo={"S03": None},
                          scenes={"S03": {"beats": []}}, inherited=lambda sid: None, reader=lambda sid: {})
    assert ev._m27_first_brief(run, "S03", {"scene": {}}) == ([], [])
    [kw] = seen
    assert kw.get("refinements") == stored["mentions"] if stored else "refinements" not in kw


@pytest.mark.parametrize("field, bad, code", [("stateRefinements", "true", "refinements_invalid"),
                                              ("stateRefinements", True, "refinements_invalid"),
                                              ("statePeople", {"C_A": "chr_a"}, "people_invalid")])
def test_the_m27_evaluation_script_refuses_a_malformed_mark_as_replay_does(monkeypatch, field, bad, code):
    """CD-95 F2bR-8 (and PV12-F2's identical pattern): a malformed mark is refused, never read as absent."""
    from types import SimpleNamespace

    from app.core import rc3_state_v2 as v2
    from scripts import rc3_e1d_evaluation as ev

    monkeypatch.setattr(v2, "evaluate_scene", lambda *a, **k: pytest.fail("evaluated with a malformed mark"))
    record = {"graph": {"scene": {}}, "stateFacts": None, field: bad}
    run = SimpleNamespace(release=lambda sid: "positions", records={"S03": record}, geo={"S03": None},
                          scenes={"S03": {"beats": []}}, inherited=lambda sid: None, reader=lambda sid: {})
    with pytest.raises(rs.StateReviewRefusedError) as caught:
        ev._m27_first_brief(run, "S03", {"scene": {}})
    assert caught.value.code == code


