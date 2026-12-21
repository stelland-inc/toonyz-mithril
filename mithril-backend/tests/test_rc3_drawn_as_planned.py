"""A neighbouring picture goes with a redraw only when it was taken where that shot's camera stands now: one from an older plan
shows the place laid out otherwise, and the new picture copied it (the meadow's bench, shots 1-2 to 1-4, 2026-12-20)."""

from __future__ import annotations

import pytest

from app.core import rc3_world_model as wm
from app.services import rc3_world_model as service

RECORD = {"placeKey": "BG:M", "version": 1, "madeBy": wm.PLANNED, "openings": [{"openingId": "d", "ajarAngle": 50}]}
NOW = {"x": 1.0, "y": 2.0, "z": 1.5, "yaw": 2.0}


def _frame(place="BG:M", ok=True, **camera):
    return {"worldModel": {"ok": ok, "record": {"placeKey": place}, "camera": {**NOW, **camera}}}


@pytest.fixture(autouse=True)
def planned_now(monkeypatch):
    asked = []
    monkeypatch.setattr(service, "plan_only", lambda doc, shot, record, *a: asked.append((shot, record)) or {"ok": True, "plan": {"camera": NOW}})
    return asked


@pytest.mark.parametrize("moved,same", [
    ({}, True), ({"x": 1.2}, True), ({"yaw": 358.0}, True), ({"x": 1.5}, False), ({"y": 3.0}, False), ({"z": 2.0}, False), ({"yaw": 12.0}, False)])
def test_a_picture_from_another_camera_is_not_sent(moved, same):
    assert service.drawn_as_planned({}, RECORD, _frame(**moved), "S1", "16:9") is same


def test_the_other_shot_is_planned_with_its_own_door_and_not_this_one_s(planned_now):
    service.drawn_as_planned({}, RECORD, _frame(), "S1", "16:9")
    assert planned_now[0][0] == "S1" and "ajarAngle" not in planned_now[0][1]["openings"][0] and RECORD["openings"][0]["ajarAngle"] == 50


@pytest.mark.parametrize("record,frame", [
    (None, _frame(x=9.0)), ({**RECORD, "madeBy": "measured"}, _frame(x=9.0)), (RECORD, None), (RECORD, {}), (RECORD, _frame(place="BG:OTHER", x=9.0)),
    (RECORD, _frame(ok=False, x=9.0)), (RECORD, _frame(x=None))])
def test_where_nothing_can_be_said_it_goes_as_before(record, frame, planned_now):
    assert service.drawn_as_planned({}, record, frame, "S1", "16:9") is True and not planned_now


def test_a_shot_that_cannot_be_planned_now_goes_as_before(monkeypatch):
    monkeypatch.setattr(service, "plan_only", lambda *a: {"ok": False})
    assert service.drawn_as_planned({}, RECORD, _frame(x=9.0), "S1", "16:9") is True


@pytest.mark.parametrize("sent,sketch_now,same", [
    (["WORLD:BG:M:m:in", "WORLD:BG:M:guide"], True, True), (["WORLD:BG:M:m:in"], True, False), (["WORLD:BG:M:m:in"], False, True), (None, True, True)])
def test_a_picture_drawn_without_the_sketch_it_would_have_now_is_not_sent(monkeypatch, sent, sketch_now, same):
    monkeypatch.setattr(service, "plan_only", lambda *a: {"ok": True, "plan": {"camera": NOW, "guide": sketch_now}})
    frame = _frame()
    if sent is not None:
        frame["worldModel"]["references"] = [{"assetId": a, "name": "x"} for a in sent]
    assert service.drawn_as_planned({}, RECORD, frame, "S1", "16:9") is same


def test_the_same_input_is_solved_once_and_every_caller_gets_their_own(monkeypatch):
    runs = []
    monkeypatch.setattr(wm, "shot_plan", lambda record, inputs, *a, **k: runs.append(inputs) or {"ok": True, "camera": {}})
    service._PLANS.clear()
    first = service._solved(RECORD, {"shotId": "S", "cutAbove": {"b", "a"}}, 1.7, None)
    first["guide"] = False
    again = service._solved(RECORD, {"shotId": "S", "cutAbove": {"a", "b"}}, 1.7, None)
    assert len(runs) == 1 and "guide" not in again
    service._solved(RECORD, {"shotId": "T"}, 1.7, None)
    service._solved(RECORD, {"shotId": "S", "cutAbove": {"a", "b"}}, 1.7, {"ok": True, "placed": {"a": 1}})
    service._solved({**RECORD, "version": 2}, {"shotId": "S", "cutAbove": {"a", "b"}}, 1.7, None)
    assert len(runs) == 4
    for i in range(service._PLANS_KEPT + 3):
        service._solved(RECORD, {"shotId": i}, 1.7, None)
    assert len(service._PLANS) == service._PLANS_KEPT
    service._PLANS.clear()


CLOSE = {"room": "m", "distance": 1.3, "hfov": 50.0, "yaw": 300.0}


@pytest.mark.parametrize("now,guide,alike", [
    ({}, True, True), ({"distance": 1.6}, True, True), ({"distance": 2.0}, True, False), ({"hfov": 80.0}, True, False), ({"yaw": 330.0}, True, False),
    ({"room": "other"}, True, False), ({"distance": 2.0}, False, True), ({"distance": None}, True, True)])
def test_a_neighbour_framed_otherwise_stays_out_where_the_shot_has_its_own_sketch(now, guide, alike):
    assert service.framed_alike({"guide": guide, "camera": {**CLOSE, **now}}, {"worldModel": {"camera": CLOSE}}) is alike
    assert service.framed_alike({"guide": guide, "camera": {**CLOSE, **now}}, {}) is True and service.framed_alike(None, None) is True


# --- the check asks only of what the frame shows (2026-12-20) ---------------------------------------------------------------


def _asked(*items):
    from app.core import rc3_visual_qa as vq

    return vq.for_what_shows([{"id": f"q{i}", "kind": k, "severity": "soft", "question": q, "expect": "yes", "correction": ""} for i, (k, q) in enumerate(items, 1)])


def test_clothes_hair_and_doors_outside_the_frame_are_no_fault():
    coat, worn, hair, door, side = _asked(
        ("identity", "Is Ben wearing the costume from Ben's sheet (coat; black shoes)?"), ("record_outfit", "Is Ana wearing this: a cardigan, and jeans?"),
        ("record_hair", "Does Ben's hair look like this: grey, soft bangs?"), ("opening", "Is Front Door open?"), ("side", "Is Ana inside the entryway?"))
    assert coat["question"].endswith("(judge only the clothes that are in view)?") and worn["question"].endswith("(judge only the clothes that are in view)?")
    assert "in view" in hair["question"] and "unsure_ok" not in hair
    assert all(i["unsure_ok"] and i["question"].endswith("(unsure if what tells it is not in view)?") for i in (door, side))
    assert [i["id"] for i in (coat, worn, hair, door, side)] == ["q1", "q2", "q3", "q4", "q5"]


def test_the_approved_outfit_is_asked_about_once():
    left = _asked(("identity", "Is Ana wearing the costume from Ana's sheet (strap shoes)?"), ("record_outfit", "Is Ana wearing this: sneakers?"),
                  ("identity", "Is Ben wearing the costume from Ben's sheet (coat)?"))
    assert [i["question"].split()[1] + i["kind"] for i in left] == ["Anarecord_outfit", "Benidentity"]


def test_who_must_not_be_there_is_told_from_somebody_with_that_name_in_theirs():
    grown, other = _asked(("identity", "Is Young Narin's hair the same?"), ("absent", "Is Narin visible?"), ("absent", "Is Ben visible?"))[1:]
    assert grown["question"] == "Is Narin visible (Young Narin is somebody else and may be there)?" and other["question"] == "Is Ben visible?"


def test_nothing_asked_stays_nothing_and_nothing_is_said_twice():
    from app.core import rc3_visual_qa as vq

    assert vq.for_what_shows(None) is None and vq.for_what_shows([]) == []
    once = _asked(("opening", "Is Front Door open?"), ("outfit", "Is Ana wearing a coat?"))
    assert vq.for_what_shows(once) == once
