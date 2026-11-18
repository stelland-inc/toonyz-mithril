"""RC4 E3-1 (E3_1_PROPOSAL.md; E3-D1..D11, A-1..A-4, P-1..P-3 and the owner's instructions 1-5, 2026-11-18): the
pure camera core, ``app.core.rc3_camera``.

Fixtures: 나린's room at layout version 3 as the sandbox holds it (E3-0: 7 objects on N, E and W, 6 zones, 4 draft
views), and a qualitative F1 bedroom (design §15.1) for a second shape. Graphs: an unstamped test graph
(``tests.test_rc3_visual_qa``) and the stamped REF graphs (``tests.test_rc3_state_v2_episode_carry``). Offline, $0."""

from __future__ import annotations

import ast
import copy
import pathlib
import random
import re

import pytest

from app.core import rc3_camera as cam
from app.core import rc3_scene_graph as sg
from app.core import rc3_shot_spec
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.test_rc3_state_v2_episode_carry import _doc, _ref
from tests.test_rc3_state_v2_readers_b2 import _passthrough
from tests.test_rc3_visual_qa import doc as qa_doc
from tests.test_rc3_visual_qa import graph as qa_graph

NARIN, EUNHO = "C_NARIN_PRESENT", "C_BAEK_EUNHO_PRESENT"


def _obj(object_id, name, category, permanence, wall, order, description="", essential=True, confidence="inferred"):
    return {"objectId": object_id, "name": name, "category": category, "permanence": permanence,
            "description": description, "against": wall, "order": order, "position": None, "size": None,
            "yaw": None, "continuityEssential": essential, "confidence": confidence, "source": "rc3Places"}


def _zone(zone_id, wall, anchors, boundary=False):
    return {"zoneId": zone_id, "label": zone_id, "wall": wall, "anchors": list(anchors),
            **({"boundary": True} if boundary else {}), "polygon": None, "confidence": "inferred"}


def narin_room(confidence="inferred"):
    """나린의 자취방, layout version 3, as E3-0 read it (descriptions added for the look text)."""
    objects = [
        _obj("obj_window", "window", "structural", "fixed", "N", 1, "white sliding window"),
        _obj("obj_nightstand", "nightstand", "furniture", "movable", "N", 2, "small wooden nightstand"),
        _obj("obj_door", "door", "structural", "fixed", "N", 3, "grey glazed door"),
        _obj("obj_air_conditioner", "air conditioner", "fixture", "fixed", "W", 1),
        _obj("obj_bed", "bed", "furniture", "movable", "W", 2, "light wood single bed"),
        _obj("obj_air_conditioner_2", "air conditioner", "fixture", "fixed", "E", 1),
        _obj("obj_desk", "desk", "furniture", "movable", "E", 2, "wooden desk with three drawers"),
    ]
    for o in objects:
        o["confidence"] = confidence
    zones = [_zone("z_window", "N", ["obj_window"]), _zone("z_door", "N", ["obj_door"], boundary=True),
             _zone("z_bed", "W", ["obj_bed"]), _zone("z_nightstand", "N", ["obj_nightstand"]),
             _zone("z_desk", "E", ["obj_desk"]), _zone("z_open_floor", None, [])]
    return {"envId": "env_l_narin_studio_apartment_9ccc66", "roomId": "room_l_narin_studio_apartment_9ccc66",
            "layoutVersion": 3, "approval": "approved",
            "masterSelection": {"state": "selected", "viewId": "view_19272eb40ed8"},
            "version": {"version": 3, "objects": objects, "zones": zones,
                        "walls": [{"wallId": w, "finish": None} for w in "NESW"]}}


def narin_views(approved=()):
    views = [{"viewId": "view_06c662720b0f", "faces": "W", "kind": "plate"},
             {"viewId": "view_19272eb40ed8", "faces": "N", "kind": "sheet_master"},
             {"viewId": "view_46bb6dfce24b", "faces": None, "kind": "plate"},
             {"viewId": "view_91ab1537df0b", "faces": "N", "kind": "sheet_master"}]
    for v in views:
        v["roomId"], v["imageRef"] = "room_l_narin_studio_apartment_9ccc66", f"s3://bible/{v['viewId']}.png"
        v["approval"] = {"state": "approved" if v["viewId"] in approved else "draft"}
    return views


def f1_room():
    """Design §15.1's bedroom on walls and orders (order 1 leftmost, facing the wall from inside)."""
    objects = [
        _obj("obj_desk", "desk", "furniture", "movable", "N", 1),
        _obj("obj_aircon", "air conditioner", "fixture", "fixed", "N", 2),
        _obj("obj_window", "window", "structural", "fixed", "N", 3),
        _obj("obj_curtains", "curtains", "decor", "movable", "N", 4, essential=False),
        _obj("obj_bedside_table", "bedside table", "furniture", "movable", "E", 1),
        _obj("obj_bed", "bed", "furniture", "movable", "E", 2),
        _obj("obj_wardrobe", "wardrobe", "furniture", "movable", "S", 1),
        _obj("obj_bedroom_door", "door", "structural", "fixed", "S", 2),
        _obj("obj_chair", "chair", "furniture", "movable", None, None),
        _obj("obj_bedside_lamp", "lamp", "functional", "movable", None, None, essential=False),
    ]
    zones = [_zone("z_desk", "N", ["obj_desk"]), _zone("z_bed", "E", ["obj_bed"]),
             _zone("z_bedside", "E", ["obj_bedside_table", "obj_bedside_lamp"]),
             _zone("z_wardrobe", "S", ["obj_wardrobe"]), _zone("z_door", "S", ["obj_bedroom_door"], boundary=True),
             _zone("z_floor", None, [])]
    return {"envId": "env_host_flat", "roomId": "room_bedroom", "layoutVersion": 1, "approval": "approved",
            "version": {"version": 1, "objects": objects, "zones": zones}}


def frame(toward, size="MS", angle="eye", cast=(), zones=None, absent=(), shot="SH004"):
    """A first frame as ``first_frame`` gives it."""
    zones = dict(zones or {})
    characters = {cid: {"present": cid not in absent, "zone": zone} for cid, zone in zones.items()}
    return {"shotId": shot, "camera": {"size": size, "angle": angle, "move": "static", "toward": toward},
            "cast": list(cast), "characters": characters, "unavailable": None}


def sh004(**kw):
    return frame(NARIN, cast=[NARIN], zones={NARIN: "z_bed", EUNHO: "ext_z_door"}, **kw)


def sh006():
    return frame("obj_door", cast=[EUNHO, NARIN], zones={NARIN: "z_bed", EUNHO: "ext_z_door"}, shot="SH006")


def solve(f, room=None, views=None):
    return cam.solve(f, room if room is not None else narin_room(), narin_views() if views is None else views)


def vis(state):
    return state["visibility"]


# --- A-1: medium shots never put a side wall out of frame ------------------------------------------------------------


@pytest.mark.parametrize("size", ["MS", "MCU"])
def test_a1_medium_on_the_bed_puts_only_the_opposite_wall_out_of_frame(size):
    st = solve(sh004(size=size))
    assert st["status"] == "solved" and st["camera"]["faces"] == "W"
    assert st["walls"] == {"faced": "W", "behind": "E", "sides": ["N", "S"]}
    assert vis(st)["full"] == ["obj_bed"]
    assert vis(st)["mayShow"] == ["obj_air_conditioner", "obj_window", "obj_nightstand", "obj_door"]
    assert vis(st)["outOfFrame"] == ["obj_air_conditioner_2", "obj_desk"]
    assert st["asserted"] == {"visible": ["obj_bed"], "outOfFrame": ["obj_air_conditioner_2", "obj_desk"]}


def test_a1_medium_at_the_door_has_nothing_out_of_frame_because_the_south_wall_is_empty():
    st = solve(frame(NARIN, cast=[NARIN], zones={NARIN: "z_door"}, shot="SH012"))
    assert st["camera"]["faces"] == "N" and vis(st)["full"] == ["obj_door"]
    assert vis(st)["outOfFrame"] == [] and st["asserted"]["outOfFrame"] == []
    assert vis(st)["mayShow"] == ["obj_window", "obj_nightstand", "obj_air_conditioner_2", "obj_desk",
                                  "obj_air_conditioner", "obj_bed"]


def test_a1_f1_medium_at_the_desk_puts_the_wardrobe_and_door_out_of_frame():
    st = solve(frame("C_HOST", cast=["C_HOST"], zones={"C_HOST": "z_desk"}), f1_room(), [])
    assert st["camera"]["faces"] == "N" and vis(st)["full"] == ["obj_desk"]
    assert vis(st)["mayShow"] == ["obj_aircon", "obj_window", "obj_curtains", "obj_bedside_table", "obj_bed",
                                  "obj_bedside_lamp"]
    assert vis(st)["outOfFrame"] == ["obj_wardrobe", "obj_bedroom_door"]
    assert vis(st)["unplaced"] == ["obj_chair"]  # the lamp is anchored by z_bedside


def test_a1_wide_shot_puts_the_side_walls_at_the_edges():
    st = solve(sh004(size="WS"))
    assert vis(st)["full"] == ["obj_air_conditioner", "obj_bed"]
    assert vis(st)["edge"] == ["obj_window", "obj_nightstand", "obj_door"]
    assert vis(st)["outOfFrame"] == ["obj_air_conditioner_2", "obj_desk"] and vis(st)["mayShow"] == []


# --- A-2 (strict, P-2): one wall for the whole first frame -----------------------------------------------------------


def test_a2_a_cast_across_the_doorway_faces_the_door_wall():
    st = solve(frame(NARIN, cast=[NARIN, EUNHO], zones={NARIN: "z_door", EUNHO: "ext_z_door"}, shot="SH009"))
    assert st["status"] == "solved" and st["camera"]["faces"] == "N"
    assert st["audit"]["zoneWalls"] == {"z_door": "N", "ext_z_door": "N"}


def test_a2_sh006_is_unknown_when_the_zones_give_two_walls():
    st = solve(sh006())
    assert st["status"] == "unknown" and st["unknown"]["code"] == "walls_disagree"
    assert st["unknown"]["detail"] == "ext_z_door -> N; z_bed -> W; obj_door -> N"
    assert st["camera"]["faces"] is None and st["audit"]["zoneWalls"] == {"ext_z_door": "N", "z_bed": "W"}
    assert st["audit"]["targetWall"] == "N"


def test_a2_a_zone_with_no_wall_makes_the_shot_unknown():
    st = solve(frame(NARIN, cast=[NARIN, EUNHO], zones={NARIN: "z_door", EUNHO: "z_open_floor"}))
    assert st["unknown"]["code"] == "zone_without_wall"


def test_a2_an_exterior_zone_needs_a_boundary_zone():
    st = solve(frame("obj_door", cast=[EUNHO], zones={EUNHO: "ext_z_bed"}))
    assert st["unknown"]["code"] == "ext_without_boundary"


def test_a2_a_target_outside_the_room_is_never_solved_from_inside():
    st = solve(frame(EUNHO, size="MCU", cast=[EUNHO], zones={EUNHO: "ext_z_door"}, shot="SH008"))
    assert st["unknown"]["code"] == "target_outside_room" and st["camera"]["faces"] is None


def test_a2_a_close_up_on_the_door_across_the_doorway_faces_the_door_wall_and_asserts_nothing():
    st = solve(frame("obj_door", size="CU", angle="low", cast=[NARIN, EUNHO],
                     zones={NARIN: "z_door", EUNHO: "ext_z_door"}, shot="SH010"))
    assert st["camera"]["faces"] == "N" and st["camera"]["sizeClass"] == "close"
    assert vis(st) == {"full": [], "mayShow": [], "edge": [], "outOfFrame": [], "unplaced": []}
    assert st["asserted"] == {"visible": [], "outOfFrame": []}


def test_a2_an_empty_frame_on_an_object_faces_its_wall():
    st = solve(frame("obj_window", cast=[], zones={}))
    assert st["camera"]["faces"] == "N" and st["camera"]["targetKind"] == "object" and vis(st)["full"] == ["obj_window"]


def test_a2_a_zone_target_faces_the_zone_wall():
    st = solve(frame("z_desk", cast=[], zones={}))
    assert st["camera"]["faces"] == "E" and st["camera"]["targetKind"] == "zone" and vis(st)["full"] == ["obj_desk"]


def test_a2_a_zone_whose_wall_and_anchor_disagree_is_unknown():
    room = narin_room()
    room["version"]["zones"][0]["anchors"] = ["obj_bed"]  # z_window says N, its anchor stands against W
    st = solve(frame(NARIN, cast=[NARIN], zones={NARIN: "z_window"}), room)
    assert st["unknown"]["code"] == "zone_wall_conflict"


def test_a2_a_zone_wall_comes_from_its_anchor_when_it_has_none_of_its_own():
    room = narin_room()
    room["version"]["zones"][2]["wall"] = None  # z_bed: anchored by the bed, against W
    st = solve(sh004(), room)
    assert st["camera"]["faces"] == "W" and st["audit"]["zoneWalls"] == {"z_bed": "W"}


def test_a2_anchors_on_two_walls_are_a_conflict():
    room = narin_room()
    room["version"]["zones"][2].update(wall=None, anchors=["obj_bed", "obj_desk"])
    assert solve(sh004(), room)["unknown"]["code"] == "zone_wall_conflict"


def test_a2_a_zone_staging_invented_is_not_in_the_room():
    st = solve(frame(NARIN, cast=[NARIN], zones={NARIN: "alley"}))
    assert st["unknown"]["code"] == "zone_not_in_room"


# --- A-3 and instruction 4: names are only text ------------------------------------------------------------------------


def test_a3_an_out_of_frame_name_that_may_show_is_never_asked_but_the_object_stays():
    st = solve(sh004())
    assert "obj_air_conditioner_2" in vis(st)["outOfFrame"] and "obj_air_conditioner" in vis(st)["mayShow"]
    assert cam.check_targets(st) == {"visible": [{"name": "bed", "objectIds": ["obj_bed"]}],
                                     "outOfFrame": [{"name": "desk", "objectIds": ["obj_desk"]}]}


def test_a3_names_are_compared_normalised():
    room = narin_room()
    room["version"]["objects"][5]["name"] = "  Air   Conditioner "
    assert [g["name"] for g in cam.check_targets(solve(sh004(), room))["outOfFrame"]] == ["desk"]


def test_a3_two_objects_with_one_name_are_never_merged():
    st = solve(frame("z_window", size="WS", cast=[], zones={}))
    assert vis(st)["edge"] == ["obj_air_conditioner_2", "obj_desk", "obj_air_conditioner", "obj_bed"]
    assert st["labels"]["obj_air_conditioner"] == st["labels"]["obj_air_conditioner_2"] == "air conditioner"


def test_a3_two_visible_objects_with_one_name_are_one_question_with_both_ids():
    room = narin_room()
    room["version"]["objects"][5].update(against="W", order=3)
    st = solve(sh004(size="WS"), room)
    assert cam.check_targets(st)["visible"] == [
        {"name": "air conditioner", "objectIds": ["obj_air_conditioner", "obj_air_conditioner_2"]},
        {"name": "bed", "objectIds": ["obj_bed"]}]


def test_e3_d6_only_fixed_or_essential_objects_are_asserted():
    st = solve(frame("C_HOST", size="WS", cast=["C_HOST"], zones={"C_HOST": "z_desk"}), f1_room(), [])
    assert "obj_curtains" in vis(st)["full"] and "obj_curtains" not in st["asserted"]["visible"]
    assert st["asserted"]["visible"] == ["obj_desk", "obj_aircon", "obj_window"]


# --- A-4 and instruction 5: when a screen hint may be given -----------------------------------------------------------


def test_a4_narin_today_gets_no_screen_hint():
    for f in (sh004(), sh004(size="WS"), frame("z_window", size="WS", cast=[], zones={}),
              frame(NARIN, cast=[NARIN], zones={NARIN: "z_nightstand"})):
        st = solve(f)
        assert st["status"] == "solved" and st["screen"] == {}
        assert "towards the" not in cam.visible_set_block(st)


def test_a4_a_measured_wall_gets_thirds_by_order():
    st = solve(sh004(size="WS"), narin_room(confidence="measured"))
    assert st["screen"] == {"obj_air_conditioner": "left", "obj_bed": "right"}


def test_a4_one_inferred_object_withholds_every_hint_on_its_wall():
    room = narin_room(confidence="measured")
    room["version"]["objects"][4]["confidence"] = "inferred"  # the bed
    assert solve(sh004(size="WS"), room)["screen"] == {}


def test_a4_read_and_measured_together_allow_hints():
    room = narin_room(confidence="measured")
    room["version"]["objects"][4]["confidence"] = "read"
    assert solve(sh004(size="WS"), room)["screen"] == {"obj_air_conditioner": "left", "obj_bed": "right"}


def test_a4_the_v3_order_reads_left_to_right_facing_the_far_wall():
    st = solve(frame("z_window", size="WS", cast=[], zones={}), narin_room(confidence="measured"))
    assert st["screen"] == {"obj_window": "left", "obj_nightstand": "center", "obj_door": "right"}


def test_a4_medium_neighbours_are_left_or_right_of_the_target_by_order():
    st = solve(frame(NARIN, cast=[NARIN], zones={NARIN: "z_nightstand"}), narin_room(confidence="measured"))
    assert vis(st)["full"] == ["obj_nightstand"]
    assert st["screen"] == {"obj_window": "left", "obj_door": "right"}


def test_p3_edges_never_get_a_side():
    st = solve(frame("z_window", size="WS", cast=[], zones={}), narin_room(confidence="measured"))
    block = cam.visible_set_block(st)
    edge_line = next(line for line in block.splitlines() if "edges" in line)
    assert "towards" not in edge_line and "left" not in edge_line and "right" not in edge_line


# --- instruction 2: StampedGraphError --------------------------------------------------------------------------------


@pytest.fixture
def no_readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})


@pytest.fixture
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def _ref_doc():
    s02, s03, _ = _ref()
    return _doc(("S02_MEETING", s02), ("S03_WARNING", s03))


def _shot_ids(doc):
    return [x["shot_id"] for x in doc["direction"]["shots"]]


def test_sg1_a_stamped_graph_without_its_reader_is_state_unavailable(no_readers):
    doc = _ref_doc()
    for shot_id in _shot_ids(doc):
        f = cam.first_frame(doc, shot_id)
        assert f["unavailable"]["code"] == "state_unavailable"
        assert "stamped (v2) graph needs its v2 reader" in f["unavailable"]["detail"]
        st = cam.solve(f, narin_room(), narin_views())
        assert st["status"] == "unknown" and st["unknown"]["code"] == "state_unavailable"


@pytest.mark.parametrize("kind", ["ENGINE_ERROR", "ROOM_UNAVAILABLE"])
def test_sg2_a_scene_the_engine_did_not_walk_is_state_unavailable(kind, readers, monkeypatch):
    s02, _s03, episode = _ref()
    s03 = v2.scene_record(s.ref_s03(), _passthrough(kind, episode["scenes"][0]["effectiveExit"], monkeypatch))["graph"]
    doc = _doc(("S02_MEETING", s02), ("S03_WARNING", s03))
    for shot in s03["scene"]["shots"]:
        f = cam.first_frame(doc, shot["shot_id"])
        assert f["unavailable"]["code"] == "state_unavailable", shot["shot_id"]


@pytest.mark.parametrize("tamper", ["unknown state model", "malformed entry"])
def test_sg3_a_tampered_stamp_is_state_unavailable(tamper, readers):
    doc = _ref_doc()
    for entry in doc["sceneGraphs"].values():
        g = entry["graph"]
        if tamper == "unknown state model":
            g["stamp"]["stateModel"] = "rc9"
        else:
            g["stamp"]["reader"]["entry"]["characters"][s.HOST] = "x"
    for shot_id in _shot_ids(doc):
        assert cam.first_frame(doc, shot_id)["unavailable"]["code"] == "state_unavailable"


def test_sg4_an_unavailable_frame_leaves_everything_empty(no_readers):
    doc = _ref_doc()
    st = cam.solve(cam.first_frame(doc, _shot_ids(doc)[0]), narin_room(), narin_views(approved=("view_19272eb40ed8",)))
    assert st["camera"]["faces"] is None and st["reference"] is None and st["screen"] == {}
    assert all(v == [] for v in st["visibility"].values()) and st["asserted"] == {"visible": [], "outOfFrame": []}
    assert cam.visible_set_block(st) is None and cam.check_targets(st) == {"visible": [], "outOfFrame": []}


def test_sg5_any_other_error_propagates(monkeypatch):
    def broken(*a, **k):
        raise ValueError("a bug")
    monkeypatch.setattr(sg, "walk", broken)
    with pytest.raises(ValueError, match="a bug"):
        cam.first_frame(qa_doc(), "SH1")


def _spec_cast(doc, shot_id):
    spec = rc3_shot_spec.build(doc, shot_id)
    return [(c["entityId"], c.get("zone")) for c in spec["visibleCast"]]


def _frame_cast(f):
    return [(c, f["characters"][c]["zone"]) for c in f["cast"]]


def test_sg6_the_stamped_first_frame_is_the_shotspecs(readers):
    doc = _ref_doc()
    for shot_id in _shot_ids(doc):
        f = cam.first_frame(doc, shot_id)
        assert f["unavailable"] is None
        assert _frame_cast(f) == _spec_cast(doc, shot_id), shot_id


@pytest.mark.parametrize("camera", [{}, {"size": "CU", "toward": "P1"}, {"angle": "pov", "toward": "P2"}])
def test_sg7_the_unstamped_first_frame_is_the_shotspecs(camera):
    g = qa_graph()
    g["scene"]["shots"][0]["camera"].update(camera)
    if camera.get("size") == "CU":
        g["scene"]["shots"][0]["in_frame"].append({"entity_id": "P2", "screen": "right", "depth": "back"})
    doc = qa_doc(g)
    f = cam.first_frame(doc, "SH1")
    assert f["unavailable"] is None and _frame_cast(f) == _spec_cast(doc, "SH1")
    assert f["camera"]["toward"] == (camera.get("toward") or g["scene"]["shots"][0]["camera"]["toward"])


def test_a_shot_no_current_graph_holds_has_no_first_frame():
    assert cam.first_frame({}, "SH1")["unavailable"]["code"] == "no_current_graph"
    assert cam.first_frame(qa_doc(), "SH9")["unavailable"]["code"] == "no_current_graph"
    assert cam.first_frame(qa_doc(digest="stale"), "SH1")["unavailable"]["code"] == "no_current_graph"


# --- instruction 1: unknown stays unknown ------------------------------------------------------------------------------


def _with(room_change=None, **frame_kw):
    room = narin_room()
    if room_change:
        room_change(room)
    return room, frame(**frame_kw)


UNKNOWN_CASES = {
    "state_unavailable": (narin_room(), {**sh004(), "unavailable": {"code": "state_unavailable", "detail": "x"}}),
    "no_current_graph": (narin_room(), {**sh004(), "unavailable": {"code": "no_current_graph", "detail": "x"}}),
    "room_unavailable": (None, sh004()),
    "size_unknown": (narin_room(), sh004(size="XL")),
    "angle_pov": (narin_room(), sh004(angle="pov")),
    "angle_unknown": (narin_room(), sh004(angle="dutch")),
    "target_missing": (narin_room(), frame(None, cast=[NARIN], zones={NARIN: "z_bed"})),
    "target_not_present": (narin_room(), frame(NARIN, cast=[], zones={NARIN: "z_bed"}, absent=[NARIN])),
    "target_without_zone": (narin_room(), frame(NARIN, cast=[NARIN], zones={NARIN: None})),
    "target_outside_room": (narin_room(), frame(EUNHO, cast=[EUNHO], zones={EUNHO: "ext_z_door"})),
    "object_not_in_layout": (narin_room(), frame("obj_chair", cast=[], zones={})),
    "object_without_wall": (f1_room(), frame("obj_chair", cast=[], zones={})),
    "target_unrecognised": (narin_room(), frame("o_front_door", cast=[], zones={})),
    "cast_without_zone": (narin_room(), frame("obj_door", cast=[NARIN], zones={NARIN: None})),
    "zone_not_in_room": (narin_room(), frame(NARIN, cast=[NARIN], zones={NARIN: "alley"})),
    "zone_without_wall": (narin_room(), frame(NARIN, cast=[NARIN], zones={NARIN: "z_open_floor"})),
    "zone_wall_conflict": _with(lambda r: r["version"]["zones"][0].update(anchors=["obj_bed"]),
                                toward=NARIN, cast=[NARIN], zones={NARIN: "z_window"}),
    "ext_without_boundary": (narin_room(), frame("obj_door", cast=[EUNHO], zones={EUNHO: "ext_z_bed"})),
    "walls_disagree": (narin_room(), sh006()),
}


def test_uk1_every_unknown_code_is_reached():
    assert set(UNKNOWN_CASES) == set(cam.UNKNOWN_CODES)


@pytest.mark.parametrize("code", sorted(UNKNOWN_CASES))
def test_uk2_every_unknown_is_empty_and_auditable(code):
    room, f = UNKNOWN_CASES[code]
    st = cam.solve(f, room, narin_views(approved=("view_19272eb40ed8", "view_06c662720b0f")))
    assert st["status"] == "unknown" and st["unknown"]["code"] == code and st["unknown"]["detail"]
    assert st["camera"]["faces"] is None and st["camera"]["confidence"] is None and st["walls"] is None
    assert all(v == [] for v in st["visibility"].values()) and st["asserted"] == {"visible": [], "outOfFrame": []}
    assert st["screen"] == {} and st["reference"] is None and st["labels"] == {} and st["looks"] == {}
    assert cam.visible_set_block(st) is None and cam.check_targets(st) == {"visible": [], "outOfFrame": []}
    assert st["audit"]["cast"] == list(f.get("cast") or [])


def test_uk2_an_unknown_frame_without_a_toward_is_not_a_string():
    assert solve(frame(7, cast=[], zones={}))["unknown"]["code"] == "target_unrecognised"


@pytest.mark.parametrize("change", ["approve every view", "draft room", "extra object", "measured layout"])
def test_uk3_unrelated_inputs_never_turn_unknown_into_solved(change):
    room, views = narin_room(), narin_views()
    if change == "approve every view":
        views = narin_views(approved=tuple(v["viewId"] for v in views))
    elif change == "draft room":
        room["approval"] = "draft"
    elif change == "extra object":
        room["version"]["objects"].append(_obj("obj_rug", "rug", "decor", "movable", "S", 1))
    else:
        room = narin_room(confidence="measured")
    st = cam.solve(sh006(), room, views)
    assert st["status"] == "unknown" and st["unknown"]["code"] == "walls_disagree"


# --- immutability, determinism, purity --------------------------------------------------------------------------------


SOLVE_CASES = [(narin_room(), sh004()), (narin_room(), sh006()), (narin_room(), sh004(size="WS")),
               (narin_room(), sh004(angle="top")), (f1_room(), frame("C_HOST", cast=["C_HOST"], zones={"C_HOST": "z_desk"})),
               *UNKNOWN_CASES.values()]


@pytest.mark.parametrize("index", range(len(SOLVE_CASES)))
def test_im1_nothing_changes_its_inputs(index):
    room, f = copy.deepcopy(SOLVE_CASES[index])
    views = narin_views(approved=("view_06c662720b0f",))
    before = copy.deepcopy((room, f, views))
    st = cam.solve(f, room, views)
    cam.check_targets(st)
    cam.visible_set_block(st)
    assert (room, f, views) == before


def test_im1_first_frame_changes_nothing(readers):
    for doc in (qa_doc(), _ref_doc()):
        before = copy.deepcopy(doc)
        for shot_id in _shot_ids(doc) if "direction" in doc else ["SH1"]:
            cam.first_frame(doc, shot_id)
        assert doc == before


def test_im2_the_result_shares_nothing_with_the_inputs():
    room, f, views = narin_room(), sh004(size="WS"), narin_views()
    before = copy.deepcopy((room, f, views))
    st = cam.solve(f, room, views)
    for value in st["visibility"].values():
        value.append("x")
    st["labels"]["obj_bed"] = "x"
    st["audit"]["cast"].append("x")
    assert (room, f, views) == before
    doc = qa_doc()
    first = cam.first_frame(doc, "SH1")
    first["cast"].append("x")
    first["camera"]["toward"] = "x"
    assert cam.first_frame(doc, "SH1")["cast"] != first["cast"]


def test_im3_the_same_inputs_give_the_same_state():
    assert solve(sh004()) == solve(sh004())


def test_im4_shuffled_views_objects_and_zones_give_the_same_state():
    expected = cam.solve(sh004(size="WS"), narin_room(), narin_views(approved=("view_06c662720b0f",)))
    rng = random.Random(4)
    for _ in range(5):
        room, views = narin_room(), narin_views(approved=("view_06c662720b0f",))
        rng.shuffle(room["version"]["objects"])
        rng.shuffle(room["version"]["zones"])
        rng.shuffle(views)
        assert cam.solve(sh004(size="WS"), room, views) == expected


def test_im5_the_module_is_pure():
    path = pathlib.Path(cam.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{a.name}" for a in node.names}
    assert imported == {"__future__.annotations", "copy", "re", "collections.abc.Iterable", "typing.Any",
                        "app.core.rc3_bible_views", "app.core.rc3_environments", "app.core.rc3_scene_graph",
                        "app.runtime.errors.STATE_UNAVAILABLE"}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"open", "get_settings", "get_db", "datetime", "time", "random", "environ"}


def test_only_first_frame_reads_the_scene_graph():
    tree = ast.parse(pathlib.Path(cam.__file__).read_text(encoding="utf-8"))
    readers = {top.name for top in tree.body if isinstance(top, ast.FunctionDef)
               and any(isinstance(n, ast.Name) and n.id == "sg" for n in ast.walk(top))}
    assert readers == {"first_frame"}


# --- the text (no ID, no compass word) ---------------------------------------------------------------------------------


ID_PATTERN = re.compile(r"\b(obj|z|C|view|env|room|ext)_\w+")
COMPASS_WORDS = re.compile(r"\b(north|south|east|west)\b", re.I)


def test_tx1_the_bed_shot():
    assert cam.visible_set_block(solve(sh004())) == (
        "VISIBLE SET (the room as this camera sees it):\n"
        "- In the picture, against the wall the camera faces: bed (light wood single bed).\n"
        "- May also show: air conditioner; window (white sliding window); nightstand (small wooden nightstand); "
        "and door (grey glazed door).\n"
        "- Behind the camera, so not in this picture: desk.")


def test_tx1_the_wide_far_wall():
    assert cam.visible_set_block(solve(frame("z_window", size="WS", cast=[], zones={}))) == (
        "VISIBLE SET (the room as this camera sees it):\n"
        "- In the picture, against the wall the camera faces: window (white sliding window); nightstand (small "
        "wooden nightstand); and door (grey glazed door).\n"
        "- At the picture's edges, the side walls may show: air conditioner; desk (wooden desk with three drawers); "
        "and bed (light wood single bed).")


def test_tx1_a_close_shot_does_not_ask_for_the_room():
    st = solve(frame(NARIN, size="CU", angle="low", cast=[NARIN], zones={NARIN: "z_door"}, shot="SH007"))
    assert cam.visible_set_block(st) == ("VISIBLE SET (a close shot): no part of the room is required in this frame; "
                                         "do not build the room around it.")


def test_tx1_seen_from_above():
    assert cam.visible_set_block(solve(sh004(angle="top"))) == (
        "VISIBLE SET (the room as this camera sees it):\n- Seen from above: bed (light wood single bed).")


def test_tx1_a_measured_wall_names_its_sides():
    st = solve(sh004(size="WS"), narin_room(confidence="measured"))
    assert ("- In the picture, against the wall the camera faces: air conditioner, towards the left; and bed (light "
            "wood single bed), towards the right.") in cam.visible_set_block(st)


@pytest.mark.parametrize("index", range(5))
def test_tx2_no_id_and_no_compass_word_reaches_the_text(index):
    room, f = SOLVE_CASES[index]
    text = cam.visible_set_block(cam.solve(f, room, narin_views())) or ""
    assert not ID_PATTERN.search(text) and not COMPASS_WORDS.search(text)


# --- the reference (E3-D4) ----------------------------------------------------------------------------------------------


def test_cv1_an_approved_view_facing_the_wall_covers_the_shot():
    st = solve(sh004(), views=narin_views(approved=("view_06c662720b0f",)))
    assert st["reference"] == {"status": "covered", "viewId": "view_06c662720b0f", "draftViewIds": []}


def test_cv2_the_master_first_then_the_lowest_view_id():
    both = narin_views(approved=("view_19272eb40ed8", "view_91ab1537df0b"))
    f = frame("z_window", cast=[], zones={})
    assert solve(f, views=both)["reference"]["viewId"] == "view_19272eb40ed8"
    room = narin_room()
    room["masterSelection"] = {"state": "selected", "viewId": "view_91ab1537df0b"}
    assert cam.solve(f, room, both)["reference"]["viewId"] == "view_91ab1537df0b"
    room.pop("masterSelection")
    assert cam.solve(f, room, both)["reference"]["viewId"] == "view_19272eb40ed8"


def test_cv3_drafts_only_leave_the_shot_unverified():
    st = solve(frame("z_window", cast=[], zones={}))
    assert st["reference"] == {"status": "VIEW_UNVERIFIED", "viewId": None,
                               "draftViewIds": ["view_19272eb40ed8", "view_91ab1537df0b"]}
    assert solve(frame("z_desk", cast=[], zones={}))["reference"] == {"status": "VIEW_UNVERIFIED", "viewId": None,
                                                                         "draftViewIds": []}


def test_cv4_a_rejected_view_or_one_facing_no_wall_never_counts():
    views = narin_views(approved=("view_46bb6dfce24b",))
    views[0]["approval"] = {"state": "rejected"}
    st = solve(sh004(), views=views)
    assert st["reference"] == {"status": "VIEW_UNVERIFIED", "viewId": None, "draftViewIds": []}


# --- the state's shape ------------------------------------------------------------------------------------------------


def test_the_solved_state_keeps_the_design_fields_empty_and_says_how_it_was_solved():
    st = solve(sh004())
    assert st["schema"] == "rc4.shot_state.v1" and st["shotId"] == "SH004"
    assert st["room"] == {"envId": "env_l_narin_studio_apartment_9ccc66",
                          "roomId": "room_l_narin_studio_apartment_9ccc66", "layoutVersion": 3, "approval": "approved"}
    camera = st["camera"]
    assert (camera["position"], camera["yaw"], camera["pitch"], camera["hfov"]) == (None, None, None, None)
    assert camera["confidence"] == "qualitative" and camera["targetKind"] == "character"
    assert camera["solvedFrom"] == "toward C_NARIN_PRESENT in z_bed (wall W); MS -> medium"
    assert st["looks"] == {"obj_bed": "light wood single bed", "obj_window": "white sliding window",
                           "obj_nightstand": "small wooden nightstand", "obj_door": "grey glazed door",
                           "obj_desk": "wooden desk with three drawers"}
