"""Shared pieces of the Step 4 blocking tests: a furnished room, builders, and an **independent oracle**.

The oracle is a second, deliberately simple walk over a staging reply's own words. It imports nothing from ``app``, so it
cannot share a mistake with the engine or with ``rc3_blocking``: the scenario tests compare the plan to it, and to tables
written by hand. Synthetic; nothing here calls a provider or Firestore."""

from __future__ import annotations

import copy
from typing import Any

from app.core import rc3_state_v2 as v2

A, B, C = "C_ARIN", "C_BORA", "C_CHAN"
CUP = "I_CUP"
PLACE, YARD = "L_LIVING_ROOM", "L_YARD"
REF = "P0001"  # every sourced event cites this paragraph


def bible_room() -> dict[str, Any]:
    """Entrance door west, sofa east, window north, table south, open floor in the middle."""
    return {
        "envId": "env_t", "roomId": "room_t", "layoutVersion": 2, "approval": "approved", "connections": [],
        "zones": ["z_entrance", "z_sofa", "z_window", "z_table", "z_center"],
        "version": {
            "version": 2,
            "objects": [
                {"objectId": "obj_door", "name": "front door", "category": "structural", "against": "W", "order": 1},
                {"objectId": "obj_sofa", "name": "sofa", "category": "furniture", "against": "E", "order": 1},
                {"objectId": "obj_window", "name": "window", "category": "structural", "against": "N", "order": 1},
                {"objectId": "obj_table", "name": "table", "category": "furniture", "against": "S", "order": 1},
            ],
            "zones": [
                {"zoneId": "z_entrance", "label": "by the front door", "boundary": True, "connection": None, "anchors": ["obj_door"]},
                {"zoneId": "z_sofa", "label": "sofa area", "boundary": None, "connection": None, "anchors": ["obj_sofa"]},
                {"zoneId": "z_window", "label": "by the window", "boundary": None, "connection": None, "anchors": ["obj_window"]},
                {"zoneId": "z_table", "label": "table area", "boundary": None, "connection": None, "anchors": ["obj_table"]},
                {"zoneId": "z_center", "label": "middle of the room", "boundary": None, "connection": None, "anchors": []},
            ],
        },
    }


ROOMS = {PLACE: bible_room()}


def who(cid: str, zone: str | None, *, facing: str = "", posture: str = "standing", present: bool = True,
        holding: list[str] | None = None, interaction: dict[str, Any] | None = None, outfit: str = "day clothes") -> dict[str, Any]:
    return {"entity_id": cid, "name": cid.split("_")[1].title(), "present": present, "zone": zone, "posture": posture,
            "facing": facing, "holding": holding or [], "outfit": outfit, "condition": "", "conditions": [],
            "interaction": interaction, "movement": "stationary"}


def prop(pid: str, zone: str | None = None, holder: str | None = None, carry: str | None = None) -> dict[str, Any]:
    return {"prop_id": pid, "description": "a tea cup", "holder": holder, "zone": zone, "condition": "", "carry": carry,
            "contained_in": None}


def on(cid: str, screen: str = "center", depth: str = "mid") -> dict[str, Any]:
    return {"entity_id": cid, "screen": screen, "depth": depth}


def do(verb: str, actor: str | None, *, target: str | None = None, to: str | None = None, refs: bool = True,
       salience: str = "low", **extra: Any) -> dict[str, Any]:
    return {"verb": verb, "actor": actor, "target": target, "to": to, "outfit": None,
            "source_refs": [REF] if refs else [], "salience": salience, "detail": None, "characters": None, "reason": None,
            "carry": None, "conditions": None, **extra}


def act(cid: str, role: str = "actor", *, intensity: int = 2, gaze: str = "", reacts_to: str | None = None) -> dict[str, Any]:
    return {"entity_id": cid, "role": role, "intent": "x", "nuance": "neutral.calm", "start_nuance": "neutral.calm",
            "end_nuance": "neutral.calm", "intensity": intensity, "gaze": gaze, "reacts_to": reacts_to, "line": None,
            "nuance_path": []}


def take(shot_id: str, frame: list[dict[str, Any]], *events: dict[str, Any], toward: str = "z_center", size: str = "MS",
         angle: str = "eye", move: str = "static", kind: str = "cut_in", acting: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"shot_id": shot_id, "camera": {"size": size, "angle": angle, "move": move, "toward": toward}, "in_frame": frame,
            "events": list(events), "performances": acting or [], "transition_in": {"kind": kind, "reason": ""}}


def reply(scene_id: str, characters: list[dict[str, Any]], shots: list[dict[str, Any]], *, props: list[dict[str, Any]] | None = None,
          door: str = "closed", zones: list[str] | None = None, openings: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"status": "ready", "issues": [], "scene": {
        "scene_id": scene_id, "look": {"time_of_day": "day", "light": "soft"},
        "geography": {"zones": [{"zone_id": z, "description": z} for z in zones or ["z_center"]], "openings": openings or []},
        "entry": {"characters": characters, "props": props or [],
                  "openings": [{"opening_id": "obj_door", "state": door, "blocked_by": None}] if door else []},
        "shots": shots,
    }}


def script_scene(scene_id: str = "S1", place: str = PLACE, actors: tuple[str, ...] = (A, B), time: str = "낮",
                 kind: str = "action") -> dict[str, Any]:
    return {"scene_id": scene_id, "location_ref": place, "time_context": time,
            "beats": [{"beat_id": f"{scene_id}_B01", "kind": kind, "actor_refs": list(actors), "text": "x", "source_refs": [REF]}]}


def record(graph: dict[str, Any], scene: dict[str, Any] | None = None, *, room: bool = True, inherited: dict[str, Any] | None = None,
           release: str | None = None, camera: dict[str, Any] | None = None) -> dict[str, Any]:
    """The scene stamped by the real v2 engine, as the direction job stores it."""
    scene = scene or script_scene(graph["scene"]["scene_id"])
    release = release or ("all" if inherited is None else "none")
    result = v2.evaluate_scene(
        {"sceneId": scene["scene_id"], "graph": graph, "room": v2.derive_room(bible_room() if room else None),
         "beats": scene["beats"], "release": release, "decisionContinuous": release == "none"},
        inherited, previous_camera=camera)
    return v2.scene_record(graph, result, base={"error": None, "repaired": False})


def direction_shots(graph: dict[str, Any], **extra: dict[str, Any]) -> list[dict[str, Any]]:
    return [{"shot_id": s["shot_id"], "scene_id": graph["scene"]["scene_id"], "primary_beat_ids": [], "acting": [], "asset_ids": [],
             **extra.get(s["shot_id"], {})} for s in graph["scene"]["shots"]]


def assets(*cids: str, items: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    return [*({"asset_id": f"CHAR:{c}", "kind": "character", "entity_ref": c} for c in cids),
            *({"asset_id": f"ITEM:{i}", "kind": "item", "entity_ref": i} for i in items)]


def doc(*scenes: tuple[dict[str, Any], dict[str, Any]], shots: list[dict[str, Any]] | None = None,
        sheets: list[dict[str, Any]] | None = None, **extra: Any) -> dict[str, Any]:
    """A stored direction: ``scenes`` are ``(staging reply, its stored record)``."""
    listed = shots if shots is not None else [x for graph, _ in scenes for x in direction_shots(graph)]
    return {"direction": {"shots": listed}, "sceneGraphs": {g["scene"]["scene_id"]: r for g, r in scenes},
            "directionDigest": "d1", "sceneGraphDigest": "d1", "assets": sheets if sheets is not None else assets(A, B, C), **extra}


# --- the independent oracle -------------------------------------------------------------------------------------------

_SETS_POSTURE = {"sit": "sitting", "stand": "standing", "lie": "lying", "fall": "fallen"}


def oracle(graph: dict[str, Any]) -> list[dict[str, dict[str, dict[str, Any]]]]:
    """``[{"start": {actor: …}, "end": {actor: …}}]`` per shot, from the reply's words alone: ``zone``, ``posture``,
    ``facing`` and ``holding``. Only for replies every event of which can happen; it judges nothing."""
    scene = graph["scene"]
    held_by = {p["prop_id"]: p["holder"] for p in scene["entry"]["props"]}
    people = {c["entity_id"]: {"zone": c["zone"] if c["present"] else None, "posture": c["posture"], "facing": c["facing"]}
              for c in scene["entry"]["characters"]}

    def snapshot() -> dict[str, dict[str, Any]]:
        return {cid: {**p, "holding": sorted(i for i, h in held_by.items() if h == cid)} for cid, p in people.items()}

    out = []
    for shot in scene["shots"]:
        events = list(shot["events"])
        while events and events[0]["verb"] == "reblock":  # a repositioning at the cut is part of the first frame
            for item in events.pop(0)["characters"]:
                for key in ("zone", "posture", "facing"):
                    if item.get(key):
                        people[item["entity_id"]][key] = item[key]
        start = copy.deepcopy(snapshot())
        for event in events:
            verb, actor, target, to = event["verb"], event["actor"], event["target"], event["to"]
            if verb in ("move", "enter", "appear", "cross"):
                people[actor]["zone"] = to
            elif verb in ("exit", "disappear"):
                people[actor]["zone"] = None
            elif verb in _SETS_POSTURE:
                people[actor]["posture"] = _SETS_POSTURE[verb]
            elif verb == "turn":
                people[actor]["facing"] = target or to
            elif verb == "pick_up":
                held_by[target] = actor
            elif verb == "hand_over":
                held_by[target] = to
            elif verb == "put_down":
                held_by[target] = None
        out.append({"start": start, "end": copy.deepcopy(snapshot())})
    return out


# --- a sample episode, shared with the page's tests -------------------------------------------------------------------


def sample() -> tuple[dict[str, Any], dict[str, Any]]:
    """``(stored direction, script)``: a visit in a furnished room with a few mistakes in it, then a yard with no room."""
    visit = reply("S01_VISIT", [
        who(A, None, present=False),
        who(B, "z_sofa", facing="obj_window", posture="sitting", interaction={"with": "obj_sofa", "kind": "sitting_on"}, holding=[CUP]),
    ], [
        take("S01_SH01", [on(B, "center")], do("stand", B), do("move", B, to="z_entrance"), do("open", B, target="obj_door"),
             do("enter", A, to="z_entrance"), do("turn", A, target=B), do("turn", B, target=A), toward="z_center", kind="establishing"),
        take("S01_SH02", [on(A, "left"), on(B, "right")], do("hand_over", B, target=CUP, to=A), toward=B, acting=[act(A, gaze=B), act(B, gaze=A)]),
        take("S01_SH03", [on(A, "left")], do("move", A, to="z_window"), do("sit", A, target="obj_window"), toward=A, size="MLS", move="track"),
        take("S01_SH04", [on(A, "left", "fore"), on(B, "right", "mid")], do("push", B, target="obj_door", salience="high"), toward=B,
             acting=[act(A, "reactor", intensity=4, gaze=B, reacts_to="S01_SH04#0"), act(B, gaze=A)]),
        take("S01_SH05", [on(B, "right")], toward=B, acting=[act(B, gaze=A)]),
        take("S01_SH06", [on(A, "right"), on(B, "left")], toward="z_center", kind="cut_out", acting=[act(A, gaze=B), act(B, gaze=A)]),
        take("S01_SH07", [on(A, "center")], do("move", A, to="z_table"), do("exit", A, refs=False), toward=A, size="MCU"),
    ], props=[prop(CUP, holder=B, carry="hand")])
    yard = reply("S02_YARD", [who(A, "z_path", facing="o_gate"), who(B, "z_lawn", facing="o_gate")], [
        take("S02_SH01", [on(A, "left", "fore"), on(B, "right")], toward="o_gate", kind="scene_change", size="WS"),
    ], zones=["z_path", "z_lawn"], door="", openings=[{"opening_id": "o_gate", "between": ["z_path", "z_lawn"], "description": "a garden gate"}])
    yard["scene"]["geography"]["zones"] = [{"zone_id": "z_path", "description": "the path outside the gate"},
                                           {"zone_id": "z_lawn", "description": "the lawn"}]
    yard["scene"]["entry"]["openings"] = [{"opening_id": "o_gate", "state": "closed"}]
    scenes = [script_scene("S01_VISIT"), script_scene("S02_YARD", place=YARD)]
    stored = doc((visit, record(visit, scenes[0])), (yard, record(yard, scenes[1], room=False)))
    return stored, {"scenes": scenes}
