"""Which doorway the camera sees somebody through, by the zones and openings staging recorded, for ``rc4_shot_record_v2``.

The zones are joined only by the openings that name them (``between``), by ID. Two zones no opening joins are not taken to
be one space: which side of a door they are on is then not recorded, and said so."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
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

UNKNOWN = "?"  # begins the name of a side no zone is given for

Answer = tuple[str | None, dict[str, Any] | None]  # (door ID, unresolved)


@dataclass(frozen=True)
class Way:
    """One opening between two zones: ``door``, or an archway or a gap that hides nobody."""
    id: str
    name: str
    a: str
    b: str
    door: bool


def ways(openings: dict[str, Any]) -> list[Way]:
    """The scene's openings, in scene order; windows lead nowhere. A door that does not say which two zones it joins is
    kept, with an unknown zone in place of each side it does not give: it may be the one between two people. An opening
    with no name at all may be a door."""
    out = []
    for opening_id, o in openings.items():
        if not isinstance(o, dict):
            continue
        name = str(o.get("description") or "").strip().rstrip(".")
        door = words.is_doorway(opening_id, name)
        if words.is_window(opening_id, name):
            continue
        between = o.get("between")
        sides = [z for z in between if isinstance(z, str) and z] if isinstance(between, list) else []
        if len(sides) != 2 or len(between) != 2 or sides[0] == sides[1]:
            if not door:
                continue
            sides = [(sides[0] if len(set(sides)) == 1 else f"{UNKNOWN}a {opening_id}"), f"{UNKNOWN}b {opening_id}"]
        out.append(Way(str(opening_id), name or str(opening_id), sides[0], sides[1], door or not name))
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
    if not _joined(camera, zone, scene_ways):
        return open_question(NOT_RECORDED, may_show)
    free = _routes(camera, zone, [w for w in scene_ways if not w.door or states.get(w.id) != "closed"])
    if free is None:
        return open_question(SEVERAL_DOORS, may_show)
    if not free:  # closed on every recorded way: only a door whose sides are not recorded could still show them
        loose = [w.id for w in scene_ways if w.id in may_show and w.b.startswith(UNKNOWN)]
        return open_question(NOT_RECORDED, loose) if loose else (None, None)
    between = sorted({d for doors in free for d in doors})
    if len(free) > 1 or len(between) > 1:
        return open_question(SEVERAL_DOORS, between)
    if not between:
        return None, None
    return (between[0], None) if between[0] in states else open_question(DOOR_UNKNOWN, between)


def _joined(start: str, goal: str, scene_ways: list[Way]) -> bool:
    been, todo = {start}, [start]
    while todo:
        at = todo.pop()
        new = {w.b if at == w.a else w.a for w in scene_ways if at in (w.a, w.b)} - been
        been |= new
        todo.extend(new)
    return goal in been


_STEPS = 2000  # more steps than this and the zones are joined in too many ways to tell which door it is


def _routes(start: str, goal: str, scene_ways: list[Way]) -> set[frozenset[str]] | None:
    """The doors on each way from one zone to the other that enters no zone twice; None when there are too many ways."""
    out: set[frozenset[str]] = set()
    todo: list[tuple[str, frozenset[str], frozenset[str]]] = [(start, frozenset({start}), frozenset())]
    for _step in range(_STEPS):
        if not todo:
            return out
        at, been, doors = todo.pop()
        if at == goal:
            out.add(doors)
            continue
        for w in scene_ways:
            if at in (w.a, w.b):
                other = w.b if at == w.a else w.a
                if other not in been:
                    todo.append((other, been | {other}, doors | {w.id} if w.door else doors))
    return None if todo else out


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
    people: dict[str, Any] = field(default_factory=dict)  # everybody in the frame: their zone

    def asked(self) -> bool:
        """Whether anybody can ask who is seen through a doorway here: the words speak of one, or a door is recorded and the
        people and the camera are not all in one zone, or not known to be, or not by the words."""
        zones_in_view = list(self.people.values())
        doors = [w.id for w in self.ways if w.door]
        if self.threshold or any(d.state != words.CLOSED for d in self.said) or (doors and self.said):
            return True
        known = {z for z in [*zones_in_view, self.camera] if isinstance(z, str) and z in self.zones}
        missing = any(not isinstance(z, str) or z not in self.zones for z in [*zones_in_view, self.camera])
        if doors and any(self._put_elsewhere(who, zone) for who, zone in self.people.items()):
            return True
        return bool(doors) and (len(known) > 1 or (missing and any(self.states.get(d) != "closed" for d in doors)))

    def of(self, who: str, zone: Any) -> tuple[str | None, dict[str, Any] | None]:
        """``(door name, unresolved)``: the answer by the zones and the doors as both requests get them, and only where the
        other source gives the same one: neither is preferred, and one that is silent disputes nothing. Unresolved keeps its
        first reason; ``also`` holds every further one, so that settling the first does not hide the next."""
        answer = self._solve(self.states, zone)
        questions = [answer[1]] if answer[1] else []
        elsewhere, disputed = self._put_elsewhere(who, zone), self._disputed()
        questions += self._not_staged(zone, answer) + self._position(who, zone, answer, elsewhere)
        questions += self._door(zone, answer, disputed) + self._width(who, answer)
        if not questions and any(self._solve(self._flipped(d), z) != answer for z in {z for _w, there in elsewhere for z in there}
                                 for size in range(1, len(disputed) + 1) for d in combinations(disputed, size)):
            # each difference alone changes nothing; the words' place and the words' door together do
            questions = [*(self._place_question(zone, where) for where, _there in elsewhere),
                         *(self._door_question(i, disputed) for i in disputed)]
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

    def _position(self, who: str, zone: Any, answer: Answer, elsewhere: list[tuple[str, list[str]]]) -> list[dict[str, Any]]:
        out = []
        on_it = [kinds for names, kinds in self.threshold if who in names]
        doors = sorted({w.name for kinds in on_it for w in self._named(kinds)})
        if on_it and (doors or not any(w.door for w in self.ways)):
            out.append({"reason": POSITION_DISAGREE, "doors": doors, "sources": {"staging": zone, "direction": ON_THE_THRESHOLD}})
        return out + [self._place_question(zone, where) for where, there in elsewhere
                      if not there or any(self._solve(self.states, z) != answer for z in there)]

    def _place_question(self, zone: Any, where: str) -> dict[str, Any]:
        return {"reason": POSITION_DISAGREE, "doors": sorted({w.name for w in self.ways if w.door}),
                "sources": {"staging": zone, "direction": where}}

    def _put_elsewhere(self, who: str, zone: Any) -> list[tuple[str, list[str]]]:
        """``[(where, the zones that is)]`` for every place the words put them that is not staging's."""
        out = []
        for where in dict.fromkeys(where for names, where in self.places if who in names):
            if not isinstance(zone, str) or zone not in self.zones or self._is(zone, where, who):
                continue
            others = [z for z in self.zones if z != zone]
            there = [z for z in others if self._is(z, where, who)]
            if there or where in (words.OUTSIDE, words.INSIDE, words.BEYOND, words.BEYOND_FROM):
                out.append((where, there))
                continue
            # staging has no such room: it may be any other zone inside, or no zone at all
            inside = [z for z in others if not self._is(z, words.OUTSIDE, who)]
            if inside or self._is(zone, words.OUTSIDE, who):
                out.append((where, inside))
        return out

    def _is(self, zone: str, where: str, who: str) -> bool:
        if where in (words.BEYOND, words.BEYOND_FROM):  # seen from the camera, or from somebody else in the picture
            seen_from = [self.camera, *(z for w, z in self.people.items() if w != who and where == words.BEYOND_FROM)]
            return self.camera not in self.zones or any(z != zone for z in seen_from)
        text = rc3_handoff_carry.described(self.zones, zone)
        if text is None:
            return False
        kind = words.kind_of(text)
        if where not in (words.OUTSIDE, words.INSIDE):
            return where == kind
        outside = rc3_handoff_carry.places_outside(text) or kind in (words.OUTSIDE, "balcony") or (
            kind is None and rc3_handoff_carry.hints_outside(text))
        return outside if where == words.OUTSIDE else not outside

    def _disputed(self) -> dict[str, tuple[Way, str, set[str]]]:
        """The doors that one of the sources has open and the other closed."""
        out: dict[str, tuple[Way, str, set[str]]] = {}
        for w in self.ways:
            state = self.states.get(w.id)
            if not w.door or state is None:
                continue
            staged = self.staged.get(w.id, state)
            said = {d.state for d in self.said if words.means(d.kinds, w.name)}
            may_be = {s for s in said if s != words.UNCLEAR} | ({"open", "closed"} if words.UNCLEAR in said else set()) | {staged}
            if any((s == "closed") != (state == "closed") for s in may_be):
                out[w.id] = (w, staged, said)
        return dict(list(out.items())[:_MANY + 1])

    def _flipped(self, ids: Any) -> dict[str, str]:
        return {**self.states, **{i: ("open" if self.states[i] == "closed" else "closed") for i in ids}}

    def _door(self, zone: Any, answer: Answer, disputed: dict[str, tuple[Way, str, set[str]]]) -> list[dict[str, Any]]:
        """The doors on whose state the sources differ, and that change the answer: alone, or only together."""
        matter: set[str] = set(disputed) if len(disputed) > _MANY else set()
        for size in range(1, len(disputed) + 1):
            if matter:
                break
            for flipped in combinations(disputed, size):
                if self._solve(self._flipped(flipped), zone) != answer:
                    matter |= set(flipped)
        return [self._door_question(i, disputed) for i in disputed if i in matter]

    def _door_question(self, i: str, disputed: dict[str, tuple[Way, str, set[str]]]) -> dict[str, Any]:
        way, staged, said = disputed[i]
        return {"reason": DOOR_DISAGREE, "doors": [way.name],
                "sources": {"staging": staged, "direction": "/".join(sorted(said or {self.states[i]}))}}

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
