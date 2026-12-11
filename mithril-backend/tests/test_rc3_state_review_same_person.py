"""PV12-F2 in the review replay: a direction staged with the same-person map stores it on each evaluated record
(``statePeople``); ``replay`` (the K-1 self-check and every owner answer) evaluates each scene with it, read in full by
``people_of`` or refused (409 ``people_invalid``). A direction whose records carry none replays exactly as before.
Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_state_review as rs
from tests.test_rc3_staging_v4_same_person import PEOPLE, S02, S03, stage

SCRIPT = {"scenes": [S02, S03]}


def check(records):
    return rs.self_check(records, rs.state_chain(SCRIPT, records), rs.script_beats(SCRIPT))


@pytest.mark.asyncio
async def test_a_direction_staged_without_the_map_replays_as_before():
    out, _ = await stage()
    assert not any("statePeople" in record for record in out.values())
    assert check(out) == []


@pytest.mark.asyncio
async def test_records_without_the_map_read_as_none():
    out, _ = await stage()
    assert rs.people_of(out) is None


@pytest.mark.asyncio
async def test_a_direction_staged_with_the_map_replays_with_it():
    out, _ = await stage(people=dict(PEOPLE))
    assert rs.people_of(out) == PEOPLE
    assert check(out) == []
    replayed = rs.replay(out, rs.state_chain(SCRIPT, out), rs.script_beats(SCRIPT))["records"]
    assert replayed == out and replayed["S03"]["violations"] == []


@pytest.mark.asyncio
async def test_removing_the_map_is_seen_as_a_mismatch_never_silently_accepted():
    out, _ = await stage(people=dict(PEOPLE))
    for record in out.values():
        record.pop("statePeople")
    assert check(out) == ["S03"]  # replayed without it, the finding comes back


def _refused(records, scene_id, why):
    with pytest.raises(rs.StateReviewRefusedError) as caught:
        rs.people_of(records)
    assert caught.value.code == rs.PEOPLE_INVALID and caught.value.status == 409
    assert str(caught.value) == (f"The stored same-person map of scene {scene_id} cannot be read in full ({why}); only a "
                                 "re-run clears it")
    assert check(records) and check(records)[0].startswith("people_invalid: ")


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [{}, [], "x", {"C_A": "chr_a"}, {"C_A": "chr_a", "C_B": "chr_b"}, {"C_A": 1, "C_B": 1},
                                 {"": "chr_a", "C_B": "chr_a"}, {"C_A": "", "C_B": ""}],
                         ids=["empty", "list", "text", "one_id", "two_records", "not_text", "empty_id", "empty_key"])
async def test_a_malformed_map_is_refused(bad):
    """On every staged scene alike, so only the map's own check can refuse it."""
    out, _ = await stage(people=dict(PEOPLE))
    for record in out.values():
        record["statePeople"] = copy.deepcopy(bad)
    if not isinstance(bad, dict) or not bad:
        why = "it is not a non-empty map of script IDs"
    elif any(not isinstance(k, str) or not k or not isinstance(v, str) or not v for k, v in bad.items()):
        k, v = next((k, v) for k, v in bad.items() if not isinstance(k, str) or not k or not isinstance(v, str) or not v)
        why = f"{k!r} -> {v!r} is not a script ID and a record key"
    else:
        why = "a record key is held by one script ID only"
    _refused(out, "S02", why)


@pytest.mark.asyncio
async def test_a_map_on_some_staged_scenes_only_is_refused():
    out, _ = await stage(people=dict(PEOPLE))
    del out["S02"]["statePeople"]
    _refused(out, "S02", "a staged scene carries none, where other scenes do")


@pytest.mark.asyncio
async def test_two_scenes_with_different_maps_are_refused():
    out, _ = await stage(people=dict(PEOPLE))
    out["S03"]["statePeople"] = {**PEOPLE, "C_THIRD": "chr_host"}
    _refused(out, "S03", "it differs from another scene's")


@pytest.mark.asyncio
async def test_a_scene_with_no_staging_result_never_carries_the_map():
    out, _ = await stage(people=dict(PEOPLE))
    out["S04"] = {"graph": None, "error": "boom", "statePeople": dict(PEOPLE)}
    _refused(out, "S04", "a scene with no staging result carries it")


@pytest.mark.asyncio
async def test_a_failed_scene_without_the_map_beside_staged_scenes_with_it_is_read():
    out, _ = await stage(people=dict(PEOPLE))
    out = {"S00": {"graph": None, "error": "boom"}, **out}
    assert rs.people_of(out) == PEOPLE


@pytest.mark.asyncio
@pytest.mark.parametrize("with_map", [False, True])
async def test_replay_passes_the_map_only_when_the_records_carry_one(monkeypatch, with_map):
    """Off, the engine's keywords are exactly as before PV12-F2 (no ``people`` keyword at all)."""
    from app.core import rc3_continuity_calibration as cal

    out, _ = await stage(**({"people": dict(PEOPLE)} if with_map else {}))
    seen = []
    real = cal.enforce

    def spy(evaluate, scene, inherited, **kw):
        seen.append(kw)
        return real(evaluate, scene, inherited, **kw)

    monkeypatch.setattr(cal, "enforce", spy)
    assert check(out) == []
    assert len(seen) == 2
    assert all(kw.get("people") == PEOPLE for kw in seen) if with_map else all("people" not in kw for kw in seen)


@pytest.mark.parametrize("call", [("keep_inherited", "a long enough reason"), ("not_an_answer", ""),
                                  ("accept_staged", "short")])
def test_an_answer_is_refused_on_an_unreadable_map_before_the_answer_and_its_reason(call):
    from tests.test_rc3_state_review_facts import answer, open_items, review

    doc, run = review()
    bad = copy.deepcopy(doc)
    for record in bad["sceneGraphs"].values():
        if record.get("graph"):
            record["statePeople"] = {}
    kind, reason = call
    with pytest.raises(rs.StateReviewRefusedError) as caught:
        answer(bad, run, [], open_items(doc)[0], kind, reason=reason)
    assert (caught.value.code, caught.value.status) == (rs.PEOPLE_INVALID, 409)


@pytest.mark.asyncio
async def test_people_of_never_changes_the_records():
    out, _ = await stage(people=dict(PEOPLE))
    kept = copy.deepcopy(out)
    found = rs.people_of(out)
    found["C_X"] = "chr_x"
    assert out == kept


@pytest.mark.parametrize("stored", [None, PEOPLE])
def test_the_m27_evaluation_script_evaluates_the_first_reply_with_the_stored_map(monkeypatch, stored):
    """F2R-3: ``rc3_e1d_evaluation._m27_first_brief`` re-evaluates a first reply "exactly as stage_scenes evaluated it",
    so it passes the record's ``statePeople`` as staging and replay do, and no keyword without one."""
    from types import SimpleNamespace

    from app.core import rc3_state_v2 as v2
    from scripts import rc3_e1d_evaluation as ev

    seen = []

    def fake(scene, inherited, **kw):
        seen.append(kw)
        return {"violations": [], "findings": []}

    monkeypatch.setattr(v2, "evaluate_scene", fake)
    record = {"graph": {"scene": {}}, "stateFacts": None, **({"statePeople": dict(stored)} if stored else {})}
    run = SimpleNamespace(release=lambda sid: "positions", records={"S03": record}, geo={"S03": None},
                          scenes={"S03": {"beats": []}}, inherited=lambda sid: None, reader=lambda sid: {})
    assert ev._m27_first_brief(run, "S03", {"scene": {}}) == ([], [])
    [kw] = seen
    assert kw.get("people") == stored if stored else "people" not in kw
