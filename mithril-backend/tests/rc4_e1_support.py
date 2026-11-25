"""Shared fixtures for the RC4 E1 P1 tests, and builders for hand-written fixture graphs. Nothing here calls a provider
or Firestore.

The fixtures under ``fixtures/rc4_e1`` are **synthetic**. The original sandbox exports (client story content) stay
local and are not committed:
- ``bible_rooms.json``: a hand-made room with the structure of the approved Bible v3 room (six zones, one boundary zone
  anchored on a structural door, a structural window that is not a boundary, furniture);
- ``stored_stagings.json`` (``stored_a`` to ``stored_e``: the sandbox's five stored stagings, in the proposal's order),
  ``e1d_runs.json`` (E1d runs 1-2 and run 2's S03 repair) and ``script_scenes.json`` (the beats): structural clones of
  the originals. IDs, enums, event order, shot structure and paragraph numbers are kept, so every code path and edge
  case is exercised; every free-text value is replaced word by word by a consistent pseudo-word, so word-overlap
  heuristics behave as on the originals; a fall's detail is a canonical phrase with the same ``is_fall`` result.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from app.core import rc3_state_v2 as v2

FIX = Path(__file__).parent / "fixtures" / "rc4_e1"
HOST, VISITOR = "C_HOST_PRESENT", "C_VISITOR_PRESENT"


def load(name: str) -> Any:
    return json.loads((FIX / name).read_text())


def bible_room() -> dict[str, Any]:
    return load("bible_rooms.json")["L_HOST_STUDIO_APARTMENT"]


def room() -> dict[str, Any]:
    return v2.derive_room(bible_room())


def beats(scene_id: str) -> list[dict[str, Any]]:
    return next(s["beats"] for s in load("script_scenes.json") if s["scene_id"] == scene_id)


def run(label: str) -> dict[str, Any]:
    return load("e1d_runs.json")[label]


def scene_input(graph: dict[str, Any], scene_id: str, *, release: str | None = None, timeline: str = "main",
                with_room: bool = True, with_beats: bool = True, decision_continuous: bool = True) -> dict[str, Any]:
    out = {"sceneId": scene_id, "graph": graph, "room": room() if with_room else v2.derive_room(None),
           "beats": beats(scene_id) if with_beats else None, "timeline": timeline,
           "decisionContinuous": decision_continuous}
    if release is not None:
        out["release"] = release
    return out


def graph(scene_id: str, characters: list[dict[str, Any]], shots: list[dict[str, Any]], *, props=None, openings=None,
          zones=None) -> dict[str, Any]:
    """A v4-style staging reply: entry, geography (staging's own text) and shots."""
    return {"scene": {
        "scene_id": scene_id,
        "geography": {"zones": [{"zone_id": z, "description": d} for z, d in (zones or {}).items()], "openings": []},
        "entry": {"characters": characters, "props": props or [], "openings": openings or []},
        "shots": shots,
    }}


def char(cid: str, zone: str | None, *, present: bool = True, posture: str = "standing", conditions=None,
         interaction=None, outfit: str = "", facing: str = "", movement: str | None = None) -> dict[str, Any]:
    c = {"entity_id": cid, "name": cid, "present": present, "zone": zone, "posture": posture, "facing": facing,
         "outfit": outfit, "conditions": conditions or [], "interaction": interaction}
    if movement:
        c["movement"] = movement
    return c


def shot(shot_id: str, events: list[dict[str, Any]] | None = None, *, kind: str = "cut_in", camera=None,
         in_frame=None) -> dict[str, Any]:
    return {"shot_id": shot_id, "camera": camera or {"size": "MS", "angle": "eye", "toward": HOST},
            "transition_in": {"kind": kind}, "events": events or [], "in_frame": in_frame or []}


def ev(verb: str, actor: str | None = None, *, target=None, to=None, refs=None, **extra) -> dict[str, Any]:
    e = {"verb": verb, "actor": actor, "target": target, "to": to, "source_refs": refs if refs is not None else []}
    e.update(extra)
    return e


def deep(x: Any) -> Any:
    return copy.deepcopy(x)


# --- REF: hand-written reference graphs of the S02/S03 pair under the approved model (proposal §8, M25) -----------
# Generic wording. The host wakes, picks up a phone, dresses at a time skip, takes a bag (worn) and puts the phone in
# it, opens the door; the visitor stays outside. In S03 the visitor's foot holds the door ajar (block), then withdraws
# (unblock); the host closes the door, the visitor leaves, the host takes the phone out of the bag.

OUTFIT_DAY = "day clothes"
OUTFIT_VISITOR = "dark coat"


def ref_s02() -> dict[str, Any]:
    return graph("S02_MEETING", [
        char(HOST, "z_bed", posture="lying", outfit="nightwear", facing="up",
             conditions=[{"text": "drowsy", "kind": "temporary", "until": "time_skip"}]),
        char(VISITOR, None, present=False, outfit=OUTFIT_VISITOR),
    ], [
        shot("SH004", kind="scene_change"),
        shot("SH005", [ev("sit", HOST, refs=["P0036"]), ev("pick_up", HOST, target="I_HOST_PHONE", refs=["P0036"]),
                       ev("stand", HOST, refs=["P0036"])], kind="cut_in"),
        shot("SH006", [
            ev("reblock", None, reason="time_passes", refs=["P0038"],
               characters=[{"entity_id": HOST, "zone": "z_door", "posture": "standing", "movement": "running",
                            "facing": "obj_door"}]),
            ev("change_outfit", HOST, refs=["P0038"], outfit=OUTFIT_DAY),
            ev("pick_up", HOST, target="p_host_bag", carry="worn", refs=["P0038"]),
            ev("put_down", HOST, target="I_HOST_PHONE", to="p_host_bag", refs=["P0038"]),
            ev("enter", VISITOR, to="ext_z_door", refs=["P0038"]),
            ev("open", HOST, target="obj_door", refs=["P0038"]),
            ev("fall", HOST, target=VISITOR, detail="bumps into the visitor", refs=["P0038"]),
        ], kind="time_skip", camera={"size": "MS", "angle": "eye", "toward": "obj_door"}),
        shot("SH007", [ev("turn", HOST, target=VISITOR, refs=["P0042"])], kind="reaction",
             camera={"size": "CU", "angle": "low", "toward": HOST}),
        shot("SH008", kind="shot_reverse_shot", camera={"size": "MS", "angle": "eye", "toward": VISITOR}),
        shot("SH009", [ev("hug", VISITOR, target=HOST, refs=["P0054"]), ev("push", HOST, target=VISITOR, refs=["P0061"])],
             kind="cut_out", camera={"size": "MS", "angle": "eye", "toward": HOST}),
    ], props=[
        {"prop_id": "I_HOST_PHONE", "description": "the host's phone", "zone": "z_bed", "holder": None, "condition": ""},
        {"prop_id": "p_host_bag", "description": "the host's shoulder bag", "zone": "z_door", "holder": None,
         "condition": ""},
    ], openings=[{"opening_id": "obj_door", "state": "closed"}])


def ref_s03() -> dict[str, Any]:
    return graph("S03_WARNING", [
        char(HOST, "z_door", outfit=OUTFIT_DAY, facing=VISITOR),
        char(VISITOR, "ext_z_door", outfit=OUTFIT_VISITOR),
    ], [
        shot("SH010", [ev("close", HOST, target="obj_door", to="ajar", refs=["P0074"]),
                       ev("block", VISITOR, target="obj_door", refs=["P0074"])], kind="scene_change",
             camera={"size": "MS", "angle": "eye", "toward": "obj_door"}),
        shot("SH011", [ev("unblock", VISITOR, target="obj_door", refs=["P0084"]),
                       ev("close", HOST, target="obj_door", refs=["P0084"]),
                       ev("exit", VISITOR, refs=["P0084"])], kind="cut_in",
             camera={"size": "CU", "angle": "eye", "toward": "obj_door"}),
        shot("SH012", [ev("pick_up", HOST, target="I_HOST_PHONE", refs=["P0087"])], kind="reaction",
             camera={"size": "CU", "angle": "eye", "toward": HOST}),
    ], props=[
        {"prop_id": "I_HOST_PHONE", "description": "the host's phone", "zone": None, "holder": None,
         "contained_in": "p_host_bag", "condition": ""},
        {"prop_id": "p_host_bag", "description": "the host's shoulder bag", "zone": None, "holder": HOST,
         "carry": "worn", "condition": ""},
    ], openings=[{"opening_id": "obj_door", "state": "open"}])


def ref_episode(answers=None) -> dict[str, Any]:
    scenes = [scene_input(ref_s02(), "S02_MEETING", release="all"),
              scene_input(ref_s03(), "S03_WARNING", release="none")]
    return v2.evaluate_episode(scenes, answers=answers)
