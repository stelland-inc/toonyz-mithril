"""Mutation follow-up 2026-12-17 (run-1, ``app/core/rc4_place_pack.py``, diff scope since b1d878b24): the shape rules
of each pack entry (``errors``) and the solver's layout record (``world``) at the edges the earlier tests left open.

Invented data only (P6): a one-room flat, its corridor and their furniture. Offline, $0: no provider, no Firestore.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc4_place_pack as pp
from tests.test_rc4_place_pack import AT, BED, DOOR, MASTER, OBJECTS, OWNER, ROOM, ZONE, _pack

DESIGN = {"designId": "d_bed", "name": "single bed", "category": "furniture", "size": {"w": 1.2, "d": 2.0, "h": 0.5},
          "material": "wood", "colour": "pale", "look": "pale wood frame", "front": "foot", "back": "headboard",
          "reference": None}


def _with(kind, value):
    return pp.set_entry(_pack(), kind, value, by=OWNER, at=AT)


# --- errors: an entry's fields and its writing marks -------------------------------------------------------------------


def test_the_flat_s_pack_has_no_errors():
    assert pp.errors(_pack(), OBJECTS) == []


def test_an_entry_that_is_not_a_dict_is_named_by_its_kind_alone_and_never_raises():
    pack = _pack()
    pack["views"].append("not an entry")
    assert pp.errors(pack, OBJECTS) == ["views.?: FIELDS"]


@pytest.mark.parametrize("change, expected", [
    ({"note": "a stray field"}, "views.master: FIELDS"),  # a field no view has
    ({"crops": None}, "views.master: FIELDS"),  # a field a view must have (removed below)
    ({"viewId": None}, "views.?: FIELDS"),  # its own key missing: named by its kind alone
])
def test_a_view_with_a_field_too_many_or_too_few_is_refused_by_its_fields_alone(change, expected):
    pack = _pack()
    view = pack["views"][0]
    for key, value in change.items():
        if value is None:
            view.pop(key)
        else:
            view[key] = value
    assert pp.errors(pack, OBJECTS) == [expected]


@pytest.mark.parametrize("marks", [
    {"at": "yesterday"},  # no time
    {"origin": "maybe"},  # neither a design nor a suggestion
    {"by": "nobody"},  # no writer
])
def test_one_bad_writing_mark_alone_is_a_meta_error(marks):
    pack = _pack()
    pack["views"][0].update(marks)
    assert pp.errors(pack, OBJECTS) == ["views.master: META"]


# --- errors: each kind's rules at their edges --------------------------------------------------------------------------


@pytest.mark.parametrize("room", [
    {"polygon": [[0, 0], [4, 0], [0, 3]], "height": 2.5},  # a triangle is a room
    {**ROOM, "height": 1.5}, {**ROOM, "height": 20},  # the lowest and the highest
    {**ROOM, "floor": "f" * 200, "ceiling": "plain white"},  # 200 characters of floor words
])
def test_a_room_at_its_limits_is_valid(room):
    assert pp.errors(_with("room", room), OBJECTS) == []


@pytest.mark.parametrize("room, expected", [
    ({**ROOM, "height": 20.5}, "room.?: GEOMETRY"),
    ({**ROOM, "floor": "f" * 201}, "room.?: WORDS"),
    ({**ROOM, "floor": "   "}, "room.?: WORDS"),
    ({**ROOM, "ceiling": 7}, "room.?: WORDS"),
])
def test_a_room_beyond_its_limits_is_refused(room, expected):
    assert pp.errors(_with("room", room), OBJECTS) == [expected]


def test_a_leaf_that_swings_into_a_third_room_is_refused_even_when_the_doorway_leads_somewhere_real():
    assert pp.errors(_with("openings", {**DOOR, "swingInto": "room_attic"}), OBJECTS) == ["openings.door_front: TARGET"]


@pytest.mark.parametrize("change, expected", [
    ({"rotation": 0}, []),  # facing north is a rotation
    ({"rotation": 0.5}, []),
    ({"designId": "d_bed"}, []),
    ({"designId": "bed design"}, ["objects.obj_bed: DESIGN"]),  # not an ID
])
def test_a_placement_s_rotation_and_design_id(change, expected):
    assert pp.errors(_with("objects", {**BED, **change}), OBJECTS) == expected


@pytest.mark.parametrize("change, expected", [
    ({}, []),
    ({"size": None}, []),  # a design may not know its size yet
    ({"name": "n" * 80}, []),
    ({"name": "n" * 81}, ["designs.d_bed: ID"]),
    ({"size": {"w": 30, "d": 2.0, "h": 0.5}}, []),
    ({"size": {"w": 30.5, "d": 2.0, "h": 0.5}}, ["designs.d_bed: SIZE"]),
])
def test_a_design_s_name_and_size_limits(change, expected):
    assert pp.errors(_with("designs", {**DESIGN, **change}), OBJECTS) == expected


@pytest.mark.parametrize("change", [{"zoneId": "the bed"}, {"label": ""}])  # a bad ID alone, a blank name alone
def test_a_zone_needs_an_id_and_a_name_if_any(change):
    assert pp.errors(_with("zones", {**ZONE, **change}), OBJECTS) == [f"zones.{change.get('zoneId', 'zone_bed')}: ID"]


@pytest.mark.parametrize("change, expected", [
    ({"faces": "left"}, []),
    ({"faces": "up"}, ["views.master: FIELDS"]),
    ({"baseImageRef": "https://cdn/flat-empty.png"}, []),
    ({"baseImageRef": 7}, ["views.master: FIELDS"]),
    ({"size": None}, []),
    ({"size": [1, 1]}, []),
    ({"pose": {**MASTER["pose"], "hfov": 10}}, []),
    ({"pose": {**MASTER["pose"], "hfov": 150}}, []),
    ({"pose": {**MASTER["pose"], "hfov": 150.5}}, ["views.master: POSE"]),
    *[({"pose": {k: v for k, v in MASTER["pose"].items() if k != gone}}, ["views.master: POSE"])
      for gone in ("x", "y", "z", "yaw")],
])
def test_a_view_s_facing_base_picture_size_and_camera(change, expected):
    assert pp.errors(_with("views", {**MASTER, **change}), OBJECTS) == expected


# --- world: the layout record -------------------------------------------------------------------------------------------


def _hall(**door):
    hall = pp.set_entry(pp.new_pack("frm_flat"), "room", {"polygon": [[4, 0], [9, 0], [9, 3], [4, 3]], "height": 2.6},
                        by=OWNER, at=AT)
    return pp.set_entry(hall, "openings", {**DOOR, "objectId": None, "swingInto": "here", "leadsTo": "room_flat", **door},
                        by=OWNER, at=AT)


def test_a_pack_with_no_approved_layout_adds_no_room_and_the_place_key_defaults_to_none():
    world = pp.world({"room_flat": pp.read(_pack(by="script:world_import"))})
    assert world["rooms"] == [] and world["placeKey"] == ""


def test_two_rooms_that_agree_on_their_doorway_join_it_once_and_a_disagreement_is_a_conflict():
    agree = pp.world({"room_flat": pp.read(_pack()), "room_hall": pp.read(_hall())})
    assert agree["conflicts"] == [] and len(agree["openings"]) == 1 and agree["openings"][0]["sized"] is True
    disagree = pp.world({"room_flat": pp.read(_pack()), "room_hall": pp.read(_hall(span=[[4, 1], [4, 2.2]]))})
    assert disagree["conflicts"] == [{"openingId": "door_front", "rooms": ["room_flat", "room_hall"]}]
    assert len(disagree["openings"]) == 1


def test_a_door_whose_leaf_swings_nowhere_says_none_in_both_rooms():
    flat = pp.set_entry(_pack(), "openings", {**DOOR, "hinge": None, "swingInto": None}, by=OWNER, at=AT)
    world = pp.world({"room_flat": pp.read(flat), "room_hall": pp.read(_hall(hinge=None, swingInto=None))})
    assert world["openings"][0]["swingInto"] is None and world["conflicts"] == []


def test_a_doorway_to_a_room_with_no_approved_record_is_missing_with_where_it_is():
    world = pp.world({"room_flat": pp.read(_pack())})
    assert world["openings"] == [] and len(world["missing"]) == 1
    assert (world["missing"][0]["room"], world["missing"][0]["leadsTo"]) == ("room_flat", "room_hall")


def test_a_picture_s_crops_name_this_room_s_objects_by_their_layout_id_and_keep_any_other():
    flat = pp.set_entry(_pack(), "views", {**MASTER, "crops": {"obj_bed": [0, 400, 300, 720],
                                                               "obj_lamp": [10, 10, 50, 90]}}, by=OWNER, at=AT)
    picture = pp.world({"room_flat": pp.read(flat)})["pictures"][0]
    assert picture["room"] == "room_flat"
    assert picture["crops"] == {"room_flat.obj_bed": [0, 400, 300, 720], "obj_lamp": [10, 10, 50, 90]}


def _objects(read_pack, objects=None):
    return {o["objectId"]: o for o in pp.world({"room_flat": read_pack}, objects=objects)["objects"]}


def test_an_object_with_no_words_and_no_design_is_an_object_with_no_look():
    bed = _objects(pp.read(_pack()))["room_flat.obj_bed"]
    assert (bed["label"], bed["look"]) == ("object", "")


def test_an_object_takes_its_design_s_name_look_and_words_that_are_there():
    design = {**DESIGN, "size": None, "front": None, "back": "a padded headboard"}
    pack = pp.set_entry(pp.set_entry(_pack(), "designs", design, by=OWNER, at=AT), "objects",
                        {**BED, "designId": "d_bed"}, by=OWNER, at=AT)
    bed = _objects(pp.read(pack))["room_flat.obj_bed"]
    assert (bed["label"], bed["look"], bed["designId"], bed["category"]) == (
        "single bed", "pale wood frame", "d_bed", "furniture")
    assert "size" not in bed and "front" not in bed and bed["back"] == "a padded headboard"


def test_an_object_that_names_no_design_is_never_given_one():
    read = pp.read(_pack())
    read["designs"] = [{**copy.deepcopy(DESIGN), "designId": None}]  # a design with no ID never matches "no design"
    bed = _objects(read)["room_flat.obj_bed"]
    assert "designId" not in bed and bed["category"] is None and bed["label"] == "object"
