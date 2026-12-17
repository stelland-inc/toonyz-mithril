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


@pytest.mark.parametrize("wall", [7, -1, 0, 2])
def test_a_mounted_object_names_a_wall_of_the_outline_that_it_touches(wall):
    """Review M5: wall 7 is not there; -1 is no number; walls 0 and 2 are across the room or on the other wing."""
    pack = pp.set_entry(_pack(), "objects", {**AC, "wall": wall}, by=OWNER, at=AT)
    found = [e for e in pp.placement_errors(pack) if e["code"] == "PACK_WALL"]
    assert found == [{"code": "PACK_WALL", "id": "obj_ac", "wall": wall}]
    assert {"code": "PACK_WALL", "id": "obj_ac", "wall": wall} in pp.approval_errors(pack, OBJECTS) or wall == -1


def test_a_mounted_object_on_its_own_wall_passes_and_a_floor_one_names_none():
    assert [e for e in pp.placement_errors(_pack()) if e["code"] == "PACK_WALL"] == []
    near = pp.set_entry(_pack(), "objects", {**AC, "box": [1.0, 4.7, 1.8, 4.9]}, by=OWNER, at=AT)  # 10 cm off: kept
    assert pp.wall_errors(near) == []
    far = pp.set_entry(_pack(), "objects", {**AC, "box": [1.0, 4.5, 1.8, 4.7]}, by=OWNER, at=AT)  # 30 cm off
    assert pp.wall_errors(far) == [{"code": "PACK_WALL", "id": "obj_ac", "wall": 4}]
    assert pp.wall_errors({**_pack(), "room": None}) == []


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
    # review M2: a confirmation stamps the picture with the layout as it is at that moment
    assert confirmed["views"][0]["basis"]["layout"] == pp.layout_digest(pp.read(confirmed))
    assert pp.stale_views(pp.read(confirmed)) == []
    again = pp.set_entry(confirmed, "objects", {**BED, "box": [0.2, 2.9, 1.2, 4.9]}, by=OWNER, at=AT)
    assert pp.stale_views(pp.read(again)) == ["master"]  # changed after the confirmation: stale again
    with pytest.raises(pp.PackError, match="OWNER_ONLY"):
        pp.confirm_view(moved, "master", by=SCRIPT)
    with pytest.raises(pp.PackError, match="NO_ENTRY"):
        pp.confirm_view(moved, "nothing", by=OWNER)


def test_a_view_s_basis_has_its_shape():
    pack = _pack()
    pack["views"][0]["basis"] = {"layout": 3}
    assert any(e.endswith("BASIS") for e in pp.errors(pack, OBJECTS))


def test_a_picture_s_basis_is_the_server_s_never_written_by_a_change():
    """Review M2: a change never writes a basis; the same picture keeps its own; a replaced picture has none."""
    stamped = pp.stamp_views(_pack())
    basis = stamped["views"][0]["basis"]
    forged = pp.set_entry(pp.new_pack(FRAME), "views", {**MASTER, "basis": {"layout": "x", "designs": {}}},
                          by=OWNER, at=AT)
    assert "basis" not in forged["views"][0]
    moved = pp.set_entry(stamped, "objects", {**BED, "box": [0.3, 2.9, 1.3, 4.9]}, by=OWNER, at=AT)
    rewritten = pp.set_entry(moved, "views", {**MASTER, "basis": None, "crops": {}}, by=OWNER, at=AT)
    assert rewritten["views"][0]["basis"] == basis and pp.stale_views(pp.read(rewritten)) == ["master"]
    replaced = pp.set_entry(moved, "views", {**MASTER, "imageRef": "https://cdn/flat2.png"}, by=OWNER, at=AT)
    assert "basis" not in replaced["views"][0]  # a new picture: stamped when this version is approved


def test_a_picture_approved_before_stamping_shows_the_layout_it_was_approved_with():
    """Review M2: an unstamped picture the previous approved version already held is stamped with that version's
    layout (stale if the layout changed since), never silently with the new one; a new picture shows the new one."""
    previous = _pack()  # approved before pictures were stamped: no basis
    moved = pp.set_entry(previous, "objects", {**BED, "box": [0.3, 2.9, 1.3, 4.9]}, by=OWNER, at=AT)
    new = {**MASTER, "viewId": "v_new", "imageRef": "https://cdn/new.png", "role": "view"}
    moved = pp.set_entry(moved, "views", new, by=OWNER, at=AT)
    stamped = pp.stamp_views(moved, previous)
    by_id = {v["viewId"]: v["basis"]["layout"] for v in stamped["views"]}
    assert by_id["master"] == pp.layout_digest(pp.read(previous)) != by_id["v_new"]
    assert pp.stale_views(pp.read(stamped)) == ["master"]
    unchanged = pp.stamp_views(previous, previous)  # nothing changed: the picture is current
    assert pp.stale_views(pp.read(unchanged)) == []
    assert pp.stale_views(pp.read(pp.stamp_views(moved))) == []  # no previous version: the first approval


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
    pack = confirmed["versions"][-1]["content"]["pack"]
    assert pp.stale_views(pp.read(pack)) == []  # review M2: stamped with the layout as confirmed
    again = rooms.approve(confirmed, version=confirmed["head"]["pending"], decisions=len(confirmed["decisions"]),
                          by=OWNER, at=LATER, reason="checked", approvers=APPROVERS, session_ref=REF)["history"]
    assert pp.stale_views(pp.read(again["versions"][-1]["content"]["pack"])) == []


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

    heights = {"C_MINA": "158 cm", "C_JUN": None,  # no height: left out, never estimated from a "tall" build
               "C_TINY": "12 cm"}  # a transformation state of this scene: miniature
    monkeypatch.setattr(approved_look, "height_of", lambda package, sid, scene: heights.get(sid))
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


def test_a_stale_picture_is_no_approved_picture_of_the_place_anywhere():
    """Review M1: the gate's place pictures, its main-picture check and its freshness check leave a stale one out."""
    stamped = pp.read(pp.stamp_views(_pack()))
    moved = copy.deepcopy(stamped)
    moved["objects"][0]["box"] = [0.3, 2.9, 1.3, 4.9]
    now, then = {"room_flat": {"pack": stamped}}, {"room_flat": {"pack": moved}}
    assert [v["viewId"] for v in g.room_views(now, "room_flat")] == ["master"] and g.room_views(then, "room_flat") == []
    assert g.place_pictures(now, ["BG:L1"]) == {"BG:L1": {g._norm_ref(MASTER["imageRef"])}}
    assert g.place_pictures(then, ["BG:L1"]) == {"BG:L1": set()}
    found, approved = g.approved_pictures({}, [{"assetId": "BG:L1", "imageRef": MASTER["imageRef"], "kind": "view"}],
                                          "S1", rooms=then)
    assert approved == {} and [f["code"] for f in found] == [g.REFERENCE_NOT_APPROVED]
    frame = {"factGate": {"snapshot": {"WORLD:BG:L1:S1": {"view": MASTER["imageRef"]}}}}
    assert g.fresh_views(frame, now) is True and g.fresh_views(frame, then) is False
    assert pp.current_views(None) == [] and pp.current_views(stamped) == stamped["views"]


def test_one_crop_references_every_placement_of_its_design():
    """Review M3: the crop names the object it cuts, so a second bed of the same design is referenced as well."""
    pack = _pack()
    pack = pp.set_entry(pack, "designs", {**BED_DESIGN, "reference": {"kind": "crop", "viewId": "master",
                                                                      "objectId": "obj_bed"}}, by=OWNER, at=AT)
    pack = pp.set_entry(pack, "objects", {**BED, "objectId": "obj_bed2", "box": [1.3, 0.2, 2.3, 2.2]}, by=OWNER, at=AT)
    world = pp.world({"room_flat": pp.read(pack)})
    referenced = {o["objectId"]: o["referenced"] for o in world["objects"]}
    assert referenced["room_flat.obj_bed"] is True and referenced["room_flat.obj_bed2"] is True
    gone = pp.set_entry(pack, "views", {**MASTER, "crops": {}}, by=OWNER, at=AT)  # the crop no longer cut
    assert not any(o["referenced"] for o in pp.world({"room_flat": pp.read(gone)})["objects"]
                   if o.get("designId") == "d_bed")
    old = pp.set_entry(pack, "designs", BED_DESIGN, by=OWNER, at=AT)  # an older crop reference: this object's own
    assert {o["objectId"]: o["referenced"] for o in pp.world({"room_flat": pp.read(old)})["objects"]}[
        "room_flat.obj_bed2"] is False
    bad = pp.set_entry(pack, "designs", {**BED_DESIGN, "reference": {"kind": "crop", "viewId": "master",
                                                                     "objectId": "a b"}}, by=OWNER, at=AT)
    assert any(e.endswith("REFERENCE") for e in pp.errors(bad, OBJECTS | {"obj_bed2"}))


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
    assert designs["obj_bed"]["reference"] == {"kind": "crop", "viewId": "master", "objectId": "obj_bed"}
    assert designs["obj_ac"]["category"] == "fixture" and designs["obj_ac"]["reference"] is None
    placed = {o["objectId"]: o for o in pack["objects"]}
    assert placed["obj_ac"]["anchor"] == "wall" and placed["obj_ac"]["wall"] == 2  # the north edge, (4,5)-(0,5)
    assert placed["obj_bed"]["anchor"] == "floor" and "rotation" not in placed["obj_bed"]  # orientation unknown
    assert pp.placement_errors(pack) == []


def test_a_box_measured_just_off_the_floor_stands_on_it_with_its_height_kept():
    """Review M6: up to 5 cm off the floor is the floor (never refused as a floor object off the floor)."""
    record = {"placeKey": "BG:L1", "rooms": [{"roomId": "flat", "polygon": [[0, 0], [4, 0], [4, 5], [0, 5]],
                                              "height": 2.5}], "openings": [], "zones": [], "pictures": [],
              "objects": [{"objectId": "bed", "room": "flat", "box": [0, 3, 1.2, 5], "z": [0.03, 0.53]}]}
    pack = pp.from_world(record, "flat", {"flat": "room_flat"}, FRAME, by=SCRIPT, at=AT, object_ids={"bed": "obj_bed"})
    assert pack["objects"][0]["z"] == [0, 0.5] and pack["objects"][0]["anchor"] == "floor"
    assert pp.errors(pack, {"obj_bed"}) == [] and pp.placement_errors(pack) == []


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


# --- re-review N1-N3 --------------------------------------------------------------------------------------------------------


def test_the_layout_digest_does_not_depend_on_the_order_of_entries():
    """Re-review N3: rewriting an entry unchanged moves it to the end of its list; the layout (and its pictures) stays."""
    pack = pp.stamp_views(_pack())
    resaved = pp.set_entry(pack, "objects", BED, by=OWNER, at=AT)
    assert [o["objectId"] for o in resaved["objects"]] == ["obj_ac", "obj_bed"]
    assert pp.layout_digest(pp.read(resaved)) == pp.layout_digest(pp.read(pack))
    assert pp.stale_views(pp.read(resaved)) == []


def test_the_page_s_stale_list_and_a_confirmation_read_the_pending_version_alike():
    """Re-review N1: with a suggestion still pending, a confirmed picture is no longer listed as stale."""
    from app.core import rc4_room_page as page

    pack = pp.stamp_views(_pack())
    pending = pp.set_entry(pack, "zones", {"zoneId": "z_door", "label": "by the door", "point": [3.5, 1.0],
                                           "lying": None, "leadsTo": None}, by=SCRIPT, at=AT)  # a suggestion
    assert page.pack_view(pending)["staleViews"] == ["master"]
    confirmed = pp.confirm_view(pending, "master", by=OWNER)
    assert page.pack_view(confirmed)["staleViews"] == []
    accepted = pp.accept_entry(confirmed, "zones", "z_door", by=OWNER, at=AT)  # accepted unchanged: still current
    assert page.pack_view(accepted)["staleViews"] == []
    assert pp.stale_views(pp.read(pp.stamp_views(accepted))) == []


def test_a_place_whose_only_main_picture_is_stale_is_not_approved():
    """Re-review N2: an approved place the gate could never film is refused (PACK_MASTER_STALE); a connected space whose
    pictures are all stale likewise (PACK_PICTURES_STALE)."""
    pack = pp.stamp_views(_pack())
    moved = pp.set_entry(pack, "objects", {**BED, "box": [0.3, 2.9, 1.3, 4.9]}, by=OWNER, at=AT)
    assert {"code": "PACK_MASTER_STALE"} in pp.approval_errors(moved, OBJECTS)
    assert pp.picture_errors(pp.confirm_view(moved, "master", by=OWNER)) == []
    space = copy.deepcopy(moved)
    space["bindings"] = []
    space["openings"] = [{"openingId": "door_a", "objectId": None, "kind": "door", "label": "door", "span": [[4, 1], [4, 2]],
                          "height": 2.0, "hinge": [4, 1], "swingInto": "here", "leadsTo": "outside", "stagingIds": [],
                          "origin": pp.DESIGN, "by": OWNER, "at": AT}]
    assert pp.picture_errors(space) == [{"code": "PACK_PICTURES_STALE"}]
    assert pp.picture_errors(_pack()) == []  # unstamped pictures: stamped now, at this approval


def test_approval_refuses_a_main_picture_approved_before_stamping_once_the_layout_changed(monkeypatch):
    """Re-review N2: the legacy picture is stamped with the previous version's layout at approval, so the approval that
    would leave the place with no current main picture is refused."""
    from tests.test_rc4_place_pack import APPROVERS, KEY, LATER, REF

    made = rooms.create(KEY, _record_ops(), by=OWNER, at=AT, reason="the flat", room_type="studio",
                        setting="interior")["history"]
    with monkeypatch.context() as m:  # approved before pictures were stamped
        m.setattr(pp, "stamp_views", lambda pack, previous=None: pack)
        legacy = rooms.approve(made, version=made["head"]["pending"], decisions=len(made["decisions"]), by=OWNER,
                               at=LATER, reason="checked", approvers=APPROVERS, session_ref=REF)["history"]
    assert "basis" not in legacy["versions"][-1]["content"]["pack"]["views"][0]
    changed = rooms.change(legacy, [{"op": "pack_set", "kind": "objects", "value": {**BED, "box": [0.3, 2.9, 1.3, 4.9]}}],
                           decisions=len(legacy["decisions"]), by=OWNER, at=LATER, reason="moved")["history"]
    with pytest.raises(rooms.RoomError, match="PACK_MASTER_STALE"):
        rooms.approve(changed, version=changed["head"]["pending"], decisions=len(changed["decisions"]), by=OWNER,
                      at=LATER, reason="checked", approvers=APPROVERS, session_ref=REF)
    same = rooms.change(legacy, [{"op": "pack_set", "kind": "objects", "value": BED}],
                        decisions=len(legacy["decisions"]), by=OWNER, at=LATER, reason="saved unchanged")["history"]
    again = rooms.approve(same, version=same["head"]["pending"], decisions=len(same["decisions"]), by=OWNER,
                          at=LATER, reason="checked", approvers=APPROVERS, session_ref=REF)["history"]
    assert pp.stale_views(pp.read(again["versions"][-1]["content"]["pack"])) == []


# --- the paid validation's finding: things placed in the camera's own terms ---------------------------------------------


def _plan_for(world, pose, aspect=16 / 9):
    doors = {o["openingId"]: "closed" for o in world["openings"]}
    seen = wm.view(world, {"pitch": 0.0, **pose}, {}, doors, aspect)
    return {"camera": {"room": wm.room_of(world, (pose["x"], pose["y"])), "z": 1.6, **pose}, "view": seen,
            "references": {"missing": []}, "scale": []}


def test_the_frame_lines_place_each_thing_and_each_end_in_the_camera_s_own_terms():
    """Paid validation finding (2026-12-11): compass words alone put the bed the wrong way round. From the flat's
    south-east, looking north-west, the bed (headboard north) shows its headboard end to the right and its foot to the
    left, the foot nearer; the window is named where it falls; the room's corners in view are named."""
    world = _world()
    plan = _plan_for(world, {"x": 3.5, "y": 0.5, "z": 1.6, "yaw": 315.0, "hfov": 75.0})
    lines = wm.frame_lines(world, plan)
    bed = next(line for line in lines if line.startswith("single bed:"))
    assert "its headboard end at the" in bed and "its foot end at the" in bed
    assert "its headboard end at the bottom right" in bed and "its foot end at the bottom," not in bed
    assert "its foot end at the bottom;" in bed  # the headboard (north) to the camera's right, the foot ahead
    assert bed.endswith("its foot end is nearer the camera")
    assert any(line.startswith("a corner of the room") for line in lines)
    block = wm.world_block(world, plan)
    assert "Where things are in THIS frame" in block and bed in block
    assert "not shown in the reference pictures are plain" in block  # nothing invented on other walls (F2: but kept
    assert "add no door, window, archway, tiles or furniture" in block  # what an approved picture shows)


def test_a_prototype_record_gets_no_frame_lines():
    world = _world()
    proto = {**world, "objects": [{k: v for k, v in o.items() if k not in ("corners", "rotation", "size", "front",
                                                                            "back", "designId")}
                                  for o in world["objects"]],
             "openings": [{k: v for k, v in o.items() if k != "sized"} for o in world["openings"]],
             "missing": [{k: v for k, v in o.items() if k != "sized"} for o in world["missing"]]}
    plan = _plan_for(proto, {"x": 3.5, "y": 0.5, "z": 1.6, "yaw": 315.0, "hfov": 75.0})
    assert wm.frame_lines(proto, plan) == [] and "Where things are" not in wm.world_block(proto, plan)


@pytest.mark.parametrize("u, v, words", [
    (0.1, 0.1, "top far left"), (0.3, 0.2, "top left"), (0.5, 0.5, "centre"), (0.7, 0.5, "right"),
    (0.9, 0.5, "far right"), (0.5, 0.9, "bottom"), (0.5, 0.1, "top"), (0.3, 0.5, "left"), (0.7, 0.8, "bottom right"),
    (1.4, 0.5, "far right (out of frame there)"), (0.5, -0.2, "top (out of frame there)"), (0.6, 0.35, "centre"),
    (0.4, 0.65, "centre"), (0.15, 0.5, "left"), (0.85, 0.5, "right"),
])
def test_a_frame_spot_is_named_by_bands(u, v, words):
    assert wm._frame_spot(u, v) == words


def test_the_gate_s_layout_number_is_the_pack_s_own_and_ignores_list_order():
    """Re-review L-a: an unchanged entry saved again (moved to the end of its list) keeps the keyframes fresh."""
    read = pp.read(_pack())
    unordered = copy.deepcopy(read)
    unordered["objects"].reverse()
    assert g.layout_digest({"pack": read}) == pp.layout_digest(read) == g.layout_digest({"pack": unordered})
    assert g.layout_digest({"pack": None}) is None and g.layout_digest(None) is None


def test_no_end_is_named_for_a_facing_nobody_approved():
    """Final review F1: a design with front and back words but a placement with no rotation (the import's default) gets
    no end lines: its footprint does not say which way it faces."""
    pack = pp.set_entry(_pack(), "objects", {**BED, "rotation": None}, by=OWNER, at=AT)
    world = pp.world({"room_flat": pp.read(pack)}, names={"room_flat": "the flat"},
                     objects={"room_flat": {"obj_bed": {"label": "single bed", "look": ""},
                                            "obj_ac": {"label": "air conditioner", "look": ""}}})
    bed = next(o for o in world["objects"] if o["objectId"] == "room_flat.obj_bed")
    assert bed.get("corners") and bed.get("front") == "foot" and bed.get("rotation") is None
    lines = wm.frame_lines(world, _plan_for(world, {"x": 3.5, "y": 0.5, "z": 1.6, "yaw": 315.0, "hfov": 75.0}))
    line = next(x for x in lines if x.startswith("single bed:"))
    assert "end" not in line.split(":", 1)[1] and "nearer" not in line


# --- a doorway's own leaf in the object list (Guardians ep.1, 2026-12-16) ----------------------------------------------------


def _two_rooms(door_object="obj_leaf"):
    """A flat and its corridor, joined by one door whose leaf is also an object with its own design and crop."""
    def leaf(x):  # the leaf against the wall, on the room's own side of it
        return {"objectId": "obj_leaf", "box": [x - 0.45, 0.975, x + 0.45, 1.025], "z": [0, 2.1], "designId": None,
                "rotation": 90.0, "anchor": "floor"}

    side = {"objectId": "obj_side_door", "box": [5.0, 0.0, 5.9, 0.05], "z": [0, 2.1], "designId": None, "rotation": 0.0,
            "anchor": "floor"}
    door = {"openingId": "door_front", "objectId": door_object, "kind": "door", "label": "front door",
            "span": [[4.0, 0.55], [4.0, 1.45]], "height": 2.1, "hinge": [4.0, 1.45], "stagingIds": ["door_front"]}
    common = {"frameId": FRAME, "bindings": [], "items": [], "designs": [], "zones": [], "views": []}
    return {"room_flat": {**common, "room": {"polygon": [[0, 0], [4, 0], [4, 5], [0, 5]], "height": 2.5},
                          "openings": [{**door, "leadsTo": "room_hall", "swingInto": "here"}], "objects": [leaf(3.975)]},
            "room_hall": {**common, "room": {"polygon": [[4, 0], [8, 0], [8, 2], [4, 2]], "height": 2.5},
                          "openings": [{**door, "leadsTo": "room_flat", "swingInto": "room_flat"}],
                          "objects": [leaf(4.025), side]}}


WORDS = {k: {"obj_leaf": {"label": "wooden front door"}, "obj_side_door": {"label": "neighbour's door"}}
         for k in ("room_flat", "room_hall")}


def _hall_plan(record, state="open"):
    shot = {"shotId": "S", "camera": {"size": "WS", "angle": "eye", "toward": "door_front"}, "inFrame": [], "people": [],
            "doors": {"door_front": state}}
    plan = wm.shot_plan(record, shot)
    pose = {"x": 7.5, "y": 1.2, "z": 1.4, "yaw": 262.0, "hfov": 60.0, "pitch": 0.0}
    plan["camera"] = {**plan["camera"], **pose, "room": "room_hall"}
    plan["view"] = wm.view(record, pose, {}, plan["doors"], 16 / 9)
    return plan


def test_a_doorway_and_its_own_leaf_are_one_door_to_the_image_model():
    record = pp.world(_two_rooms(), objects=WORDS)
    assert {o["objectId"]: o.get("doorOf") for o in record["objects"]} == {
        "room_flat.obj_leaf": "door_front", "room_hall.obj_leaf": "door_front", "room_hall.obj_side_door": None}
    plan = _hall_plan(record)
    in_view = {it["id"] for it in plan["view"]["items"]}
    assert {"door_front", "room_hall.obj_leaf", "room_hall.obj_side_door"} <= in_view  # still there for its design
    text = wm.world_block(record, plan)
    assert "wooden front door" not in text and text.count("front door") >= 1 and "neighbour's door" in text
    # an object that is no doorway's leaf is named as before
    apart = pp.world(_two_rooms(door_object=None), objects=WORDS)
    assert "wooden front door" in wm.world_block(apart, _hall_plan(apart))


def test_a_door_to_a_place_with_no_approved_record_is_still_drawn_named_and_counted():
    """Its doorway is in ``missing``, so nothing else draws it: a closed approved front door had left the picture, and a
    correct picture showing it failed the count."""
    from app.core import rc3_posed_view as posed
    from app.core import rc3_world_guide as guide
    from app.core import rc4_render_contract as contract
    from app.core import rc4_visual_facts as vf

    record = pp.world({"room_hall": _two_rooms()["room_hall"]}, objects=WORDS)
    assert [o["openingId"] for o in record["missing"]] == ["door_front"] and record["openings"] == []
    assert not any(o.get("doorOf") for o in record["objects"])
    pose = {"x": 7.5, "y": 1.2, "z": 1.4, "yaw": 262.0, "hfov": 60.0}
    plan = posed.plan(record, "room_hall", pose)
    assert "wooden front door" in posed.prompt(record, plan).split("In this picture, left to right: ")[1].split("\n")[0]
    assert sum(colour == guide.OBJECT_TOP for _f, colour in guide._quads(record, plan)) == 2
    facts = contract.facts(record, {**_hall_plan(pp.world(_two_rooms(), objects=WORDS)), "view": plan["view"],
                                    "camera": plan["camera"]}, {}, world_text="w")
    count = next(i for i in vf.checklist({"facts": facts, "qa": {"people": [], "finishes": [], "rooms": {}}})
                 if i["kind"] == vf.OPENINGS)
    assert count["counts"]["doors"] == 2


def test_a_doorway_s_leaf_without_an_approved_design_still_holds():
    from app.services import rc4_fact_gate as service

    record = pp.world(_two_rooms(), objects=WORDS)
    held = {f["subject"] for f in service.design_findings(_hall_plan(record), record, "S1")
            if f["code"] == g.OBJECT_DESIGN_MISSING}
    assert "room_hall.obj_leaf" in held


def test_the_guide_draws_the_leaf_once_in_its_staged_state():
    from app.core import rc3_world_guide as guide

    record = pp.world(_two_rooms(), objects=WORDS)
    faces = guide._quads(record, _hall_plan(record))
    assert sum(colour == guide.DOOR for _f, colour in faces) == 1
    assert sum(colour == guide.OBJECT_TOP for _f, colour in faces) == 1  # the neighbour's door only
    # a turned thing is drawn at its turned footprint
    apart = pp.world(_two_rooms(door_object=None), objects=WORDS)
    tops = [{(round(x, 3), round(y, 3)) for x, y, _z in f} for f, colour in guide._quads(apart, _hall_plan(apart))
            if colour == guide.OBJECT_TOP]
    leaf = next(o for o in apart["objects"] if o["objectId"] == "room_hall.obj_leaf")
    assert {(round(x, 3), round(y, 3)) for x, y in leaf["corners"]} in tops


def test_the_contract_s_view_says_which_doorway_a_leaf_belongs_to():
    from app.core import rc4_render_contract as contract

    record = pp.world(_two_rooms(), objects=WORDS)
    facts = contract.facts(record, _hall_plan(record), {}, world_text="w")
    assert {e["id"]: e.get("doorOf") for e in facts["inView"]} == {
        "door_front": None, "room_hall.obj_leaf": "door_front", "room_flat.obj_leaf": "door_front",
        "room_hall.obj_side_door": None}
