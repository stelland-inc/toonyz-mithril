"""Slice 2 completion, the Step 3 world builder (owner brief 2026-12-10): object designs separate from placements,
placements turned and mounted, non-rectangular rooms, pictures stamped with the layout they show, approved heights, and
the WORLD words the image model is given. Invented data only (P6). Offline and $0.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_bible_room_records as rooms
from app.core import rc3_world_model as wm
from app.core import rc4_fact_gate as g
from app.core import rc4_place_pack as pp

OWNER = "owner:uid_owner"
SCRIPT = "script:world_import"
AT = "2026-12-10T10:00:00+07:00"
FRAME = "frm_flat"
L_ROOM = [[0, 0], [4, 0], [4, 3], [2.5, 3], [2.5, 5], [0, 5]]  # an L-shaped flat (invented)
BED_DESIGN = {"designId": "d_bed", "name": "single bed", "category": "furniture", "size": {"w": 1.0, "d": 2.0, "h": 0.5},
              "material": "wood", "colour": "pale", "look": "pale wood frame", "front": "foot", "back": "headboard",
              "reference": {"kind": "crop", "viewId": "master"}}
AC_DESIGN = {"designId": "d_ac", "name": "air conditioner", "category": "fixture", "size": {"w": 0.8, "d": 0.2, "h": 0.3},
             "material": None, "colour": "white", "look": None, "front": None, "back": None,
             "reference": {"kind": "picture", "imageRef": "https://cdn/ac.png"}}
# the bed's head against the north wall (y = 5 in the L's west wing): its front (foot) faces south, rotation 180
BED = {"objectId": "obj_bed", "box": [0.2, 2.9, 1.2, 4.9], "z": [0, 0.5], "designId": "d_bed", "rotation": 180.0,
       "anchor": "floor"}
AC = {"objectId": "obj_ac", "box": [1.0, 4.8, 1.8, 5.0], "z": [2.0, 2.3], "designId": "d_ac", "rotation": 180.0,
      "anchor": "wall", "wall": 4}
MASTER = {"viewId": "master", "imageRef": "https://cdn/flat.png", "baseImageRef": None, "role": "master", "faces": None,
          "pose": {"x": 1.2, "y": 0.3, "z": 1.4, "yaw": 0.0, "hfov": 75.0}, "size": [1280, 720],
          "crops": {"obj_bed": [0, 300, 400, 720]}, "lookOnly": False, "peopleCheck": None}
OBJECTS = {"obj_bed", "obj_ac"}


def _pack(**over):
    pack = pp.new_pack(FRAME)
    entries = [("room", {"polygon": L_ROOM, "height": 2.5, "floor": "light oak boards", "ceiling": "white"}),
               ("designs", BED_DESIGN), ("designs", AC_DESIGN), ("objects", BED), ("objects", AC),
               ("bindings", {"assetId": "BG:L1"}), ("views", MASTER)]
    for kind, value in entries:
        pack = pp.set_entry(pack, kind, {**value, **over.get(kind, {})} if kind in over else value, by=OWNER, at=AT)
    return pack


# --- the data contract -------------------------------------------------------------------------------------------------------


def test_an_l_shaped_room_with_designs_and_turned_placements_is_valid_and_approvable():
    pack = _pack()
    assert pp.errors(pack, OBJECTS) == [] and pp.approval_errors(pack, OBJECTS) == []
    assert pp.layout_errors(pack, "room_flat") == []


def test_a_pack_written_before_designs_existed_stays_valid():
    pack = _pack()
    old = {k: v for k, v in pack.items() if k != "designs"}
    old["objects"] = [{k: v for k, v in o.items() if k in ("objectId", "box", "z", "origin", "by", "at")}
                      for o in old["objects"]]
    assert pp.errors(old, OBJECTS) == [] and pp.read(old)["designs"] == []


def test_an_outline_that_crosses_itself_is_no_room():
    bow = pp.set_entry(pp.new_pack(FRAME), "room", {"polygon": [[0, 0], [4, 4], [4, 0], [0, 4]], "height": 2.5},
                       by=OWNER, at=AT)
    assert "room.room: GEOMETRY" in pp.errors(bow, OBJECTS) or any("GEOMETRY" in e for e in pp.errors(bow, OBJECTS))


@pytest.mark.parametrize("change, code", [
    ({"size": {"w": 1.0, "d": 2.0}}, "SIZE"), ({"size": {"w": 0, "d": 2.0, "h": 0.5}}, "SIZE"),
    ({"category": "chair"}, "ID"), ({"name": ""}, "ID"), ({"material": "x" * 201}, "WORDS"),
    ({"reference": {"kind": "crop"}}, "REFERENCE"), ({"reference": {"kind": "picture", "imageRef": ""}}, "REFERENCE"),
    ({"reference": {"kind": "sketch", "imageRef": "x"}}, "REFERENCE"),
])
def test_a_design_is_a_named_category_with_a_size_in_metres_and_a_reference(change, code):
    pack = pp.set_entry(_pack(), "designs", {**BED_DESIGN, **change}, by=OWNER, at=AT)
    assert any(e.endswith(code) for e in pp.errors(pack, OBJECTS)), pp.errors(pack, OBJECTS)


@pytest.mark.parametrize("change, code", [
    ({"rotation": 360}, "ROTATION"), ({"rotation": -5}, "ROTATION"),
    ({"anchor": "shelf"}, "ANCHOR"), ({"anchor": "wall"}, "ANCHOR"),  # a wall-mounted object names its wall
    ({"anchor": "floor", "z": [0.2, 0.7]}, "ANCHOR"),  # a floor object stands on the floor
    ({"wall": "north", "anchor": "wall"}, "WALL"), ({"z": [-0.1, 0.4]}, "GEOMETRY"),
])
def test_a_placement_is_turned_anchored_and_on_a_wall_by_its_number(change, code):
    pack = pp.set_entry(_pack(), "objects", {**BED, **change}, by=OWNER, at=AT)
    assert any(e.endswith(code) for e in pp.errors(pack, OBJECTS)), pp.errors(pack, OBJECTS)


def test_a_wall_mounted_object_is_not_on_the_floor():
    pack = _pack()
    ac = next(o for o in pack["objects"] if o["objectId"] == "obj_ac")
    assert ac["anchor"] == "wall" and ac["wall"] == 4 and ac["z"] == [2.0, 2.3]


def test_one_size_for_every_instance_its_placement_must_match_its_design():
    big = pp.set_entry(_pack(), "objects", {**BED, "box": [0.2, 2.9, 1.6, 4.9]}, by=OWNER, at=AT)
    assert pp.placement_errors(big) == [{"code": "PACK_SIZE_CONFLICT", "id": "obj_bed", "design": "d_bed"}]
    assert {"code": "PACK_SIZE_CONFLICT", "id": "obj_bed", "design": "d_bed"} in pp.approval_errors(big, OBJECTS)
    orphan = pp.set_entry(_pack(), "objects", {**BED, "designId": "d_nothing"}, by=OWNER, at=AT)
    assert pp.placement_errors(orphan) == [{"code": "PACK_NO_DESIGN", "id": "obj_bed"}]
    unsized = pp.set_entry(_pack(), "designs", {**BED_DESIGN, "size": None}, by=OWNER, at=AT)
    assert pp.placement_errors(unsized) == []  # a missing size is the gate's hold, not a contradiction


def test_a_turned_footprint_keeps_its_size_and_turns_about_its_centre():
    assert pp.footprint({"box": [0, 0, 1, 2], "rotation": 0}) == [(0.0, 0.0), (1.0, 0.0), (1.0, 2.0), (0.0, 2.0)]
    quarter = pp.footprint({"box": [0, 0, 1, 2], "rotation": 90})  # its front now faces east
    xs, ys = [c[0] for c in quarter], [c[1] for c in quarter]
    assert (round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3)) == (2.0, 1.0)
    assert (round(sum(xs) / 4, 3), round(sum(ys) / 4, 3)) == (0.5, 1.0)
    eighth = pp.footprint({"box": [0, 0, 1, 1], "rotation": 45})
    assert round(max(c[0] for c in eighth) - min(c[0] for c in eighth), 3) == round(2 ** 0.5, 3)
    assert pp.footprint_size({"box": [0, 0, 1, 2], "rotation": 90}) == (1, 2)


# --- pictures stamped with their layout --------------------------------------------------------------------------------------


def test_approval_stamps_each_picture_with_its_layout_and_a_changed_layout_makes_it_stale():
    pack = pp.stamp_views(_pack())
    basis = pack["views"][0]["basis"]
    assert basis["layout"] == pp.layout_digest(pp.read(pack)) and set(basis["designs"]) == {"d_bed", "d_ac"}
    assert pp.stale_views(pp.read(pack)) == []
    moved = pp.set_entry(pack, "objects", {**BED, "box": [0.3, 2.9, 1.3, 4.9]}, by=OWNER, at=AT)
    assert pp.stale_views(pp.read(moved)) == ["master"]
    assert pp.stamp_views(moved)["views"][0]["basis"] == basis  # a stamped picture is never stamped again silently
    confirmed = pp.confirm_view(moved, "master", by=OWNER)
    assert "basis" not in confirmed["views"][0] and pp.stale_views(pp.read(confirmed)) == []
    with pytest.raises(pp.PackError, match="OWNER_ONLY"):
        pp.confirm_view(moved, "master", by=SCRIPT)
    with pytest.raises(pp.PackError, match="NO_ENTRY"):
        pp.confirm_view(moved, "nothing", by=OWNER)


def test_a_view_s_basis_has_its_shape():
    pack = pp.set_entry(_pack(), "views", {**MASTER, "basis": {"layout": 3}}, by=OWNER, at=AT)
    assert any(e.endswith("BASIS") for e in pp.errors(pack, OBJECTS))


def _record_ops():
    return [{"op": "set", "field": "name", "value": {"en": "the flat"}},
            {"op": "add_object", "objectId": "obj_bed", "kindKey": "bed", "category": "furniture",
             "name": {"en": "single bed"}},
            {"op": "add_object", "objectId": "obj_ac", "kindKey": "air_conditioner", "category": "fixture",
             "name": {"en": "air conditioner"}},
            {"op": "pack_start", "frameId": FRAME},
            *({"op": "pack_set", "kind": k, "value": v} for k, v in (
                ("room", {"polygon": L_ROOM, "height": 2.5}), ("designs", BED_DESIGN), ("designs", AC_DESIGN),
                ("objects", BED), ("objects", AC), ("bindings", {"assetId": "BG:L1"}), ("views", MASTER)))]


def test_the_record_s_approval_stamps_its_pictures_and_the_owner_confirms_one_later():
    from tests.test_rc4_place_pack import APPROVERS, KEY, LATER, REF

    made = rooms.create(KEY, _record_ops(), by=OWNER, at=AT, reason="the flat", room_type="studio",
                        setting="interior")["history"]
    approved = rooms.approve(made, version=made["head"]["pending"], decisions=len(made["decisions"]), by=OWNER,
                             at=LATER, reason="checked", approvers=APPROVERS, session_ref=REF)["history"]
    content = approved["versions"][-1]["content"]
    assert content["pack"]["views"][0]["basis"]["layout"] == pp.layout_digest(pp.read(content["pack"]))
    assert rooms.history_errors(approved) == []
    changed = rooms.change(approved, [{"op": "pack_set", "kind": "objects", "value": {**BED, "box": [0.3, 2.9, 1.3, 4.9]}}],
                           decisions=len(approved["decisions"]), by=OWNER, at=LATER, reason="moved")["history"]
    pending = changed["versions"][-1]["content"]["pack"]
    assert pp.stale_views(pp.read(pending)) == ["master"]  # the picture shows the bed where it was
    confirmed = rooms.change(changed, [{"op": "pack_confirm", "id": "master"}], decisions=len(changed["decisions"]),
                             by=OWNER, at=LATER, reason="the picture still shows it")["history"]
    assert "basis" not in confirmed["versions"][-1]["content"]["pack"]["views"][0]


# --- the solver and the WORLD words ------------------------------------------------------------------------------------------


def _world(heights=None):
    return pp.world({"room_flat": pp.read(_pack())}, names={"room_flat": "the flat"}, heights=heights or {},
                    objects={"room_flat": {"obj_bed": {"label": "single bed", "look": ""},
                                           "obj_ac": {"label": "air conditioner", "look": ""}}})


def test_the_layout_record_carries_each_object_s_turned_footprint_size_and_words():
    record = _world()
    bed = next(o for o in record["objects"] if o["objectId"] == "room_flat.obj_bed")
    assert bed["size"] == {"w": 1.0, "d": 2.0, "h": 0.5} and bed["rotation"] == 180.0
    assert (bed["front"], bed["back"], bed["category"], bed["referenced"]) == ("foot", "headboard", "furniture", True)
    assert len(bed["corners"]) == 4 and wm.validate(record) == []
    ac = next(o for o in record["objects"] if o["objectId"] == "room_flat.obj_ac")
    assert ac["referenced"] is True and ac["z"] == [2.0, 2.3]


def test_world_words_state_size_how_it_stands_and_mounted_height():
    record = _world()
    bed = next(o for o in record["objects"] if o["objectId"] == "room_flat.obj_bed")
    assert wm.object_words(record, bed) == "1.00 m wide, 2.00 m deep, 0.50 m high, its headboard against the north wall"
    ac = next(o for o in record["objects"] if o["objectId"] == "room_flat.obj_ac")
    assert wm.object_words(record, ac) == ("0.80 m wide, 0.20 m deep, 0.30 m high, mounted 2.00 m above the floor, "
                                           "its back against the north wall")
    free = {**bed, "corners": [[1.5, 1], [2.5, 1], [2.5, 3], [1.5, 3]], "rotation": 90.0}
    assert wm.object_words(record, free).endswith("its foot facing east")
    unturned = {**bed, "rotation": None}  # no approved facing: no front, no width/depth, its footprint
    assert wm.object_words(record, unturned) == "2.00 × 1.00 m footprint, 0.50 m high"


def test_door_words_state_size_hinge_side_and_swing_as_seen_from_the_camera():
    record = {"schema": wm.SCHEMA, "rooms": [{"roomId": "a", "label": "flat", "height": 2.5,
                                              "polygon": [[0, 0], [4, 0], [4, 4], [0, 4]]},
                                             {"roomId": "b", "label": "corridor", "height": 2.5,
                                              "polygon": [[0, 4], [4, 4], [4, 6], [0, 6]]}]}
    door = {"openingId": "d1", "kind": "door", "label": "front door", "rooms": ["a", "b"],
            "span": [[1.5, 4.0], [2.5, 4.0]], "height": 2.05, "hinge": [1.5, 4.0], "swingInto": "b", "sized": True}
    facing_north = {"x": 2.0, "y": 1.0, "z": 1.5, "yaw": 0.0, "hfov": 60.0, "pitch": 0.0}
    words = wm.door_words(record, door, facing_north, "a")
    assert words == "1.00 m wide, 2.05 m tall, hinged on its left edge as seen here, opening into the corridor, " \
                    "away from the camera"
    assert "toward the camera" in wm.door_words(record, {**door, "swingInto": "a"}, facing_north, "a")
    assert "right edge" in wm.door_words(record, {**door, "hinge": [2.5, 4.0]}, facing_north, "a")
    assert wm.door_words(record, {**door, "kind": "arch", "hinge": None, "swingInto": None}, facing_north, "a") == \
        "1.00 m wide, 2.05 m tall"


def test_a_prototype_record_s_words_are_unchanged():
    """Objects and doorways without the world builder's fields read exactly as before (the prototype's golden)."""
    record = _world()
    plain = copy.deepcopy(record)
    for o in plain["objects"]:
        for k in ("size", "rotation", "corners", "front", "back", "designId", "category", "referenced"):
            o.pop(k, None)
    plan = {"camera": {"room": "room_flat", "x": 1.2, "y": 0.5, "z": 1.4, "yaw": 0.0, "hfov": 70.0, "pitch": 0.0},
            "view": {"cameraRoom": "room_flat", "items": [{"kind": "object", "id": "room_flat.obj_bed",
                                                           "label": "single bed", "room": "room_flat"}],
                     "rooms": ["room_flat"]},
            "references": {"missing": []}, "scale": []}
    assert "single bed." in wm.world_block(plain, plan) and "m wide" not in wm.world_block(plain, plan)
    assert "single bed (1.00 m wide, 2.00 m deep" in wm.world_block(record, plan)


def test_rotated_objects_are_seen_by_their_corners():
    record = _world()
    pose = {"x": 1.2, "y": 0.5, "z": 1.4, "yaw": 0.0, "hfov": 75.0, "pitch": 0.0}
    seen = wm.view(record, pose, {}, {}, 16 / 9)
    assert "room_flat.obj_bed" in {it["id"] for it in seen["items"]}


# --- heights (W6) -----------------------------------------------------------------------------------------------------------


def test_each_person_s_approved_height_for_the_shot_s_scene_and_none_invented(monkeypatch):
    from app.core import rc4_approved_look as approved_look
    from app.services import rc4_fact_gate as service

    looks = {"C_MINA": ({"parts": {"height": "158 cm", "gender": "female"}}, {}),
             "C_JUN": ({"parts": {"build": "tall"}}, {}),  # no height: left out, never estimated from "tall"
             "C_TINY": ({"parts": {"height": "12 cm"}}, {})}  # a transformation state of this scene: miniature
    monkeypatch.setattr(approved_look, "look_of", lambda package, sid, scene, *a: looks.get(sid, (None, {})))
    monkeypatch.setattr(approved_look, "scene_of", lambda doc, shot: "SC1")
    package = {"lookup": {k: {"approved": True} for k in ("C_MINA", "C_JUN", "C_TINY", "I_PHONE")}}
    assert service.shot_heights(package, {}, "S1") == {"C_MINA": 1.58, "C_TINY": 0.12}
    assert service.shot_heights(None, {}, "S1") == {}
    record = service.place_world({"room_flat": {"pack": pp.read(_pack()), "objectWords": {}}}, ["BG:L1"],
                                 {"C_MINA": 1.58})
    assert record["cast"] == [{"entityId": "C_MINA", "height": 1.58}]


def test_a_person_with_no_approved_height_is_a_note_and_an_object_without_a_design_holds():
    from app.services import rc4_fact_gate as service

    record = _world()
    bed = next(o for o in record["objects"] if o["objectId"] == "room_flat.obj_bed")
    plan = {"view": {"items": [{"kind": "object", "id": bed["objectId"], "label": "single bed"},
                               {"kind": "person", "id": "C_JUN"}, {"kind": "person", "id": "C_MINA"}]},
            "placed": {"C_JUN": {"name": "Jun", "heightKnown": False}, "C_MINA": {"name": "Mina"}}}
    found = service.design_findings(plan, record, "S1")
    assert [(f["code"], f["level"], f["name"]) for f in found] == [(g.HEIGHT_UNKNOWN, g.NOTE, "Jun")]
    for change, missing in (({"designId": None}, "design"), ({"size": None}, "size"), ({"referenced": False},
                                                                                         "design picture")):
        broken = copy.deepcopy(record)
        target = next(o for o in broken["objects"] if o["objectId"] == bed["objectId"])
        target.update(change)
        holds = [f for f in service.design_findings(plan, broken, "S1") if f["code"] == g.OBJECT_DESIGN_MISSING]
        assert len(holds) == 1 and missing in holds[0]["message"] and holds[0]["step"] == "step3"
    decor = copy.deepcopy(record)
    next(o for o in decor["objects"] if o["objectId"] == bed["objectId"]).update(category="decor", size=None)
    assert [f["code"] for f in service.design_findings(plan, decor, "S1")] == [g.HEIGHT_UNKNOWN]  # decor needs none
    assert service.design_findings(plan, None, "S1") == []


def test_a_stale_picture_is_never_a_reference():
    from app.services import rc4_fact_gate as service

    stamped = pp.read(pp.stamp_views(_pack()))
    rooms_now = {"room_flat": {"pack": stamped, "objectWords": {}}}
    assert [p["pictureId"] for p in service.place_world(rooms_now, ["BG:L1"])["pictures"]] == ["room_flat.master"]
    moved = copy.deepcopy(stamped)
    moved["objects"][0]["box"] = [0.3, 2.9, 1.3, 4.9]
    assert service.place_world({"room_flat": {"pack": moved, "objectWords": {}}}, ["BG:L1"])["pictures"] == []


# --- the import proposes designs -------------------------------------------------------------------------------------------


def test_the_measured_import_proposes_each_object_s_design_as_a_suggestion():
    record = {"placeKey": "BG:L1", "rooms": [{"roomId": "flat", "polygon": [[0, 0], [4, 0], [4, 5], [0, 5]],
                                              "height": 2.5}],
              "openings": [], "zones": [],
              "objects": [{"objectId": "bed", "room": "flat", "box": [0, 3, 1.2, 5], "z": [0, 0.5],
                           "look": "wooden bed"},
                          {"objectId": "ac", "room": "flat", "box": [1, 4.8, 1.8, 5], "z": [2.0, 2.3]}],
              "pictures": [{"pictureId": "master", "room": "flat", "imageRef": "https://cdn/f.png",
                            "pose": {"x": 2, "y": 0.3, "z": 1.3, "yaw": 0, "hfov": 70}, "size": [1280, 720],
                            "crops": {"bed": [0, 300, 400, 720]}}]}
    pack = pp.from_world(record, "flat", {"flat": "room_flat"}, FRAME, by=SCRIPT, at=AT,
                         object_ids={"bed": "obj_bed", "ac": "obj_ac"})
    designs = {d["designId"]: d for d in pack["designs"]}
    assert {d["origin"] for d in pack["designs"]} == {pp.SUGGESTED}
    assert designs["obj_bed"]["size"] == {"w": 1.2, "d": 2.0, "h": 0.5} and designs["obj_bed"]["category"] == "furniture"
    assert designs["obj_bed"]["reference"] == {"kind": "crop", "viewId": "master"}
    assert designs["obj_ac"]["category"] == "fixture" and designs["obj_ac"]["reference"] is None
    placed = {o["objectId"]: o for o in pack["objects"]}
    assert placed["obj_ac"]["anchor"] == "wall" and placed["obj_ac"]["wall"] == 2  # the north edge, (4,5)-(0,5)
    assert placed["obj_bed"]["anchor"] == "floor" and "rotation" not in placed["obj_bed"]  # orientation unknown
    assert pp.placement_errors(pack) == []


def test_the_staging_lists_are_the_spots_and_doors_of_the_scenes_set_in_the_place(monkeypatch):
    from app.config import get_settings
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2
    from app.services import rc4_fact_gate as service
    from tests.test_rc4_fact_gate import _scene

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    doc = _scene()
    lists = service.staging_lists(doc, ["BG:L1"])
    zone_ids = [z["zoneId"] for z in lists["zones"]]
    assert "zone_bed" in zone_ids and "zone_hallway" in zone_ids
    assert all(z["label"] and z["shots"] for z in lists["zones"])
    assert any(d["stagingId"] for d in lists["doors"]) and all(d["shots"] for d in lists["doors"])
    assert service.staging_lists(doc, ["BG:L9"]) == {"zones": [], "doors": []}
    assert service.staging_lists(None, ["BG:L1"]) == {"zones": [], "doors": []}
