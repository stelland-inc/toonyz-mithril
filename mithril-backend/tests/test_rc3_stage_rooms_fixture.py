"""Step 4 StageBoard: the page's tests run on a plan the server really gives (``src/lib/rc3/__fixtures__/stageRooms.json``).

Several rooms: a room with its front door, a kitchen beyond an archway, and a place with no room; people who cross, follow,
and try to leave. The page cannot import the backend, so the contract between them is a file: this test keeps it equal to
what the plan is now. To write it again after a deliberate change:
``WRITE_BLOCKING_FIXTURE=1 python -m pytest tests/test_rc3_stage_rooms_fixture.py``. Synthetic; $0."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.core import rc3_blocking as blocking
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc3_blocking_support as t

FIXTURE = Path(__file__).resolve().parents[2] / "src" / "lib" / "rc3" / "__fixtures__" / "stageRooms.json"
A, B, C = t.A, t.B, t.C
ABOUT = ("Made by the server's own blocking code (tests/test_rc3_stage_rooms_fixture.py keeps it so) from a synthetic staged direction: "
         "no story, no provider call. S01: a room with its front door, and a kitchen beyond an archway. S02: that kitchen. "
         "S03: a place with no room.")


def _room(room_id, zones, objects):
    return {"envId": "env_h", "roomId": room_id, "layoutVersion": 1, "approval": "approved", "connections": [],
            "zones": [z["zoneId"] for z in zones], "version": {"version": 1, "objects": objects, "zones": zones}}


def _zone(zone_id, label, anchors=(), boundary=None, connection=None):
    return {"zoneId": zone_id, "label": label, "boundary": boundary, "connection": connection, "anchors": list(anchors)}


def _object(object_id, name, wall, category="furniture"):
    return {"objectId": object_id, "name": name, "category": category, "against": wall, "order": 1}


LIVING = _room("room_living", [
    _zone("z_entry", "by the front door", ["obj_front_door"], boundary=True), _zone("z_sofa", "sofa area", ["obj_sofa"]),
    _zone("z_middle", "middle of the room"),
    _zone("z_archway", "by the kitchen archway", ["obj_bookcase"], boundary=True,
          connection={"toRoom": "room_kitchen", "toZone": "z_counter"})],
    [_object("obj_front_door", "front door", "W", "structural"), _object("obj_sofa", "sofa", "S"),
     _object("obj_bookcase", "bookcase", "E")])
KITCHEN = _room("room_kitchen", [_zone("z_counter", "counter", ["obj_counter"]), _zone("z_stove", "stove", ["obj_stove"])],
                [_object("obj_counter", "counter", "N"), _object("obj_stove", "stove", "E")])
ROOMS = {"L_LIVING": LIVING, "L_KITCHEN": KITCHEN}


def _record(graph, scene, room, accept=()):
    """The scene as the worker stores it; ``accept`` are the events (shot, index) the owner let stand."""
    base = {"sceneId": scene["scene_id"], "graph": graph, "room": v2.derive_room(room), "beats": scene["beats"],
            "release": "all", "decisionContinuous": False}
    result = v2.evaluate_scene(base, None)
    answers = {
        item["id"]: {"answerId": "a-" + item["id"][:6], "answer": "accept_staged", "inheritedValue": item.get("inherited"),
                     "stagedValue": item.get("staged")}
        for item in result["reviewItems"] if item["kind"] == "event" and (item["shot"], item["eventIndex"]) in accept}
    if answers:
        result = v2.evaluate_scene(base, None, answers=answers)
    return v2.scene_record(graph, result, base={"error": None, "repaired": False, "violations": []})


def _living():
    graph = t.reply(
        "S01_LIVING",
        [t.who(A, "z_sofa", facing=B, holding=[t.CUP]), t.who(B, "ext_z_entry", facing="obj_front_door"), t.who(C, None, present=False)],
        [t.take("S01_SH01", [t.on(A, "center")], toward=A, kind="establishing"),
         t.take("S01_SH02", [t.on(A, "left", "fore"), t.on(B, "right")], t.do("move", A, to="z_entry"),
                t.do("open", A, target="obj_front_door"), toward="obj_front_door"),
         t.take("S01_SH03", [t.on(A, "left"), t.on(B, "right")], t.do("cross", B, target="obj_front_door", to="z_entry"), toward=B),
         t.take("S01_SH04", [t.on(A, "left"), t.on(B, "right")], t.do("move", A, to="z_archway"), t.do("move", A, to="ext_z_archway"), toward=A),
         t.take("S01_SH05", [t.on(B, "center")], t.do("exit", B, refs=False), toward=B),
         t.take("S01_SH06", [t.on(B, "center")], t.do("move", B, to="z_archway"), t.do("move", B, to="ext_z_archway"),
                t.do("close", B, target="obj_front_door", refs=False), toward=B)],
        props=[t.prop(t.CUP, holder=A, carry="hand")])
    graph["scene"]["entry"]["openings"] = [{"opening_id": "obj_front_door", "state": "closed", "blocked_by": None}]
    scene = t.script_scene("S01_LIVING", place="L_LIVING", actors=(A, B))
    return graph, scene, _record(graph, scene, LIVING, accept={("S01_SH03", 0)})


def _kitchen():
    graph = t.reply(
        "S02_KITCHEN", [t.who(A, "z_counter", facing=B, holding=[t.CUP]), t.who(B, "z_stove", facing=A, posture="sitting")],
        [t.take("S02_SH01", [t.on(A, "left"), t.on(B, "right")], toward="z_counter", kind="scene_change"),
         t.take("S02_SH02", [t.on(A, "right"), t.on(B, "left")], t.do("move", B, to="z_counter"), toward="z_stove")],
        props=[t.prop(t.CUP, holder=A, carry="hand")], door="")
    scene = t.script_scene("S02_KITCHEN", place="L_KITCHEN", actors=(A, B), time="낮")
    return graph, scene, _record(graph, scene, KITCHEN)


def _gate():
    graph = t.reply(
        "S03_GATE", [t.who(A, "z_path", facing="o_gate"), t.who(B, "z_lawn", facing="o_gate"), t.who(C, "z_far_hill", facing=A)],
        [t.take("S03_SH01", [t.on(A, "left", "fore"), t.on(B, "right")], toward="o_gate", kind="scene_change", size="WS"),
         t.take("S03_SH02", [t.on(A, "left"), t.on(B, "right")], t.do("open", A, target="o_gate"),
                t.do("cross", A, target="o_gate", to="z_lawn"), toward="o_gate")],
        zones=["z_path", "z_lawn", "z_far_hill"], door="",
        openings=[{"opening_id": "o_gate", "between": ["z_path", "z_lawn"], "description": "a garden gate"}])
    graph["scene"]["geography"]["zones"] = [
        {"zone_id": "z_path", "description": "the path outside the gate"}, {"zone_id": "z_lawn", "description": "the lawn"},
        {"zone_id": "z_far_hill", "description": "a far hill"}]
    graph["scene"]["entry"]["openings"] = [{"opening_id": "o_gate", "state": "closed"}]
    scene = t.script_scene("S03_GATE", place="L_GATE", actors=(A, B, C))
    return graph, scene, _record(graph, scene, None)


@pytest.fixture
def content(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    parts = [_living(), _kitchen(), _gate()]
    stored = {**t.doc(*[(graph, record) for graph, _, record in parts]), "sceneTimelines": None}
    script = {"scenes": [scene for _, scene, _ in parts]}
    made = {"_": ABOUT, "codes": sorted(blocking.CODES), "plan": blocking.plan(stored, script, ROOMS),
            "sceneGraphs": stored["sceneGraphs"], "direction": stored["direction"], "script": script}
    return json.loads(json.dumps(made, ensure_ascii=False))


def test_the_page_s_fixture_is_what_the_server_gives(content):
    if os.environ.get("WRITE_BLOCKING_FIXTURE"):
        FIXTURE.write_text(json.dumps(content, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == content


def test_the_fixture_holds_the_cases_the_page_is_tested_on(content):
    living, kitchen, gate = content["plan"]["scenes"]
    zones = {z["id"] for z in living["layout"]["zones"]}
    where = lambda shot: {a["id"]: a["zone"] for a in shot["actors"] if a["present"]}  # noqa: E731
    # An accepted crossing through the front door; then another room's area, which this scene's layout does not hold.
    assert where(living["shots"][2])[B] == "ext_z_entry" and where(living["shots"][3])[B] == "z_entry"
    assert where(living["shots"][4])[A] == "z_counter" and "z_counter" not in zones
    # Refused events move nobody.
    assert [(c["verb"], c["applied"], c["waiting"]) for c in living["shots"][4]["changes"]] == [("exit", False, True)]
    assert where(living["shots"][5])[B] == "z_entry"
    assert kitchen["layout"]["roomId"] == "room_kitchen" and kitchen["start"]["from"] == "S01_LIVING"
    assert gate["layout"]["source"] == "staging" and gate["layout"]["gaps"] == ["NO_ROOM"]
    assert [f["code"] for f in content["plan"]["findings"]] == ["MOVES_WHILE_SEATED", "BEHIND_CLOSED_DOOR"]
