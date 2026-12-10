"""Slice 2 (D2, D3): the place pack (``app.core.rc4_place_pack``) on a Step 3 room record v2
(``app.core.rc3_bible_room_records``), and the room page's approval offered only with both switches on.

Invented data only (P6): a two-room flat and its hallway. Offline, $0: no provider, no Firestore.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_bible_room_records as rooms
from app.core import rc4_place_pack as pp

AT = "2026-12-10T10:00:00+07:00"
LATER = "2026-12-10T11:00:00+07:00"
OWNER = "owner:uid_owner"
SCRIPT = "script:world_import"
MODEL = "model:planner"
APPROVERS = frozenset({"uid_owner"})
REF = "k1:" + "a" * 64
KEY = "room_flat"
FRAME = "frm_flat"

ROOM = {"polygon": [[0, 0], [4, 0], [4, 3], [0, 3]], "height": 2.5}
DOOR = {"openingId": "door_front", "objectId": "obj_front_door", "kind": "door", "label": "front door", "span": [[4, 1], [4, 2]], "height": 2.05,
        "hinge": [4, 2], "swingInto": "room_hall", "leadsTo": "room_hall", "stagingIds": ["door_front"]}
BED = {"objectId": "obj_bed", "box": [0, 1, 1.2, 3], "z": [0, 0.5]}
ZONE = {"zoneId": "zone_bed", "label": "the bed", "point": [1.5, 2], "lying": [0.6, 2.2], "leadsTo": None}
HALL_ZONE = {"zoneId": "zone_hall", "label": None, "point": None, "lying": None, "leadsTo": "room_hall"}
BIND = {"assetId": "BG:L_FLAT"}
MASTER = {"viewId": "master", "imageRef": "https://cdn/flat.png", "baseImageRef": None, "role": "master",
          "faces": None, "pose": {"x": 2, "y": 0.3, "z": 1.3, "yaw": 0, "hfov": 70}, "size": [1280, 720],
          "crops": {"obj_bed": [0, 400, 300, 720]}, "lookOnly": False, "peopleCheck": "pass"}
ITEM = {"objectId": "obj_bed", "itemId": "itm_bed01"}


def _pack(by=OWNER):
    pack = pp.new_pack(FRAME)
    for kind, value in (("room", ROOM), ("openings", DOOR), ("objects", BED), ("zones", ZONE), ("zones", HALL_ZONE),
                        ("bindings", BIND), ("views", MASTER), ("items", ITEM)):
        if kind == "views" and by != OWNER:  # review M1: only a person says a picture is empty of people
            value = {**value, "peopleCheck": None}
        pack = pp.set_entry(pack, kind, value, by=by, at=AT)
    return pack


OBJECTS = {"obj_bed", "obj_front_door"}


# --- the pack --------------------------------------------------------------------------------------------------------------


def test_a_person_s_pack_is_designs_and_can_be_approved():
    pack = _pack()
    assert pp.errors(pack, OBJECTS) == [] and pp.approval_errors(pack, OBJECTS) == []
    assert {e["origin"] for k in pp.KINDS[1:] for e in pack[k]} == {pp.DESIGN} and pack["room"]["origin"] == pp.DESIGN


def test_an_import_only_suggests_and_a_suggestion_is_never_approved_in_bulk():
    pack = _pack(by=SCRIPT)
    assert pp.errors(pack, OBJECTS) == []
    codes = [(e["code"], e.get("kind")) for e in pp.approval_errors(pack, OBJECTS)]
    assert codes.count(("PACK_NOT_DECIDED", "views")) == 1 and ("PACK_NOT_DECIDED", "room") in codes
    assert len(codes) == 8  # every entry: room, door, bed box, two zones, binding, view, item
    for kind, key in (("room", None), ("openings", "door_front"), ("objects", "obj_bed"), ("zones", "zone_bed"),
                      ("zones", "zone_hall"), ("bindings", "BG:L_FLAT"), ("views", "master"), ("items", "obj_bed")):
        pack = pp.accept_entry(pack, kind, key, by=OWNER, at=LATER)
    assert pp.approval_errors(pack, OBJECTS) == []
    assert pack["views"][0]["by"] == OWNER and pack["views"][0]["at"] == LATER


def test_only_a_person_accepts_or_removes():
    pack = _pack(by=MODEL)
    with pytest.raises(pp.PackError, match="OWNER_ONLY"):
        pp.accept_entry(pack, "views", "master", by=SCRIPT, at=LATER)
    with pytest.raises(pp.PackError, match="OWNER_ONLY"):
        pp.remove_entry(pack, "views", "master", by=MODEL)
    with pytest.raises(pp.PackError, match="NO_ENTRY"):
        pp.accept_entry(pack, "views", "nope", by=OWNER, at=LATER)
    with pytest.raises(pp.PackError, match="NO_ENTRY"):
        pp.remove_entry(pack, "views", "nope", by=OWNER)
    assert pp.remove_entry(pack, "views", "master", by=OWNER)["views"] == []
    assert pp.remove_entry(pack, "room", None, by=OWNER)["room"] is None
    with pytest.raises(pp.PackError, match="IMPORT_BY_PERSON"):
        pp.from_world({}, "studio", {}, FRAME, by=OWNER, at=AT)
    with pytest.raises(pp.PackError, match="WRITER"):
        pp.set_entry(pp.new_pack(FRAME), "room", ROOM, by="nobody", at=AT)
    with pytest.raises(pp.PackError, match="KIND"):
        pp.set_entry(pp.new_pack(FRAME), "walls", ROOM, by=OWNER, at=AT)


def test_a_design_written_by_anyone_but_a_person_is_refused_by_the_shape():
    pack = _pack()
    pack["views"][0]["by"] = SCRIPT  # forged: a design by a script
    assert "views.master: DESIGN_BY_PERSON" in pp.errors(pack, OBJECTS)


@pytest.mark.parametrize("kind, value, error", [
    ("room", {"polygon": [[0, 0], [1, 1]], "height": 2.5}, "room.?: GEOMETRY"),
    ("room", {**ROOM, "height": 40}, "room.?: GEOMETRY"),
    ("openings", {**DOOR, "objectId": "obj_unknown"}, "openings.door_front: ID"),
    ("openings", {**DOOR, "leadsTo": "kitchen"}, "openings.door_front: TARGET"),
    ("openings", {**DOOR, "span": [[0, 0]]}, "openings.door_front: GEOMETRY"),
    ("openings", {**DOOR, "stagingIds": ["bad id"]}, "openings.door_front: STAGING_IDS"),
    ("objects", {**BED, "objectId": "obj_sofa"}, "objects.obj_sofa: NOT_IN_ROOM"),
    ("objects", {**BED, "box": [2, 0, 1, 1]}, "objects.obj_bed: GEOMETRY"),
    ("objects", {**BED, "z": [1, 0]}, "objects.obj_bed: GEOMETRY"),
    ("zones", {**ZONE, "leadsTo": "room_hall"}, "zones.zone_bed: PLACE"),  # a point and another room
    ("zones", {**ZONE, "point": None}, "zones.zone_bed: PLACE"),  # neither
    ("bindings", {"assetId": "CHAR:C_X"}, "bindings.CHAR:C_X: ASSET"),
    ("views", {**MASTER, "role": "hero"}, "views.master: FIELDS"),
    ("views", {**MASTER, "pose": {"x": 0, "y": 0, "z": 1, "yaw": 0}}, "views.master: POSE"),
    ("views", {**MASTER, "pose": {**MASTER["pose"], "hfov": 200}}, "views.master: POSE"),
    ("views", {**MASTER, "size": [0, 720]}, "views.master: SIZE"),
    ("views", {**MASTER, "crops": {"obj_bed": [10, 10, 5, 20]}}, "views.master: CROPS"),
    ("views", {**MASTER, "imageRef": ""}, "views.master: ID"),
    ("items", {**ITEM, "itemId": "a bed"}, "items.obj_bed: ITEM"),
])
def test_shape_rules(kind, value, error):
    pack = pp.set_entry(_pack(), kind, value, by=OWNER, at=AT)
    assert error in pp.errors(pack, OBJECTS)


def test_shape_rules_of_the_pack_itself():
    assert pp.errors(None, OBJECTS) == ["PACK_FIELDS"]
    assert pp.errors({**_pack(), "schema": "x"}, OBJECTS) == ["PACK_SCHEMA"]
    assert "FRAME" in pp.errors({**_pack(), "frameId": "flat"}, OBJECTS)
    twice = _pack()
    twice["views"].append(copy.deepcopy(twice["views"][0]))
    assert "views: TWICE" in pp.errors(twice, OBJECTS)
    assert "views: LIST" in pp.errors({**_pack(), "views": None}, OBJECTS)
    assert pp.approval_errors({**_pack(), "views": None}, OBJECTS)[0]["code"] == "PACK_SHAPE"


def test_what_an_approval_needs():
    empty = pp.new_pack(FRAME)
    assert [e["code"] for e in pp.approval_errors(empty, OBJECTS)] == ["PACK_NO_LAYOUT", "PACK_NO_BINDING"]
    bound = pp.set_entry(empty, "bindings", {"assetId": "BG:L1"}, by=OWNER, at=AT)
    assert [e["code"] for e in pp.approval_errors(bound, OBJECTS)] == ["PACK_NO_LAYOUT", "PACK_NO_MASTER"]
    assert [e["code"] for e in pp.approval_errors(
        pp.set_entry(bound, "views", {**MASTER, "role": "view"}, by=OWNER, at=AT), OBJECTS)] == [
        "PACK_NO_LAYOUT", "PACK_NO_MASTER"]  # a story place needs its main picture, another view is not enough


def test_a_connected_space_needs_a_doorway_and_a_picture_but_no_background_of_its_own():
    """A corridor beyond the door: no background binds it; it is reached through a doorway of its own pack."""
    hall = pp.set_entry(pp.new_pack(FRAME), "room", {"polygon": [[4, 0], [8, 0], [8, 2], [4, 2]], "height": 2.5},
                        by=OWNER, at=AT)
    assert [e["code"] for e in pp.approval_errors(hall, OBJECTS)] == ["PACK_NO_BINDING"]  # connected to nothing
    door = {"openingId": "door_front", "objectId": None, "kind": "door", "label": "front door", "span": [[4, 0.5], [4, 1.4]], "height": 2.0, "hinge": None,
            "swingInto": None, "leadsTo": "room_flat", "stagingIds": []}
    hall = pp.set_entry(hall, "openings", door, by=OWNER, at=AT)
    assert [e["code"] for e in pp.approval_errors(hall, OBJECTS)] == ["PACK_NO_PICTURE"]
    hall = pp.set_entry(hall, "views", {**MASTER, "viewId": "hall_out", "role": "view"}, by=OWNER, at=AT)
    assert pp.approval_errors(hall, OBJECTS) == []
    failed = pp.set_entry(_pack(), "views", {**MASTER, "peopleCheck": "fail"}, by=OWNER, at=AT)
    assert pp.approval_errors(failed, OBJECTS) == [{"code": "PACK_VIEW_PEOPLE", "id": "master"}]


def test_read_keeps_designs_without_their_marks():
    pack = pp.set_entry(_pack(), "views", {**MASTER, "viewId": "desk", "peopleCheck": None}, by=SCRIPT,
                        at=AT)  # a suggestion
    read = pp.read(pack)
    assert [v["viewId"] for v in read["views"]] == ["master"] and "origin" not in read["views"][0]
    assert read["room"] == ROOM and read["frameId"] == FRAME
    assert pp.read(None) is None and pp.read({"schema": "x"}) is None
    assert pp.read({**_pack(by=SCRIPT)})["room"] is None


def test_world_joins_connected_rooms_and_zone_room_finds_them():
    hall = pp.new_pack(FRAME)
    hall = pp.set_entry(hall, "room", {"polygon": [[4, 0], [9, 0], [9, 3], [4, 3]], "height": 2.6}, by=OWNER, at=AT)
    hall = pp.set_entry(hall, "openings", {**DOOR, "objectId": None, "swingInto": "here", "leadsTo": "room_flat"},
                        by=OWNER, at=AT)
    hall = pp.set_entry(hall, "zones", {"zoneId": "zone_corridor", "label": "the corridor", "point": [6, 1.5], "lying": None, "leadsTo": None},
                        by=OWNER, at=AT)
    packs = {"room_flat": pp.read(_pack()), "room_hall": pp.read(hall)}
    world = pp.world(packs, objects={"room_flat": {"obj_bed": {"label": "bed", "look": "pale wood"}}},
                     heights={"C_A": 1.6}, place_key="BG:L_FLAT", names={"room_flat": "studio flat"})
    assert [r["roomId"] for r in world["rooms"]] == ["room_flat", "room_hall"]
    assert [r["label"] for r in world["rooms"]] == ["studio flat", "room"]  # a name, never the record's key
    assert (world["openings"][0]["kind"], world["openings"][0]["label"]) == ("door", "front door")
    assert [z["label"] for z in world["zones"]] == ["the bed", "the corridor"] and world["missing"] == []
    assert len(world["openings"]) == 1 and world["openings"][0]["rooms"] == ["room_flat", "room_hall"]
    assert world["openings"][0]["swingInto"] == "room_hall"
    assert world["objects"] == [{"objectId": "room_flat.obj_bed", "label": "bed", "room": "room_flat", "box": [0, 1, 1.2, 3],
                                 "z": [0, 0.5], "look": "pale wood", "category": None, "referenced": False}]
    assert [z["zoneId"] for z in world["zones"]] == ["zone_bed", "zone_corridor"]
    assert world["pictures"][0]["imageRef"] == "https://cdn/flat.png" and world["cast"] == [
        {"entityId": "C_A", "height": 1.6}]
    assert pp.zone_room(packs, "zone_bed") == "room_flat" and pp.zone_room(packs, "zone_hall") == "room_hall"
    assert pp.zone_room(packs, "zone_corridor") == "room_hall" and pp.zone_room(packs, "zone_x") is None


def test_from_world_suggests_one_room_s_layout_doorways_zones_pictures_and_boxes():
    record = {"placeKey": "BG:L_FLAT", "rooms": [{"roomId": "studio", "polygon": ROOM["polygon"], "height": 2.5},
                                                 {"roomId": "hall", "polygon": [[4, 0], [9, 0], [9, 3]], "height": 2.6}],
              "openings": [{"openingId": "door_front", "rooms": ["studio", "hall"], "span": DOOR["span"],
                            "height": 2.05, "hinge": [4, 2], "swingInto": "hall", "stagingIds": ["door_front"]},
                           {"openingId": "arch_k", "kind": "arch", "label": "kitchen archway", "rooms": ["studio", "kit"],
                            "span": [[1, 3], [2, 3]], "height": 2.1, "hinge": None, "swingInto": None,
                            "stagingIds": []}],
              "objects": [{"objectId": "bed", "room": "studio", "box": BED["box"], "z": BED["z"]},
                          {"objectId": "rack", "room": "hall", "box": [5, 0, 6, 1], "z": [0, 1]}],
              "zones": [{"zoneId": "zone_bed", "label": "the bed", "room": "studio", "at": [1.5, 2], "lying": [0.6, 2.2]},
                        {"zoneId": "zone_corridor", "room": "hall", "at": [6, 1.5]}],
              "pictures": [{"pictureId": "master", "room": "studio", "imageRef": "https://cdn/flat.png",
                            "pose": {**MASTER["pose"], "pitch": -2}, "size": [1280, 720],
                            "crops": {"bed": [0, 400, 300, 720], "door_front": [900, 0, 1000, 720]}}]}
    with pytest.raises(pp.PackError, match="UNMAPPED.*kit"):  # review L5: a connected space is named, never guessed
        pp.from_world(record, "studio", {"studio": "room_flat", "hall": "room_hall"}, FRAME, by=SCRIPT, at=AT)
    pack = pp.from_world(record, "studio", {"studio": "room_flat", "hall": "room_hall", "kit": "room_kit"}, FRAME,
                         by=SCRIPT, at=AT, object_ids={"bed": "obj_bed", "door_front": "obj_front_door"})
    assert pp.errors(pack, OBJECTS) == []
    assert {e["origin"] for k in pp.KINDS[1:] for e in pack[k]} == {pp.SUGGESTED}
    assert pack["openings"][0]["leadsTo"] == "room_hall" and pack["openings"][0]["swingInto"] == "room_hall"
    assert pack["openings"][0]["objectId"] == "obj_front_door"
    assert [(o["kind"], o["label"], o["leadsTo"]) for o in pack["openings"]] == [
        ("door", "door", "room_hall"), ("arch", "kitchen archway", "room_kit")]
    assert pack["zones"][0]["label"] == "the bed"
    assert [o["objectId"] for o in pack["objects"]] == ["obj_bed"]  # the hall's rack is the hall's
    assert [z["zoneId"] for z in pack["zones"]] == ["zone_bed"]
    assert pack["views"][0]["crops"] == {"obj_bed": [0, 400, 300, 720], "obj_front_door": [900, 0, 1000, 720]}
    assert pack["views"][0]["pose"]["pitch"] == -2 and pack["bindings"][0]["assetId"] == "BG:L_FLAT"
    hall = pp.from_world(record, "hall", {"studio": "room_flat", "hall": "room_hall"}, FRAME, by=SCRIPT, at=AT)
    assert hall["bindings"] == [] and hall["openings"][0]["swingInto"] == "here"


# --- the room record v2 ------------------------------------------------------------------------------------------------------


def _record_ops(by=OWNER):
    ops = [{"op": "set", "field": "name", "value": {"en": "the flat"}},
           {"op": "add_object", "objectId": "obj_bed", "kindKey": "bed", "category": "furniture",
            "name": {"en": "single bed"}},
           {"op": "add_object", "objectId": "obj_front_door", "kindKey": "door", "category": "structural",
            "name": {"en": "front door"}},
           {"op": "set", "object": "obj_front_door", "field": "kind", "value": "door"},
           {"op": "pack_start", "frameId": FRAME}]
    for kind, value in (("room", ROOM), ("openings", DOOR), ("objects", BED), ("zones", ZONE), ("bindings", BIND),
                        ("views", MASTER), ("items", ITEM)):
        ops.append({"op": "pack_set", "kind": kind, "value": value})
    return ops


def test_a_room_record_v2_is_approved_with_its_pack_and_read_with_it():
    made = rooms.create(KEY, _record_ops(), by=OWNER, at=AT, reason="the flat", room_type="studio",
                        setting="interior")["history"]
    pending = made["versions"][-1]["content"]
    assert pending["schema"] == rooms.SCHEMA_V2 and rooms.errors(pending) == []
    approved = rooms.approve(made, version=made["head"]["pending"], decisions=len(made["decisions"]), by=OWNER,
                             at=LATER, reason="checked", approvers=APPROVERS, session_ref=REF)["history"]
    read = rooms.approved_room(approved, root="projects/p1")
    assert read["state"] == "approved" and read["pack"]["bindings"] == [BIND]
    assert read["pack"]["views"][0]["imageRef"] == MASTER["imageRef"]
    assert read["objectWords"]["obj_bed"]["label"] == {"en": "single bed"}


def test_a_pack_suggestion_blocks_the_record_s_approval_until_accepted():
    ops = _record_ops()
    made = rooms.create(KEY, ops, by=OWNER, at=AT, reason="the flat", room_type="studio", setting="interior")["history"]
    changed = rooms.change(made, [{"op": "pack_set", "kind": "views",
                                   "value": {**MASTER, "viewId": "desk", "peopleCheck": None}}],
                           decisions=len(made["decisions"]), by=SCRIPT, at=LATER, reason="a view drawn")["history"]
    content = changed["versions"][-1]["content"]
    assert {"code": "PACK_NOT_DECIDED", "kind": "views", "id": "desk"} in rooms.approval_errors(content)
    with pytest.raises(rooms.RoomError):
        rooms.approve(changed, version=changed["head"]["pending"], decisions=len(changed["decisions"]), by=OWNER,
                      at=LATER, reason="checked", approvers=APPROVERS, session_ref=REF)
    accepted = rooms.change(changed, [{"op": "pack_accept", "kind": "views", "id": "desk"}],
                            decisions=len(changed["decisions"]), by=OWNER, at=LATER, reason="looked at it")["history"]
    assert rooms.approval_errors(accepted["versions"][-1]["content"]) == []


def test_pack_operations_need_a_started_pack_and_refuse_bad_entries():
    base = [{"op": "set", "field": "name", "value": {"en": "the flat"}}]
    with pytest.raises(rooms.RoomError, match="NO_PACK"):
        rooms.create(KEY, [*base, {"op": "pack_set", "kind": "room", "value": ROOM}], by=OWNER, at=AT, reason="x",
                     room_type="studio", setting="interior")
    with pytest.raises(rooms.RoomError, match="PACK_TWICE"):
        rooms.create(KEY, [*base, {"op": "pack_start", "frameId": FRAME}, {"op": "pack_start", "frameId": FRAME}],
                     by=OWNER, at=AT, reason="x", room_type="studio", setting="interior")
    with pytest.raises(rooms.RoomError, match="OWNER_ONLY"):
        rooms.create(KEY, [*base, {"op": "pack_start", "frameId": FRAME}, {"op": "pack_remove", "kind": "views",
                                                                           "id": "x"}],
                     by=SCRIPT, at=AT, reason="x", room_type="studio", setting="interior")
    with pytest.raises(rooms.RoomError):  # a box for an object the record does not list: refused by the shape
        rooms.create(KEY, [*base, {"op": "pack_start", "frameId": FRAME},
                           {"op": "pack_set", "kind": "objects", "value": BED}],
                     by=OWNER, at=AT, reason="x", room_type="studio", setting="interior")


def test_a_v1_record_is_read_as_before():
    made = rooms.create(KEY, [{"op": "set", "field": "name", "value": {"en": "the flat"}}], by=OWNER, at=AT,
                        reason="x", room_type="studio", setting="interior")["history"]
    content = made["versions"][-1]["content"]
    assert content["schema"] == rooms.SCHEMA and "pack" not in content and rooms.errors(content) == []
    approved = rooms.approve(made, version=1, decisions=len(made["decisions"]), by=OWNER, at=LATER, reason="ok",
                             approvers=APPROVERS, session_ref=REF)["history"]
    assert "pack" not in rooms.approved_room(approved, root="projects/p1")
    assert rooms.errors({**content, "pack": None}) == ["FIELDS"]  # a v1 record holds no pack


# --- the room page's decisions -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("records, gate, offered", [(False, False, False), (True, False, False),
                                                     (False, True, False), (True, True, True)])
def test_approval_is_offered_only_with_both_switches(monkeypatch, records, gate, offered):
    from app.api.routes import rc4_room_records as route

    monkeypatch.setattr(route.get_settings(), "rc4_room_records_enabled", records)
    monkeypatch.setattr(route.get_settings(), "rc4_fact_gate_enabled", gate)
    monkeypatch.setattr(route, "references_can_be_made", lambda: True)
    assert route.approval_on() is offered
    assert route.available() == {"approve": offered, "discard": offered}
    assert route.APPROVAL_AVAILABLE is False  # CD-29 stands everywhere else


@pytest.mark.parametrize("change", [{"kind": "window"}, {"label": ""}, {"label": "x" * 81},
                                    {"kind": "arch"},  # an arch has no leaf: no hinge, no swing
                                    {"kind": "arch", "hinge": None}])
def test_a_doorway_is_a_door_or_an_arch_with_a_name(change):
    pack = pp.set_entry(_pack(), "openings", {**DOOR, **change}, by=OWNER, at=AT)
    assert any(e.endswith("KIND") for e in pp.errors(pack, OBJECTS))


def test_an_arch_without_a_leaf_is_valid():
    arch = {**DOOR, "openingId": "arch_k", "kind": "arch", "label": "archway", "hinge": None, "swingInto": None}
    assert pp.errors(pp.set_entry(_pack(), "openings", arch, by=OWNER, at=AT), OBJECTS) == []


# --- mutation remediation (campaign on f30c42330): the approval-time layout check (review M3) ------------------------------


def test_layout_errors_pass_a_layout_the_solver_can_film():
    pack = _pack()
    assert pp.layout_errors(pack, "room_flat") == []
    assert pp.layout_errors({**pack, "room": None}, "room_flat") == []  # no layout: PACK_NO_LAYOUT says so already


def test_layout_errors_refuse_a_doorway_or_a_spot_leading_to_the_room_itself():
    pack = pp.set_entry(_pack(), "openings", {**DOOR, "openingId": "door_loop", "leadsTo": "room_flat",
                                               "swingInto": None}, by=OWNER, at=AT)
    pack = pp.set_entry(pack, "zones", {**HALL_ZONE, "zoneId": "zone_loop", "leadsTo": "room_flat"}, by=OWNER, at=AT)
    assert pp.layout_errors(pack, "room_flat") == [{"code": "PACK_SELF_DOORWAY", "id": "door_loop"},
                                                   {"code": "PACK_SELF_DOORWAY", "id": "zone_loop"}]
    assert all(e["code"] != "PACK_SELF_DOORWAY" for e in pp.layout_errors(pack, "room_other"))


def test_layout_errors_refuse_furniture_or_a_spot_outside_the_room():
    outside = pp.set_entry(_pack(), "objects", {**BED, "box": [5, 1, 6, 3]}, by=OWNER, at=AT)  # the room is 4 m wide
    found = pp.layout_errors(outside, "room_flat")
    assert [e["code"] for e in found] == ["PACK_LAYOUT"] and any("obj_bed" in p for p in found[0]["problems"])
    stray = pp.set_entry(_pack(), "zones", {**ZONE, "point": [9, 9]}, by=OWNER, at=AT)
    assert [e["code"] for e in pp.layout_errors(stray, "room_flat")] == ["PACK_LAYOUT"]


def test_a_record_with_a_layout_the_solver_cannot_read_is_not_approvable():
    content = {"schema": "x"}
    assert rooms.approval_errors(content)  # never raises
    outside = pp.set_entry(_pack(), "objects", {**BED, "box": [5, 1, 6, 3]}, by=OWNER, at=AT)
    assert pp.approval_errors(outside, OBJECTS) == []  # the shape is fine: only the layout check catches it
    assert [e["code"] for e in pp.layout_errors(outside, "room_flat")] == ["PACK_LAYOUT"]


def test_world_keeps_each_entry_s_words_and_drops_none():
    record = pp.world({"room_flat": pp.read(_pack())}, names={"room_flat": "the flat"})
    assert record["units"] == "m" and record["props"] == [] and record["status"] == "approved"
    zone = record["zones"][0]
    assert zone == {"zoneId": "zone_bed", "label": "the bed", "room": "room_flat", "at": [1.5, 2], "lying": [0.6, 2.2],
                    "match": []}
    pic = record["pictures"][0]
    assert (pic["role"], pic["lookOnly"], pic["size"]) == ("master", False, [1280, 720])
    assert record["missing"][0]["stagingIds"] == ["door_front"] and record["missing"][0]["height"] == 2.05
    unnamed = pp.world({"room_flat": {**pp.read(_pack()), "zones": [{**ZONE, "label": None}]}})
    assert unnamed["zones"][0]["label"] == "" and "lying" in unnamed["zones"][0]
    nolying = pp.world({"room_flat": {**pp.read(_pack()), "zones": [{**ZONE, "lying": None}]}})
    assert "lying" not in nolying["zones"][0]
