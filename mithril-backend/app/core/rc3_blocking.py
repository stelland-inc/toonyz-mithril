"""Step 4 actor blocking: where every actor is, shot by shot, and what does not add up (ACTOR_STAGING_BLOCKING_AUDIT.md).

The staging engine already computes the scene's physical state (``rc3_scene_graph.walk``, or the verified v2 walk of a
stamped graph). Nothing showed it: the page lists staging's raw events, and nothing checked what staging wrote about the
*picture* (who is in frame, which side, what the camera faces) against that state. On the v4 path not even v1's own frame
checks run (owner decision C7a-3). This module reads the computed state and gives:

- ``plan``: per scene its layout (zones, openings, walls when the Background Bible has them), every actor's start
  position, and per shot each actor's place, posture, facing, held items, view to the camera, what changed and why, who
  stands where relative to whom, and the state at the end of the shot;
- ``findings``: what the state and the framing disagree on, and what is simply not known.

**Advice only.** No finding blocks anything, changes a reply, asks for a repair or reaches an image or video prompt.

**Nothing is invented.** Positions are zones and openings, never metres. A camera has no position in staging's data, only
what it faces, so a *view* (front, back) is given only where it follows from what the camera and the actor face; else it
is ``unknown``. A missing zone, facing or wall is a gap that is listed, never filled in. A judgement that needs a fact the
data does not have is not made.

**The engine decides what happened.** Every event is read from the engine's state before and after it (the same walk, cut
after that event), so a change the engine refused never counts as a step, a door that opened or a reason.

Pure: no I/O, no settings, no provider. One scene that cannot be read, or is malformed, never hides the others.
"""

from __future__ import annotations

import itertools
import logging
import re
from typing import Any

from app.core import rc3_scene_graph as sg
from app.runtime.errors import STATE_UNAVAILABLE  # the one definition of the code (P4-C-0)

logger = logging.getLogger(__name__)

VERSION = 1

OK, UNAVAILABLE, FAILED = "ok", STATE_UNAVAILABLE, "failed"

# --- finding codes -------------------------------------------------------------------------------------------------
SCENE_NOT_STAGED, SHOT_NOT_STAGED = "SCENE_NOT_STAGED", "SHOT_NOT_STAGED"
ACTOR_NOT_STAGED, POSITION_UNKNOWN, FACING_UNKNOWN = "ACTOR_NOT_STAGED", "POSITION_UNKNOWN", "FACING_UNKNOWN"
MOVES_WHILE_SEATED, SEAT_UNKNOWN = "MOVES_WHILE_SEATED", "SEAT_UNKNOWN"
ENTERS_AWAY_FROM_DOOR, EXITS_AWAY_FROM_DOOR, DOOR_CLOSED = "ENTERS_AWAY_FROM_DOOR", "EXITS_AWAY_FROM_DOOR", "DOOR_CLOSED"
CONTACT_FROM_AFAR = "CONTACT_FROM_AFAR"
IN_FRAME_ABSENT, IN_FRAME_UNKNOWN, BEHIND_CLOSED_DOOR = "IN_FRAME_ABSENT", "IN_FRAME_UNKNOWN", "BEHIND_CLOSED_DOOR"
CAMERA_TARGET_ABSENT, CAMERA_TARGET_OFF = "CAMERA_TARGET_ABSENT", "CAMERA_TARGET_NOT_IN_FRAME"
ACTOR_OFF_SCREEN = "ACTOR_OFF_SCREEN"
AXIS_CROSSED, SINGLE_SIDE_FLIPPED = "AXIS_CROSSED", "SINGLE_SIDE_FLIPPED"
CONTINUOUS_SIDE_JUMP, CONTINUOUS_SETUP_CHANGED = "CONTINUOUS_SIDE_JUMP", "CONTINUOUS_SETUP_CHANGED"
REACTION_MISSING, REACTION_OFF_SCREEN, FACE_HIDDEN = "REACTION_MISSING", "REACTION_OFF_SCREEN", "FACE_HIDDEN"
GAZE_TARGET_ABSENT, FACE_NOT_STAGED = "GAZE_TARGET_ABSENT", "FACE_NOT_STAGED"
FACING_LEFT_BEHIND = "FACING_LEFT_BEHIND"
ITEM_NOT_STAGED, SCENE_START_CHANGED = "ITEM_NOT_STAGED", "SCENE_START_CHANGED"

# Every code and the group the page shows it under.
GROUPS: dict[str, tuple[str, ...]] = {
    "position": (SCENE_NOT_STAGED, SHOT_NOT_STAGED, ACTOR_NOT_STAGED, POSITION_UNKNOWN, FACING_UNKNOWN, ITEM_NOT_STAGED,
                 SEAT_UNKNOWN),
    "movement": (MOVES_WHILE_SEATED, ENTERS_AWAY_FROM_DOOR, EXITS_AWAY_FROM_DOOR, DOOR_CLOSED, CONTACT_FROM_AFAR,
                 SCENE_START_CHANGED),
    "camera": (IN_FRAME_ABSENT, IN_FRAME_UNKNOWN, BEHIND_CLOSED_DOOR, CAMERA_TARGET_ABSENT, CAMERA_TARGET_OFF,
               ACTOR_OFF_SCREEN, FACE_NOT_STAGED),
    "screen": (AXIS_CROSSED, SINGLE_SIDE_FLIPPED, CONTINUOUS_SIDE_JUMP, CONTINUOUS_SETUP_CHANGED),
    "acting": (REACTION_MISSING, REACTION_OFF_SCREEN, FACE_HIDDEN, GAZE_TARGET_ABSENT, FACING_LEFT_BEHIND),
}
CODES: tuple[str, ...] = tuple(code for codes in GROUPS.values() for code in codes)
GROUP_OF = {code: group for group, codes in GROUPS.items() for code in codes}

# --- vocabulary ----------------------------------------------------------------------------------------------------
_ARRIVE = frozenset({"enter", "appear"})
_TRAVEL = frozenset({"move", "cross", "exit"})
_CONTACT = frozenset({"hug", "push", "hand_over"})
# Postures a person cannot walk in. Kneeling and fallen can crawl, so they are not judged.
_SEATED = frozenset({"sitting", "lying"})
_SEAT_KIND = {"sitting": "sitting_on", "lying": "lying_on"}
_KINDS = {
    **dict.fromkeys(("enter", "appear"), "enter"), **dict.fromkeys(("exit", "disappear"), "exit"),
    **dict.fromkeys(("move", "cross"), "move"), "turn": "turn", "reblock": "reblock",
    **dict.fromkeys(("sit", "stand", "lie", "fall", "kneel"), "posture"), **dict.fromkeys(("pick_up", "put_down", "hand_over"), "item"),
    **dict.fromkeys(("open", "close", "block", "unblock"), "door"), **dict.fromkeys(("hug", "push"), "contact"),
}
# Camera moves that can carry the camera across the line between two people. A push-in, pull-back or tilt cannot.
_ORBITS = frozenset({"track", "pan", "handheld"})
# A cut that tells the viewer where they are again: the sides start afresh.
_REORIENTS = frozenset({"establishing", "time_skip", "scene_change", "dream_exit", "dream_enter"})
_RANK = {"left": 0, "center": 1, "right": 2}
_NEAR = {"fore": 0, "mid": 1, "back": 2}
# A facing in words settles a view only when it says exactly that, and nothing else ("camera left" does not).
_AWAY = re.compile(r"(?:with\s+)?(?:(?:his|her|their|the)\s+)?back\s+(?:turned\s+)?to\s+(?:the\s+)?(?:camera|lens|viewer)"
                   r"|(?:(?:turned|facing|looking)\s+)?(?:directly\s+)?away\s+from\s+(?:the\s+)?(?:camera|lens|viewer)|카메라를\s*등(?:지고|진\s*채|짐)?", re.IGNORECASE)
_TO_CAMERA = re.compile(r"(?:(?:straight\s+)?(?:to|toward|towards|at|into|facing)\s+)?(?:the\s+)?(?:camera|lens|viewer)"
                        r"|카메라(?:를\s*(?:봄|향함|바라봄)|\s*(?:쪽|정면))?", re.IGNORECASE)
# The people a shot needs to be seen acting.
_REACTING = frozenset({"reactor", "listener", "witness"})
# A performance this strong is meant to be seen.
_STRONG = 3
# A body left turned away is named from this many shots on: one shot may be a glance.
_LEFT_BEHIND_SHOTS = 2
_COMPASS = frozenset({"N", "E", "S", "W"})

VIEW_FRONT, VIEW_BACK, VIEW_SIDE, VIEW_UNKNOWN = "front", "back", "side", "unknown"


def _finding(code: str, scene: Any, shot: Any = None, *, entity: Any = None, **detail: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"code": code, "group": GROUP_OF[code], "sceneId": scene, "shotId": shot, "entity": entity}
    known = {k: v for k, v in detail.items() if v is not None}
    if known:
        out["detail"] = known
    return out


def _words(entity_id: Any) -> str:
    """An ID as words (``obj_air_conditioner`` -> ``air conditioner``): shown only where no name is known."""
    return re.sub(r"_+", " ", re.sub(r"^(ext_z|ext|obj|z|op|o)_", "", str(entity_id))).strip()


def _dicts(value: Any) -> list[dict[str, Any]]:
    """The objects of a stored list; anything else in it is left out."""
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _mapping(value: Any) -> dict[Any, Any]:
    return value if isinstance(value, dict) else {}


def _id(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _ids(value: Any) -> list[str]:
    return [x for x in value if _id(x)] if isinstance(value, list) else []


# --- the scene's geometry ------------------------------------------------------------------------------------------


class _Geo:
    """A scene's zones, spaces and openings: the stamped room's geometry, or staging's own geography for a scene with no
    Bible room (``roomless``: which zones share one room is then not known, except across a named opening)."""

    def __init__(self, graph: dict[str, Any], room: dict[str, Any] | None):
        scene = sg._scene(graph)
        reader = _mapping(_mapping(graph.get("stamp")).get("reader")) if sg._stamped(graph) else {}
        geo = _mapping(reader.get("geo"))
        self.roomless = bool(geo.get("roomless", True))
        self.room_id = geo.get("roomId")
        self.zones: dict[str, dict[str, Any]] = {}
        for zid, z in _mapping(geo.get("zones")).items():
            self.zones[zid] = {"id": zid, "label": (z or {}).get("label") or _words(zid),
                               "boundary": bool((z or {}).get("boundary")), "anchors": list((z or {}).get("anchors") or []),
                               "outside": False}
        for sid, space in _mapping(geo.get("spaces")).items():
            self.zones[sid] = {"id": sid, "label": (space or {}).get("label") or _words(sid), "boundary": False,
                               "anchors": [], "outside": True}
        self.spaces = set(_mapping(geo.get("spaces")))
        self.openings: dict[str, dict[str, Any]] = {}
        for oid, o in _mapping(geo.get("openings")).items():
            self.openings[oid] = {"id": oid, "label": (o or {}).get("name") or _words(oid),
                                  "between": [x for x in (o or {}).get("between") or [] if x]}
        if not geo:  # an unstamped graph: staging's own geography is all there is
            for zid, z in sg._zones(scene).items():
                self.zones[zid] = {"id": zid, "label": z.get("description") or _words(zid), "boundary": False,
                                   "anchors": [], "outside": False}
            for oid, o in sg._openings(scene).items():
                self.openings[oid] = {"id": oid, "label": o.get("description") or _words(oid),
                                      "between": [x for x in o.get("between") or [] if x]}
        self.aliases = dict(_mapping(geo.get("aliases")))
        self.labels = dict(_mapping(geo.get("labels")))
        self.same_room = bool(self.room_id) and _mapping(room).get("roomId") == self.room_id
        self.objects: dict[str, dict[str, Any]] = {}
        self.layout_version = _mapping(room).get("layoutVersion") if self.same_room else None
        if self.same_room:
            version = _mapping(_mapping(room).get("version"))
            for o in _dicts(version.get("objects")):
                if o.get("objectId"):
                    self.objects[o["objectId"]] = {
                        "id": o["objectId"], "label": o.get("name") or _words(o["objectId"]),
                        "wall": o.get("against") if o.get("against") in _COMPASS else None,
                        "order": o.get("order") if isinstance(o.get("order"), int) else None}
            for z in _dicts(version.get("zones")):
                if z.get("zoneId") in self.zones:
                    against = {self.objects[a]["wall"] for a in z.get("anchors") or [] if a in self.objects} - {None}
                    stated = z.get("wall") if z.get("wall") in _COMPASS else None
                    self.zones[z["zoneId"]]["wall"] = stated or (next(iter(against)) if len(against) == 1 else None)

    def resolve(self, value: Any) -> str | None:
        """A zone or space of this scene by ID, alias or exact label, as the engine reads it; else None."""
        if value in self.zones:
            return value
        if value in self.aliases:
            return self.aliases[value]
        return self.labels.get(str(value).strip()) if value is not None else None

    def opening(self, value: Any) -> str | None:
        """An opening by ID or, as the engine reads it, by its name."""
        if value in self.openings:
            return value
        name = str(value or "").strip().lower()
        return next((oid for oid, o in self.openings.items() if name and str(o["label"]).strip().lower() == name), None)

    def space(self, zone: Any) -> str | None:
        """The space a zone is in: ``room``, or an outside space's own ID. None when not known: a roomless scene has no
        model of which zones share a room, and another room's zone is not this room's."""
        if self.roomless or zone not in self.zones:
            return None
        return zone if zone in self.spaces else "room"

    def joining(self, a: Any, b: Any) -> str | None:
        """The opening between two zones, or between the spaces they are in."""
        if a is None or b is None:
            return None
        for oid, o in self.openings.items():
            if {a, b} <= set(o["between"]):
                return oid
        if self.space(a) is None or self.space(b) is None or self.space(a) == self.space(b):
            return None
        return next((oid for oid, o in self.openings.items()
                     if {self.space(a), self.space(b)} == {self.space(x) for x in o["between"]}), None)

    def doors_at(self, zone: Any) -> list[str]:
        return [oid for oid, o in self.openings.items() if zone in o["between"]]

    def wall(self, zone: Any) -> str | None:
        return (self.zones.get(zone) or {}).get("wall")

    def anchored(self, object_id: Any) -> str | None:
        """The zone an object stands in, when exactly one zone names it."""
        zones = [zid for zid, z in self.zones.items() if object_id in z["anchors"]]
        return zones[0] if len(zones) == 1 else None


def _open(state: dict[str, Any], oid: Any) -> bool:
    """Whether someone or something behind the opening can be seen or touched through it."""
    return _mapping(state.get("openings")).get(oid, "closed") in ("open", "ajar")


def _apart(geo: _Geo, state: dict[str, Any], a: Any, b: Any) -> str:
    """How far apart two zones are, in the only terms the data has: ``same_area``, ``same_room``, ``across_opening``
    (through an open one), ``behind_closed`` or ``unknown``."""
    if a is None or b is None:
        return "unknown"
    if a == b:
        return "same_area"
    if geo.space(a) is not None and geo.space(a) == geo.space(b):
        return "same_room"
    oid = geo.joining(a, b)
    if oid is None:
        return "unknown"
    return "across_opening" if _open(state, oid) else "behind_closed"


# --- the engine's states, event by event -------------------------------------------------------------------------------


def _held_back(entry: dict[str, Any]) -> dict[tuple[Any, Any], bool]:
    """``{(shot, event index): waiting}`` for the events the v2 engine did not apply: ``waiting`` for the owner's answer,
    or declined by it."""
    out: dict[tuple[Any, Any], bool] = {}
    for item in _dicts(_mapping(entry.get("stateValidation")).get("reviewItems")):
        if item.get("kind") != "event":
            continue
        accepted = _mapping(item.get("answer")).get("answer") == "accept_staged"
        if item.get("open") or not accepted:
            out[(item.get("shot"), item.get("eventIndex"))] = bool(item.get("open"))
    return out


class _Step:
    """One event with the engine's state before and after it, whether it happened, and whether it belongs to the cut."""

    __slots__ = ("index", "event", "before", "after", "applied", "waiting", "at_cut")

    def __init__(self, index: int, event: dict[str, Any], before: dict[str, Any], after: dict[str, Any], applied: bool,
                 waiting: bool, at_cut: bool):
        self.index, self.event, self.before, self.after = index, event, before, after
        self.applied, self.waiting, self.at_cut = applied, waiting, at_cut


def _engine(graph: dict[str, Any]) -> tuple[Any, Any]:
    """``(initial_state, walk)`` of the engine that owns this graph: v1's, or for a stamped graph the v2 engine's own two
    readers, the same functions a process has when ``rc3_state_v2_readers_enabled`` is on. Asked directly, so the plan of a
    stamped scene does not depend on that setting (owner decision of 2026-11-25: the plan is available in every environment
    with nothing to configure). Nothing is registered, so that setting still decides everything else it decided before, and
    a stamp this engine cannot read still fails closed. The engine loads here, only for a stamped graph."""
    if not sg._stamped(graph):
        return sg.initial_state, sg.walk
    from app.core import rc3_state_v2 as v2

    return v2.initial_state_reader, v2.walk_v2


class _Walked:
    """A scene's shots with their start state, end state and steps. Only the graph's own engine is asked (``_engine``), on
    the scene cut after a shot or an event: a stamped graph is always read by the v2 engine, and the end of a shot is never
    the next shot's first frame, which already holds its cut-time changes (Q-B2-3)."""

    def __init__(self, graph: dict[str, Any], entry: dict[str, Any]):
        scene = sg._scene(graph)
        self.graph, self.stamped = graph, sg._stamped(graph)
        self.shots = _dicts(scene.get("shots"))
        initial_state, self._engine_walk = _engine(graph)
        self.opening = initial_state(graph)
        held = _held_back(entry)
        states, _violations = self._walk(len(self.shots))
        self.starts = states[:len(self.shots)]
        self.final = states[-1]
        self.ends: list[dict[str, Any]] = []
        self.steps: list[list[_Step]] = []
        for i, shot in enumerate(self.shots):
            events = _dicts(shot.get("events"))
            before = self.ends[i - 1] if i else self.opening
            mistakes = len(self._walk(i)[1]) if events and not self.stamped else 0
            cut = len(list(itertools.takewhile(lambda e: e.get("verb") in ("reblock", "change_outfit") or e.get("at_cut") is True, events))) if self.stamped else 0
            steps: list[_Step] = []
            for k, event in enumerate(events):
                found = self._walk(i, events[:k + 1])
                after = found[0][-1]
                if not steps:
                    before = before if cut else self.starts[i]
                elif k == cut:
                    before = self.starts[i]  # the first frame, after the cut's own changes
                if self.stamped:
                    applied = (shot.get("shot_id"), k) not in held
                else:
                    refused, mistakes = len(found[1]) > mistakes, len(found[1])
                    applied = not refused or after != before
                steps.append(_Step(k, event, before, after, applied, held.get((shot.get("shot_id"), k), False), k < cut))
                before = after
            self.steps.append(steps)
            self.ends.append(steps[-1].after if steps else self._walk(i + 1)[0][-1])

    def _walk(self, shots: int, events: list[dict[str, Any]] | None = None) -> tuple[list[dict[str, Any]], list[Any]]:
        """The walk of the first ``shots`` shots, and of the next one cut after ``events``."""
        kept = self.shots[:shots]
        if events is not None:
            kept = [*kept, {**self.shots[shots], "events": events}]
        return self._engine_walk({**self.graph, "scene": {**sg._scene(self.graph), "shots": kept}})

    def happened(self, i: int) -> list[_Step]:
        return [s for s in self.steps[i] if s.applied]

    def opened(self, i: int, oid: Any) -> bool:
        """Whether an opening is open or ajar at any point of the shot."""
        return _open(self.starts[i], oid) or any(_open(s.after, oid) for s in self.steps[i])

    def here(self, i: int, cid: Any) -> bool:
        """Whether someone is in the scene at any point of the shot."""
        states = [self.starts[i], *(s.after for s in self.steps[i])]
        return any(_mapping(s["characters"].get(cid)).get("present") for s in states)


# --- one shot --------------------------------------------------------------------------------------------------------


def _held(state: dict[str, Any], cid: str) -> list[dict[str, Any]]:
    character = _mapping(state["characters"].get(cid))
    carries = {c.get("prop_id"): c.get("carry") for c in _dicts(character.get("carrying"))}
    return [{"id": pid, "label": _mapping(_mapping(state.get("props")).get(pid)).get("description") or _words(pid),
             "carry": carries.get(pid) or "hand"} for pid in character.get("holding") or []]


def _frame(shot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {x["entity_id"]: x for x in _dicts(shot.get("in_frame")) if x.get("entity_id")}


def _shown(frame: dict[str, dict[str, Any]], state: dict[str, Any]) -> list[str]:
    """The people staging lists in the frame who are there when the shot starts."""
    return [cid for cid in frame if _mapping(state["characters"].get(cid)).get("present")]


def _side(geo: _Geo, state: dict[str, Any], cid: str) -> Any:
    zone = state["characters"][cid].get("zone")
    return geo.space(zone) or zone


def _camera_side(geo: _Geo, frame: dict[str, dict[str, Any]], state: dict[str, Any]) -> Any:
    """The space the camera is in, only when the people in the foreground settle it: it is on their side of any door."""
    sides = {_side(geo, state, cid) for cid in _shown(frame, state) if _NEAR.get(frame[cid].get("depth")) == 0}
    return next(iter(sides)) if len(sides) == 1 else None


def _behind(geo: _Geo, frame: dict[str, dict[str, Any]], state: dict[str, Any], cid: str) -> str | None:
    """The closed opening an actor in the frame stands behind when the shot starts, seen from the camera's side."""
    near = _camera_side(geo, frame, state)
    if near is None or cid not in _shown(frame, state) or _side(geo, state, cid) == near:
        return None
    for other in _shown(frame, state):
        a, b = state["characters"][other].get("zone"), state["characters"][cid].get("zone")
        if _side(geo, state, other) == near and _apart(geo, state, a, b) == "behind_closed":
            return geo.joining(a, b)
    return None


def _view(geo: _Geo, item: dict[str, Any], character: dict[str, Any], shot: dict[str, Any],
          frame: dict[str, dict[str, Any]], state: dict[str, Any]) -> str:
    """Which side of an actor the camera sees, only where the data settles it.

    ``back``: the camera faces what the actor faces and the actor stands between the two: nearer than the person both
    face, in the foreground before the area both face, or on the camera's side of the opening both face.
    ``front``: the actor faces the camera, or faces back over a nearer actor the camera is aimed at, or stands beyond the
    doorway the camera looks through, facing it.
    ``side``: two actors at the same depth, the camera on one, the other facing that one.
    Otherwise ``unknown``: the camera has no position in the data, only what it faces."""
    camera = _mapping(shot.get("camera"))
    facing = str(character.get("facing") or "").strip()
    if camera.get("angle") == "pov":
        return VIEW_UNKNOWN
    if _AWAY.fullmatch(facing):
        return VIEW_BACK
    if _TO_CAMERA.fullmatch(facing):
        return VIEW_FRONT
    toward, who = camera.get("toward"), item.get("entity_id")
    if not toward or not facing or toward == who or facing != toward:
        return VIEW_UNKNOWN
    depth = _NEAR.get(item.get("depth"))
    target = state["characters"].get(toward)
    if target is not None:
        far = _NEAR.get(_mapping(frame.get(toward)).get("depth"))
        if not target.get("present") or depth is None or far is None:
            return VIEW_UNKNOWN
        return VIEW_BACK if depth < far else VIEW_SIDE if depth == far else VIEW_FRONT
    if toward not in geo.openings:
        # An area they are not in: only someone in the foreground is surely before it. Their own area, or a thing that
        # may be in their hands, settles nothing.
        away = toward in geo.zones and character.get("zone") not in (None, toward)
        return VIEW_BACK if away and depth == 0 else VIEW_UNKNOWN
    near = _camera_side(geo, frame, state)
    if near is None and not _open(state, toward):
        # Through a closed door the camera can show one side only.
        sides = {_side(geo, state, cid) for cid in _shown(frame, state)}
        near = next(iter(sides)) if len(sides) == 1 else None
    if near is None or who not in _shown(frame, state):
        return VIEW_UNKNOWN
    if _side(geo, state, who) == near:
        return VIEW_BACK
    return VIEW_FRONT if _open(state, toward) else VIEW_UNKNOWN


def _faces(geo: _Geo, state: dict[str, Any], cid: str, other: str) -> bool:
    """Whether an actor's body faces another: the person, the opening between the two of them (or the one the other stands
    at), or the other's area (or something standing in it), when that is not their own."""
    c, o = state["characters"][cid], state["characters"][other]
    facing, mine, theirs = c.get("facing"), c.get("zone"), o.get("zone")
    if not facing:
        return False
    if facing == other:
        return True
    if theirs is None or mine is None or mine == theirs:
        return False
    if facing in geo.openings and (geo.joining(mine, theirs) == facing or theirs in geo.openings[facing]["between"]):
        return True
    return geo.resolve(facing) == theirs or facing in (geo.zones.get(theirs) or {}).get("anchors", [])


def _relations(geo: _Geo, state: dict[str, Any], present: list[str]) -> list[dict[str, Any]]:
    """Every pair of present actors: how far apart, and who faces whom (``_faces``)."""
    out = []
    for i, a in enumerate(present):
        for b in present[i + 1:]:
            ca, cb = state["characters"][a], state["characters"][b]
            touching = any(_mapping(c.get("interaction")).get("with") == other
                           and _mapping(c.get("interaction")).get("kind") in ("hugging", "holding_hands")
                           for c, other in ((ca, b), (cb, a)))
            one, two = _faces(geo, state, a, b), _faces(geo, state, b, a)
            out.append({"a": a, "b": b, "distance": "contact" if touching else _apart(geo, state, ca.get("zone"), cb.get("zone")),
                        "facing": "each_other" if one and two else "a_to_b" if one else "b_to_a" if two else "neither"})
    return out


def _sit(seats: dict[Any, Any], step: _Step) -> None:
    """Follow what people sit or lie on: the state keeps the posture and drops the target of a ``sit`` or ``lie``. Someone
    who then stands, walks, leaves or is placed elsewhere has left it."""
    event, actor = step.event, step.event.get("actor")
    if event.get("verb") in ("sit", "lie") and event.get("target"):
        seats[actor] = event["target"]
        return
    if event.get("verb") in ("sit", "lie"):
        seats.pop(actor, None)
    for cid, after in step.after["characters"].items():
        was = _mapping(step.before["characters"].get(cid))
        if any(was.get(k) != after.get(k) for k in ("present", "zone", "posture")):
            seats.pop(cid, None)


def _actor(geo: _Geo, state: dict[str, Any], cid: str, frame: dict[str, dict[str, Any]], shot: dict[str, Any],
           arriving: bool, seats: dict[Any, Any]) -> dict[str, Any]:
    c = state["characters"][cid]
    item = frame.get(cid)
    interaction = _mapping(c.get("interaction")) or None
    if interaction is None and seats.get(cid) and c.get("posture") in _SEAT_KIND:
        interaction = {"kind": _SEAT_KIND[c["posture"]], "with": seats[cid]}
    return {
        "id": cid, "present": bool(c.get("present")), "zone": c.get("zone"), "posture": c.get("posture") or None,
        "movement": c.get("movement") or None, "facing": c.get("facing") or None,
        "doing": {"kind": interaction.get("kind"), "with": interaction.get("with")} if interaction else None,
        "holding": _held(state, cid), "inFrame": item is not None, "arriving": arriving and not c.get("present"),
        "screen": (item or {}).get("screen"), "depth": (item or {}).get("depth"),
        # In the frame by the plan, but behind a closed door when the shot starts: not in its first picture.
        "behind": _behind(geo, frame, state, cid) if item is not None else None,
        "view": _view(geo, item, c, shot, frame, state) if item is not None and c.get("present") else None,
    }


def _beats_by_ref(scene: dict[str, Any]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for beat in _dicts(scene.get("beats")):
        for ref in beat.get("source_refs") or []:
            out.setdefault(ref, []).append(beat.get("beat_id"))
    return out


def _zone(state: dict[str, Any], cid: Any) -> Any:
    c = _mapping(state["characters"].get(cid))
    return c.get("zone") if c.get("present") else None


def _asked(geo: _Geo, event: dict[str, Any], here: Any) -> str | None:
    """Where a step that did not happen would have led: its zone, or the other side of the opening it goes through."""
    to = geo.resolve(event.get("to"))
    if to is None and event.get("verb") == "cross":
        between = (geo.openings.get(geo.opening(event.get("target"))) or {}).get("between") or []
        to = next((z for z in between if z != here), None) if here in between else None
    return to


def _changes(geo: _Geo, steps: list[_Step], beats: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Each event of the shot as who, what, from where, to where, with what, and the script beats it comes from. Where
    someone came from and went is the engine's; a change that did not happen says where it would have led."""
    out = []
    for step in steps:
        event = step.event
        verb, actor = event.get("verb"), event.get("actor")
        kind = _KINDS.get(verb, "other")
        change: dict[str, Any] = {
            "kind": kind, "verb": verb, "actor": actor, "target": event.get("target"), "from": None, "to": None,
            "applied": step.applied, "waiting": step.waiting, "atCut": step.at_cut,
            "beats": list(dict.fromkeys(b for ref in event.get("source_refs") or [] for b in beats.get(ref, []))),
        }
        if event.get("salience"):
            change["salience"] = event["salience"]
        if kind == "reblock":
            change["reason"] = event.get("reason")
            change["moves"] = [
                {"id": i.get("entity_id"), "from": _zone(step.before, i.get("entity_id")),
                 "to": (_zone(step.after, i.get("entity_id")) if step.applied
                        else geo.resolve(i.get("zone")) or _zone(step.before, i.get("entity_id"))),
                 "posture": i.get("posture"), "facing": i.get("facing")}
                for i in _dicts(event.get("characters"))]
        elif kind in ("enter", "move", "exit"):
            change["from"] = None if kind == "enter" else _zone(step.before, actor)
            change["to"] = _zone(step.after, actor) if step.applied else _asked(geo, event, change["from"])
        elif kind in ("item", "turn", "door"):
            change["to"] = event.get("to")
        out.append(change)
    return out


def _end(start: dict[str, Any], end: dict[str, Any]) -> list[dict[str, Any]]:
    """The actors whose place, posture, facing or hands differ at the shot's end."""
    out = []
    for cid, after in end["characters"].items():
        before = _mapping(start["characters"].get(cid))
        if any(before.get(k) != after.get(k) for k in ("present", "zone", "posture", "facing", "holding")):
            out.append({"id": cid, "present": bool(after.get("present")), "zone": after.get("zone"),
                        "posture": after.get("posture") or None, "facing": after.get("facing") or None,
                        "holding": _held(end, cid)})
    return out


# --- the findings of one scene -----------------------------------------------------------------------------------------


def _known_facing(value: Any, geo: _Geo, state: dict[str, Any]) -> bool:
    """An ID the scene knows, or a plain direction in words ("the camera", "down"). An unknown ID is not a direction; an
    object's ID cannot be checked when the room was not read."""
    text = str(value or "").strip()
    if not text:
        return False
    if text in state["characters"] or text in _mapping(state.get("props")) or geo.resolve(text) is not None \
            or geo.opening(text) is not None or text in geo.objects or geo.anchored(text) is not None:
        return True
    if text.startswith("obj_") and not geo.roomless and not geo.same_room:
        return True
    return not sg._ID_LIKE.fullmatch(text)


def _start_findings(scene_id: Any, geo: _Geo, entry: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for cid, c in entry["characters"].items():
        if not c.get("present"):
            continue
        if c.get("zone") is None:
            out.append(_finding(POSITION_UNKNOWN, scene_id, entity=cid))
        if not _known_facing(c.get("facing"), geo, entry):
            out.append(_finding(FACING_UNKNOWN, scene_id, entity=cid, facing=c.get("facing") or None))
    return out


def _coverage_findings(scene_id: Any, scene: dict[str, Any], shots: list[dict[str, Any]], staged: set[Any],
                       entry: dict[str, Any], people: set[Any], assets: dict[Any, dict[str, Any]]) -> list[dict[str, Any]]:
    """The direction's people, items and shots the staging leaves out."""
    out: list[dict[str, Any]] = []
    named = dict.fromkeys(ref for beat in _dicts(scene.get("beats")) for ref in beat.get("actor_refs") or [] if ref in people)
    out.extend(_finding(ACTOR_NOT_STAGED, scene_id, entity=cid) for cid in named if cid not in entry["characters"])
    missing: dict[Any, Any] = {}
    for shot in shots:
        shot_id = shot.get("shot_id")
        if shot_id not in staged:
            out.append(_finding(SHOT_NOT_STAGED, scene_id, shot_id))
        for asset_id in shot.get("asset_ids") or []:
            asset = assets.get(asset_id) or {}
            if asset.get("kind") == "item" and asset.get("entity_ref") not in _mapping(entry.get("props")):
                missing.setdefault(asset.get("entity_ref"), shot_id)
    out.extend(_finding(ITEM_NOT_STAGED, scene_id, shot_id, entity=item) for item, shot_id in missing.items())
    return out


def _movement_findings(scene_id: Any, geo: _Geo, shot_id: Any, steps: list[_Step]) -> list[dict[str, Any]]:
    """What a body cannot do: walk while seated, come or go where there is no door or through a closed one, touch someone
    across the room. Each event against the engine's state just before it, only for events that happened."""
    out: list[dict[str, Any]] = []
    walked: set[Any] = set()  # once per actor and shot
    for step in steps:
        event, before = step.event, step.before
        verb, actor, target = event.get("verb"), event.get("actor"), event.get("target")
        was = _mapping(before["characters"].get(actor))
        if verb in _TRAVEL and was.get("posture") in _SEATED and actor not in walked:
            walked.add(actor)
            out.append(_finding(MOVES_WHILE_SEATED, scene_id, shot_id, entity=actor, posture=was["posture"], verb=verb))
        if verb in ("sit", "lie") and not target and not event.get("to") and was.get("posture") not in _SEATED \
                and not (geo.zones.get(was.get("zone")) or {}).get("anchors"):
            out.append(_finding(SEAT_UNKNOWN, scene_id, shot_id, entity=actor, verb=verb))
        if verb in ("enter", "appear") and _zone(step.after, actor) is None:
            out.append(_finding(POSITION_UNKNOWN, scene_id, shot_id, entity=actor, verb=verb))
        if verb in ("enter", "exit"):
            here = _zone(step.after, actor) if verb == "enter" else was.get("zone")
            # Only a modelled room says where its doors are: staging's own geography need not list every way out, and an
            # area at the room's edge may be a way out with no door to name.
            if geo.openings and geo.space(here) == "room":
                at = geo.doors_at(here)
                if not at and not geo.zones[here]["boundary"]:
                    out.append(_finding(ENTERS_AWAY_FROM_DOOR if verb == "enter" else EXITS_AWAY_FROM_DOOR, scene_id, shot_id,
                                        entity=actor, zone=here))
                elif at and not any(_open(before, oid) for oid in at):
                    out.append(_finding(DOOR_CLOSED, scene_id, shot_id, entity=actor, verb=verb, opening=at[0]))
        if verb == "cross":
            oid = geo.opening(target)
            if oid is not None and _mapping(before.get("openings")).get(oid, "closed") == "closed":
                out.append(_finding(DOOR_CLOSED, scene_id, shot_id, entity=actor, verb=verb, opening=oid))
        if verb in _CONTACT:
            other = target if verb != "hand_over" else event.get("to")
            if other in before["characters"]:
                apart = _apart(geo, before, _zone(before, actor), _zone(before, other))
                if apart in ("same_room", "behind_closed"):
                    out.append(_finding(CONTACT_FROM_AFAR, scene_id, shot_id, entity=actor, other=other, verb=verb,
                                        distance=apart))
    return out


def _frame_findings(scene_id: Any, geo: _Geo, walked: _Walked, i: int) -> list[dict[str, Any]]:
    """What the camera cannot show: someone absent, unknown or behind a closed door, or a subject that is not there."""
    out: list[dict[str, Any]] = []
    shot, start = walked.shots[i], walked.starts[i]
    shot_id, characters, frame = shot.get("shot_id"), start["characters"], _frame(shot)
    for eid in frame:
        if eid not in characters:
            if eid not in _mapping(start.get("props")):
                out.append(_finding(IN_FRAME_UNKNOWN, scene_id, shot_id, entity=eid))
        elif not walked.here(i, eid):
            out.append(_finding(IN_FRAME_ABSENT, scene_id, shot_id, entity=eid))
    shown, near, hidden = _shown(frame, start), _camera_side(geo, frame, start), set()
    for x, first in enumerate(shown):
        for second in shown[x + 1:]:
            a, b = characters[first].get("zone"), characters[second].get("zone")
            # A door that opens in this shot shows them by then: not a mistake (``behind`` says it is not the first frame).
            if _apart(geo, start, a, b) != "behind_closed" or walked.opened(i, geo.joining(a, b)):
                continue
            eid, other = (first, second) if near is not None and _side(geo, start, second) == near else (second, first)
            if eid not in hidden:
                hidden.add(eid)
                out.append(_finding(BEHIND_CLOSED_DOOR, scene_id, shot_id, entity=eid, other=other, opening=geo.joining(a, b)))
    toward = _mapping(shot.get("camera")).get("toward")
    if toward in characters:
        if not walked.here(i, toward):
            out.append(_finding(CAMERA_TARGET_ABSENT, scene_id, shot_id, entity=toward))
        elif toward not in frame:
            out.append(_finding(CAMERA_TARGET_OFF, scene_id, shot_id, entity=toward))
    return out


def _turned_away(geo: _Geo, state: dict[str, Any], cid: str, gaze: Any) -> bool:
    """Whether an actor's body clearly faces somewhere that is not where the person they look at is: an area, object or
    door along another wall of a room whose walls are known. Anything less certain is not judged: an unknown place, their
    own area, the middle of a room, another person, a direction in words."""
    c, other = state["characters"][cid], _mapping(state["characters"].get(gaze))
    facing, mine, theirs = c.get("facing"), c.get("zone"), other.get("zone")
    if not other.get("present") or not facing or mine is None or theirs is None or _faces(geo, state, cid, gaze):
        return False
    faced = geo.resolve(facing) or geo.anchored(facing)
    if faced is None and facing in geo.openings:
        faced = next((z for z in geo.openings[facing]["between"] if geo.wall(z)), None)
    if faced is None or faced in (mine, theirs):
        return False
    return geo.wall(faced) is not None and geo.wall(theirs) is not None and geo.wall(faced) != geo.wall(theirs)


def _acting_findings(scene_id: Any, geo: _Geo, walked: _Walked, planned: list[dict[str, Any]],
                     directed: dict[Any, dict[str, Any]], beat_by_id: dict[Any, dict[str, Any]],
                     takes: dict[Any, list[Any]]) -> list[dict[str, Any]]:
    """Reactions and actions the camera cannot show, and looks at someone who is not there."""
    out: list[dict[str, Any]] = []
    cast = [{a["id"]: a for a in p["actors"]} for p in planned]

    def seen(index: int, who: Any) -> bool:
        """In frame in shot ``index`` with a face the camera can see (a back is the only view that rules it out)."""
        if not 0 <= index < len(cast):
            return False
        actor = cast[index].get(who)
        return bool(actor and actor["inFrame"] and actor["view"] != VIEW_BACK)

    performances = [{p.get("entity_id"): p for p in _dicts(s.get("performances"))} for s in walked.shots]
    performed = any(performances)
    turned: dict[tuple[Any, Any, Any], list[Any]] = {}
    for i, shot in enumerate(walked.shots):
        shot_id, start = shot.get("shot_id"), walked.starts[i]
        for step in walked.happened(i):
            event = step.event
            if event.get("salience") != "high" or not performed:
                continue
            actor, key = event.get("actor"), f"{shot_id}#{step.index}"
            where = _zone(step.before, actor) or _zone(step.after, actor)
            for cid, c in step.after["characters"].items():
                if cid in (actor, event.get("target")) or not c.get("present"):
                    continue
                if _apart(geo, step.after, where, c.get("zone")) not in ("same_area", "same_room", "across_opening"):
                    continue
                following = performances[i + 1] if i + 1 < len(performances) else {}
                if not any(_mapping(p.get(cid)).get("reacts_to") == key for p in (performances[i], following)):
                    out.append(_finding(REACTION_MISSING, scene_id, shot_id, entity=cid, actor=actor, verb=event.get("verb")))
        for cid, p in performances[i].items():
            if cid not in start["characters"]:
                continue
            intensity = p.get("intensity")
            strong = bool(p.get("reacts_to")) and isinstance(intensity, int) and intensity >= _STRONG
            if strong and p.get("role") in _REACTING and not seen(i, cid) and not seen(i + 1, cid):
                actor_ = cast[i].get(cid)
                out.append(_finding(FACE_HIDDEN if actor_ and actor_["inFrame"] else REACTION_OFF_SCREEN, scene_id, shot_id,
                                    entity=cid))
            gaze = p.get("gaze")
            if gaze in start["characters"] and not walked.here(i, gaze):
                out.append(_finding(GAZE_TARGET_ABSENT, scene_id, shot_id, entity=cid, other=gaze))
            elif _mapping(cast[i].get(cid)).get("inFrame") and not _moved(walked.happened(i), {cid}) and not any(
                    s.event.get("verb") == "turn" and s.event.get("actor") == cid for s in walked.happened(i)) \
                    and _turned_away(geo, start, cid, gaze):
                turned.setdefault((cid, start["characters"][cid].get("facing"), gaze), []).append(shot_id)
        for note in _dicts(_mapping(directed.get(shot_id)).get("acting")):
            who, beat = note.get("actor_ref"), beat_by_id.get(note.get("beat_id")) or {}
            framed = _mapping(cast[i].get(who)).get("inFrame")
            # A line can be heard from off screen; an action or a reaction has to be seen.
            if beat.get("kind") in ("action", "reaction") and who in start["characters"] and not framed and not seen(i + 1, who):
                out.append(_finding(ACTOR_OFF_SCREEN, scene_id, shot_id, entity=who, beat=note.get("beat_id")))
        for who in takes.get(shot_id) or []:
            if who in start["characters"] and not seen(i, who):
                framed = _mapping(cast[i].get(who)).get("inFrame")
                out.append(_finding(FACE_NOT_STAGED, scene_id, shot_id, entity=who, view=VIEW_BACK if framed else None))
    # One finding per actor and pair of directions: the body was turned once and left that way.
    out += [_finding(FACING_LEFT_BEHIND, scene_id, ids[0], entity=cid, facing=facing, other=gaze, shots=ids)
            for (cid, facing, gaze), ids in turned.items() if len(ids) >= _LEFT_BEHIND_SHOTS]
    return out


# --- screen direction -------------------------------------------------------------------------------------------------


def _order(a: dict[str, Any], b: dict[str, Any]) -> int | None:
    """-1 when ``a`` is left of ``b``, 1 when right, None when the picture does not say."""
    one, two = _RANK.get(a.get("screen")), _RANK.get(b.get("screen"))
    if one is None or two is None or one == two:
        return None
    return -1 if one < two else 1


def _moved(steps: list[_Step], who: set[Any]) -> bool:
    """Whether one of ``who`` changes place in these steps, or the two of them close in on each other."""
    for step in steps:
        event = step.event
        for cid in who:
            before, after = _mapping(step.before["characters"].get(cid)), _mapping(step.after["characters"].get(cid))
            if any(before.get(k) != after.get(k) for k in ("present", "zone")):
                return True
        if event.get("verb") == "reblock" and who & {i.get("entity_id") for i in _dicts(event.get("characters")) if i.get("posture")}:
            return True
        if event.get("verb") in ("hug", "push") and len(who) == 2 and {event.get("actor"), event.get("target")} == who:
            return True  # pushing a door moves nobody
    return False


def _screen(scene_id: Any, walked: _Walked, characters: set[Any]
            ) -> tuple[list[dict[str, Any]], dict[Any, list[dict[str, Any]]]]:
    """``(findings, {shot: axis changes that the plan explains})`` over one scene.

    The side two people hold is followed through the whole scene, not only between two neighbouring shots: a pair seen
    left and right, then apart, then swapped, is still a swap. A swap is explained by one of them changing place, a
    camera that moves around them, a shot from above, or a cut that re-establishes the place."""
    findings: list[dict[str, Any]] = []
    explained: dict[Any, list[dict[str, Any]]] = {}
    # pair -> (order, shot index it was last seen, the side each of the two was on)
    sides: dict[tuple[Any, Any], tuple[int, int, dict[Any, Any]]] = {}
    previous: dict[Any, dict[str, Any]] = {}
    shots = walked.shots
    for i, shot in enumerate(shots):
        shot_id, kind = shot.get("shot_id"), _mapping(shot.get("transition_in")).get("kind")
        camera = _mapping(shot.get("camera"))
        frame = {eid: x for eid, x in _frame(shot).items() if eid in characters}
        if kind == "continuous" and i > 0:
            before = _mapping(shots[i - 1].get("camera"))
            still = before.get("move") == "static"  # a moving camera can end its shot on the new setup
            if still and any(before.get(k) != camera.get(k) for k in ("size", "angle", "toward")):
                findings.append(_finding(CONTINUOUS_SETUP_CHANGED, scene_id, shot_id))
            for cid, item in frame.items():
                was = _mapping(previous.get(cid))
                if still and {was.get("screen"), item.get("screen")} == {"left", "right"} and not _moved(walked.happened(i - 1), {cid}):
                    findings.append(_finding(CONTINUOUS_SIDE_JUMP, scene_id, shot_id, entity=cid,
                                             was=was.get("screen"), now=item.get("screen")))
        if kind in _REORIENTS:
            if sides:
                explained.setdefault(shot_id, []).append({"reason": kind})
            sides = {}
        ids = sorted(frame, key=str)
        overhead = camera.get("angle") == "top"
        for x, a in enumerate(ids):
            for b in ids[x + 1:]:
                order = _order(frame[a], frame[b])
                if order is None or overhead:
                    continue
                known = sides.get((a, b))
                if known and known[0] != order:
                    between = range(known[1], i)
                    last = _mapping(shots[i - 1].get("camera"))
                    if any(_moved(walked.happened(n), {a, b}) for n in range(known[1], i + 1)):
                        explained.setdefault(shot_id, []).append({"reason": "actor_moved", "a": a, "b": b})
                    elif camera.get("move") in _ORBITS or last.get("move") in _ORBITS:
                        explained.setdefault(shot_id, []).append({"reason": "camera_moves", "a": a, "b": b})
                    elif any(_mapping(shots[n].get("camera")).get("angle") == "top" for n in between):
                        explained.setdefault(shot_id, []).append({"reason": "neutral_shot", "a": a, "b": b})
                    else:
                        findings.append(_finding(AXIS_CROSSED, scene_id, shot_id, entity=a, other=b,
                                                 since=shots[known[1]].get("shot_id")))
                sides[(a, b)] = (order, i, {a: frame[a].get("screen"), b: frame[b].get("screen")})
        if len(frame) == 1 and kind in ("shot_reverse_shot", "reaction", "cut_in") and camera.get("move") not in _ORBITS:
            (cid, item), = frame.items()
            for (a, b), (_order_, at, held) in sides.items():
                # Only their own side counts: someone who was in the centre has no side to keep.
                if cid in (a, b) and {held[cid], item.get("screen")} == {"left", "right"} \
                        and not any(_moved(walked.happened(n), {a, b}) for n in range(at, i + 1)):
                    findings.append(_finding(SINGLE_SIDE_FLIPPED, scene_id, shot_id, entity=cid, other=b if cid == a else a,
                                             was=held[cid], now=item.get("screen"), since=shots[at].get("shot_id")))
                    break
        previous = frame
    return findings, explained


# --- scene to scene ----------------------------------------------------------------------------------------------------

_CARRIED = ("zone", "posture", "holding")


def _carry(scene_id: Any, scene: dict[str, Any], geo: _Geo, entry: dict[str, Any], release: Any,
           previous: dict[str, Any] | None, opens: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """``(how the scene starts, findings)``. ``release`` is the stamp's (``none``: goes on from the scene before;
    ``positions``: time has passed, what people hold and wear stays; ``all``: nothing carries). A v1 scene has none: a
    start in the same place and time that differs from the last end, with no skip into it, is a finding (a place only when
    both scenes know it by the same ID: staging may word its own areas anew)."""
    out: dict[str, Any] = {"mode": release, "from": (previous or {}).get("sceneId"), "changes": []}
    if previous is None:
        return out, []
    changes = []
    for cid, c in entry["characters"].items():
        was = _mapping(previous["state"]["characters"].get(cid))
        if not was.get("present") or not c.get("present"):
            continue
        for key in _CARRIED:
            before, now = was.get(key), c.get(key)
            if key == "zone" and (before is None or before not in geo.zones):
                continue
            if (sorted(before) if isinstance(before, list) else before) != (sorted(now) if isinstance(now, list) else now):
                changes.append({"entity": cid, "attribute": key, "from": before, "to": now})
    out["changes"] = changes
    same = previous["location"] == scene.get("location_ref") and previous["time"] == scene.get("time_context")
    if release is None and same and opens not in _REORIENTS - {"scene_change"}:
        return out, [_finding(SCENE_START_CHANGED, scene_id, entity=ch["entity"], attribute=ch["attribute"],
                              was=ch["from"], now=ch["to"], previous=previous["sceneId"]) for ch in changes]
    return out, []


# --- the plan ------------------------------------------------------------------------------------------------------------


def _layout(geo: _Geo, scene: dict[str, Any], state: dict[str, Any]) -> dict[str, Any]:
    gaps = []
    if geo.roomless:
        gaps.append("NO_ROOM")
    elif not geo.same_room:
        gaps.append("ROOM_NOT_READ")
    elif not any(z.get("wall") for z in geo.zones.values()):
        gaps.append("NO_WALLS")
    else:
        # An area with nothing in it stands free in the room: only one that has something, or is at the edge, has a wall.
        gaps += [f"ZONE_WITHOUT_WALL:{z['id']}" for z in geo.zones.values()
                 if not z["outside"] and not z.get("wall") and (z["anchors"] or z["boundary"])]
    return {
        "source": "staging" if geo.roomless else "room", "roomId": geo.room_id, "layoutVersion": geo.layout_version,
        "place": scene.get("location_ref"), "zones": list(geo.zones.values()),
        "openings": [{**o, "state": _mapping(state.get("openings")).get(oid)} for oid, o in geo.openings.items()],
        "objects": list(geo.objects.values()), "gaps": gaps,
    }


def _names(state: dict[str, Any]) -> dict[str, str]:
    names = {cid: c.get("name") for cid, c in state["characters"].items() if c.get("name")}
    names.update({pid: p.get("description") for pid, p in _mapping(state.get("props")).items() if p.get("description")})
    return names


def _scene_plan(scene: dict[str, Any], shots: list[dict[str, Any]], entry: dict[str, Any], room: dict[str, Any] | None,
                assets: dict[Any, dict[str, Any]], people: set[Any], takes: dict[Any, list[Any]],
                previous: dict[str, Any] | None) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    scene_id, graph = scene.get("scene_id"), entry["graph"]
    walked = _Walked(graph, entry)
    geo = _Geo(graph, room)
    beats = _beats_by_ref(scene)
    findings = _coverage_findings(scene_id, scene, shots, {s.get("shot_id") for s in walked.shots}, walked.opening, people, assets)
    findings += _start_findings(scene_id, geo, walked.opening)
    planned = []
    seats: dict[Any, Any] = {}
    for i, shot in enumerate(walked.shots):
        start, frame = walked.starts[i], _frame(shot)
        for step in walked.happened(i):
            if step.at_cut:
                _sit(seats, step)  # a repositioning at the cut is already in the stamped first frame
        present = [cid for cid, c in start["characters"].items() if c.get("present")]
        listed = list(dict.fromkeys([*present, *(c for c in frame if c in start["characters"])]))
        planned.append({
            "shotId": shot.get("shot_id"),
            "camera": {k: _mapping(shot.get("camera")).get(k) for k in ("size", "angle", "move", "toward")},
            "transition": _mapping(shot.get("transition_in")).get("kind"),
            "actors": [_actor(geo, start, cid, frame, shot, walked.here(i, cid), seats) for cid in listed],
            "relations": _relations(geo, start, present),
            "doors": {oid: _mapping(start.get("openings")).get(oid) for oid in geo.openings},
            "changes": _changes(geo, walked.steps[i], beats), "end": _end(start, walked.ends[i]),
        })
        for step in walked.happened(i):
            if not step.at_cut:
                _sit(seats, step)
        findings += _movement_findings(scene_id, geo, shot.get("shot_id"), walked.happened(i))
        findings += _frame_findings(scene_id, geo, walked, i)
    findings += _acting_findings(scene_id, geo, walked, planned, {s.get("shot_id"): s for s in shots},
                                 {b.get("beat_id"): b for b in _dicts(scene.get("beats"))}, takes)
    screen, explained = _screen(scene_id, walked, set(walked.opening["characters"]))
    findings += screen
    for p in planned:
        if p["shotId"] in explained:
            p["axis"] = explained[p["shotId"]]
    release = _mapping(_mapping(graph.get("stamp")).get("reader")).get("release") if walked.stamped else None
    start_info, carried = _carry(scene_id, scene, geo, walked.opening, release, previous,
                                 planned[0]["transition"] if planned else None)
    findings += carried
    plan_ = {
        "sceneId": scene_id, "status": OK, "layout": _layout(geo, scene, walked.opening), "names": _names(walked.final),
        "start": {**start_info, "actors": [
            {"id": cid, "present": bool(c.get("present")), "zone": c.get("zone"), "posture": c.get("posture") or None,
             "facing": c.get("facing") or None, "holding": _held(walked.opening, cid)}
            for cid, c in walked.opening["characters"].items()]},
        "shots": planned,
    }
    return plan_, findings, {"sceneId": scene_id, "state": walked.final, "location": scene.get("location_ref"),
                             "time": scene.get("time_context")}


def _scenes(script: Any, by_scene: dict[Any, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """The script's scenes that have shots, in order, then any scene only the direction knows."""
    known = [s for s in _dicts(_mapping(script).get("scenes")) if by_scene.get(_id(s.get("scene_id")))]
    ids = {s.get("scene_id") for s in known}
    return [*known, *({"scene_id": sid} for sid in by_scene if sid not in ids)]


def plan(direction_doc: dict[str, Any] | None, script: dict[str, Any] | None,
         rooms: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """``{version, current, scenes, findings, counts}`` for a stored direction.

    ``current``: the staging was made for the direction as it is now; a stale one is planned as staged and says so.
    ``rooms``: the Background Bible's rooms by place (``rooms_by_place``), read only, for the walls; without them the
    layout says ``ROOM_NOT_READ``. A scene whose verified state cannot be read, or whose stored data is malformed, is
    ``state_unavailable`` and never hides the others."""
    doc = _mapping(direction_doc)
    graphs = _mapping(doc.get("sceneGraphs"))
    assets = {a["asset_id"]: a for a in _dicts(doc.get("assets")) if _id(a.get("asset_id"))}
    people = {a.get("entity_ref") for a in assets.values() if a.get("kind") == "character" and _id(a.get("entity_ref"))}
    takes = {s["shot_id"]: _ids(_mapping(s.get("take")).get("faces_seen"))
             for s in _dicts(_mapping(doc.get("reading")).get("shots")) if _id(s.get("shot_id"))}
    by_scene: dict[Any, list[dict[str, Any]]] = {}
    for shot in _dicts(_mapping(doc.get("direction")).get("shots")):
        if _id(shot.get("scene_id")):
            by_scene.setdefault(shot["scene_id"], []).append(shot)
    scenes: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    chains: dict[str, dict[str, Any] | None] = {}
    for scene in _scenes(script, by_scene):
        scene_id = scene.get("scene_id")
        entry = _mapping(graphs.get(scene_id))
        timeline = _id(_mapping(_mapping(doc.get("sceneTimelines")).get(scene_id)).get("timeline")) or "main"
        last = None
        if not isinstance(entry.get("graph"), dict) or entry.get("error"):
            scenes.append({"sceneId": scene_id, "status": FAILED, "shots": []})
            findings.append(_finding(SCENE_NOT_STAGED, scene_id))
        else:
            try:
                planned, found, last = _scene_plan(scene, by_scene[scene_id], entry,
                                                   _mapping(rooms).get(scene.get("location_ref")), assets, people, takes,
                                                   chains.get(timeline))
            except Exception as exc:  # noqa: BLE001 - one scene that cannot be read never hides the others
                if not isinstance(exc, sg.StampedGraphError):
                    logger.warning("[RC3-BLOCKING] scene %s could not be planned", scene_id, exc_info=True)
                scenes.append({"sceneId": scene_id, "status": UNAVAILABLE, "shots": []})
                findings.append(_finding(SCENE_NOT_STAGED, scene_id, reason=UNAVAILABLE))
            else:
                scenes.append(planned)
                findings.extend(found)
        # A dream or flashback chain ends when the story returns; a scene that could not be read starts its chain anew.
        chains = {"main": last} if timeline == "main" else {**chains, timeline: last}
    counts: dict[str, int] = {}
    for f in findings:
        counts[f["group"]] = counts.get(f["group"], 0) + 1
    return {"version": VERSION, "current": sg.graph_is_current(doc), "scenes": scenes, "findings": findings, "counts": counts}
