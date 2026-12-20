"""P3 of the Seedance research (2026-12-20, ``rc4_door_in_picture_enabled``): a door the shot is about is in its first picture."""

from __future__ import annotations

import pytest

from app.core import rc3_frame_prompt, rc4_clip_story
from app.core import rc3_world_model as wm
from app.core import rc4_door_in_picture as dp
from app.services import rc3_world_model as ws
from tests.test_rc3_place_plan import world

DOOR = {"openingId": "D", "kind": "door", "label": "Front Door", "rooms": ["in", "out"], "span": [[0.0, 0.0], [1.0, 0.0]]}


def _plan(record, zone, label, **more):
    """Narin inside, Eunho in the corridor, one on each side of the open front door (the 3-3 and 3-4 staging)."""
    return wm.shot_plan(record, {
        "shotId": "SH01", "camera": {"size": "MS", "angle": "eye", "toward": "CN"},
        "inFrame": [{"entity_id": "CN", "screen": "left", "depth": "mid"}, {"entity_id": "CE", "screen": "right", "depth": "fore"}],
        "people": [{"entityId": "CN", "name": "Narin", "zone": "entry", "posture": "standing"},
                   {"entityId": "CE", "name": "Eunho", "zone": "s2", "zoneLabel": "corridor outside", "posture": "standing"}],
        "doors": {"op_1": "open"}, "doorZones": {"op_1": {"between": ["entry", "s2"], "labels": ["entry", "corridor outside"]}},
        "cameraZone": zone, "cameraZoneLabel": label, **more}, 16 / 9)


def _item(kind, oid, area=0.3, uc=0.5, label="Front Door"):
    return {"kind": kind, "id": oid, "label": label, "box": {"area": area, "uc": uc}}


@pytest.mark.parametrize(("x", "y", "yaw", "through"), [
    (0.5, -1.0, 0.0, True),     # before the doorway, looking through it
    (0.5, 1.2, 180.0, True),    # behind it, looking back through
    (0.5, -1.0, 180.0, False),  # before it, looking away
    (0.5, -1.0, 60.0, False),   # before it, looking along the wall
    (2.5, -1.0, 0.0, False),    # beside it
    (0.5, -2.5, 0.0, False),    # too far off to stand "in" it
])
def test_a_camera_stands_in_a_doorway_only_within_its_width_near_it_and_looking_through(x, y, yaw, through):
    assert dp.looks_through([DOOR], x, y, yaw) is through
    assert dp.looks_through([{**DOOR, "span": [[0.0, 0.0], [0.0, 0.0]]}], x, y, yaw) is False


def test_the_camera_steps_out_of_a_doorway_it_is_told_to_and_still_shows_the_door():
    record, _ = world()
    door = record["openings"]
    usual = _plan(record, "s2", "corridor outside")
    assert dp.looks_through(door, usual["camera"]["x"], usual["camera"]["y"], usual["camera"]["yaw"])
    moved = _plan(record, "s2", "corridor outside", outOfDoorway=["front"])
    assert moved["ok"] and moved["camera"]["room"] == usual["camera"]["room"]
    assert not dp.looks_through(door, moved["camera"]["x"], moved["camera"]["y"], moved["camera"]["yaw"])
    assert dp.shows(moved, "front")
    assert _plan(record, "s2", "corridor outside", outOfDoorway=["elsewhere"])["camera"] == usual["camera"]


def test_a_door_with_somebody_in_the_picture_on_each_side_takes_part():
    record, _ = world()
    plan = _plan(record, "s2", "corridor outside")
    assert dp.taking_part(None, "SH01", record, plan) == ["front"]
    alone = {**plan, "view": {**plan["view"], "items": [it for it in plan["view"]["items"] if it["id"] != "CE"]}}
    assert dp.taking_part(None, "SH01", record, alone) == []
    assert dp.taking_part(None, "SH01", {**record, "madeBy": "builder"}, plan) == []
    assert dp.taking_part(None, "SH01", record, {**plan, "ok": False}) == []


def test_a_door_that_moves_or_is_held_takes_part(monkeypatch):
    record, _ = world()
    plan = _plan(record, "s2", "corridor outside")
    plan = {**plan, "view": {**plan["view"], "items": [it for it in plan["view"]["items"] if it["id"] != "CE"]}}
    label = record["openings"][0]["label"]
    for facts, want in (([{"name": label, "way": "closes", "held": False}], ["front"]),
                        ([{"name": label, "way": None, "held": True}], ["front"]),
                        ([{"name": label, "way": None, "held": False}], []),
                        ([{"name": "Some Other Door", "way": "opens", "held": False}], [])):
        monkeypatch.setattr(rc4_clip_story, "door_facts", lambda *a, f=facts: f)
        assert dp.taking_part({}, "SH01", record, plan) == want


def test_a_plan_in_the_doorway_is_solved_again_and_kept_only_when_that_shows_the_door(monkeypatch):
    record, _ = world()
    plan = _plan(record, "s2", "corridor outside")
    other = {**plan, "camera": {**plan["camera"], "x": 9.0}}
    asked = []
    monkeypatch.setattr(wm, "in_doorway", lambda r, p: "far" if p is plan else None)
    kept = dp.keep_in_view(record, None, "SH01", plan, lambda ids: asked.append(ids) or other)
    assert asked == [["front"]] and kept["camera"]["x"] == 9.0 and kept["doorSeen"] == ["front"]
    hidden = {**other, "view": {**other["view"], "items": [it for it in other["view"]["items"] if it["id"] != "front"]}}
    for bad in ({"ok": False}, plan, hidden):
        left = dp.keep_in_view(record, None, "SH01", plan, lambda ids, b=bad: b)
        assert left["camera"] == plan["camera"] and "doorSeen" not in left
        assert left["findings"][-1] == {"code": dp.UNSEEN, "openingIds": ["front"]}


def test_a_plan_that_shows_the_door_is_kept_and_one_with_no_such_door_is_left_alone(monkeypatch):
    record, _ = world()
    plan = _plan(record, "s2", "corridor outside")
    monkeypatch.setattr(wm, "in_doorway", lambda r, p: None)
    kept = dp.keep_in_view(record, None, "SH01", plan, lambda ids: pytest.fail("no need to solve again"))
    assert kept["camera"] == plan["camera"] and kept["doorSeen"] == ["front"] and "doorHand" not in kept
    hidden = {**plan, "view": {**plan["view"], "items": [it for it in plan["view"]["items"] if it["id"] != "front"]}}
    assert dp.keep_in_view(record, None, "SH01", hidden, lambda ids: plan)["camera"] == plan["camera"]
    alone = {**plan, "view": {**plan["view"], "items": [it for it in plan["view"]["items"] if it["id"] != "CE"]}}
    assert dp.keep_in_view(record, None, "SH01", alone, lambda ids: pytest.fail("not about a door")) is alone


def test_the_hand_of_the_one_who_moves_the_door_is_on_its_handle(monkeypatch):
    record, _ = world()
    plan = _plan(record, "entry", "entry")
    label = record["openings"][0]["label"]
    monkeypatch.setattr(rc4_clip_story, "door_facts", lambda *a: [{"name": label, "way": "closes", "held": False}])
    acting = {"direction": {"shots": [{"shot_id": "SH01", "acting": [
        {"actor_ref": "CN", "instruction": "현관문을 힘껏 밀어 닫는다."}, {"actor_ref": "CE", "instruction": "웃는다."}]}]}}
    assert dp.door_hand(record, acting, "SH01", plan, ["front"]) == {"id": "front", "label": label, "who": "Narin", "verb": "close"}
    monkeypatch.setattr(rc4_clip_story, "door_facts", lambda *a: [{"name": label, "way": "opens", "held": False}])
    assert dp.door_hand(record, acting, "SH01", plan, ["front"])["verb"] == "open"
    assert dp.door_hand(record, acting, "SH01", {**plan, "floor": True}, ["front"]) is None
    assert dp.door_hand(record, acting, "SH01", plan, []) is None
    both = {"direction": {"shots": [{"shot_id": "SH01", "acting": [
        {"actor_ref": "CN", "instruction": "Pushes the door."}, {"actor_ref": "CE", "instruction": "Holds the door."}]}]}}
    assert dp.door_hand(record, both, "SH01", plan, ["front"]) is None  # whose hand is not plain
    nobody = {"direction": {"shots": [{"shot_id": "SH01", "acting": [{"actor_ref": "CN", "instruction": "웃는다."}]}]}}
    assert dp.door_hand(record, nobody, "SH01", plan, ["front"]) is None
    monkeypatch.setattr(rc4_clip_story, "door_facts", lambda *a: [{"name": label, "way": None, "held": True}])
    assert dp.door_hand(record, acting, "SH01", plan, ["front"]) is None  # held still: nobody moves it
    monkeypatch.setattr(rc4_clip_story, "door_facts", lambda *a: [{"name": label, "way": "closes", "held": False}])
    monkeypatch.setattr(dp, "reaches_handle", lambda *a: False)
    assert dp.door_hand(record, acting, "SH01", plan, ["front"]) is None


def test_a_picture_reaches_the_handle_only_when_its_top_at_the_doorway_is_above_it():
    o = {"span": [[0.0, 0.0], [1.0, 0.0]]}
    at = {"x": 0.5, "y": -2.0, "yaw": 0.0, "hfov": 60.0, "pitch": 0.0}
    assert dp.reaches_handle({}, {"camera": {**at, "z": 1.5}}, o)
    assert not dp.reaches_handle({}, {"camera": {**at, "z": 0.12, "y": -0.4, "hfov": 30.0, "pitch": -10.0}}, o)
    assert not dp.reaches_handle({}, {"camera": {**at, "yaw": 180.0, "z": 1.5}}, o)  # turned away


def test_the_check_asks_for_the_door_and_the_hand_and_for_nothing_else():
    plan = {"view": {"items": [_item("opening", "D", uc=0.2), _item("opening", "W", label="Window"),
                               _item("opening", "E", area=0.01, label="Back Door"), _item("person", "D")]},
            "doorSeen": ["D", "E"]}
    (door,) = dp.check(plan)
    assert door["kind"] == wm.PLAN_CHECK and door["severity"] == "hard" and door["expect"] == "yes"
    assert door["question"] == "Can the Front Door be seen on the left of the frame, at least its doorway's frame and its leaf where it is open?"
    middle = dp.check({**plan, "view": {"items": [_item("opening", "D", uc=0.5)]}})
    assert "near the middle of the frame" in middle[0]["question"]
    assert dp.check({**plan, "doorSeen": []}) == []
    hand = {"id": "D", "label": "Front Door", "who": "Narin", "verb": "close"}
    asks = dp.check({**plan, "doorHand": hand})
    assert asks[-1]["question"] == "Is Narin's hand on the handle of the Front Door?" and asks[-1]["unsure_ok"]
    assert asks[-1]["correction"] == "Put Narin's hand on the handle of the Front Door, about to close it."


def test_the_check_and_the_drawing_are_told_only_with_a_door_seen():
    record, _ = world()
    plan = _plan(record, "entry", "entry")
    before = wm.qa_questions(record, plan)
    assert not any("at least its doorway's frame" in q["question"] for q in before)
    seen = {**plan, "doorSeen": ["front"]}
    assert any("at least its doorway's frame" in q["question"] for q in wm.qa_questions(record, seen))
    hand = {**seen, "doorHand": {"id": "front", "label": "front door", "who": "Narin", "verb": "close"}}
    told = "\n".join(rc3_frame_prompt.place_lines(record, hand, set(), set()))
    assert "Narin's hand already holds its handle, about to close it." in told
    assert "hand" not in "\n".join(rc3_frame_prompt.place_lines(record, seen, set(), set()))


def test_every_plan_goes_through_the_door_rule_only_with_its_switch(monkeypatch):
    record, _ = world()
    direction = {"direction": {"shots": [{"shot_id": "SH01", "entry_state": "", "acting": []}]}}
    inputs = {"shotId": "SH01", "camera": {"size": "MS", "angle": "eye", "toward": "CN"},
              "inFrame": [{"entity_id": "CN", "screen": "left", "depth": "mid"}, {"entity_id": "CE", "screen": "right", "depth": "fore"}],
              "people": [{"entityId": "CN", "name": "Narin", "zone": "entry", "posture": "standing"},
                         {"entityId": "CE", "name": "Eunho", "zone": "s2", "zoneLabel": "corridor outside", "posture": "standing"}],
              "doors": {"op_1": "open"}, "doorZones": {"op_1": {"between": ["entry", "s2"], "labels": ["entry", "corridor outside"]}},
              "cameraZone": "s2", "cameraZoneLabel": "corridor outside"}
    monkeypatch.setattr(wm, "shot_inputs", lambda *a: dict(inputs))
    monkeypatch.setattr(wm, "in_doorway", lambda r, p: "far" if not (p.get("camera") or {}).get("notes") else None)
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "rc4_door_in_picture_enabled", False)
    off = ws._plan_shot(record, direction, "SH01", 16 / 9, None, None)
    assert off["ok"] and "doorSeen" not in off
    monkeypatch.setattr(get_settings(), "rc4_door_in_picture_enabled", True)
    on = ws._plan_shot(record, direction, "SH01", 16 / 9, None, None)
    assert on["doorSeen"] == ["front"] and on["camera"] != off["camera"]
    assert not dp.looks_through(record["openings"], on["camera"]["x"], on["camera"]["y"], on["camera"]["yaw"])


def test_a_sliver_of_a_doorway_at_the_edge_is_no_door_in_the_picture():
    plan = {"view": {"items": [_item("opening", "D", area=0.019)]}}
    assert not dp.shows(plan, "D") and dp.shows({"view": {"items": [_item("opening", "D", area=0.02)]}}, "D")
    assert not dp.shows({"view": {"items": [_item("person", "D")]}}, "D")


def test_a_plan_that_leaves_the_door_out_is_solved_again_even_outside_the_doorway(monkeypatch):
    record, _ = world()
    plan = _plan(record, "s2", "corridor outside")
    monkeypatch.setattr(wm, "in_doorway", lambda r, p: None)
    hidden = {**plan, "view": {**plan["view"], "items": [it for it in plan["view"]["items"] if it["id"] != "front"]}}
    other = {**plan, "camera": {**plan["camera"], "x": 9.0}}
    assert dp.keep_in_view(record, None, "SH01", hidden, lambda ids: other)["camera"]["x"] == 9.0


def test_the_plan_carries_the_hand_of_whoever_moves_the_door(monkeypatch):
    record, _ = world()
    plan = _plan(record, "entry", "entry")
    label = record["openings"][0]["label"]
    monkeypatch.setattr(rc4_clip_story, "door_facts", lambda *a: [{"name": label, "way": "closes", "held": False}])
    monkeypatch.setattr(wm, "in_doorway", lambda r, p: None)
    acting = {"direction": {"shots": [{"shot_id": "SH01", "acting": [{"actor_ref": "CN", "instruction": "Pushes the door shut."}]}]}}
    kept = dp.keep_in_view(record, acting, "SH01", plan, lambda ids: pytest.fail("the door shows"))
    assert kept["doorHand"] == {"id": "front", "label": label, "who": "Narin", "verb": "close"}


def test_nobody_out_of_the_picture_has_a_hand_on_the_door(monkeypatch):
    record, _ = world()
    plan = _plan(record, "entry", "entry")
    label = record["openings"][0]["label"]
    monkeypatch.setattr(rc4_clip_story, "door_facts", lambda *a: [{"name": label, "way": "closes", "held": False}])
    acting = {"direction": {"shots": [{"shot_id": "SH01", "acting": [{"actor_ref": "CE", "instruction": "Pushes the door shut."}]}]}}
    assert dp.door_hand(record, acting, "SH01", plan, ["front"])["who"] == "Eunho"
    gone = {**plan, "view": {**plan["view"], "items": [it for it in plan["view"]["items"] if it["id"] != "CE"]}}
    assert dp.door_hand(record, acting, "SH01", gone, ["front"]) is None


def _in_his_arms(door_seen):
    record = {"rooms": [{"roomId": "FLAT", "label": "Ana's Flat"}, {"roomId": "HALL", "label": "Hall"}],
              "openings": [{"openingId": "d", "kind": "door", "label": "Flat Door", "rooms": ["FLAT", "HALL"], "swingInto": "HALL"}],
              "objects": []}
    spec = {"framing": {"size": "MCU"}, "visibleCast": [{"name": "Ana", "entityId": "a", "side": "left"}, {"name": "Ben", "entityId": "b", "side": "right"}]}
    made = {"camera": {"room": "HALL", "x": 0, "y": -2, "z": 1.5, "yaw": 0}, "doors": {"d": "open"}, "view": {"items": [
        {"kind": "opening", "state": "open", "label": "Flat Door", "rooms": ["FLAT", "HALL"]}]},
        "placed": {"a": {"x": 0, "y": 1, "room": "FLAT", "name": "Ana"}, "b": {"x": .5, "y": -1, "room": "HALL", "name": "Ben"}},
        **({"doorSeen": ["d"]} if door_seen else {})}
    return rc3_frame_prompt.who_lines(
        spec, made, look=None, staging=None, performance=None, looks_at={}, feelings={},
        words={"entry_state": "Ana stands stiff in Ben's arms, both palms on his chest."},
        beyond_door=rc3_frame_prompt.behind_doors(record, made), nearer=rc3_frame_prompt.door_is_nearer(record, made))


def test_in_his_arms_across_a_shown_doorway_she_still_stands_behind_it(monkeypatch):
    """Shot 3-4, 2026-12-20: Narin in Eunho's arms, the camera behind him in the corridor. The touch words dropped where
    she stands, and she was drawn twice out in the corridor, in front of the open leaf."""
    monkeypatch.setattr(wm, "in_doorway", lambda *a: False)
    ana, ben = _in_his_arms(True)[:2]
    assert "On the far side of the Flat Door, in Ana's Flat" in ana and "not on this side in front of its leaf" in ana
    assert "far side" not in ben
    assert all("far side" not in line for line in _in_his_arms(False))  # without the door rule, not one character changes
