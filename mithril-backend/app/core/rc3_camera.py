"""RC4 E3-1 (design §4.8, §5.0 layer 4; E3-D1..D11, amendments A-1..A-4 and P-1..P-3, owner decisions 2026-11-18):
the camera's shot state, solved qualitatively on a Bible room's walls. Pure: no I/O, no clock, no settings, no
provider. Wired into nothing until E3-3.

**What it solves.** A Bible layout holds walls and an order along each wall, never coordinates (E2-D6). So the camera
is solved to the **wall it faces** (``F``), not to a position: the design's metric fields (``position``, ``yaw``,
``pitch``, ``hfov``) are present and empty, with ``confidence: qualitative`` (E3-D1).

- **The first frame** (``first_frame``) is the ShotSpec's: the walk's state at the start of the shot (for a stamped
  graph, after the cut-time items), the first-frame cast, and the camera's subject when staging left them out. It is
  the one function here that reads a scene graph (P-1: a P4-F consumer). A ``StampedGraphError`` (no v2 reader, an
  unwalked scene, a foreign stamp) makes the frame ``state_unavailable``; every other error propagates.
- **The wall** (``solve``, A-2 strict, P-2). Every zone of the first-frame cast and the target's zone or object map to
  a wall: a room zone by its own ``wall``, else the one wall its anchors stand against (both, when present, must
  agree); ``ext_<zone>`` by the wall of ``<zone>``, a boundary zone of the room. A direction exists only when all of
  them give **one** wall. A target in an ``ext_`` zone is outside the room (E5), never solved from inside.
- **Visibility by shot size (A-1, refined by F-3 in E3-2.1).** Wide: the faced wall's objects, the side walls' objects
  at the picture's edges, the opposite wall's objects out of frame. Medium: the target's own objects (its zone's
  anchors on ``F``, or the object itself) in frame; every other object on ``F`` and every side-wall object may show;
  only the opposite wall's objects are out of frame. Close: no environment requirement. Top-down: the target zone's
  anchors. In wide, medium and top-down shots an object a zone anchors but no wall holds may show (where it stands is
  not known, so it is never out of frame).
- **What is asserted (E3-D6).** Only fixed or continuity-essential objects. Objects with no wall and no zone anchoring
  them are ``unplaced`` and never asserted.
- **Identity (instruction 4).** Objects are identified by ``objectId`` everywhere; names are text only. Two objects
  with one name (나린's two air conditioners) stay two objects.
- **Names in questions (A-3).** ``check_targets`` never asks a name out of frame that also names an object in frame,
  that may show, that is at an edge, or that is unplaced (F-3).
- **Screen hints (A-4, P-3).** Order 1 is the leftmost object facing the wall from inside the room (E3-D2). A hint is
  given only on a faced wall whose objects are all ``measured`` or ``read``; edge objects never get a side.
- **The reference (E3-D4).** An approved view facing ``F`` (the selected master first, then the lowest view ID);
  without one the shot is ``VIEW_UNVERIFIED``, listing the live draft views that face ``F``.
- **Unknown stays unknown (instruction 1).** The first step that cannot be established makes the state ``unknown``
  with an auditable ``code`` and ``detail``; nothing is partly solved, and the audit keeps what was found.
- **The keyframe check's questions (E3-2; Q-1..Q-5, owner decisions 2026-11-18).** ``with_camera_questions`` appends
  the camera's questions to a checklist ``rc3_visual_qa.keyframe_checklist`` made, which stays byte-identical: E1's
  readers are not touched (Q-1). Two new kinds, ``layout_visible`` and ``layout_out_of_frame`` (Q-3), always
  ``soft`` (Q-2), so they never change a frame's anchoring, never call the escalation model and never redraw; one
  neutral wording (Q-4); at most six per kind, in wall order (Q-5). An unknown, invalid or ambiguous state gives no
  question at all (fail closed).
- **E3-2.1 (F-1..F-5, owner decisions 2026-11-18).** Every visibility list and label is checked before any question,
  and only an approved room is asked about; malformed input gives no question and never raises. An empty checklist
  stays empty, a checklist that already holds camera questions gets none, and question IDs are matched in full.
- **E3-2.2 (R-1, R-2, owner decisions 2026-11-18).** The labels must name exactly the objects of the five visibility
  lists (a missing or orphan label gives no question), and every list element and question ID is checked for its type,
  form and length before it is converted or hashed (no oversized value raises).
- **E3-2.3 (K-1, owner decision 2026-11-18).** Plain JSON is recognised by type identity alone, so a value whose
  ``__eq__`` (or whose metaclass's ``__eq__``) raises is refused without ever being compared.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable
from typing import Any

from app.core import rc3_bible_views as bible_views
from app.core import rc3_environments as env
from app.core import rc3_scene_graph as sg
from app.runtime.errors import STATE_UNAVAILABLE  # the one definition of the code (P4-C-0)

SCHEMA = "rc4.shot_state.v1"
SOLVED, UNKNOWN = "solved", "unknown"
QUALITATIVE = "qualitative"
COVERED, VIEW_UNVERIFIED = "covered", "VIEW_UNVERIFIED"

WALLS = env.COMPASS  # N, E, S, W: compass bearings run clockwise
SIZE_CLASS = {"WS": "wide", "EWS": "wide", "MLS": "wide", "MS": "medium", "MCU": "medium", "CU": "close",
              "ECU": "close"}
ANGLES = ("eye", "low", "high", "top")
POV = "pov"
EXTERIOR = "ext_"
OBJECT = "obj_"
VERIFIED_CONFIDENCE = ("measured", "read")  # A-4: an order the owner placed, or took from a view read
ASSERTED_PERMANENCE = "fixed"  # E3-D6, with ``continuityEssential``

# Instruction 1: every reason a shot is not solved. ``first_frame`` gives the first two.
NO_CURRENT_GRAPH = "no_current_graph"
UNKNOWN_CODES = (
    STATE_UNAVAILABLE, NO_CURRENT_GRAPH,
    "room_unavailable", "size_unknown", "angle_pov", "angle_unknown",
    "target_missing", "target_not_present", "target_without_zone", "target_outside_room",
    "object_not_in_layout", "object_without_wall", "target_unrecognised",
    "cast_without_zone", "zone_not_in_room", "zone_without_wall", "zone_wall_conflict", "ext_without_boundary",
    "walls_disagree",
)


# --- the first frame (the one graph reader; P-1) -----------------------------------------------------------------


def first_frame(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, Any]:
    """The shot's first frame as the ShotSpec sees it: ``{shotId, camera, cast, characters, unavailable}``. ``camera``
    keeps staging's IDs (``toward`` is never a name); ``cast`` is the first-frame cast plus the camera's subject when
    present; ``characters`` is every known character's ``{present, zone}``. ``unavailable`` is ``None``, or
    ``{code, detail}`` when no first frame can be read: only a ``StampedGraphError`` is caught (instruction 2)."""
    frame: dict[str, Any] = {"shotId": shot_id, "camera": {}, "cast": [], "characters": {}, "unavailable": None}
    try:
        graph = sg._current_graph_with(direction_doc, shot_id)
        shots = sg._scene(graph).get("shots") or [] if graph is not None else []
        index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
        if graph is None or index is None:
            frame["unavailable"] = {"code": NO_CURRENT_GRAPH, "detail": f"no current scene graph holds {shot_id}"}
            return frame
        states, _violations = sg.walk(graph)
        state = states[index]
        listed = sg.first_frame_cast(state, shots[index])
    except sg.StampedGraphError as exc:
        frame["unavailable"] = {"code": STATE_UNAVAILABLE, "detail": str(exc)}
        return frame
    shot = shots[index]
    camera = shot.get("camera") or {}
    characters = state.get("characters") or {}
    cast = [item.get("entity_id") for item in listed if item.get("entity_id")]
    subject = camera.get("toward")
    if subject in characters and subject not in cast and (characters.get(subject) or {}).get("present"):
        cast.append(subject)  # as rc3_shot_spec.build: the camera's subject is seen even when staging left them out
    frame["camera"] = {k: camera.get(k) for k in ("size", "angle", "move", "toward")}
    frame["cast"] = list(dict.fromkeys(cast))
    frame["characters"] = {cid: {"present": bool((c or {}).get("present")), "zone": (c or {}).get("zone")}
                           for cid, c in sorted(characters.items())}
    return copy.deepcopy(frame)


# --- the room ------------------------------------------------------------------------------------------------------


def _objects(version: dict[str, Any]) -> list[dict[str, Any]]:
    return [o for o in version.get("objects") or [] if isinstance(o, dict) and o.get("objectId")]


def _on_wall(version: dict[str, Any], wall: str) -> list[dict[str, Any]]:
    """The objects against ``wall`` in their order along it (order 1 leftmost, facing the wall from inside)."""
    objects = [o for o in _objects(version) if o.get("against") == wall]
    return sorted(objects, key=lambda o: (o.get("order") if isinstance(o.get("order"), int) else 1_000_000,
                                          str(o["objectId"])))


def _ids(objects: Iterable[dict[str, Any]]) -> list[str]:
    return [o["objectId"] for o in objects]


def _zones(version: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {z["zoneId"]: z for z in version.get("zones") or [] if isinstance(z, dict) and z.get("zoneId")}


def _zone_wall(zone_id: str, version: dict[str, Any]) -> tuple[str | None, dict[str, str] | None]:
    """``(wall, None)`` or ``(None, {code, detail})`` for one zone (A-2)."""
    zones = _zones(version)
    if zone_id.startswith(EXTERIOR):
        base = zone_id[len(EXTERIOR):]
        zone = zones.get(base)
        if not zone or not zone.get("boundary"):
            return None, {"code": "ext_without_boundary",
                          "detail": f"{zone_id}: {base} is not a boundary zone of the room"}
        wall, problem = _zone_wall(base, version)
        if problem:
            return None, {"code": problem["code"], "detail": f"{zone_id} through {base}: {problem['detail']}"}
        return wall, None
    zone = zones.get(zone_id)
    if zone is None:
        return None, {"code": "zone_not_in_room", "detail": f"{zone_id} is not one of the room's zones"}
    by_id = {o["objectId"]: o for o in _objects(version)}
    anchor_walls = sorted({by_id[a].get("against") for a in zone.get("anchors") or []
                           if a in by_id and by_id[a].get("against") in WALLS})
    own = zone.get("wall") if zone.get("wall") in WALLS else None
    if own and anchor_walls and anchor_walls != [own]:
        return None, {"code": "zone_wall_conflict",
                      "detail": f"{zone_id}: its wall is {own}, its anchors stand against {', '.join(anchor_walls)}"}
    if own:
        return own, None
    if len(anchor_walls) == 1:
        return anchor_walls[0], None
    if anchor_walls:
        return None, {"code": "zone_wall_conflict",
                      "detail": f"{zone_id}: its anchors stand against {', '.join(anchor_walls)}"}
    return None, {"code": "zone_without_wall", "detail": f"{zone_id} has no wall and no anchor against a wall"}


def _walls_around(faced: str) -> dict[str, Any]:
    i = WALLS.index(faced)
    return {"faced": faced, "behind": WALLS[(i + 2) % 4], "sides": sorted((WALLS[(i - 1) % 4], WALLS[(i + 1) % 4]),
                                                                          key=WALLS.index)}


def _asserted(o: dict[str, Any]) -> bool:
    return o.get("permanence") == ASSERTED_PERMANENCE or bool(o.get("continuityEssential"))


# --- solve -----------------------------------------------------------------------------------------------------------


def _empty_state(frame: dict[str, Any], room: dict[str, Any] | None) -> dict[str, Any]:
    camera = frame.get("camera") or {}
    return {
        "schema": SCHEMA, "shotId": frame.get("shotId"), "status": UNKNOWN, "unknown": None,
        "room": ({k: room.get(k) for k in ("envId", "roomId", "layoutVersion", "approval")}
                 if isinstance(room, dict) else None),
        "camera": {"faces": None, "sizeClass": None, "size": camera.get("size"), "angle": camera.get("angle"),
                   "move": camera.get("move"), "toward": camera.get("toward"), "targetKind": None, "targetZone": None,
                   "position": None, "yaw": None, "pitch": None, "hfov": None, "confidence": None,
                   "solvedFrom": None},
        "walls": None,
        "visibility": {"full": [], "mayShow": [], "edge": [], "outOfFrame": [], "unplaced": []},
        "asserted": {"visible": [], "outOfFrame": []},
        "screen": {},
        "reference": None,
        "labels": {},
        "looks": {},
        "audit": {"cast": list(frame.get("cast") or []), "zoneWalls": {}, "targetWall": None},
    }


def _unknown(state: dict[str, Any], code: str, detail: str) -> dict[str, Any]:
    state["status"], state["unknown"] = UNKNOWN, {"code": code, "detail": detail}
    return state


def solve(frame: dict[str, Any], room: dict[str, Any] | None, views: Iterable[dict[str, Any]] | None) -> dict[str, Any]:
    """The shot state (layer 4) of one first frame in one Bible room. ``room`` is ``BibleStore.rooms_by_place``'s entry
    (``envId``, ``roomId``, ``layoutVersion``, ``approval``, ``version``), ``views`` the room's view docs. Never changes
    its inputs; the result shares nothing with them."""
    frame, room = copy.deepcopy(frame or {}), copy.deepcopy(room)
    views = copy.deepcopy([v for v in views or [] if isinstance(v, dict)])
    state = _empty_state(frame, room)
    camera = frame.get("camera") or {}
    # 1. the first frame
    if frame.get("unavailable"):
        problem = frame["unavailable"]
        return _unknown(state, str(problem.get("code")), str(problem.get("detail") or ""))
    # 2. the room
    version = (room or {}).get("version") if isinstance(room, dict) else None
    if not isinstance(version, dict):
        return _unknown(state, "room_unavailable", "the scene's place has no Bible room with a layout version")
    # 3. size and angle
    size, angle = camera.get("size"), camera.get("angle")
    size_class = SIZE_CLASS.get(size)
    if size_class is None:
        return _unknown(state, "size_unknown", f"shot size {size!r}")
    if angle == POV:
        return _unknown(state, "angle_pov", "a point-of-view shot looks from a character, whose facing is not known")
    if angle not in ANGLES:
        return _unknown(state, "angle_unknown", f"camera angle {angle!r}")
    # 4. the target
    toward = camera.get("toward")
    characters = frame.get("characters") or {}
    zones = _zones(version)
    by_id = {o["objectId"]: o for o in _objects(version)}
    target_zone: str | None = None
    target_wall: str | None = None
    target_object: str | None = None
    if not toward:
        return _unknown(state, "target_missing", "the camera faces nothing (no toward)")
    if not isinstance(toward, str):
        return _unknown(state, "target_unrecognised", f"toward {toward!r} is not an ID")
    if toward in characters:
        kind = "character"
        who = characters[toward] or {}
        if not who.get("present"):
            return _unknown(state, "target_not_present", f"{toward} is not present at the first frame")
        target_zone = who.get("zone")
        if not target_zone:
            return _unknown(state, "target_without_zone", f"{toward} has no zone at the first frame")
        if target_zone.startswith(EXTERIOR):
            return _unknown(state, "target_outside_room", f"{toward} is in {target_zone}, outside the room")
    elif toward in zones:
        kind, target_zone = "zone", toward
    elif toward.startswith(OBJECT):
        kind, target_object = "object", toward
        if toward not in by_id:
            return _unknown(state, "object_not_in_layout", f"{toward} is not in layout version "
                                                           f"{(room or {}).get('layoutVersion')}")
        target_wall = by_id[toward].get("against") if by_id[toward].get("against") in WALLS else None
        if target_wall is None:
            return _unknown(state, "object_without_wall", f"{toward} stands against no wall")
    else:
        return _unknown(state, "target_unrecognised", f"toward {toward!r} is no character, zone or object here")
    state["camera"]["targetKind"], state["camera"]["targetZone"] = kind, target_zone
    # 5. A-2: every zone to a wall
    zone_walls: dict[str, str | None] = {}
    for who in frame.get("cast") or []:
        zone = (characters.get(who) or {}).get("zone")
        if not zone:
            return _unknown(state, "cast_without_zone", f"{who} is in the first frame with no zone")
        if zone not in zone_walls:
            wall, problem = _zone_wall(zone, version)
            zone_walls[zone] = wall
            state["audit"]["zoneWalls"] = dict(zone_walls)
            if problem:
                return _unknown(state, problem["code"], problem["detail"])
    if target_zone and target_zone not in zone_walls:
        wall, problem = _zone_wall(target_zone, version)
        zone_walls[target_zone] = wall
        state["audit"]["zoneWalls"] = dict(zone_walls)
        if problem:
            return _unknown(state, problem["code"], problem["detail"])
    if target_zone:
        target_wall = zone_walls[target_zone]
    state["audit"]["zoneWalls"], state["audit"]["targetWall"] = dict(zone_walls), target_wall
    # 6. A-2 strict (instruction 3, P-2): one wall for the whole first frame
    walls = {w for w in zone_walls.values()} | ({target_wall} if target_wall else set())
    if len(walls) != 1 or None in walls:
        parts = [f"{z} -> {w}" for z, w in sorted(zone_walls.items())]
        if target_object:
            parts.append(f"{target_object} -> {target_wall}")
        return _unknown(state, "walls_disagree", "; ".join(parts) or "no wall")
    faced = walls.pop()
    around = _walls_around(faced)
    # 7. visibility (A-1)
    on_faced, behind = _on_wall(version, faced), _on_wall(version, around["behind"])
    sides = [o for w in around["sides"] for o in _on_wall(version, w)]
    anchored = {a for z in zones.values() for a in z.get("anchors") or []}
    wall_less = [o for o in _objects(version) if o.get("against") not in WALLS]
    unplaced = sorted(o["objectId"] for o in wall_less if o["objectId"] not in anchored)
    # F-3 (E3-2.1): an object a zone anchors but no wall holds stands somewhere in the room; it may show, never out
    loose = sorted((o for o in wall_less if o["objectId"] in anchored), key=lambda o: str(o["objectId"]))
    full: list[dict[str, Any]] = []
    may: list[dict[str, Any]] = []
    edge: list[dict[str, Any]] = []
    out: list[dict[str, Any]] = []
    own: list[dict[str, Any]] = []
    if size_class == "close":
        pass  # QA-BG-02: no environment requirement
    elif angle == "top":
        anchors = set((zones.get(target_zone or "") or {}).get("anchors") or []) | ({target_object} if target_object else set())
        full = [o for o in _objects(version) if o["objectId"] in anchors]
        full.sort(key=lambda o: str(o["objectId"]))
        may = [o for o in loose if o not in full]
    elif size_class == "wide":
        full, may, edge, out = on_faced, loose, sides, behind
    else:
        anchors = set((zones.get(target_zone or "") or {}).get("anchors") or []) | ({target_object} if target_object else set())
        own = [o for o in on_faced if o["objectId"] in anchors]
        # F-3 (E3-2.1): every other object on the faced wall may show, however far along it (no coordinates)
        others = [o for o in on_faced if o not in own]
        full, may, out = own, others + sides + loose, behind
    state["status"], state["unknown"] = SOLVED, None
    state["camera"].update({
        "faces": faced, "sizeClass": size_class, "confidence": QUALITATIVE,
        "solvedFrom": (f"toward {toward} in {target_zone} (wall {faced})" if target_zone
                       else f"toward {toward} against wall {faced}") + f"; {size} -> {size_class}"
                      + ("; seen from above" if angle == "top" and size_class != "close" else ""),
    })
    state["walls"] = around
    state["visibility"] = {"full": _ids(full), "mayShow": _ids(may), "edge": _ids(edge), "outOfFrame": _ids(out),
                           "unplaced": unplaced}
    state["asserted"] = {"visible": _ids(o for o in full if _asserted(o)),
                         "outOfFrame": _ids(o for o in out if _asserted(o))}
    named = set(_ids(full + may + edge + out))
    # F-3 (E3-2.1): unplaced objects are named too, so A-3 never asks a name that may be anywhere in the room
    state["labels"] = {o["objectId"]: str(o.get("name") or "").strip() for o in _objects(version)
                       if o["objectId"] in named or o["objectId"] in unplaced}
    state["looks"] = {o["objectId"]: str(o.get("description") or "").strip() for o in _objects(version)
                      if o["objectId"] in named and str(o.get("description") or "").strip()}
    # 8. the reference (E3-D4)
    state["reference"] = covering_view(faced, room, views)
    # 9. screen hints (A-4, P-3)
    state["screen"] = _screen(size_class, angle, on_faced, own, may)
    return state


def covering_view(wall: str, room: dict[str, Any] | None, views: Iterable[dict[str, Any]] | None) -> dict[str, Any]:
    """E3-D4: the approved view facing ``wall`` (the selected master first, then the lowest view ID), or
    ``VIEW_UNVERIFIED`` with the live draft views that face it. A rejected view, or one facing no wall, never counts."""
    facing = [v for v in views or [] if isinstance(v, dict) and bible_views.faces(v) == wall
              and bible_views.state_of(v) != bible_views.REJECTED]
    approved = sorted((v for v in facing if bible_views.state_of(v) == bible_views.APPROVED),
                      key=lambda v: str(v.get("viewId")))
    master = ((room or {}).get("masterSelection") or {}).get("viewId") if isinstance(room, dict) else None
    chosen = next((v for v in approved if master and v.get("viewId") == master), approved[0] if approved else None)
    if chosen:
        return {"status": COVERED, "viewId": chosen.get("viewId"), "draftViewIds": []}
    drafts = sorted(str(v.get("viewId")) for v in facing if bible_views.state_of(v) == bible_views.DRAFT)
    return {"status": VIEW_UNVERIFIED, "viewId": None, "draftViewIds": drafts}


def _screen(size_class: str, angle: str, on_faced: list[dict[str, Any]], own: list[dict[str, Any]],
            may: list[dict[str, Any]]) -> dict[str, str]:
    """A-4: screen sides from the order along the faced wall, only when every object on it is measured or read."""
    if angle == "top" or not on_faced or any(o.get("confidence") not in VERIFIED_CONFIDENCE for o in on_faced):
        return {}
    if size_class == "wide":
        n, out = len(on_faced), {}
        for i, o in enumerate(on_faced):
            p = (i + 0.5) / n
            out[o["objectId"]] = "left" if p < 1 / 3 else "right" if p > 2 / 3 else "center"
        return out
    if size_class == "medium" and own:
        orders = [o["order"] for o in own if isinstance(o.get("order"), int)]
        if not orders:
            return {}
        lo, hi = min(orders), max(orders)
        faced_ids = {o["objectId"] for o in on_faced}
        return {o["objectId"]: ("left" if o["order"] < lo else "right") for o in may
                if o["objectId"] in faced_ids and isinstance(o.get("order"), int) and not lo <= o["order"] <= hi}
    return {}


# --- text and check data ---------------------------------------------------------------------------------------------


def _norm(name: Any) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip().casefold()


def _grouped(ids: Iterable[str], labels: dict[str, str]) -> list[dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for object_id in ids:
        name = labels.get(object_id) or ""
        key = _norm(name)
        if not key:
            continue
        out.setdefault(key, {"name": name.strip(), "objectIds": []})["objectIds"].append(object_id)
    return list(out.values())


def check_targets(state: dict[str, Any] | None) -> dict[str, list[dict[str, Any]]]:
    """The keyframe check's data (E3-D6, A-3): ``{visible, outOfFrame}``, each a list of ``{name, objectIds}`` grouped
    by name for the question text only. An out-of-frame name that also names an object in frame, that may show, at an
    edge, or unplaced (anywhere in the room; F-3, E3-2.1) is never asked. Empty for an unknown or close shot."""
    if not state or state.get("status") != SOLVED:
        return {"visible": [], "outOfFrame": []}
    labels = state.get("labels") or {}
    seen = state.get("visibility") or {}
    shown = {_norm(labels.get(i)) for key in ("full", "mayShow", "edge", "unplaced") for i in seen.get(key) or []}
    asserted = state.get("asserted") or {}
    away = [i for i in asserted.get("outOfFrame") or [] if _norm(labels.get(i)) not in shown]
    return {"visible": _grouped(asserted.get("visible") or [], labels), "outOfFrame": _grouped(away, labels)}


def _listing(items: list[str]) -> str:
    items = [n for n in dict.fromkeys(items) if n]
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return "; ".join(items[:-1]) + f"; and {items[-1]}"


def visible_set_block(state: dict[str, Any] | None) -> str | None:
    """The ``VISIBLE SET`` block for one shot, or None (unknown: the caller keeps today's SET block). It names the room's
    objects only (FRAMING places the cast), each with its look from the layout, so it can stand in for the SET block.
    No ID and no compass word reaches the text; left and right only as A-4 allows, never for an edge (P-3)."""
    if not state or state.get("status") != SOLVED:
        return None
    labels, looks = state.get("labels") or {}, state.get("looks") or {}
    seen = state.get("visibility") or {}
    screen = state.get("screen") or {}
    camera = state.get("camera") or {}
    if camera.get("sizeClass") == "close":
        return "VISIBLE SET (a close shot): no part of the room is required in this frame; do not build the room around it."

    def label(object_id: str, sided: bool = True) -> str:
        text = labels.get(object_id) or ""
        if not text:
            return ""
        look = looks.get(object_id)
        text = f"{text} ({look})" if look else text
        side = screen.get(object_id) if sided else None
        return f"{text}, towards the {side}" if side in ("left", "right") else text

    lines = ["VISIBLE SET (the room as this camera sees it):"]
    if camera.get("angle") == "top":
        shown = _listing([label(i, sided=False) for i in seen.get("full") or []])
        lines.append(f"- Seen from above: {shown}." if shown else "- Seen from above: the floor around the subject.")
    else:
        full = _listing([label(i) for i in seen.get("full") or []])
        if full:
            lines.append(f"- In the picture, against the wall the camera faces: {full}.")
        may = _listing([label(i) for i in seen.get("mayShow") or []])
        if may:
            lines.append(f"- May also show: {may}.")
        edge = _listing([label(i, sided=False) for i in seen.get("edge") or []])
        if edge:
            lines.append(f"- At the picture's edges, the side walls may show: {edge}.")
    away = _listing([g["name"] for g in check_targets(state)["outOfFrame"]])
    if away:
        lines.append(f"- Behind the camera, so not in this picture: {away}.")
    return "\n".join(lines) if len(lines) > 1 else None


# --- the keyframe check's questions (E3-2) ---------------------------------------------------------------------------

KIND_VISIBLE, KIND_OUT_OF_FRAME = "layout_visible", "layout_out_of_frame"  # Q-3: new kinds, calibrated on their own
CHECK_KINDS = (KIND_VISIBLE, KIND_OUT_OF_FRAME)
FINDING_CODES = {KIND_VISIBLE: "VISIBLE_SET_MISSING", KIND_OUT_OF_FRAME: "PLACE_LAYOUT_BROKEN"}  # design §4.8, §15.2
SOFT = "soft"  # Q-2: rc3_visual_qa.SOFT; a soft finding never anchors, escalates or redraws
MAX_QUESTIONS = 6  # Q-5: per kind and frame, in wall order
# F-5 (E3-2.1): matched in full, never in part; R-2 (E3-2.2): at most nine digits, so int() never sees an oversized number
_QUESTION_ID = re.compile(r"q([1-9][0-9]{0,8})")
_OBJECT_ID_FORM = re.compile(r"obj_[a-z0-9_]{1,80}")  # the Bible's object IDs (rc3_bible_layout), matched in full
VISIBILITY_LISTS = ("full", "mayShow", "edge", "outOfFrame", "unplaced")  # F-1: each must be present and valid
LABELLED_LISTS = ("full", "mayShow", "edge", "outOfFrame")  # F-1: each ID needs a non-empty string label
APPROVED_ROOM = "approved"  # F-2: E3-D6 asks only about an approved room
_MAX_DEPTH = 32


def _json_like(value: Any, depth: int = 0) -> bool:
    """F-1 (E3-2.1): plain JSON data only (string keys; str, int, float, bool, None, list, dict), at most 32 levels
    deep. Anything else is malformed: it is never compared, copied or read, so no malformed input raises.
    K-1 (E3-2.3): types are tested by identity only, never with ``==`` or ``in``, so no ``__eq__`` (of a value or of
    its metaclass) is ever called; subclasses of the plain types are refused."""
    if depth > _MAX_DEPTH:
        return False
    kind = type(value)
    if value is None or kind is str or kind is int or kind is float or kind is bool:
        return True
    if kind is list:
        return all(_json_like(v, depth + 1) for v in value)
    if kind is dict:
        return all(type(k) is str and _json_like(v, depth + 1) for k, v in value.items())
    return False


def _id_list(value: Any) -> list[str] | None:
    """A list of distinct, well-formed object IDs, or None (malformed). A missing list is malformed, never empty.
    R-2 (E3-2.2): every element's type and form is checked first, so nothing else is ever converted or hashed."""
    if type(value) is not list or not all(type(i) is str and _OBJECT_ID_FORM.fullmatch(i) for i in value):
        return None
    return list(value) if len(set(value)) == len(value) else None


def _questionable(state: Any) -> bool:
    """Owner term 4, F-1/F-2 (E3-2.1) and R-1/R-2 (E3-2.2): only a solved, well-formed, unambiguous state of an
    approved room is asked about; anything else (missing, malformed, unknown, ambiguous) fails closed, without raising.
    The labels name exactly the objects of the five visibility lists: a missing label (one the A-3 check would need)
    and an orphan label (an object dropped from its list) are both ambiguous."""
    if type(state) is not dict or not _json_like(state):
        return False
    if state.get("schema") != SCHEMA or state.get("status") != SOLVED or state.get("unknown") is not None:
        return False
    camera, room, seen, asserted, labels = (state.get(k) for k in ("camera", "room", "visibility", "asserted",
                                                                   "labels"))
    if not all(type(x) is dict for x in (camera, room, seen, asserted, labels)):
        return False
    if room.get("approval") != APPROVED_ROOM:
        return False
    if camera.get("faces") not in WALLS or camera.get("sizeClass") not in ("wide", "medium"):
        return False
    lists = {key: _id_list(seen.get(key)) for key in VISIBILITY_LISTS}
    if any(ids is None for ids in lists.values()):
        return False
    every = [i for ids in lists.values() for i in ids]
    if len(set(every)) != len(every):
        return False  # one object in two visibility lists is ambiguous
    visible, away = _id_list(asserted.get("visible")), _id_list(asserted.get("outOfFrame"))
    if visible is None or away is None:
        return False
    both = visible + away
    if not (set(visible) <= set(lists["full"]) and set(away) <= set(lists["outOfFrame"])
            and len(set(both)) == len(both)):
        return False
    if set(labels) != set(every) or not all(type(labels[i]) is str for i in every):
        return False  # R-1: no missing label, no orphan label, every label a string
    return all(_norm(labels[i]) for key in LABELLED_LISTS for i in lists[key])  # unplaced names may be empty


def _question(kind: str, group: dict[str, Any]) -> dict[str, Any]:
    name = re.sub(r"\s+", " ", str(group["name"])).strip()
    if kind == KIND_VISIBLE:
        expect, correction = "yes", f"redraw with the {name} against the wall the camera faces, as the set describes it"
    else:
        expect, correction = "no", f"redraw without the {name}: it is behind the camera in this shot"
    return {"kind": kind, "severity": SOFT, "question": f"Does the picture show the {name}?", "expect": expect,
            "correction": correction, "objectIds": list(group["objectIds"])}


def camera_questions(state: Any) -> list[dict[str, Any]]:
    """The camera's questions for one keyframe, unnumbered, in ``rc3_visual_qa``'s item shape plus ``objectIds``
    (every ID that shares the name). From ``check_targets`` (E3-D6, A-3); none for an unknown, close, invalid or
    ambiguous state."""
    if not _questionable(state):
        return []
    targets = check_targets(state)  # A-3: an out-of-frame name that also shows is already left out
    return ([_question(KIND_VISIBLE, g) for g in targets["visible"][:MAX_QUESTIONS]]
            + [_question(KIND_OUT_OF_FRAME, g) for g in targets["outOfFrame"][:MAX_QUESTIONS]])


def with_camera_questions(checklist: list[dict[str, Any]] | None, state: Any) -> list[dict[str, Any]] | None:
    """Q-1: ``checklist`` (``rc3_visual_qa.keyframe_checklist``'s, never changed) followed by the camera's questions,
    numbered after the last ``q<n>``. The result is a new list sharing nothing with its inputs. Fail closed, never
    raising (F-1, F-4, F-5; E3-2.1):

    - ``None`` stays ``None``, and an empty checklist stays empty: a camera question never creates a check (F-4);
    - a checklist that already holds a camera question gets none (idempotent; the cap holds) (F-5);
    - a checklist whose IDs are not unique, fully matched ``q<n>`` gets none (F-5);
    - a checklist that is not plain JSON data is returned as given, with nothing added (it cannot be copied safely)."""
    if checklist is None:
        return None
    if not _json_like(checklist):
        return checklist
    out = copy.deepcopy(checklist)
    if type(checklist) is not list or not checklist or any(type(item) is not dict for item in checklist):
        return out
    if any(item.get("kind") in CHECK_KINDS for item in checklist):
        return out
    numbers = []
    for item in checklist:
        match = _QUESTION_ID.fullmatch(item["id"]) if type(item.get("id")) is str else None
        if match is None:
            return out
        numbers.append(int(match.group(1)))
    if len(set(numbers)) != len(numbers):
        return out
    start = max(numbers, default=0) + 1
    return out + [{"id": f"q{start + i}", **item} for i, item in enumerate(camera_questions(state))]
