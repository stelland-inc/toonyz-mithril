"""Who is listed in a shot's frame and has no place in its first picture (2026-12-28).

A person who comes in during the shot is in staging's frame from the start; at the first frame they are nowhere yet. The
plan broke on the line between the two people (KeyError, ``WORLD_ERROR``), and the picture was drawn and paid for without
its layout; so was the next shot's, planned after this one. The line is drawn only between people who have a place; all
else is as it was: who is not in the picture is named in the findings. Invented data only. Offline and $0.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_world_model as wm
from app.services import rc3_world_model as service
from tests.test_cd105_handoff_off_baseline import _direction
from tests.test_rc3_world_model import FLAT

SHOT, NEXT = "S03_SH01", "S03_SH02"
OPEN = {"verb": "open", "actor": "C_JUN", "target": "door_front", "to": "open", "salience": "mid", "source_refs": ["P0038"]}
ENTER, LEAVE = {**OPEN, "verb": "enter", "target": None, "to": "zone_hallway"}, {**OPEN, "verb": "exit", "target": None, "to": None}


@pytest.fixture(autouse=True)
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def _doc(*events, toward="C_JUN", frame=("C_JUN", "C_MINA"), jun=None, zed=False) -> dict:
    """Mina is in the flat; Jun is not in the scene yet, or as ``jun`` has him. ``zed``: a third person, in the flat."""
    doc = _direction()
    graph = doc["sceneGraphs"]["SCENE_03"]["graph"]
    people = graph["stamp"]["reader"]["entry"]["characters"]
    people["C_JUN"].update(jun or {"present": False, "zone": None})
    if zed:
        people["C_ZED"] = {**copy.deepcopy(people["C_MINA"]), "name": "Zed", "zone": "zone_bed"}
    shot = graph["scene"]["shots"][0]
    assert [s["shot_id"] for s in graph["scene"]["shots"]][:2] == [SHOT, NEXT]
    shot["camera"] = {**shot["camera"], "size": "MS", "angle": "eye", "toward": toward}
    shot["in_frame"] = [{"entity_id": e, "screen": side, "depth": "mid"} for e, side in zip(frame, ("left", "right", "center"), strict=False)]
    shot["events"] = [copy.deepcopy(e) for e in events]
    return doc


def _planned(doc, shot_id=SHOT):
    made = service.plan_only(doc, shot_id, {**copy.deepcopy(FLAT), "madeBy": wm.PLANNED}, None, "16:9")
    assert made["ok"], made["trace"]
    return made["plan"]


@pytest.mark.parametrize("events", [(OPEN, ENTER), (OPEN, {**ENTER, "verb": "appear"}), (ENTER, LEAVE), ()])
@pytest.mark.parametrize("toward", ["C_JUN", "C_MINA"])
@pytest.mark.parametrize("frame", [("C_JUN", "C_MINA"), ("C_MINA", "C_JUN")])
def test_the_picture_is_planned_with_who_is_there(events, toward, frame):
    plan = _planned(_doc(*events, toward=toward, frame=frame))
    assert list(plan["placed"]) == ["C_MINA"] and plan["axis"] is None and plan["side"] is None
    assert [it["id"] for it in plan["view"]["items"] if it["kind"] == "person"] == ["C_MINA"]
    assert "C_JUN" in {f.get("entityId") for f in plan["findings"]}, "said, as with a third person before"


@pytest.mark.parametrize("frame,toward", [(("C_MINA", "C_JUN"), "door_front"), (("C_JUN", "C_MINA"), "C_MINA"), (("C_MINA", "prop_phone"), "door_front")])
def test_the_camera_is_the_one_for_who_is_there(frame, toward):
    """A second entry of the frame took the rule away that keeps the face of somebody alone toward the camera."""
    both = _doc(OPEN, ENTER, toward=toward, frame=frame)
    alone = copy.deepcopy(both)
    shot = alone["sceneGraphs"]["SCENE_03"]["graph"]["scene"]["shots"][0]
    shot["in_frame"] = [f for f in shot["in_frame"] if f["entity_id"] == "C_MINA"]
    one, two = _planned(alone), _planned(both)
    assert two["camera"] == one["camera"] and two["placed"] == one["placed"]


def test_somebody_there_whom_the_staging_has_nowhere_breaks_nothing_either():
    assert _planned(_doc(jun={"present": True, "zone": None}))["axis"] is None


def test_the_shot_after_the_arrival_is_planned_too():
    """It is planned after the shot before it, and broke with it."""
    assert _planned(_doc(OPEN, ENTER), NEXT)


def test_the_line_is_between_the_two_who_have_a_place():
    plan = _planned(_doc(OPEN, ENTER, frame=("C_JUN", "C_MINA", "C_ZED"), zed=True))
    assert plan["axis"] == ["C_MINA", "C_ZED"] and plan["side"] in (1, -1)


def test_a_thing_listed_among_the_people_breaks_nothing():
    prop = sorted(sg.walk(_direction()["sceneGraphs"]["SCENE_03"]["graph"])[0][0]["props"])[0]
    assert _planned(_doc(frame=("C_MINA", prop), toward="C_MINA"))["axis"] is None


def test_who_is_alone_in_the_frame_and_comes_in_later_brings_nobody_else_into_it():
    plan = _planned(_doc(OPEN, ENTER, frame=("C_JUN",), toward="door_front"))
    assert [it["id"] for it in plan["view"]["items"] if it["kind"] == "person"] == []
