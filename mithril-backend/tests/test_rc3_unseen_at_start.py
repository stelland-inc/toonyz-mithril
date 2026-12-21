"""Someone a door still hides at a shot's first frame (Guardians ep.1 S03_SH01, 2026-12-16).

Staging: the door between two zones is closed at the start, the shot opens it and the person behind it comes out. The
first frame showed them all the same ("in frame, screen left"), so the request asked for a person and a closed door in
front of them, and the fact gate held the shot at Step 4, which nobody could clear without a new Direction. The first
frame now shows who it can show; the shot (and its clip) keeps everyone. Invented data only (P6). Offline and $0.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_handoff_carry as carry
from app.core import rc3_scene_graph as sg
from app.core import rc3_shot_spec
from app.core import rc3_visual_qa as vq
from app.core import rc3_world_model as wm
from tests.test_cd105_handoff_off_baseline import _direction
from tests.test_rc3_world_model import FLAT

SHOT = "S03_SH01"
OPEN = {"verb": "open", "actor": "C_MINA", "target": "door_front", "to": "open", "salience": "mid", "source_refs": ["P0038"]}
CROSS = {"verb": "cross", "actor": "C_MINA", "target": "door_front", "to": "zone_hallway", "salience": "high",
         "source_refs": ["P0038"]}


@pytest.fixture(autouse=True)
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def _doc(door="closed", events=(OPEN, CROSS), mina="mid", jun="fore", **camera) -> dict:
    """Scene 3 opening on a closed door: Mina inside it, Jun in the corridor in front of the camera."""
    doc = _direction()
    graph = doc["sceneGraphs"]["SCENE_03"]["graph"]
    graph["stamp"]["reader"]["entry"]["openings"]["door_front"]["position"] = door
    shot = graph["scene"]["shots"][0]
    assert shot["shot_id"] == SHOT
    shot["camera"] = {**shot["camera"], "size": "MS", "angle": "eye", "toward": "C_MINA", **camera}
    shot["in_frame"] = [{"entity_id": "C_MINA", "screen": "left", "depth": mina},
                        {"entity_id": "C_JUN", "screen": "right", "depth": jun}]
    shot["events"] = copy.deepcopy(list(events))
    return doc


def _unseen(doc) -> dict:
    states, _ = sg.walk(doc["sceneGraphs"]["SCENE_03"]["graph"])
    return {e: c["unseenBehind"] for e, c in states[0]["characters"].items() if "unseenBehind" in c}


def test_a_person_the_shot_s_own_door_hides_is_not_in_its_first_frame():
    doc = _doc()
    assert _unseen(doc) == {"C_MINA": "door_front"}
    block = sg.staging_for_shot(doc, SHOT, {}, first_frame=True, handoff=True, partners=True)
    assert "In frame: Jun" in block and "In frame: Mina" not in block and "Not in frame: Mina" in block
    assert "is closed at the start" in block


def test_the_shot_and_its_clip_keep_everyone():
    block = sg.staging_for_shot(_doc(), SHOT, {}, handoff=True)
    assert "In frame: Mina" in block and "In frame: Jun" in block and "Mina opens" in block and "goes through" in block


def test_every_reader_of_the_first_frame_agrees():
    doc = _doc()
    spec = rc3_shot_spec.build(doc, SHOT, set())
    assert [c["entityId"] for c in spec["visibleCast"]] == ["C_JUN"]  # nor as the camera's unlisted subject
    assert spec["framing"]["toward"] == "Pale wooden front door of Mina's flat with a steel lever handle"
    facts = carry.shot_facts(doc, [SHOT], keyframe_fixes=True)[0]["start_frame"]
    assert [p["ref"] for p in facts["in_frame"]] == ["C_JUN"] and [p["ref"] for p in facts["not_in_frame"]] == ["C_MINA"]
    crowd = vq.keyframe_checklist(doc, SHOT, keyframe_fixes=True)[0]
    assert "exactly 1 person" in crowd["question"]


def test_the_camera_looks_at_the_door_that_hides_them_and_the_layout_places_the_shot():
    doc = _doc()
    inputs = wm.shot_inputs(doc, SHOT)
    assert [f["entity_id"] for f in inputs["inFrame"]] == ["C_JUN"] and inputs["camera"]["toward"] == "door_front"
    assert inputs["doors"] == {"door_front": "closed"}
    plan = wm.shot_plan(copy.deepcopy(FLAT), inputs)
    assert plan["ok"] and plan["camera"]["room"] == "hall" and plan["lookingAt"] == "the front door"
    assert wm.BLOCKED not in {f["code"] for f in plan["findings"]}
    assert "C_MINA" not in {it["id"] for it in plan["view"]["items"]}


@pytest.mark.parametrize("change", [
    {"door": "open"}, {"door": "ajar"},  # already open: they are seen through it
    {"events": ()}, {"events": (CROSS,)},  # the shot never opens it: the staging is wrong, and stays held
    {"events": ({**OPEN, "target": "door_other"},)},
    {"events": ({**OPEN, "source_refs": ["P9999"]},)},  # an opening the verified walk refuses (no source) opens nothing
    {"mina": "fore"},  # the foreground stands on both sides: the camera's side is not known
    {"jun": "mid"},  # nobody in the foreground: the same
    {"stand": "zone_entry"},  # the owner put the camera inside, on Mina's side
])
def test_nothing_is_hidden_unless_the_staging_settles_it(change):
    assert "C_MINA" not in _unseen(_doc(**change))


def test_the_owner_s_stand_decides_the_side():
    """The camera stands inside with Mina: the closed door hides Jun, in the corridor."""
    assert _unseen(_doc(stand="zone_entry")) == {"C_JUN": "door_front"}
    assert _unseen(_doc(jun="mid", stand="zone_hallway")) == {"C_MINA": "door_front"}


@pytest.mark.parametrize("stand", ["zone_hallway", "C_JUN"])  # a zone, or the person whose place the camera takes
def test_with_everyone_hidden_the_place_is_the_camera_s_side_of_the_door(stand):
    doc = _doc(stand=stand)
    shot = doc["sceneGraphs"]["SCENE_03"]["graph"]["scene"]["shots"][0]
    shot["in_frame"] = [f for f in shot["in_frame"] if f["entity_id"] == "C_MINA"]
    block = sg.staging_for_shot(doc, SHOT, {}, first_frame=True, handoff=True, split_place=True)
    zones = {z["zone_id"]: z["description"] for z in
             doc["sceneGraphs"]["SCENE_03"]["graph"]["scene"]["geography"]["zones"]}
    place = next(line for line in block.split("\n") if line.startswith("Place: "))
    assert zones["zone_hallway"].rstrip(".") in place and zones["zone_entry"].rstrip(".") not in place
    assert sg.places_for_shot(doc, SHOT, first_frame=True) == [zones["zone_hallway"]]
    shot["in_frame"] = []  # nobody asked for: the scene's first zone, as before
    assert sg.places_for_shot(doc, SHOT, first_frame=True) == [next(iter(zones.values()))]


def test_a_second_open_way_between_the_zones_hides_nobody():
    doc = _doc()
    graph = doc["sceneGraphs"]["SCENE_03"]["graph"]
    graph["scene"]["geography"]["openings"].append({"opening_id": "arch", "between": ["zone_hallway", "zone_entry"],
                                                     "description": "an archway"})
    from app.core import rc3_state_v2 as v2

    state = sg.walk(_doc()["sceneGraphs"]["SCENE_03"]["graph"])[0][0]
    state["openings"]["arch"] = "open"
    scene = graph["scene"]
    assert v2._unseen_at_start(state, scene["shots"][0], sg._zones(scene), sg._openings(scene), {"door_front"}) == {}
    state["openings"]["arch"] = "closed"
    assert v2._unseen_at_start(state, scene["shots"][0], sg._zones(scene), sg._openings(scene), {"door_front"}) == {"C_MINA": "door_front"}


def test_someone_absent_at_the_start_is_not_hidden_by_a_door():
    from app.core import rc3_state_v2 as v2

    graph = _doc()["sceneGraphs"]["SCENE_03"]["graph"]
    state = sg.walk(graph)[0][0]
    state["characters"]["C_MINA"].pop("unseenBehind")
    state["characters"]["C_MINA"]["present"] = False
    scene = graph["scene"]
    assert v2._unseen_at_start(state, scene["shots"][0], sg._zones(scene), sg._openings(scene), {"door_front"}) == {}
