"""Mutation triage D (2026-12-17): the gaps the run-1 survivors of ``app/services/rc4_fact_gate.py`` showed.

The scene is CD-106's neutral fixture as ``tests/test_rc4_fact_gate.py`` uses it (Mina, Jun, the flat ``BG:L1`` with
its hallway beyond the front door); the posed-view rooms are ``tests/test_rc3_posed_view.py``'s. Invented data only.
Offline and $0: no provider, no network, no emulator.
"""

from __future__ import annotations

import copy
import logging

import pytest

from app.core import rc3_handoff_carry, rc3_shot_spec
from app.core import rc4_fact_gate as g
from app.services import rc4_fact_gate as svc
from tests.test_rc4_fact_gate import (  # noqa: F401
    HALLWAY_SHOWN,
    SCENE_PACKAGE,
    _codes,
    _scene,
    registered,
    use_places,
)

LOGGER = "app.services.rc4_fact_gate"
DOOR = g._finding(g.DOOR_CONFLICT, "step3", "door_x", "An invented door finding.")


def _shot(doc, shot_id, package=SCENE_PACKAGE, rooms=None):
    return svc.shot(doc, shot_id, built=package, refused=None, sources=doc["assetSources"], frame=None,
                    keyframe_fixes=True, rooms=rooms)


def _board(doc, rooms, frames=None):
    return svc.storyboard_shots(doc, built=SCENE_PACKAGE, refused=None, sources=doc["assetSources"], frames=frames,
                                keyframe_fixes=True, rooms=rooms)


def _warnings(caplog):
    return [r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING]


# --- one shot -----------------------------------------------------------------------------------------------------------


def test_someone_seen_through_the_door_needs_an_approved_look_too(registered):  # noqa: F811
    """S03_SH02 frames Jun; Mina stands inside the door as his partner. Her look is not approved, so the shot holds."""
    doc = _scene()
    package = copy.deepcopy(SCENE_PACKAGE)
    package["lookup"]["C_MINA"]["approved"] = False
    result = _shot(doc, "S03_SH02", package, use_places(doc))
    assert (g.CAST_NOT_APPROVED, "C_MINA") in _codes(result) and result["status"] == g.HELD


def test_an_unreadable_scene_is_logged_and_never_door_checked(registered, monkeypatch, caplog):  # noqa: F811
    def broken(*_a, **_k):
        raise RuntimeError("no graph")

    monkeypatch.setattr(rc3_shot_spec, "build", broken)
    monkeypatch.setattr(g, "door_conflicts", lambda *_a, **_k: [dict(DOOR)])
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        result = _shot(_scene(), "S02_SH01")
    assert (g.SOURCE_UNAVAILABLE, g.NO_GRAPH) in _codes(result)
    assert (g.DOOR_CONFLICT, "door_x") not in _codes(result)
    [record] = _warnings(caplog)
    assert record.getMessage() == "[RC4-FACT-GATE] the staged scene of S02_SH01 could not be read"
    assert record.exc_info is not None and isinstance(record.exc_info[1], RuntimeError)


def test_a_shot_with_no_stamped_facts_is_held_and_never_door_checked(registered, monkeypatch):  # noqa: F811
    """``facts_for_shot`` answers None for a graph with no stamp: the scene is unreadable, its doors are not read."""
    monkeypatch.setattr(rc3_handoff_carry, "facts_for_shot", lambda *_a, **_k: None)
    monkeypatch.setattr(g, "door_conflicts", lambda *_a, **_k: [dict(DOOR)])
    result = _shot(_scene(), "S02_SH01")
    assert (g.SOURCE_UNAVAILABLE, g.NO_GRAPH) in _codes(result)
    assert (g.DOOR_CONFLICT, "door_x") not in _codes(result)


def test_a_failing_door_check_is_logged_with_its_traceback(registered, monkeypatch, caplog):  # noqa: F811
    def broken(*_a, **_k):
        raise ValueError("door check")

    monkeypatch.setattr(g, "door_conflicts", broken)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        result = _shot(_scene(), "S02_SH01")
    assert (g.SOURCE_UNAVAILABLE, g.NO_GRAPH) in _codes(result)
    [record] = _warnings(caplog)
    assert record.getMessage() == "[RC4-FACT-GATE] the door check of S02_SH01 failed"
    assert record.exc_info is not None and isinstance(record.exc_info[1], ValueError)


# --- the storyboard -----------------------------------------------------------------------------------------------------


def test_the_storyboard_is_checked_inside_s2a_s_context_primed_with_its_direction(registered, monkeypatch):  # noqa: F811
    """With the request fixes on, every shot is read with the Direction it is checked against primed (what each scene
    carries over its boundary is read from it), as the keyframe reads it."""
    from app.config import get_settings
    from app.core import rc3_step5_request_fixes as fixes

    for name in (fixes.SWITCH, "rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled",
                 "rc3_scene_graph_enabled"):
        monkeypatch.setattr(get_settings(), name, True)
    seen = []
    real_build = rc3_shot_spec.build

    def build(doc, shot_id, hidden):
        seen.append(((fixes.ACTIVE.get() or {}).get(fixes._DIRECTION), doc))
        return real_build(doc, shot_id, hidden)

    monkeypatch.setattr(rc3_shot_spec, "build", build)
    doc = _scene()
    _board(doc, use_places(doc))
    assert seen and all(primed is read for primed, read in seen)


def test_frames_that_are_not_records_are_passed_over(registered):  # noqa: F811
    doc = _scene()
    rooms = use_places(doc)
    frame = {"shot_id": "S02_SH01", "start_state": "Mina waits.", "visual_instruction": "Draw the moment."}
    assert _board(doc, rooms, [None, "junk", 7, frame]) == _board(doc, rooms, [frame])


def test_only_the_shots_not_held_for_their_place_are_planned_in_it(registered):  # noqa: F811
    """World planning adds its notes (no approved height for Mina) to the shots it plans: the ones whose place is
    approved. A shot held for the unapproved hallway is never planned."""
    doc = _scene()
    record = _board(doc, use_places(doc))
    planned = {s for s, r in record["shots"].items() if (g.HEIGHT_UNKNOWN, "C_MINA") in _codes(r)}
    assert planned == set(record["shots"]) - HALLWAY_SHOWN and planned


def test_entries_of_the_shot_list_that_are_no_shot_get_no_record_and_break_nothing(registered):  # noqa: F811
    doc = _scene()
    rooms = use_places(doc)
    before = _board(doc, rooms)
    messy = copy.deepcopy(doc)
    messy["direction"]["shots"] += [{}, {"shot_id": ""}, "junk"]
    after = _board(messy, rooms)
    assert list(after["shots"]) == list(before["shots"])
    assert not any(f["subject"] == g.GATE_FAILED for r in after["shots"].values() for f in r["findings"])
    assert after["shots"]["S02_SH01"] == before["shots"]["S02_SH01"]


def _failing_gate(monkeypatch):
    def broken(*_a, **_k):
        raise KeyError("gate")

    monkeypatch.setattr(svc, "_storyboard_shots", broken)


def test_a_failed_gate_holds_each_real_shot_says_why_and_is_logged(registered, monkeypatch, caplog):  # noqa: F811
    _failing_gate(monkeypatch)
    doc = _scene()
    doc["direction"]["shots"] = [doc["direction"]["shots"][0], {}, "junk", {"shot_id": None}]
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        record = _board(doc, None)
    assert list(record["shots"]) == ["S02_SH01"] and record["held"] == ["S02_SH01"]
    [finding] = record["shots"]["S02_SH01"]["findings"]
    assert (finding["code"], finding["subject"], finding["level"]) == (g.SOURCE_UNAVAILABLE, g.GATE_FAILED, g.HOLD)
    assert finding["message"] == ("The fact check could not run on this storyboard, so nothing in it is shown "
                                  "approved.")
    [warning] = _warnings(caplog)
    assert warning.getMessage() == "[RC4-FACT-GATE] the storyboard gate failed; every shot is held"
    assert warning.exc_info is not None and isinstance(warning.exc_info[1], KeyError)


@pytest.mark.parametrize("doc", [{}, {"direction": {"shots": []}}, {"direction": {"shots": ["junk", {}]}}])
def test_a_failed_gate_with_no_shot_still_holds_the_whole_storyboard(registered, monkeypatch, doc):  # noqa: F811
    _failing_gate(monkeypatch)
    record = svc.storyboard_shots(doc, built=None, refused=None, sources=None, frames=None, keyframe_fixes=True)
    assert list(record["shots"]) == ["*"] and record["status"] == g.HELD


# --- the pictures the cameras need ---------------------------------------------------------------------------------------


def test_a_view_need_names_its_camera_view_and_record_and_an_unplaced_shot_is_not_planned(monkeypatch):
    from app.core import rc4_fact_gate as rc4_fact_gate_core
    from app.services import rc3_world_model as world_service
    from tests.test_rc3_posed_view import HALL, _need, rooms

    need = _need("S1", HALL, 5.0, 1.0, 90)
    plan = {"camera": need["camera"], "view": need["view"]}
    planned: list[str] = []

    def plan_only(doc, shot_id, rec, handoff, aspect_ratio):
        planned.append(shot_id)
        return {"ok": True, "plan": plan, "trace": {}}

    monkeypatch.setattr(world_service, "plan_only", plan_only)
    monkeypatch.setattr(rc3_handoff_carry, "facts_for_shot", lambda doc, shot_id, first_frame: {})
    monkeypatch.setattr(rc4_fact_gate_core, "_place_ids",
                        lambda doc, shot_id, frame: ["BG:L9" if shot_id == "S2" else "BG:L1"])
    monkeypatch.setattr(svc, "uncovered_rooms", lambda record, p: [(HALL, "none")] if p is plan else [])
    doc = {"direction": {"shots": [{"shot_id": "S1"}, {"shot_id": "S2"}]}}
    needs = svc.view_needs(doc, rooms(), keyframe_fixes=True, aspect_ratio="9:16")
    assert planned == ["S1"]
    assert needs == [{"shotId": "S1", "room": HALL, "why": "none", "camera": need["camera"], "view": need["view"],
                      "aspect": 9 / 16, "record": svc.place_world(rooms(), ["BG:L1"])}]
