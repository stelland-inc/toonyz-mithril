"""Which doorway the camera sees somebody through, by the zones and openings staging recorded, for ``rc4_shot_record_v2``.

The zones are joined only by the openings that name them (``between``), by ID. Two zones no opening joins are not taken to
be one space: which side of a door they are on is then not recorded, and said so."""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import combinations
from typing import Any

from app.core import rc3_handoff_carry
from app.core import rc3_world_model as wm
from app.core import rc4_doorway_words as words

SEVERAL_DOORS = "several_doors"  # two doors lie between, or two ways lead there through different doors
NO_ZONE = "no_zone"  # the walk gives the person no zone at the first frame
NO_CAMERA_ZONE = "no_camera_zone"  # nothing says in which zone the camera stands
DOOR_UNKNOWN = "door_state_unknown"  # nothing says whether the door between is open at the first frame
NOT_RECORDED = "far_side_not_recorded"  # no opening joins the person's zone and the camera's, or the words' door is not staged

Answer = tuple[str | None, dict[str, Any] | None]  # (door ID, unresolved)


@dataclass(frozen=True)
class Way:
    """One opening between two zones: ``door``, or an archway or a gap that hides nobody."""
    id: str
    name: str
    a: str
    b: str
    door: bool


def ways(openings: dict[str, Any], every_one: bool = False) -> list[Way]:
    """The scene's openings between two zones, in scene order; windows lead nowhere. ``every_one``: the words speak of a
    door, so an opening that is not called one may be it."""
    out = []
    for opening_id, o in openings.items():
        between = o.get("between") if isinstance(o, dict) else None
        if not isinstance(between, list) or len(between) != 2 or not all(isinstance(z, str) and z for z in between) or between[0] == between[1]:
            continue
        name = str(o.get("description") or "").strip().rstrip(".")
        if not words.is_window(opening_id, name):
            out.append(Way(str(opening_id), name or str(opening_id), between[0], between[1],
                           every_one or words.is_doorway(opening_id, name)))
    return out


def seen_through(zone: Any, camera: Any, zones: dict[str, Any], scene_ways: list[Way], states: dict[str, str]) -> Answer:
    """``(door ID, None)``, ``(None, None)`` (through none) or ``(None, {reason, doors})``. With every door closed nobody is
    seen through one, wherever they are."""
    names = {w.id: w.name for w in scene_ways}

    def open_question(reason: str, ids: Any) -> Answer:
        return None, {"reason": reason, "doors": sorted({names[i] for i in ids})}

    may_show = [w.id for w in scene_ways if w.door and states.get(w.id) != "closed"]
    if not may_show or (isinstance(zone, str) and zone in zones and zone == camera):
        return None, None
    if not isinstance(zone, str) or zone not in zones:
        return open_question(NO_ZONE, may_show)
    if not isinstance(camera, str) or camera not in zones:
        return open_question(NO_CAMERA_ZONE, may_show)
    routes = _routes(camera, zone, scene_ways)
    if not routes:
        return open_question(NOT_RECORDED, may_show)
    free = {doors for doors in routes if not any(states.get(d) == "closed" for d in doors)}
    if not free:
        return None, None
    between = sorted({d for doors in free for d in doors})
    if len(free) > 1 or len(between) > 1:
        return open_question(SEVERAL_DOORS, between)
    if not between:
        return None, None
    return (between[0], None) if between[0] in states else open_question(DOOR_UNKNOWN, between)


def _routes(start: str, goal: str, scene_ways: list[Way]) -> list[frozenset[str]]:
    """The doors on each way from one zone to the other that enters no zone twice."""
    out: list[frozenset[str]] = []
    todo: list[tuple[str, frozenset[str], frozenset[str]]] = [(start, frozenset({start}), frozenset())]
    while todo:
        at, been, doors = todo.pop()
        if at == goal:
            out.append(doors)
            continue
        for w in scene_ways:
            if at in (w.a, w.b):
                other = w.b if at == w.a else w.a
                if other not in been:
                    todo.append((other, been | {other}, doors | {w.id} if w.door else doors))
    return out


# --- what the two sources say, side by side -----------------------------------------------------------------------------

DOOR_DISAGREE = "door_state_source_disagreement"  # staging and the words differ on open or closed, and so does the answer
POSITION_DISAGREE = "position_source_disagreement"  # the words have the person on the threshold, or on another side than staging
ANGLE_UNCERTAIN = "door_opening_angle_uncertain"  # the sources give two widths, and the plan does not show them seen at both
ON_THE_THRESHOLD = "on_the_threshold"
_MANY = 4  # more doors in dispute than this are not tried in every combination: unresolved


@dataclass(frozen=True)
class Doorways:
    """One shot's doorways at its first picture. ``states``: each door as both requests get it; ``staged``: staging's own
    state where the agreement changed it to follow the words; ``widths``: ``{door ID: {staging, direction, seen}}`` for
    the doors the sources open to two widths, ``seen`` who the plan shows at both."""
    ways: list[Way]
    zones: dict[str, Any]
    camera: Any
    states: dict[str, str]
    staged: dict[str, str]
    said: list[words.SaidDoor]
    threshold: list[tuple[frozenset[str], frozenset[str]]]
    places: list[tuple[frozenset[str], str]]
    widths: dict[str, dict[str, Any]]

    def asked(self, zones_in_view: list[Any]) -> bool:
        """Whether anybody can ask who is seen through a doorway here: the words speak of one, or a door is recorded and the
        people and the camera are not all in one zone, or not known to be."""
        doors = [w.id for w in self.ways if w.door]
        if self.threshold or any(d.state != words.CLOSED for d in self.said) or (doors and self.said):
            return True
        known = {z for z in [*zones_in_view, self.camera] if isinstance(z, str) and z in self.zones}
        missing = any(not isinstance(z, str) or z not in self.zones for z in [*zones_in_view, self.camera])
        return bool(doors) and (len(known) > 1 or (missing and any(self.states.get(d) != "closed" for d in doors)))

    def of(self, who: str, zone: Any) -> tuple[str | None, dict[str, Any] | None]:
        """``(door name, unresolved)``: the answer by the zones and the doors as both requests get them, and only where the
        other source gives the same one: neither is preferred, and one that is silent disputes nothing. Unresolved keeps its
        first reason; ``also`` holds every further one, so that settling the first does not hide the next."""
        answer = self._solve(self.states, zone)
        questions = [answer[1]] if answer[1] else []
        questions += self._not_staged(zone, answer) + self._position(who, zone, answer)
        questions += self._door(zone, answer) + self._width(who, answer)
        if not questions:
            return next((w.name for w in self.ways if w.id == answer[0]), None), None
        first, *rest = questions
        return None, {**first, **({"also": rest} if rest else {})}

    def _solve(self, states: dict[str, str], zone: Any) -> Answer:
        return seen_through(zone, self.camera, self.zones, self.ways, states)

    def _named(self, kinds: frozenset[str]) -> list[Way]:
        return [w for w in self.ways if w.door and words.means(kinds, w.name)]

    def _not_staged(self, zone: Any, answer: Answer) -> list[dict[str, Any]]:
        """The words show an open door and staging has none it can be."""
        together = isinstance(zone, str) and zone in self.zones and zone == self.camera
        open_doors = [d for d in self.said if d.state != words.CLOSED]
        if answer != (None, None) or together or not open_doors or any(self._named(d.kinds) for d in open_doors):
            return []
        return [{"reason": NOT_RECORDED, "doors": []}]

    def _position(self, who: str, zone: Any, answer: Answer) -> list[dict[str, Any]]:
        out = []
        on_it = [kinds for names, kinds in self.threshold if who in names]
        doors = sorted({w.name for kinds in on_it for w in self._named(kinds)})
        if on_it and (doors or not any(w.door for w in self.ways)):
            out.append({"reason": POSITION_DISAGREE, "doors": doors, "sources": {"staging": zone, "direction": ON_THE_THRESHOLD}})
        for where in dict.fromkeys(where for names, where in self.places if who in names):
            if not isinstance(zone, str) or zone not in self.zones or self._is(zone, where):
                continue
            there = [z for z in self.zones if self._is(z, where)]
            if where not in (words.OUTSIDE, words.INSIDE) and not there:
                continue  # staging has no zone of that room: nothing to set against it
            if not there or any(self._solve(self.states, z) != answer for z in there):
                out.append({"reason": POSITION_DISAGREE, "doors": sorted({w.name for w in self.ways if w.door}),
                            "sources": {"staging": zone, "direction": where}})
        return out

    def _is(self, zone: str, where: str) -> bool:
        text = rc3_handoff_carry.described(self.zones, zone)
        if text is None:
            return False
        outside = rc3_handoff_carry.places_outside(text) or rc3_handoff_carry.hints_outside(text)
        return outside if where == words.OUTSIDE else not outside if where == words.INSIDE else where in words.rooms(text)

    def _door(self, zone: Any, answer: Answer) -> list[dict[str, Any]]:
        """The doors on whose state the sources differ, and that change the answer: alone, or only together."""
        either: dict[str, tuple[Way, str, set[str]]] = {}
        for w in self.ways:
            state = self.states.get(w.id)
            if not w.door or state is None:
                continue
            staged = self.staged.get(w.id, state)
            said = {d.state for d in self.said if words.means(d.kinds, w.name)}
            may_be = {s for s in said if s != words.UNCLEAR} | ({"open", "closed"} if words.UNCLEAR in said else set()) | {staged}
            if any((s == "closed") != (state == "closed") for s in may_be):
                either[w.id] = (w, staged, said)
        if len(either) > _MANY:
            matter = set(either)
        else:
            matter = set()
            for size in range(1, len(either) + 1):
                for flipped in combinations(either, size):
                    other = {i: ("open" if self.states[i] == "closed" else "closed") for i in flipped}
                    if self._solve({**self.states, **other}, zone) != answer:
                        matter |= set(flipped)
                if matter:
                    break
        return [{"reason": DOOR_DISAGREE, "doors": [w.name], "sources": {
            "staging": staged, "direction": "/".join(sorted(said or {self.states[w.id]}))}}
            for i, (w, staged, said) in either.items() if i in matter]

    def _width(self, who: str, answer: Answer) -> list[dict[str, Any]]:
        width = self.widths.get(answer[0] or "")
        if not width or who in width["seen"]:
            return []
        return [{"reason": ANGLE_UNCERTAIN, "doors": [w.name for w in self.ways if w.id == answer[0]],
                 "sources": {k: width[k] for k in ("staging", "direction")}}]


# --- seen at both widths ------------------------------------------------------------------------------------------------

_ANGLE = {words.NARROW: wm.DOOR_ANGLE["ajar"], words.HALF: wm.HALF_OPEN, words.WIDE: wm.DOOR_ANGLE["open"]}


def widths(scene_ways: list[Way], states: dict[str, str], said: list[words.SaidDoor], rows: list[dict[str, Any]],
           place: dict[str, Any] | None, plan: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """The doors the sources open to two widths (staging has ajar, a narrow gap, or open; the words any of three). ``rows``:
    the record's doors by name, with the width its own readers give and the place record's opening. ``seen``: the people whose
    line from the planned camera passes that door at both widths, so that the difference changes nothing. The planned points
    never answer the question themselves: they only keep an answer the zones gave."""
    out: dict[str, dict[str, Any]] = {}
    for w in scene_ways:
        staged = {"ajar": words.NARROW, "open": words.WIDE}.get(states.get(w.id) or "")
        mine = [r for r in rows if r.get("door") == w.name and r.get("start")]
        direction = {d.width for d in said if d.width and words.means(d.kinds, w.name)}
        direction |= {r["start"]["width"]["direction"] for r in mine if "direction" in (r["start"].get("width") or {})}
        if staged is None or not w.door or not direction - {staged}:
            continue
        alone = len(mine) == 1 and [x.name for x in scene_ways].count(w.name) == 1
        key = (mine[0].get("design") or {}).get("openingId") if alone else None
        out[w.id] = {"staging": "open" if staged == words.WIDE else staged, "direction": "/".join(sorted(direction)),
                     "seen": _seen_at(key, {_ANGLE[x] for x in {staged, *direction}}, place, plan) if key else set()}
    return out


def _seen_at(key: str, angles: set[float], place: dict[str, Any] | None, plan: dict[str, Any] | None) -> set[str]:
    """Who the plan's camera sees through this door at each of these angles: the line is free past its leaf, and stopped by
    the door when it is closed. Nobody where the plan or the place record cannot say."""
    try:
        return _seen_past(key, angles, place or {}, plan or {})
    except (AttributeError, KeyError, IndexError, TypeError, ValueError, OverflowError):
        return set()  # a plan or a place record that is not in its shape confirms nobody


def _seen_past(key: str, angles: set[float], place: dict[str, Any], plan: dict[str, Any]) -> set[str]:
    doors, openings = plan.get("doors") or {}, place.get("openings") or []
    door = next((o for o in openings if o.get("openingId") == key), None)
    if not plan.get("ok") or doors.get(key) not in ("ajar", "open") or door is None or not door.get("hinge"):
        return set()
    if not _numbers([door["hinge"], door["span"], *(r["polygon"] for r in place["rooms"])]):
        return set()

    def free(camera: Any, point: Any, state: str, angle: float) -> bool:
        turned = {**place, "openings": [{**o, "ajarAngle": angle} if o is door else o for o in openings]}
        return not wm.blocked(turned, camera, point, {**doors, key: state})

    camera = _point(plan.get("camera"))
    out = set()
    for who, at in (plan.get("placed") or {}).items():
        point = _point(at)
        if camera and point and all(free(camera, point, "ajar", a) for a in angles) and not free(camera, point, "closed", 0.0):
            out.add(who)
    return out


def _point(at: Any) -> tuple[float, float] | None:
    xy = (at.get("x"), at.get("y")) if isinstance(at, dict) else ()
    return (xy[0], xy[1]) if len(xy) == 2 and _numbers(xy) else None  # type: ignore[return-value]


def _numbers(value: Any) -> bool:
    if isinstance(value, list | tuple):
        return bool(value) and all(_numbers(v) for v in value)
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
