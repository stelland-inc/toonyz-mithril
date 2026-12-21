"""Mutation triage E (2026-12-17): the survivors of campaign run-3 on ``rc4_render_contract.py`` that are real gaps.

- Where a design picture shows its thing (``share_pictures``): judged from the picture's own camera with its pitch, the
  thing's own height, its turned footprint and the 16:9 frame; the right side of the picture is named.
- A picture shared by things the record has no view for is named for each, with no empty place words.
- A reference that is no design and shares a picture with one is sent as it was.
- What a fixed thing is called (``design_words``): an unnamed thing, a door of the second doorway, a doorway with no ID.
- The fact snapshot (``facts``): a leaf's doorway, a thing the record no longer has, a room with no ID, a wall placement.
- The no-labels rule says what it is for.

Invented data only (P6): Ivo's den, one room, one picture looking north from its south wall.
"""

from __future__ import annotations

import copy

from app.core import rc4_render_contract as rc

PIC = "https://cdn/den-north.png"
DEN = {
    "schema": "rc4.world.v1", "placeKey": "BG:DEN", "version": 1, "status": "approved", "units": "m",
    "rooms": [{"roomId": "room_den", "label": "den", "height": 2.6, "polygon": [[-3, -1], [3, -1], [3, 6], [-3, 6]]}],
    "openings": [], "objects": [], "zones": [], "cast": [], "props": [],
    # the picture's camera stands at the origin, 1.5 m up, looking north (+y), 60 degrees wide
    "pictures": [{"pictureId": "room_den.v_north", "room": "room_den", "imageRef": PIC, "size": [1280, 720],
                  "pose": {"x": 0.0, "y": 0.0, "z": 1.5, "yaw": 0.0, "hfov": 60.0, "pitch": 0.0}, "crops": {}}],
}


def _den(*objects, pitch=0.0):
    record = copy.deepcopy(DEN)
    record["objects"] = [{"room": "room_den", **o} for o in objects]
    record["pictures"][0]["pose"]["pitch"] = pitch
    return record


def _ref(object_id, image=PIC, name="its design"):
    return {"assetId": f"{rc.DESIGN_PREFIX}{object_id}", "role": "sheet", "imageRef": image, "name": name}


def _where(record, object_id):
    """What ``share_pictures`` makes of the thing's one design picture: None when it is left out (its picture's camera
    does not see it), else the name the picture is sent under."""
    out = rc.share_pictures([_ref(object_id)], record)
    assert len(out) <= 1
    return out[0]["name"] if out else None


# --- where a design picture shows its thing -----------------------------------------------------------------------


def test_a_thing_on_the_right_of_its_picture_is_said_to_be_there():
    record = _den({"objectId": "room_den.obj_shelf", "label": "bookshelf", "box": [0.9, 2.4, 1.6, 2.8], "z": [0, 2.0]})
    assert _where(record, "room_den.obj_shelf").startswith("the approved design of the bookshelf (on the right of it): ")


def test_a_picture_looking_down_shows_the_rug_at_its_feet():
    rug = {"objectId": "room_den.obj_rug", "label": "rug", "box": [-0.3, 0.5, 0.3, 1.0], "z": [0, 0.05]}
    assert _where(_den(rug, pitch=-60.0), "room_den.obj_rug").startswith("the approved design of the rug (")
    assert _where(_den(rug), "room_den.obj_rug") is None  # looking level, the rug is below the frame


def test_a_thing_high_on_the_wall_is_judged_at_its_own_height():
    """A clock at eye height close to the camera is in the picture; the same footprint at the floor would not be."""
    clock = {"objectId": "room_den.obj_clock", "label": "wall clock", "box": [-0.3, 1.0, 0.3, 1.2], "z": [1.3, 1.7]}
    assert _where(_den(clock), "room_den.obj_clock").startswith("the approved design of the wall clock (in the middle")
    low = {**clock, "z": [0.0, 1.0]}
    assert _where(_den(low), "room_den.obj_clock") is None


def test_a_turned_thing_is_judged_at_its_turned_footprint():
    """A wardrobe turned a quarter: its unturned box would reach into the picture's right edge; turned, it stands
    wholly right of the frame, so the picture does not show it."""
    wardrobe = {"objectId": "room_den.obj_wardrobe", "label": "wardrobe", "box": [0.6, 1.1, 2.2, 1.3], "z": [0, 2.0],
                "corners": [[1.3, 0.4], [1.5, 0.4], [1.5, 2.0], [1.3, 2.0]], "rotation": 90.0}
    assert _where(_den(wardrobe), "room_den.obj_wardrobe") is None
    unturned = {k: v for k, v in wardrobe.items() if k not in ("corners", "rotation")}
    assert _where(_den(unturned), "room_den.obj_wardrobe").startswith(
        "the approved design of the wardrobe (on the right of it)")


def test_a_low_bench_at_the_bottom_edge_of_the_16_9_picture():
    """The picture is 16:9: a bench whose top is just below its bottom edge is not shown; one whose top is just above
    it is."""
    out = {"objectId": "room_den.obj_bench", "label": "bench", "box": [-1.0, 1.9, 1.0, 2.0], "z": [0, 0.8]}
    assert _where(_den(out), "room_den.obj_bench") is None
    edge = {**out, "z": [0, 0.87]}
    assert _where(_den(edge), "room_den.obj_bench").startswith("the approved design of the bench (in the middle of it)")


# --- one picture for several things ---------------------------------------------------------------------------------


def test_a_picture_with_no_view_in_the_record_shared_by_two_things_is_named_for_both_without_places():
    record = _den({"objectId": "room_den.obj_lamp", "label": "floor lamp", "box": [-2.0, 5.0, -1.7, 5.3]},
                  {"objectId": "room_den.obj_chair", "label": "armchair", "box": [-1.5, 5.0, -0.7, 5.8]})
    sheet = "https://cdn/den-sheet.png"  # no view of the den is this picture: nobody knows where it shows them
    (out,) = rc.share_pictures([_ref("room_den.obj_lamp", sheet), _ref("room_den.obj_chair", sheet)], record)
    assert out["name"] == ("the approved design of the floor lamp; the armchair: the shape, material, colour and details "
                           "of each; where it stands, how big it is and which way it faces come from WORLD")
    assert out["alsoDesigns"] == [f"{rc.DESIGN_PREFIX}room_den.obj_chair"]


def test_a_reference_that_is_no_design_is_sent_as_it_was_beside_a_design_on_the_same_picture():
    record = _den({"objectId": "room_den.obj_shelf", "label": "bookshelf", "box": [0.9, 2.4, 1.6, 2.8], "z": [0, 2.0]})
    place = {"assetId": "WORLD:BG:DEN:room_den.v_north", "role": "background", "imageRef": PIC, "name": "the den"}
    out = rc.share_pictures([_ref("room_den.obj_shelf"), place], record)
    assert [r["assetId"] for r in out] == [f"{rc.DESIGN_PREFIX}room_den.obj_shelf", place["assetId"]]
    assert out[1] == place and "alsoDesigns" not in out[0]


# --- what a fixed thing is called -------------------------------------------------------------------------------------


def _rooms(**colours):
    return {"room_den": {"pack": {"objects": [{"objectId": k, "designId": f"d_{k}"} for k in colours],
                                  "designs": [{"designId": f"d_{k}", "colour": c} for k, c in colours.items()]}}}


def _items(*ids, kind="object"):
    return {"view": {"items": [{"kind": kind, "id": i} for i in ids]}}


def test_a_thing_with_no_name_is_called_an_object():
    record = _den({"objectId": "room_den.obj_crate", "box": [0, 2, 0.5, 2.5]})
    assert rc.design_words(record, _items("room_den.obj_crate"), _rooms(obj_crate="green")) == (
        "How these things look (approved; the same in every shot):\n- object: green.")


def test_a_door_is_called_by_its_own_doorway_not_the_first_one():
    record = _den({"objectId": "room_den.obj_leaf", "label": "door", "box": [2.95, 3, 3, 4], "doorOf": "door_bath"})
    record["openings"] = [{"openingId": "door_hall", "kind": "door", "label": "hall door", "span": [[-1, -1], [0, -1]]},
                          {"openingId": "door_bath", "kind": "door", "label": "bathroom door", "span": [[3, 3], [3, 4]]}]
    assert rc.design_words(record, _items("room_den.obj_leaf"), _rooms(obj_leaf="white")).endswith(
        "\n- bathroom door: white.")


def test_a_thing_that_is_no_door_keeps_its_own_name_beside_a_doorway_with_no_id():
    record = _den({"objectId": "room_den.obj_desk", "label": "desk", "box": [0, 2, 1, 2.5]})
    record["openings"] = [{"kind": "archway", "label": "archway", "span": [[-1, -1], [0, -1]]}]
    assert rc.design_words(record, _items("room_den.obj_desk"), _rooms(obj_desk="walnut")).endswith("\n- desk: walnut.")


def test_only_fixed_things_in_view_are_described():
    """A doorway or a person in view is never described as a thing, even under an ID a thing also has."""
    record = _den({"objectId": "room_den.obj_desk", "label": "desk", "box": [0, 2, 1, 2.5]})
    rooms = _rooms(obj_desk="walnut")
    for kind in ("opening", "person"):
        assert rc.design_words(record, _items("room_den.obj_desk", kind=kind), rooms) == ""
    assert rc.design_words(record, _items("room_den.obj_desk"), rooms).endswith("\n- desk: walnut.")


# --- the fact snapshot --------------------------------------------------------------------------------------------------


def _snap(record, items, rooms=None):
    plan = {"camera": {"x": 0.0, "y": 0.0, "z": 1.5, "yaw": 0.0, "hfov": 60.0, "pitch": 0.0, "room": "room_den"},
            "view": {"items": items}}
    return rc.facts(record, plan, rooms, world_text="WORLD")


def test_the_snapshot_says_which_doorway_a_leaf_belongs_to_and_only_for_a_leaf():
    record = _den({"objectId": "room_den.obj_leaf", "label": "door", "box": [2.95, 3, 3, 4], "doorOf": "door_bath"},
                  {"objectId": "room_den.obj_desk", "label": "desk", "box": [0, 2, 1, 2.5]})
    snap = _snap(record, [{"kind": "object", "id": "room_den.obj_leaf", "label": "door", "doorOf": "door_bath"},
                          {"kind": "object", "id": "room_den.obj_desk", "label": "desk"}])
    assert [(e["id"], e.get("doorOf")) for e in snap["inView"]] == [("room_den.obj_leaf", "door_bath"),
                                                                    ("room_den.obj_desk", None)]
    assert "doorOf" not in snap["inView"][1]


def test_a_thing_in_view_the_record_no_longer_has_is_listed_in_view_and_nothing_more():
    record = _den({"objectId": "room_den.obj_desk", "label": "desk", "box": [0, 2, 1, 2.5]})
    record["openings"] = [{"openingId": "room_den.obj_desk", "kind": "door", "label": "odd door",
                           "span": [[3, 3], [3, 4]]}]  # a doorway that happens to share a thing's ID
    snap = _snap(record, [{"kind": "object", "id": "room_den.obj_gone", "label": "sofa"},
                          {"kind": "opening", "id": "room_den.obj_desk", "label": "odd door"}])
    assert [e["id"] for e in snap["inView"]] == ["room_den.obj_gone", "room_den.obj_desk"]
    assert snap["objects"] == [] and [o["openingId"] for o in snap["openings"]] == ["room_den.obj_desk"]


def test_a_room_with_no_id_is_no_layout_of_the_place():
    record = _den()
    record["rooms"].append({"label": "unnamed nook", "polygon": [[3, 0], [4, 0], [4, 1], [3, 1]]})
    assert _snap(record, [])["place"]["layouts"] == {"room_den": None}


def test_a_thing_hung_on_a_wall_keeps_that_wall_in_the_snapshot():
    record = _den({"objectId": "room_den.obj_mirror", "label": "mirror", "box": [-2.95, 2, -3, 2.8], "z": [1, 1.8]})
    rooms = {"room_den": {"pack": {"objects": [{"objectId": "obj_mirror", "designId": "d_m", "anchor": "wall",
                                                "wall": "W"}],
                                   "designs": [{"designId": "d_m", "colour": "silver"}]}}}
    (thing,) = _snap(record, [{"kind": "object", "id": "room_den.obj_mirror"}], rooms)["objects"]
    assert (thing["anchor"], thing["wall"], thing["colour"]) == ("wall", "W", "silver")


# --- the no-labels rule --------------------------------------------------------------------------------------------


def test_the_no_labels_rule_tells_the_model_to_write_no_name_or_reference_number():
    text = rc.NO_LABELS.lower()
    assert "names and reference numbers" in text and "write none of them in the picture" in text
