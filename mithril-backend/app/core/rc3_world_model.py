"""One spatial record per place: the rooms, their doors and fixed objects in metres, the cast's heights, and the
approved pictures with the camera each was taken from (``rc4.world.v1``). Every keyframe of the place reads this one
record (switch ``rc3_world_model_enabled``, off by default and in every profile).

Why one metric record. The 9-10 Dec runs showed the room changing shape between shots, a corridor drawn as part of the
room, side walls drawn from the far wall's picture, and no size information anywhere. The qualitative stores
(``rc3Places`` walls, Bible wall orders, K-4b slots) cannot answer the three questions a shot needs before anything is
paid for: where the camera stands, what it can see from there (and through which door), and how big each thing is in
that frame. A small plan in metres answers all three with arithmetic, deterministically, so every shot of the place
agrees by construction and a $0 replay can check it.

What is in the record, and where each value comes from (``source`` on every entry):

- ``rooms``: a polygon per room (x east, y north, metres), its height and label. A room with no approved picture says
  so (``pictures`` holds none for it); its look is never invented, only its existence and its doors.
- ``openings``: doors and archways on a shared wall (``span``: the two end points of the gap), the two rooms they join,
  the door's height, ``hinge`` (the end point the leaf turns on) and ``swingInto`` (the room the leaf opens into), and
  ``stagingIds`` (the opening IDs staging uses for it).
- ``objects``: fixed furniture as boxes (``box`` x0 y0 x1 y1, ``z`` bottom top) in one room, with a short ``look``.
- ``zones``: each staging zone ID (or label words) mapped to a point in a room, with an optional ``lying`` point.
- ``cast``: each character's height in metres (from the record's build words; an estimate, marked so).
- ``props``: hand props' size (largest side, metres), so a phone stays hand-sized.
- ``pictures``: approved pictures of a room with the pose they were taken from (``pose`` x y z yaw hfov) and, per
  object, the pixel box it occupies in that picture (``crops``), measured on that picture's ``imageKey``.

Per shot (``shot_plan``) the module solves the camera from staging (size, angle, who is in frame on which side and at
which depth, who the camera looks toward), projects every room, door, object and person through it, and returns: the
camera, what is in view left to right (and through which opening), what is behind the camera, the reference pictures
that show this view (a whole room picture when its camera looked the same way, else crops of the objects in view),
the SCALE facts for what is in view, and soft QA questions. Nothing here calls a model, Firestore or S3.

Geometry conventions: yaw in degrees, 0 = looking north (+y), 90 = looking east (+x). Screen u in [0, 1] left to
right, v in [0, 1] top to bottom.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from typing import Any

SCHEMA = "rc4.world.v1"
PLANNED = "place_plan"  # ``madeBy`` of a record worked out from the script

# Codes recorded on a plan or a storyboard report (never an error that blocks a draw: the switch fails open).
NO_RECORD = "WORLD_NO_RECORD"
NOT_APPROVED = "WORLD_NOT_APPROVED"
UNPLACED = "WORLD_UNPLACED"  # a person in frame whose zone the record does not map
MOVED = "WORLD_MOVED_SINCE_PREVIOUS"  # review C-7: someone stands elsewhere in their zone than in the previous shot
SCREEN_UNSOLVED = "WORLD_SCREEN_UNSOLVED"  # no camera puts everyone on the side staging names
DEPTH_UNSOLVED = "WORLD_DEPTH_UNSOLVED"
OUT_OF_FRAME = "WORLD_OUT_OF_FRAME"  # a person in frame the solved camera leaves outside the frame
BLOCKED = "WORLD_SUBJECT_BLOCKED"  # a person in frame is behind a wall or a closed door from every camera tried
CAMERA_ROOM = "WORLD_CAMERA_ROOM"  # no camera in the room staging puts it in sees the shot; it stands elsewhere
NO_PICTURE = "WORLD_NO_PICTURE"  # the camera sees a room with no approved picture
PICTURE_STALE = "WORLD_PICTURE_STALE"  # the place's pinned picture is not the one the record was measured on

# Visible height of the frame at the subject, by shot size (metres): what each size shows of a standing adult.
SHOT_HEIGHT = {"ECU": 0.22, "CU": 0.42, "MCU": 0.68, "MS": 1.05, "MLS": 1.45, "LS": 2.3, "FS": 2.3, "WS": 3.4,
               "EWS": 6.0}
BASE_HFOV = 50.0  # degrees: a normal lens; wider where the room is too small to stand back, longer to stand further
MAX_HFOV = 95.0
MIN_HFOV = 28.0
# Distances tried per direction, as multiples of the normal-lens distance for the shot size (each scored).
AIM_TURNS = (0.0, 0.2, -0.2)  # yaw offsets tried per camera position, as a share of the lens width
DISTANCE_SCALES = (1.0, 1.25, 1.6, 2.0, 0.85, 0.7, 0.55, 0.42, 0.32)
MIN_DISTANCE = 0.45
WALL_MARGIN = 0.15
STANDARD_HEIGHT = 1.7  # metres: places the camera when no height is known; never stated as a fact
EYE_FRACTION = 0.93  # eyes at 93% of standing height
PLANNED_UP = 22.0  # a planned place's low angle: a close-up from knee height (43 degrees) was drawn as seen from above
ANGLE_HEIGHT = {"low": 0.75, "high": 2.15, "overhead": 2.3, "birds_eye": 2.3}
MIN_CAMERA_Z = 0.3  # Slice 5 (S5-2): a camera lowered to keep its pitch never goes below this
ANGLE_PITCH = {"low": 9.0, "high": -16.0, "overhead": -45.0, "birds_eye": -45.0, "eye": 0.0}
SCREEN_BANDS = (0.4, 0.6)  # u below: left, above: right, between: center
LYING_HEIGHT = 0.25
SITTING_FRACTION = 0.72

# Body landmarks as fractions of standing height, for "reaches about his hip".
LANDMARKS = ((0.28, "knee"), (0.5, "hip"), (0.6, "waist"), (0.72, "chest"), (0.82, "shoulder"), (0.87, "chin"),
             (0.93, "eye"))
HEAD = 0.13  # one head, as a fraction of height


# --- small vector helpers ------------------------------------------------------------------------------------------


@lru_cache(maxsize=8192)
def _forward(yaw: float) -> tuple[float, float]:
    r = math.radians(yaw)
    return math.sin(r), math.cos(r)


@lru_cache(maxsize=8192)
def _right(yaw: float) -> tuple[float, float]:
    r = math.radians(yaw)
    return math.cos(r), -math.sin(r)


def _yaw_to(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360.0


def _yaw_diff(a: float, b: float) -> float:
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


@lru_cache(maxsize=8192)
def _vfov(hfov: float, aspect: float) -> float:
    return math.degrees(2 * math.atan(math.tan(math.radians(hfov) / 2) / aspect))


def _hfov_for(vfov: float, aspect: float) -> float:
    return math.degrees(2 * math.atan(math.tan(math.radians(vfov) / 2) * aspect))


def point_in_polygon(p: tuple[float, float], poly: list[list[float]]) -> bool:
    x, y = p
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xi = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if xi > x:
                inside = not inside
    return inside


def _dist_to_edges(p: tuple[float, float], poly: list[list[float]]) -> float:
    best = math.inf
    n = len(poly)
    for i in range(n):
        best = min(best, _point_segment(p, tuple(poly[i]), tuple(poly[(i + 1) % n])))
    return best


def _point_segment(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / length2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def _cross_point(p: tuple[float, float], q: tuple[float, float], a: tuple[float, float],
                 b: tuple[float, float]) -> tuple[float, float] | None:
    """Where segment p-q crosses segment a-b, or None."""
    r = (q[0] - p[0], q[1] - p[1])
    s = (b[0] - a[0], b[1] - a[1])
    denom = r[0] * s[1] - r[1] * s[0]
    if abs(denom) < 1e-12:
        return None
    t = ((a[0] - p[0]) * s[1] - (a[1] - p[1]) * s[0]) / denom
    u = ((a[0] - p[0]) * r[1] - (a[1] - p[1]) * r[0]) / denom
    if 1e-9 < t < 1 - 1e-9 and -1e-9 <= u <= 1 + 1e-9:
        return p[0] + t * r[0], p[1] + t * r[1]
    return None


# --- the record ----------------------------------------------------------------------------------------------------


def validate(record: dict[str, Any] | None) -> list[str]:
    """What keeps ``record`` from being usable, as short messages (empty: usable). Structural only: every room has a
    polygon of at least three points, every opening joins two known rooms with a two-point span, every object and zone
    names a known room and lies inside it, every height is positive."""
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        return [f"not a {SCHEMA} record"]
    problems: list[str] = []
    rooms = {r.get("roomId"): r for r in record.get("rooms") or []}
    if not rooms:
        problems.append("no rooms")
    for room_id, room in rooms.items():
        poly = room.get("polygon") or []
        if len(poly) < 3:
            problems.append(f"room {room_id}: polygon needs three points")
        if not (room.get("height") or 0) > 0:
            problems.append(f"room {room_id}: height")
    for o in record.get("openings") or []:
        if len(o.get("rooms") or []) != 2 or any(r not in rooms for r in o.get("rooms") or []):
            problems.append(f"opening {o.get('openingId')}: rooms")
        if len(o.get("span") or []) != 2:
            problems.append(f"opening {o.get('openingId')}: span")
        if o.get("swingInto") and o["swingInto"] not in (o.get("rooms") or []):
            problems.append(f"opening {o.get('openingId')}: swingInto")
    for obj in record.get("objects") or []:
        room = rooms.get(obj.get("room"))
        box = obj.get("box") or []
        if room is None or len(box) != 4:
            problems.append(f"object {obj.get('objectId')}: room or box")
            continue
        centre = _centre(obj)
        if not point_in_polygon(centre, room["polygon"]):
            problems.append(f"object {obj.get('objectId')}: outside its room")
    for z in record.get("zones") or []:
        room = rooms.get(z.get("room"))
        if room is None or not point_in_polygon(tuple(z.get("at") or (math.nan, math.nan)), room["polygon"]):
            problems.append(f"zone {z.get('zoneId')}: outside its room")
    for c in record.get("cast") or []:
        if not (c.get("height") or 0) > 0:
            problems.append(f"cast {c.get('entityId')}: height")
    return problems


def room_of(record: dict[str, Any], p: tuple[float, float]) -> str | None:
    for room in record.get("rooms") or []:
        if point_in_polygon(p, room["polygon"]):
            return room["roomId"]
    return None


def _rooms(record: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["roomId"]: r for r in record.get("rooms") or []}


def room_names(record: dict[str, Any]) -> dict[str, str]:
    """``{room ID: what the request calls it}``, for the approved words, which name a room by its ID."""
    return {str(r["roomId"]): str(r["label"]) for r in record.get("rooms") or [] if r.get("roomId") and str(r.get("label") or "").strip()}


def _opening_for(record: dict[str, Any], staging_id: Any) -> dict[str, Any] | None:
    for o in record.get("openings") or []:
        if staging_id == o.get("openingId") or staging_id in (o.get("stagingIds") or []):
            return o
    return None


def resolve_zone(record: dict[str, Any], zone_id: Any, label: Any = None) -> dict[str, Any] | None:
    """The record's zone for a staging zone: by ID first (``zoneId`` or ``stagingIds``), then by the label words the
    record lists (``match``: every word of one entry must be in the label). None when neither matches."""
    zones = record.get("zones") or []
    for z in zones:
        if zone_id and (zone_id == z.get("zoneId") or zone_id in (z.get("stagingIds") or [])):
            return z
    words = set(str(label or "").lower().replace(",", " ").replace(".", " ").split())
    for z in zones:
        for entry in z.get("match") or []:
            need = set(str(entry).lower().split())
            if need and need <= words:
                return z
    return None


def _opening_by_zones(record: dict[str, Any], between: Any, labels: Any = None) -> dict[str, Any] | None:
    """The record's doorway between the two staging zones an opening joins: both zones resolve (``resolve_zone``) to two
    different rooms and exactly one opening of the record joins those rooms. None otherwise: one zone unknown, both in
    one room, or more than one opening between them (which one staging means is never guessed). A doorway whose far side
    has no approved record (``record["missing"]``) joins no second room, so it is matched by ID only."""
    ends = list(between) if isinstance(between, list | tuple) else []
    words = list(labels) if isinstance(labels, list | tuple) else []
    if len(ends) != 2:
        return None
    zones = [resolve_zone(record, z, words[i] if i < len(words) else None) for i, z in enumerate(ends)]
    if zones[0] is None or zones[1] is None or zones[0].get("room") == zones[1].get("room"):
        return None
    pair = {zones[0].get("room"), zones[1].get("room")}
    joining = [o for o in record.get("openings") or [] if set(o.get("rooms") or []) == pair]
    return joining[0] if len(joining) == 1 else None


def doors_by_zones(record: dict[str, Any], shot: dict[str, Any]) -> dict[str, str]:
    """``{staging opening ID: the record's openingId}`` for the staging openings no record ID names (every Direction plan
    names its doors anew), from the zones each one joins (``shot["doorZones"]``). An ID match always wins: a doorway a
    staging ID already names takes no other. Two staging openings that lead to one doorway are ambiguous: neither."""
    zones = shot.get("doorZones") or {}
    beyond = {"openings": [m for m in record.get("missing") or [] if isinstance(m, dict) and m.get("openingId")]}
    named, found = set(), {}
    for staging_id in sorted({*zones, *(shot.get("doors") or {})}, key=str):
        by_id = _opening_for(record, staging_id) or _opening_for(beyond, staging_id)
        if by_id is not None:
            named.add(by_id["openingId"])
            continue
        entry = zones.get(staging_id) or {}
        o = _opening_by_zones(record, entry.get("between"), entry.get("labels"))
        if o is not None:
            found[staging_id] = o["openingId"]
    taken = list(found.values())
    return {s: o for s, o in found.items() if o not in named and taken.count(o) == 1}


def door_state(position: Any) -> str:
    p = str(position or "closed").lower()
    return "open" if p == "open" else "ajar" if p == "ajar" else "closed"


DOOR_ANGLE = {"open": 80.0, "ajar": 30.0, "closed": 0.0}
HALF_OPEN = 50.0  # ... of an ajar door the Direction's words call half open (``half_open``)


def half_open(record: dict[str, Any], shot: dict[str, Any]) -> dict[str, Any]:
    """``record`` for one shot whose words have the door half open: staging knows only "ajar", which is read as a narrow gap,
    and nobody can stand in that (shot 3-9, 2026-12-20). ``shot``: ``shot_inputs``. Only where one door is ajar."""
    by_zones = doors_by_zones(record, shot)
    ajar = {o["openingId"] for k, v in (shot.get("doors") or {}).items() if door_state(v) == "ajar"
            and (o := _opening_for(record, k) or _opening_for(record, by_zones.get(k))) and o.get("kind") == "door" and o.get("hinge")}
    if len(ajar) != 1:
        return record
    return {**record, "openings": [{**o, "ajarAngle": HALF_OPEN} if o["openingId"] in ajar else o for o in record["openings"]]}


def door_leaf(opening: dict[str, Any], record: dict[str, Any], state: str) -> tuple[tuple[float, float],
                                                                                       tuple[float, float]] | None:
    """The leaf of a hinged door as a segment (hinge end, free end), turned into ``swingInto`` by the state's angle."""
    if opening.get("kind") != "door" or not opening.get("hinge"):
        return None
    a, b = (tuple(p) for p in opening["span"])
    hinge = tuple(opening["hinge"])
    free = b if _close(hinge, a) else a
    angle = opening.get("ajarAngle") or DOOR_ANGLE["ajar"] if state == "ajar" else DOOR_ANGLE.get(state, 0.0)
    if angle == 0:
        return hinge, free
    vx, vy = free[0] - hinge[0], free[1] - hinge[1]
    into = _rooms(record).get(opening.get("swingInto"))
    best = None
    for sign in (1, -1):
        r = math.radians(angle * sign)
        tip = (hinge[0] + vx * math.cos(r) - vy * math.sin(r), hinge[1] + vx * math.sin(r) + vy * math.cos(r))
        mid = ((hinge[0] + tip[0]) / 2, (hinge[1] + tip[1]) / 2)
        if into is None or point_in_polygon(mid, into["polygon"]):
            best = tip
            break
    return hinge, best or free


def _close(a: tuple[float, ...], b: tuple[float, ...], tol: float = 1e-6) -> bool:
    return abs(a[0] - b[0]) < tol and abs(a[1] - b[1]) < tol


def _walls(record: dict[str, Any]) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    out = []
    for room in record.get("rooms") or []:
        poly = room["polygon"]
        for i in range(len(poly)):
            out.append((tuple(poly[i]), tuple(poly[(i + 1) % len(poly)])))
    return out


def _in_gap(point: tuple[float, float], opening: dict[str, Any], depth: float = 0.25) -> bool:
    a, b = (tuple(p) for p in opening["span"])
    length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    along = (point[0] - a[0]) * ux + (point[1] - a[1]) * uy
    across = abs(-(point[0] - a[0]) * uy + (point[1] - a[1]) * ux)
    return -1e-6 <= along <= length + 1e-6 and across <= depth


def blocked(record: dict[str, Any], p: tuple[float, float], q: tuple[float, float],
            doors: dict[str, str] | None = None) -> bool:
    """True when a wall, a closed door or an open door's leaf stands between floor points ``p`` and ``q``. An open or
    ajar door's gap (beside its leaf), and any archway, lets the line through."""
    doors = doors or {}
    openings = record.get("openings") or []
    for a, b in _walls(record):
        hit = _cross_point(p, q, a, b)
        if hit is None:
            continue
        gap = next((o for o in openings if _in_gap(hit, o)), None)
        if gap is None:
            return True
        if gap.get("kind") == "door" and doors.get(gap["openingId"], "closed") == "closed":
            return True
    for o in openings:
        state = doors.get(o["openingId"], "closed")
        if o.get("kind") != "door" or state == "closed":
            continue
        leaf = door_leaf(o, record, state)
        if leaf and _cross_point(p, q, leaf[0], leaf[1]) is not None:
            return True
    return False


# --- people --------------------------------------------------------------------------------------------------------


def cast_height(record: dict[str, Any], entity_id: Any) -> float | None:
    for c in record.get("cast") or []:
        if c.get("entityId") == entity_id and not c.get("guess"):
            return float(c["height"])
    return None


def _about(record: dict[str, Any], entity_id: Any) -> float:
    """How tall someone of no known height is in the sketch: what their card's words make of them, else like anyone."""
    return next((float(c["height"]) for c in record.get("cast") or [] if c.get("entityId") == entity_id), STANDARD_HEIGHT)


def cast_name(record: dict[str, Any], entity_id: Any, fallback: Any = None) -> str:
    for c in record.get("cast") or []:
        if c.get("entityId") == entity_id and c.get("name"):
            return str(c["name"])
    return str(fallback or entity_id)


def place_people(record: dict[str, Any], people: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Each person (``entityId``, ``zone``, ``zoneLabel``, ``posture``) at a point of the record: the zone's point (its
    ``lying`` point when lying), with people sharing a zone spread along the zone's ``spread`` axis (default east-west)
    0.55 m apart, in ``entityId`` order. Returns ``(placed, unplaced entity IDs)``."""
    by_zone: dict[str, list[dict[str, Any]]] = {}
    unplaced: list[str] = []
    for person in people:
        z = resolve_zone(record, person.get("zone"), person.get("zoneLabel"))
        if z is None:
            unplaced.append(str(person.get("entityId")))
            continue
        by_zone.setdefault(z["zoneId"], []).append({**person, "_zone": z})
    placed: dict[str, dict[str, Any]] = {}
    for _zone_id, group in by_zone.items():
        group.sort(key=lambda p: str(p.get("entityId")))
        for i, person in enumerate(group):
            z = person["_zone"]
            lying = str(person.get("posture") or "") == "lying" and z.get("lying")
            at = list(z.get("lying") if lying else z["at"])
            if lying and planned(record):  # where the face and the chest are: a shot of them is no shot of the bed's middle
                how = lies(record, {"x": at[0], "y": at[1], "room": z["room"], "lying": True})
                at = [how["head"][i] - how["way"][i] * LYING_CHEST for i in (0, 1)] if how else at
            if len(group) > 1 and not lying:
                axis = z.get("spread") or [1.0, 0.0]
                offset = (i - (len(group) - 1) / 2) * SHARED_SPACING
                at = [at[0] + axis[0] * offset, at[1] + axis[1] * offset]
            known = cast_height(record, person.get("entityId"))
            height = known or _about(record, person.get("entityId"))  # camera placement only; a SCALE line never states an unknown height
            posture = str(person.get("posture") or "standing")
            top = LYING_HEIGHT + 0.5 if lying else height * (SITTING_FRACTION if posture == "sitting" else 1.0)
            placed[str(person["entityId"])] = {
                "entityId": person["entityId"], "name": cast_name(record, person["entityId"], person.get("name")),
                "x": at[0], "y": at[1], "room": z["room"], "zoneId": z["zoneId"], "posture": posture,
                "height": height, "top": top, "lying": bool(lying),
                **({} if known is not None else {"heightKnown": False}),
            }
    return placed, unplaced


LYING_CHEST = 0.4  # metres from the head of the bed to between the face and the chest of someone lying in it
SHARED_SPACING = 0.55  # metres between two people sharing a zone
TALKING_SPACING = 0.9  # ... and as far apart as people stand to talk, when a wider shot cannot tell them apart
BODY = 0.25  # metres: half a person's width, with the room to stand
STEP_ASIDE = (0.2, 0.4, 0.6, 0.8)  # how far from the zone's point a group may stand where the point has no room
# How WORLD words a door's hinge and swing: kept in ``rc3_handoff_carry``, which reads them to know a swing was stated
# (it must not import this module: the derivation's import closure reads no settings).
from app.core.rc3_handoff_carry import HINGED, OPENING_INTO, SWING_WORDS  # noqa: E402,F401

OTHER_ORDER = 0.3  # score: another way to stand must be clearly better than the usual one


def _room_to_stand(record: dict[str, Any], room: str, at: tuple[float, float], p: tuple[float, float],
                   doors: dict[str, str], others: list[tuple[float, float]] | tuple = ()) -> bool:
    """Someone can stand at ``p``: inside the room, clear of its walls, of every door leaf as it stands, of what is
    on the floor (by its turned outline where the record has one) and of the people standing at ``others``, with no
    wall or leaf between them and the zone's point ``at``."""
    polygon = _rooms(record)[room]["polygon"]
    if not point_in_polygon(p, polygon) or _dist_to_edges(p, polygon) < WALL_MARGIN or blocked(record, at, p, doors):
        return False
    for o in record.get("openings") or []:
        state = doors.get(o["openingId"], "open")
        if o.get("kind") == "door" and o.get("hinge") and state != "closed":
            hinge, free = door_leaf(o, record, state)
            if _point_segment(p, hinge, free) < BODY:
                return False
    for obj in record.get("objects") or []:
        low = (obj.get("z") or [0.0, 1.0])[0]
        if obj["room"] == room and low < STANDARD_HEIGHT and not obj.get("doorOf"):
            if obj.get("corners"):
                # review C-11: furniture turned in the room has its own outline
                outline = [(float(c[0]), float(c[1])) for c in obj["corners"]]
                if point_in_polygon(p, outline) or _dist_to_edges(p, outline) < BODY / 2:
                    return False
                continue
            x0, y0, x1, y1 = obj["box"]
            if x0 - BODY / 2 < p[0] < x1 + BODY / 2 and y0 - BODY / 2 < p[1] < y1 + BODY / 2:
                return False
    # review C-6: never into someone else's place
    return all(math.hypot(p[0] - q[0], p[1] - q[1]) >= 2 * BODY for q in others)


def arrangements(record: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]],
                 doors: dict[str, str]) -> list[dict[str, dict[str, Any]]]:
    """The other ways the people sharing a zone may stand around its point: along each of eight directions, so in either
    order, at the usual spacing and then at ``TALKING_SPACING``. A zone is one point, so which side of it each person
    takes is nobody's fact: ``place_people`` can only follow the order of their IDs, and staging's screen sides may need
    the other order, or the other axis (two people side by side in front of a doorway the camera looks at). Where a way
    has no room (a wall, a door's open leaf, furniture), the group takes the nearest spot that does, at most
    ``max(STEP_ASIDE)`` from the point. A zone whose record names its ``spread`` axis keeps it (only the order and the
    spacing may change); someone lying stays where the zone lays them. The people of one zone move together, one zone at
    a time."""
    zones = {z["zoneId"]: z for z in record.get("zones") or []}
    framed = {str(f.get("entity_id") or f.get("entityId")) for f in in_frame}
    groups: dict[str, list[str]] = {}
    for entity, person in sorted(placed.items()):
        if not person["lying"]:
            groups.setdefault(person["zoneId"], []).append(entity)
    compass = [_forward(90.0 + 45.0 * k) for k in range(8)]
    shifts = [(0.0, 0.0)] + [(dx * s, dy * s) for s in STEP_ASIDE for dx, dy in compass]
    out: list[dict[str, dict[str, Any]]] = []
    for zone_id, group in groups.items():
        zone = zones.get(zone_id)
        if zone is None or len(group) < 2 or not framed & set(group):
            continue
        at, axis = (float(zone["at"][0]), float(zone["at"][1])), zone.get("spread")
        turns = [tuple(axis), (-axis[0], -axis[1])] if axis else compass
        for (dx, dy), spacing in [(d, s) for s in (SHARED_SPACING, TALKING_SPACING) for d in turns]:
            offsets = {entity: (i - (len(group) - 1) / 2) * spacing for i, entity in enumerate(group)}
            for sx, sy in shifts:
                spots = {entity: (at[0] + sx + dx * o, at[1] + sy + dy * o) for entity, o in offsets.items()}
                others = [(q["x"], q["y"]) for e, q in placed.items() if e not in spots]
                if all(_room_to_stand(record, zone["room"], at, p, doors, others) for p in spots.values()):
                    out.append({**placed, **{e: {**placed[e], "x": p[0], "y": p[1]} for e, p in spots.items()}})
                    break
    return out


def carried(record: dict[str, Any], placed: dict[str, dict[str, Any]], previous: dict[str, Any] | None,
            doors: dict[str, str]) -> dict[str, dict[str, Any]] | None:
    """Review C-7 (2026-12-17): the people of a zone where the previous shot of the chain put them, or None. A zone is one
    point, and each shot used to choose its own way to stand around it: three chained shots of one pair gave three
    layouts, the pair swapping sides from almost the same camera. A group of two or more is carried only whole, only
    from a plan of the same place, only when each of them is still in that zone, standing, and still has room to stand
    there (a door may have moved). ``shot_plan`` keeps it unless the usual way to stand is better. Someone alone in a
    zone stands at its point, as before: a zone point is where the story puts them (at the door), and carrying a lone
    spot moved a person a metre from the door they hold and the camera out of its room (replayed on a real scene)."""
    if not isinstance(previous, dict) or not previous.get("ok") or previous.get("record") != _record_id(record):
        return None
    before = previous.get("placed") or {}
    zones = {z["zoneId"]: z for z in record.get("zones") or []}
    groups: dict[str, list[str]] = {}
    for entity, person in sorted(placed.items()):
        if not person["lying"]:
            groups.setdefault(person["zoneId"], []).append(entity)
    out = dict(placed)
    moved = False
    for zone_id, group in groups.items():
        zone = zones.get(zone_id)
        was = [before.get(e) for e in group]
        if zone is None or len(group) < 2 or any(
                not isinstance(q, dict) or q.get("zoneId") != zone_id or q.get("lying") or q.get("room") != zone["room"]
                for q in was):
            continue
        spots = {e: (float(q["x"]), float(q["y"])) for e, q in zip(group, was, strict=True)}
        if all(_close(spots[e], (placed[e]["x"], placed[e]["y"])) for e in group):
            continue
        others = [(q["x"], q["y"]) for e, q in out.items() if e not in spots]
        if all(_room_to_stand(record, zone["room"], (float(zone["at"][0]), float(zone["at"][1])), p, doors, others)
               for p in spots.values()):
            out.update({e: {**placed[e], "x": p[0], "y": p[1]} for e, p in spots.items()})
            moved = True
    return out if moved else None


MOVED_BY = 0.3  # metres: a change of spot this small between two cuts is not a move


def moved_since(placed: dict[str, dict[str, Any]], previous: dict[str, Any] | None,
                record: dict[str, Any]) -> list[str]:
    """The people standing more than ``MOVED_BY`` m from where the previous shot of the chain put them in the same zone
    of the same place (nothing in the shot says they walk: staging gives each shot one zone, its first frame)."""
    if not isinstance(previous, dict) or not previous.get("ok") or previous.get("record") != _record_id(record):
        return []
    before = previous.get("placed") or {}
    out = []
    for entity, person in sorted(placed.items()):
        q = before.get(entity)
        if (isinstance(q, dict) and q.get("zoneId") == person["zoneId"] and not q.get("lying") and not person["lying"]
                and math.hypot(person["x"] - q["x"], person["y"] - q["y"]) > MOVED_BY):
            out.append(entity)
    return out


BESIDE = 0.6  # metres from a thing to somebody the words stand beside it or in front of it
NEAR_ENOUGH = 1.2  # somebody this near a thing already stands by it


def by_the_words(record: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]],
                 doors: dict[str, str], stands: dict[str, str] | None) -> list[dict[str, dict[str, Any]]]:
    """The ways to stand that the Direction's words name: "beside the low fence", "in front of the zelkova tree" (``stands``:
    ``{entity ID: the thing's ID}``). Staging says only a zone, one point, and in a wide open place that point can be metres
    from the tree the words have behind him: then no camera showed both as written. In the same room, with room to stand, and
    tried like every other way: kept only where it is clearly better. Nobody lying or behind a door is moved."""
    things = {o["objectId"]: o for o in record.get("objects") or []}
    framed = {str(f.get("entity_id") or f.get("entityId")) for f in in_frame}
    spots: dict[str, list[tuple[float, float]]] = {}
    for entity, key in (stands or {}).items():
        person, thing = placed.get(entity), things.get(key)
        if not person or not thing or entity not in framed or person["lying"] or thing["room"] != person["room"]:
            continue
        x0, y0, x1, y1 = thing["box"]
        here = (float(person["x"]), float(person["y"]))
        near = (min(max(here[0], x0), x1), min(max(here[1], y0), y1))
        if math.hypot(here[0] - near[0], here[1] - near[1]) <= NEAR_ENOUGH:
            continue
        wx, wy = (x1 - x0) / 3, (y1 - y0) / 3  # in front of a wide thing is not past its corner
        near = (near[0] if near[1] not in (y0, y1) else min(max(here[0], x0 + wx), x1 - wx),
                near[1] if near[0] not in (x0, x1) or near[1] in (y0, y1) else min(max(here[1], y0 + wy), y1 - wy))
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        sides = [near, (mx, y0), (mx, y1), (x0, my), (x1, my)]
        ways = [(0.0, 0.0), (0.0, -1.0), (0.0, 1.0), (-1.0, 0.0), (1.0, 0.0)]
        long = math.hypot(here[0] - near[0], here[1] - near[1])
        if long < 0.05:
            continue
        ways[0] = (0.0, math.copysign(1.0, here[1] - near[1])) if near[1] in (y0, y1) else (math.copysign(1.0, here[0] - near[0]), 0.0)
        others = [(q["x"], q["y"]) for e, q in placed.items() if e != entity]
        found = [(round(a + dx * BESIDE, 3), round(b + dy * BESIDE, 3)) for (a, b), (dx, dy) in zip(sides, ways, strict=True)]
        spots[entity] = [p for p in found if _room_to_stand(record, person["room"], here, p, doors, others)]
    moved = [{**placed, e: {**placed[e], "x": p[0], "y": p[1]}} for e, ps in spots.items() for p in ps]
    first = {e: ps[0] for e, ps in spots.items() if ps}
    if len(first) > 1 and len(set(first.values())) == len(first):
        moved.insert(0, {**placed, **{e: {**placed[e], "x": p[0], "y": p[1]} for e, p in first.items()}})
    return moved


FAR_APART = 4.5  # metres: farther than this, somebody in the foreground and the others are in no one picture
FOREGROUND = ((1.4, 0.14), (1.7, 0.16), (1.1, 0.1), (2.0, 0.2))  # metres from the camera, and how far in from the edge of the picture
AT_A_DETAIL = ((1.0, 0.1), (0.8, 0.08), (0.6, 0.06), (0.5, 0.05), (0.4, 0.0))  # ... and the same for whose feet are at the side of a close-up of a doorway
HIDES = 2.0  # score: somebody in the foreground covering one of the others wholly


def far_in_the_foreground(placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]]) -> str | None:
    """The one person the words have in the foreground, at one side, where their zone's point is far off from everybody
    else of the picture in the same wide place: the woman "in the left foreground" who watches two children stood nine
    metres behind them, and was sketched as a small figure at the back. None for any other picture."""
    ids = [(str(f.get("entity_id") or f.get("entityId")), f) for f in in_frame]
    near = [e for e, f in ids if f.get("depth") == "fore" and f.get("screen") in ("left", "right") and e in placed]
    rest = [placed[e] for e, f in ids if f.get("depth") != "fore" and e in placed]
    if len(near) != 1 or not rest or placed[near[0]]["lying"] or any(p["room"] != placed[near[0]]["room"] for p in rest):
        return None
    x, y = placed[near[0]]["x"], placed[near[0]]["y"]
    return near[0] if min(math.hypot(x - p["x"], y - p["y"]) for p in rest) > FAR_APART else None


def in_the_foreground(record: dict[str, Any], placed: dict[str, dict[str, Any]], entity: str, screen: str,
                      camera: dict[str, Any], doors: dict[str, str], aspect: float,
                      spots: tuple[tuple[float, float], ...] = FOREGROUND) -> list[dict[str, dict[str, Any]]]:
    """The spots near ``camera`` (the one that shows the others) where ``entity`` is in its foreground at ``screen``."""
    person = placed[entity]
    (fx, fy), (rx, ry) = _forward(camera["yaw"]), _right(camera["yaw"])
    others = [(q["x"], q["y"]) for e, q in placed.items() if e != entity]
    out = []
    for depth, inset in spots:
        half = depth * math.tan(math.radians(camera["hfov"]) / 2)
        off = (2 * (inset if screen == "left" else 1 - inset) - 1) * half
        spot = (round(camera["x"] + fx * depth + rx * off, 3), round(camera["y"] + fy * depth + ry * off, 3))
        if _room_to_stand(record, person["room"], (person["x"], person["y"]), spot, doors, others):
            out.append({**placed, entity: {**person, "x": spot[0], "y": spot[1]}})
    return out


def _hidden_behind(seen: dict[str, Any], in_frame: list[dict[str, Any]]) -> float:
    """How much of the picture's people stands behind somebody nearer: 0 for none, 1 for one person wholly covered."""
    framed = {str(f.get("entity_id") or f.get("entityId")) for f in in_frame}
    people = [i for i in seen["items"] if i["kind"] == "person" and str(i["id"]) in framed]
    total = 0.0
    for far in people:
        a0, a1 = max(0.0, far["box"]["u0"]), min(1.0, far["box"]["u1"])
        over = [min(a1, near["box"]["u1"]) - max(a0, near["box"]["u0"]) for near in people
                if near is not far and near["box"]["depth"] < far["box"]["depth"] - 0.4]
        if a1 > a0 and over:
            total += min(1.0, max([0.0, *over]) / (a1 - a0))
    return total


GAP_STEPS = (0.1, 0.2, 0.3, 0.4, 0.5)  # how far along the wall someone framed through an ajar door may stand


def _gap_door(record: dict[str, Any], doors: dict[str, str], camera_room: str,
              person: dict[str, Any]) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """The ajar door between the camera's room and ``person``'s, as (its hinge, the unit step along its wall away from
    the hinge), or None."""
    o = next((o for o in record.get("openings") or [] if o.get("kind") == "door" and o.get("hinge")
              and doors.get(o["openingId"]) == "ajar" and set(o["rooms"]) == {camera_room, person["room"]}), None)
    if o is None:
        return None
    hinge, free = o["hinge"], next(p for p in o["span"] if not _close(tuple(p), tuple(o["hinge"])))
    width = math.hypot(free[0] - hinge[0], free[1] - hinge[1])
    return (float(hinge[0]), float(hinge[1])), ((free[0] - hinge[0]) / width, (free[1] - hinge[1]) / width)


def gap_positions(record: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]],
                  doors: dict[str, str], camera_room: str) -> list[dict[str, dict[str, Any]]]:
    """The other places someone framed through an ajar door may stand: along the door's wall, away from the hinge, by
    each of ``GAP_STEPS`` where there is room to stand. A zone point in front of a door that is only ajar is seen
    through the narrow gap from up close or not at all (the widest lens a step from the leaf, Guardians ep.1
    S03_SH12); a step towards the gap lets a camera stand back. One person moves at a time; ``shot_plan`` keeps a
    move only when it is clearly better."""
    out: list[dict[str, dict[str, Any]]] = []
    for f in in_frame:
        entity = str(f.get("entity_id") or f.get("entityId"))
        person = placed.get(entity)
        if person is None or person["room"] == camera_room or person["lying"]:
            continue
        door = _gap_door(record, doors, camera_room, person)
        if door is None:
            continue
        here, (ux, uy) = (person["x"], person["y"]), door[1]
        for s in GAP_STEPS:
            p = (here[0] + ux * s, here[1] + uy * s)
            if _room_to_stand(record, person["room"], here, p, doors,
                              [(q["x"], q["y"]) for e, q in placed.items() if e != entity]):
                out.append({**placed, entity: {**person, "x": p[0], "y": p[1]}})
    return out


ROOM_STEPS = (0.5, 0.8, 1.1)  # metres from the zone's point into the room, for someone a wide shot shows with the room


def _into_the_room(record: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]],
                   doors: dict[str, str]) -> list[tuple[float, dict[str, dict[str, Any]]]]:
    """``[(metres, placed)]``: the one person in a wide shot a little further into the room. "Passing the mirror, the wardrobe
    and the kitchenette behind her": on the mirror's own spot no camera holds both walls of the room (S02_SH02)."""
    entity = str((in_frame[0].get("entity_id") or in_frame[0].get("entityId")) if len(in_frame) == 1 else "")
    person = placed.get(entity)
    poly = (_rooms(record).get(person["room"]) or {}).get("polygon") if person and not person["lying"] else None
    if not poly or person.get("posture") not in (None, "", "standing", "walking"):
        return []
    here = (person["x"], person["y"])
    middle = (sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly))
    long = math.hypot(middle[0] - here[0], middle[1] - here[1])
    others = [(q["x"], q["y"]) for e, q in placed.items() if e != entity]
    out = []
    for s in ROOM_STEPS:
        p = (here[0] + (middle[0] - here[0]) / long * s, here[1] + (middle[1] - here[1]) / long * s) if long >= s else None
        if p and _room_to_stand(record, person["room"], here, p, doors, others):
            out.append((s, {**placed, entity: {**person, "x": round(p[0], 3), "y": round(p[1], 3)}}))
    return out


def _nearer_the_gap(record: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]],
                    doors: dict[str, str], camera_room: str) -> list[tuple[float, dict[str, dict[str, Any]]]]:
    """``[(metres, placed)]``: the one person seen through an ajar door a step nearer to it. From 0.9 m behind the gap the
    lens is so long that nothing beside the door fits in (S04_SH04: she holds the door's edge, the number plate beside it)."""
    entity = str((in_frame[0].get("entity_id") or in_frame[0].get("entityId")) if len(in_frame) == 1 else "")
    person = placed.get(entity)
    if not person or person["lying"] or person["room"] == camera_room or not _gap_door(record, doors, camera_room, person):
        return []
    o = next(o for o in record["openings"] if doors.get(o["openingId"]) == "ajar" and set(o["rooms"]) == {camera_room, person["room"]})
    (ax, ay), (bx, by) = o["span"]
    long = math.hypot(bx - ax, by - ay) or 1.0
    nx, ny = -(by - ay) / long, (bx - ax) / long
    off = (person["x"] - ax) * nx + (person["y"] - ay) * ny
    step, way, here = 0.4, 1.0 if off > 0 else -1.0, (person["x"], person["y"])
    p = (here[0] - nx * way * step, here[1] - ny * way * step)
    others = [(q["x"], q["y"]) for e, q in placed.items() if e != entity]
    if abs(off) < step + BODY or not _room_to_stand(record, person["room"], here, p, doors, others):
        return []
    return [(step, {**placed, entity: {**person, "x": round(p[0], 3), "y": round(p[1], 3)}})]


PAST_THE_LEAF = 0.2  # metres between the farthest a swinging leaf reaches and whoever stands clear of it


def clear_of_the_leaf(record: dict[str, Any], placed: dict[str, dict[str, Any]], doors: dict[str, str],
                      stops: dict[str, str]) -> dict[str, dict[str, Any]]:
    """``placed`` with whoever stops a door only later in this shot standing where its leaf does not reach, straight out from the
    doorway. Their zone's point lay within the leaf's path: the door swung through one leg and the shoe that was to come at the
    last moment stood there from the start (shot 3-5, 2026-12-20). ``stops``: ``{opening ID: entity ID}``. Only on the side the
    leaf swings into, only a door that is not shut, and nobody where there is no room to stand."""
    out = dict(placed)
    for opening_id, who in stops.items():
        me, o = out.get(who), _opening_for(record, opening_id)
        if (not me or not o or o.get("kind") != "door" or not o.get("hinge") or me["lying"] or me["room"] != o.get("swingInto")
                or doors.get(o["openingId"]) not in ("open", "ajar")):
            continue
        hinge = tuple(o["hinge"])
        (ax, ay), (bx, by) = o["span"]
        wide = math.hypot(bx - ax, by - ay) or 1.0
        reach = wide + PAST_THE_LEAF
        if math.hypot(me["x"] - hinge[0], me["y"] - hinge[1]) >= reach:
            continue
        mx, my, nx, ny = (ax + bx) / 2, (ay + by) / 2, -(by - ay) / wide, (bx - ax) / wide
        side = 1.0 if (me["x"] - mx) * nx + (me["y"] - my) * ny > 0 else -1.0
        far = math.sqrt(reach ** 2 - (wide / 2) ** 2)
        there = (round(mx + nx * side * far, 3), round(my + ny * side * far, 3))
        others = [(q["x"], q["y"]) for e, q in out.items() if e != who]
        if _room_to_stand(record, me["room"], there, there, doors, others):
            out[who] = {**me, "x": there[0], "y": there[1]}
    return out


IN_THE_GAP = (0.001, 0.15, 0.3, -0.2)  # metres from the gap's middle toward the hinges: beside the frame, the frame hides half of them
GAP_REACH = 0.8  # metres: whoever has a foot in a door's gap stands no farther from it than this


def at_the_gap(record: dict[str, Any], placed: dict[str, dict[str, Any]], doors: dict[str, str],
               blockers: dict[str, str], inward: float = 0.0) -> dict[str, dict[str, Any]]:
    """``placed`` with whoever keeps a door from closing standing at its gap, on their own side of it. Their zone is one point,
    and it lay 0.8 m behind the door whose gap their foot is in: they were drawn well back in the corridor (shot 3-9,
    2026-12-20). ``blockers``: ``{opening ID: entity ID}``. Nobody moves where there is no room to stand."""
    out = dict(placed)
    for opening_id, who in blockers.items():
        me, o = out.get(who), _opening_for(record, opening_id)
        leaf = door_leaf(o, record, "ajar") if o and me and doors.get(o["openingId"]) == "ajar" else None
        if not leaf or me["lying"] or me["room"] not in o["rooms"]:
            continue
        hinge, tip = leaf
        free = next(tuple(p) for p in o["span"] if not _close(tuple(p), tuple(hinge)))
        wide = math.hypot(free[0] - hinge[0], free[1] - hinge[1]) or 1.0
        ux, uy = (free[0] - hinge[0]) / wide, (free[1] - hinge[1]) / wide
        side = 1.0 if (me["x"] - hinge[0]) * -uy + (me["y"] - hinge[1]) * ux > 0 else -1.0
        gap = ((tip[0] + free[0]) / 2, (tip[1] + free[1]) / 2) if me["room"] == o.get("swingInto") else (
            free[0] - ux * wide * 0.25, free[1] - uy * wide * 0.25)
        gap = (gap[0] - ux * inward, gap[1] - uy * inward)
        others = [(q["x"], q["y"]) for e, q in out.items() if e != who]
        best = None
        for along in range(-8, 5):
            for off in range(4, 17):
                p = (free[0] + ux * along * 0.05 - uy * side * off * 0.05, free[1] + uy * along * 0.05 + ux * side * off * 0.05)
                far = math.hypot(p[0] - gap[0], p[1] - gap[1])
                if far <= GAP_REACH and (best is None or far < best[0]) and _room_to_stand(record, me["room"], p, p, doors, others):
                    best = (far, p)
        if best and best[0] < math.hypot(me["x"] - gap[0], me["y"] - gap[1]):
            out[who] = {**me, "x": round(best[1][0], 3), "y": round(best[1][1], 3)}
    return out


DOORWAY_STEP = 0.15  # metres past the door's line, on the side its leaf opens to: in the doorway, one step out


def _in_the_doorway(record: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]],
                    doors: dict[str, str]) -> dict[str, Any] | None:
    """``{who, openingId, placed}`` with the one inside standing in the open doorway, or None. The Direction's words have
    her "step over the threshold" into the one outside, seen from the side; the zone "inside front door" is a point 0.9 m
    into the room, from where no camera shows both of them and the corridor behind them (S03_SH01, S04_SH01). Only for two
    people in frame on either side of one door that stands open; who steps out is the one its leaf opens away from."""
    people = [placed.get(str(f.get("entity_id") or f.get("entityId"))) for f in in_frame]
    if len(people) != 2 or not all(people) or any(p["lying"] for p in people):
        return None
    o = next((o for o in record.get("openings") or [] if o.get("kind") == "door" and doors.get(o["openingId"]) == "open"
              and set(o["rooms"]) == {p["room"] for p in people}), None)
    if o is None or o.get("swingInto") not in o["rooms"]:
        return None
    me, other = (people if people[1]["room"] == o["swingInto"] else people[::-1])
    (ax, ay), (bx, by) = o["span"]
    long = math.hypot(bx - ax, by - ay) or 1.0
    mx, my, nx, ny = (ax + bx) / 2, (ay + by) / 2, -(by - ay) / long, (bx - ax) / long
    out = 1.0 if (other["x"] - mx) * nx + (other["y"] - my) * ny > 0 else -1.0
    here = {**me, "x": round(mx + nx * out * DOORWAY_STEP, 3), "y": round(my + ny * out * DOORWAY_STEP, 3), "room": o["swingInto"]}
    return {"who": me["entityId"], "openingId": o["openingId"], "placed": {**placed, me["entityId"]: here}}


APPROVED_REACH = 0.8  # metres: as far as a group already steps aside; no step of a plan takes somebody farther from an approved spot
AT_THE_DOOR = 0.3  # metres from the middle line of a doorway: who stands there is in it


def doorway_of(record: dict[str, Any], at: dict[str, Any]) -> str | None:
    """The doorway somebody placed at ``at`` stands in, or None."""
    near = [(_point_segment((at["x"], at["y"]), *(tuple(p) for p in o["span"])), o["openingId"]) for o in record.get("openings") or []
            if o.get("kind") == "door" and o.get("span") and at["room"] in (o.get("rooms") or [])]
    return min(near)[1] if near and min(near)[0] <= AT_THE_DOOR else None


def stands_in(record: dict[str, Any], at: dict[str, Any], key: str) -> bool:
    """Whether somebody placed at ``at`` stands in this doorway; an archway is one too."""
    o = _opening_for(record, key) or {}
    return bool(o.get("span")) and at["room"] in (o.get("rooms") or []) \
        and _point_segment((at["x"], at["y"]), *(tuple(p) for p in o["span"])) <= AT_THE_DOOR


def in_their_doorways(record: dict[str, Any], placed: dict[str, dict[str, Any]], doorways: dict[str, str],
                      doors: dict[str, str]) -> dict[str, dict[str, Any]]:
    """``placed`` with everybody of ``doorways`` ({entity ID: the record's opening ID}) in that doorway, on the side of their own
    zone: staging has them there, and their zone is a point a metre into the room. Beside the leaf of a door part open."""
    out = dict(placed)
    for key in sorted(set(doorways.values())):
        o = _opening_for(record, key)
        who = sorted(e for e, k in doorways.items() if k == key and e in placed)
        if not o or not o.get("span"):
            continue
        (ax, ay), (bx, by) = o["span"]
        if o.get("hinge") and _close(tuple(o["hinge"]), (bx, by)):
            (ax, ay), (bx, by) = (bx, by), (ax, ay)  # from the hinge to the free edge
        long = math.hypot(bx - ax, by - ay) or 1.0
        ux, uy = (bx - ax) / long, (by - ay) / long
        middle = 0.7 if o.get("hinge") and doors.get(o["openingId"]) == "ajar" else 0.5
        for i, e in enumerate(who):
            me = placed[e]
            along = min(max(middle * long + (i - (len(who) - 1) / 2) * 0.4, 0.15), long - 0.15)
            x, y = ax + ux * along, ay + uy * along
            side = 1.0 if (me["x"] - x) * -uy + (me["y"] - y) * ux > 0 else -1.0
            out[e] = {**me, "x": round(x - uy * side * DOORWAY_STEP, 3), "y": round(y + ux * side * DOORWAY_STEP, 3), "lying": False,
                      "room": me["room"] if me["room"] in o["rooms"] else o["rooms"][0]}
    return out


def at_their_things(record: dict[str, Any], placed: dict[str, dict[str, Any]], things: dict[str, str],
                    doors: dict[str, str], way: int = 0, was: dict[str, list[float]] | None = None) -> tuple[dict[str, dict[str, Any]], int]:
    """``placed`` with everybody of ``things`` ({entity ID: the thing of the place staging has them touch}) beside it. Their zone may be
    one the place has no spot for ("by the red wheel"), found only by its room, and is a point that can be metres from what is in their
    hands: no camera then showed both. In the same room, where there is room to stand; else, and near it already, as they were.
    ``way``: which side of the thing, of those that are free; the first is the one nearest to where they were in the shot before
    (``was``: their spots there). Second value: how many sides anybody could be moved to."""
    out, most = dict(placed), 0
    for e, key in sorted(things.items()):
        apart: dict[tuple[float, float], dict[str, dict[str, Any]]] = {}
        for w in by_the_words(record, out, [{"entity_id": e}], doors, {e: key}):
            apart.setdefault((w[e]["x"], w[e]["y"]), w)
        ways = list(apart.values())
        if was and e in was:
            ways.sort(key=lambda w, e=e: math.dist((w[e]["x"], w[e]["y"]), was[e]))
        out, most = ways[min(way, len(ways) - 1)] if ways else out, max(most, len(ways))
    return out, most


def near_their_spots(record: dict[str, Any], people: dict[str, dict[str, Any]], spots: dict[str, dict[str, Any]],
                     free: set[str] | frozenset[str] = frozenset(), held: set[str] | frozenset[str] = frozenset()) -> bool:
    """Whether everybody is still where the approved positions have them: the same room, within ``APPROVED_REACH``, and in a doorway
    only where they were in it (``held``: who stands in one, and stays right there). ``free``: whom staging itself has move for this
    picture (a foot in the gap)."""
    for e, spot in spots.items():
        at = people.get(e)
        if e in free:
            continue
        if at is None or at["room"] != spot["room"] or doorway_of(record, at) != doorway_of(record, spot) \
                or math.hypot(at["x"] - spot["x"], at["y"] - spot["y"]) > (0.05 if e in held or doorway_of(record, spot) else APPROVED_REACH) + 1e-6:
            return False
    return True


def doorway_lines(record: dict[str, Any], plan: dict[str, Any]) -> dict[str, str]:
    """``{entity ID: where they stand}`` for whoever is in a doorway by the approved positions (``inDoorways``)."""
    out = {}
    for e, key in (plan.get("inDoorways") or {}).items():
        o = _opening_for(record, key) or {}
        how = {"open": "open ", "ajar": "half-open " if o.get("ajarAngle") else "partly open "}.get((plan.get("doors") or {}).get(key) or "", "")
        out[e] = f"in the {how}doorway of the {o.get('label') or 'door'}, right on the threshold"
    return out


ARMS = 0.45  # metres between two people who hold each other
HOLDS = 1.3  # ... and never farther than this: somebody lying is held by one who stands beside the bed
INSIDE = 0.35  # metres from a doorway: one step back from the threshold


def held_close(record: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]],
               doors: dict[str, str]) -> dict[str, dict[str, Any]] | None:
    """The two people of the picture, who hold each other in its words, at arm's length of each other; None when it is not
    two standing people, or a wall is between them. Their zones are two points a metre or more apart, so the sketch was
    left out and nothing held the room: the bench of the meadow jumped to the other side (shots 1-3, 1-4, 2026-12-20).
    Through an open doorway they meet in it, each on their own side."""
    ids = [str(f.get("entity_id") or f.get("entityId")) for f in in_frame]
    if len(ids) != 2 or any(e not in placed or placed[e]["lying"] or placed[e].get("posture") not in (None, "", "standing") for e in ids):
        return None
    a, b = placed[ids[0]], placed[ids[1]]
    long = math.hypot(b["x"] - a["x"], b["y"] - a["y"])
    if long <= ARMS:
        return placed
    mx, my, ux, uy = (a["x"] + b["x"]) / 2, (a["y"] + b["y"]) / 2, (b["x"] - a["x"]) / long, (b["y"] - a["y"]) / long
    if a["room"] != b["room"]:
        o = next((o for o in record.get("openings") or [] if set(o["rooms"]) == {a["room"], b["room"]}
                  and doors.get(o["openingId"], "open") == "open"), None)
        if o is None:
            return None
        (ax, ay), (bx, by) = o["span"]
        wide = math.hypot(bx - ax, by - ay) or 1.0
        mx, my, nx, ny = (ax + bx) / 2, (ay + by) / 2, -(by - ay) / wide, (bx - ax) / wide
        side = 1.0 if (b["x"] - mx) * nx + (b["y"] - my) * ny > 0 else -1.0
        ux, uy = nx * side, ny * side
    elif blocked(record, (a["x"], a["y"]), (b["x"], b["y"]), doors):
        return None
    half = INSIDE if a["room"] != b["room"] else ARMS / 2
    return {**placed, ids[0]: {**a, "x": round(mx - ux * half, 3), "y": round(my - uy * half, 3)},
            ids[1]: {**b, "x": round(mx + ux * half, 3), "y": round(my + uy * half, 3)}}


def in_each_others_arms(record: dict[str, Any], placed: dict[str, dict[str, Any]], pairs: list[Any], stays: set[str],
                        doors: dict[str, str], seen: set[str] | None = None) -> tuple[dict[str, dict[str, Any]], list[tuple[str, str]]]:
    """``placed`` with the approved pairs who touch each other within arm's length, however many others are in the picture, and the pairs
    it could do that for. ``held_close`` knows a picture of two only: with a third there, he held an arm whose owner was planned and
    said to be four metres off (free replay ko_b S02_SH02, 2026-12-29). Who sits, lies, ``stays`` (in a doorway, at a thing) or is held by
    more than one is come up to; two who both stay, and where there is no room beside them, are left where they are (review H2, H3). ``seen``: who is in the picture (None: all); nobody else is in the way of it: he hid under the
    mat, on record right between the two, and they were left a metre apart."""
    out, held, busy = dict(placed), [], set()
    seen = set(placed) if seen is None else seen
    pairs = [(a, b) for a, b in (tuple(map(str, pair)) for pair in pairs) if a in placed and b in placed]
    held_by = {e: sum(e in pair for pair in pairs) for pair in pairs for e in pair}
    for a, b in sorted(pairs, key=lambda pair: -max(held_by[e] for e in pair)):
        still = [e for e in (a, b) if e in stays or e in busy or out[e]["lying"] or out[e].get("posture") not in (None, "", "standing")]
        if not still and max(held_by[a], held_by[b]) > 1:
            still = [a if held_by[a] >= held_by[b] else b]
        reach = 0.8 if out[a]["lying"] or out[b]["lying"] else ARMS + (0.1 if still else 0.0)
        near = out if _far(out, a, b) <= reach + 1e-6 else None
        if near is None and not still:
            near = held_close(record, out, [{"entity_id": a}, {"entity_id": b}], doors)
            if near and any(_far(near, e, o) < BODY for e in (a, b) for o in seen & set(near) - {a, b}):  # right where a third one stands
                near = next((x for w, to in ((a, b), (b, a)) if (x := _comes_up(record, placed, out, w, to, reach + 0.1, doors, seen))), None)
        elif near is None and len(still) == 1:
            near = _comes_up(record, placed, out, b if still[0] == a else a, still[0], reach, doors, seen)
        if near is not None:
            out = near
            held.append((a, b))
            busy |= {a, b}
    return out, held


def _comes_up(record: dict[str, Any], spots: dict[str, dict[str, Any]], people: dict[str, dict[str, Any]], who: str, to: str, reach: float,
              doors: dict[str, str], seen: set[str]) -> dict[str, dict[str, Any]] | None:
    """``people`` with ``who`` beside ``to``, on their own side of any doorway, where there is room to stand, and no farther than a step
    from the way between the two approved ``spots``; None where there is no such place."""
    me, at = people[who], people[to]
    here, others = (at["x"], at["y"]), [(q["x"], q["y"]) for e, q in people.items() if e in seen and e not in (who, to)]
    a, b = ((spots[e]["x"], spots[e]["y"]) for e in (who, to))
    toward = math.atan2(me["y"] - at["y"], me["x"] - at["x"])
    for more in (0.0, 0.2, 0.35):
        for turn in (0, 25, -25, 50, -50, 75, -75, 100, -100):
            p = (round(here[0] + (reach + more) * math.cos(toward + math.radians(turn)), 3), round(here[1] + (reach + more) * math.sin(toward + math.radians(turn)), 3))
            if _point_segment(p, a, b) <= APPROVED_REACH and _room_to_stand(record, me["room"], here, p, doors, others):
                return {**people, who: {**me, "x": p[0], "y": p[1]}}
    return None


def a_step_back(record: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]], doors: dict[str, str],
                previous: dict[str, Any] | None) -> dict[str, dict[str, Any]] | None:
    """``placed`` with whoever stood in the open doorway in the shot before, and is now inside it, one step inside: their zone's
    point lay a metre into the room, though the other still stands before them in the same talk and steps up to embrace them
    (shot 3-3, 2026-12-20). None when nobody did."""
    was = (previous or {}).get("inDoorway") or {}
    me, o = placed.get(was.get("entityId")), _opening_for(record, was.get("openingId"))
    framed = {str(f.get("entity_id") or f.get("entityId")) for f in in_frame}
    if (not me or not o or me["lying"] or me["entityId"] not in framed or (previous or {}).get("record") != _record_id(record)
            or doors.get(o["openingId"]) != "open" or me["room"] not in o["rooms"] or me["room"] == o.get("swingInto")
            or not any(p["room"] == o.get("swingInto") for e, p in placed.items() if e in framed)):
        return None
    (ax, ay), (bx, by) = o["span"]
    wide = math.hypot(bx - ax, by - ay) or 1.0
    mx, my, nx, ny = (ax + bx) / 2, (ay + by) / 2, -(by - ay) / wide, (bx - ax) / wide
    off = (me["x"] - mx) * nx + (me["y"] - my) * ny
    if abs(off) <= INSIDE:
        return None
    side = 1.0 if off > 0 else -1.0
    return {**placed, me["entityId"]: {**me, "x": round(mx + nx * side * INSIDE, 3), "y": round(my + ny * side * INSIDE, 3)}}


CHIN = 0.225  # metres from the top of a head to the chin
LOWEST_CUT = 0.7  # metres: a camera lower than this is no longer level with anybody


def under_the_chin(camera: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]], who: set[str],
                   aspect: float) -> dict[str, Any] | None:
    """``camera`` lowered, and level, until the picture's top edge passes at the chin of whom its words cut off there, or None:
    nobody like that, the camera looks up or down on purpose, or somebody whose face is wanted would lose it too."""
    framed = [p for f in in_frame if (p := placed.get(str(f.get("entity_id") or f.get("entityId")))) and not p["lying"]]
    cut = [p for p in framed if p["entityId"] in who]
    if not cut or abs(camera.get("pitch") or 0.0) > 12:
        return None
    fx, fy = _forward(camera["yaw"])
    half = math.tan(math.radians(_vfov(camera["hfov"], aspect)) / 2)

    def reach(p: dict[str, Any]) -> float:
        return max(0.05, (p["x"] - camera["x"]) * fx + (p["y"] - camera["y"]) * fy) * half

    z = min(p["top"] - CHIN - reach(p) for p in cut)
    if z < LOWEST_CUT or z >= camera["z"] or any(p["top"] > z + reach(p) * 0.97 for p in framed if p["entityId"] not in who):
        return None
    return {**camera, "z": round(z, 3), "pitch": 0.0}


def _leaf_room(record: dict[str, Any], o: dict[str, Any], side: str) -> str | None:
    """The room from which this door's hinges, and so its leaf as it closes, are on that side of the picture."""
    if o.get("kind") != "door" or not o.get("hinge"):
        return None
    (ax, ay), (bx, by) = o["span"]
    mid, hinge = ((ax + bx) / 2, (ay + by) / 2), o["hinge"]
    for room_id in o["rooms"]:
        for sign in (1, -1):
            at = (mid[0] - (by - ay) * 0.4 * sign, mid[1] + (bx - ax) * 0.4 * sign)
            if room_of(record, at) == room_id:
                rx, ry = _right(_yaw_to(at, mid))
                if (((hinge[0] - mid[0]) * rx + (hinge[1] - mid[1]) * ry) < 0) == (side == "left"):
                    return room_id
    return None


def _cannot_see(camera: dict[str, Any]) -> bool:
    """The solved camera left the room staging puts it in, or someone in frame is hidden from it."""
    return any(n == "camera_room" or n.endswith(":blocked") for n in camera.get("notes") or [])


def _into_the_gap(record: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]],
                  doors: dict[str, str], camera_room: str,
                  camera_at: tuple[float, float]) -> dict[str, dict[str, Any]] | None:
    """``placed`` with whoever staging frames through an ajar door standing where its gap shows them, or None when
    nobody moves. A zone is one point, and a point in front of a door lies behind the leaf of one that is only ajar: no
    camera on the other side sees it, though two people talk through that gap (Guardians ep.1 S03_SH11). Such a person
    moves along the door's wall, away from the hinge, by the smallest step (at most half a metre) that clears the line to
    the camera's zone point. Nobody else moves, and one no step clears stays where the zone puts them."""
    polygons = _rooms(record)
    out: dict[str, dict[str, Any]] = {}
    for f in in_frame:
        entity = str(f.get("entity_id") or f.get("entityId"))
        person = placed.get(entity)
        if person is None or person["room"] == camera_room:
            continue
        o = next((o for o in record.get("openings") or [] if o.get("kind") == "door" and o.get("hinge")
                  and doors.get(o["openingId"]) == "ajar" and set(o["rooms"]) == {camera_room, person["room"]}), None)
        here = (person["x"], person["y"])
        if o is None or not blocked(record, camera_at, here, doors):
            continue
        hinge, free = o["hinge"], next(p for p in o["span"] if not _close(tuple(p), tuple(o["hinge"])))
        width = math.hypot(free[0] - hinge[0], free[1] - hinge[1])
        ux, uy = (free[0] - hinge[0]) / width, (free[1] - hinge[1]) / width
        there = next((p for p in ((here[0] + ux * s, here[1] + uy * s) for s in GAP_STEPS)
                      if point_in_polygon(p, polygons[person["room"]]["polygon"])
                      and not blocked(record, camera_at, p, doors)), None)
        if there is not None:
            out[entity] = {**person, "x": there[0], "y": there[1]}
    return {**placed, **out} if out else None


# --- projection ----------------------------------------------------------------------------------------------------


def project(pose: dict[str, Any], point: tuple[float, float, float], aspect: float) -> tuple[float, float, float] | None:
    """``(u, v, depth)`` of a world point for a camera ``pose`` (x y z yaw hfov pitch), or None behind the camera."""
    fx, fy = _forward(pose["yaw"])
    rx, ry = _right(pose["yaw"])
    dx, dy, dz = point[0] - pose["x"], point[1] - pose["y"], point[2] - pose["z"]
    depth = dx * fx + dy * fy
    side = dx * rx + dy * ry
    pitch = math.radians(pose.get("pitch") or 0.0)
    up = dz * math.cos(pitch) - depth * math.sin(pitch)
    depth = depth * math.cos(pitch) + dz * math.sin(pitch)
    if depth <= 0.05:
        return None
    tan_h = math.tan(math.radians(pose["hfov"]) / 2)
    tan_v = math.tan(math.radians(_vfov(pose["hfov"], aspect)) / 2)
    return 0.5 + side / (depth * 2 * tan_h), 0.5 - up / (depth * 2 * tan_v), depth


def _box_points(box: list[float], z: list[float],
                corners: list[Any] | None = None) -> list[tuple[float, float, float]]:
    if corners:  # world builder: a turned footprint's own corners
        return [(float(c[0]), float(c[1]), h) for c in corners for h in (z[0], z[1])]
    x0, y0, x1, y1 = box
    return [(x, y, h) for x in (x0, x1) for y in (y0, y1) for h in (z[0], z[1])]


def _centre(obj: dict[str, Any]) -> tuple[float, float]:
    corners = obj.get("corners")
    if corners:
        return (sum(float(c[0]) for c in corners) / len(corners), sum(float(c[1]) for c in corners) / len(corners))
    return ((obj["box"][0] + obj["box"][2]) / 2, (obj["box"][1] + obj["box"][3]) / 2)


def screen_box(pose: dict[str, Any], points: list[tuple[float, float, float]],
               aspect: float, person: bool = False) -> dict[str, float] | None:
    """The screen box of ``points`` (clipped to the frame), with ``area`` (share of the frame) and ``depth``; None when
    nothing of it is in front of the camera and inside the frame. ``person``: only roughly a box, so its corners say where
    they are."""
    projected = [p for p in (project(pose, pt, aspect) for pt in points) if p is not None]
    if not projected:
        return None
    us = [p[0] for p in projected]
    vs = [p[1] for p in projected]
    u0, u1, v0, v1 = min(us), max(us), min(vs), max(vs)
    if len(projected) == len(points) and (u1 < 0 or u0 > 1 or v1 < 0 or v0 > 1):
        return None
    cu0, cu1, cv0, cv1 = max(u0, 0.0), min(u1, 1.0), max(v0, 0.0), min(v1, 1.0)
    if len(projected) < len(points) or u0 < 0 or u1 > 1 or v0 < 0 or v1 > 1:
        # partly outside the frame: what is really inside it, cut at its edges. The box round the corners alone may cover the
        # frame with nothing of the thing in it: a window behind a camera that looks steeply down was "in the middle"
        # (demo 2026-12-19, shot 2-1), so the room was asked for as seen from two sides at once.
        inside = _inside_frame(pose, points, aspect)
        if not inside:
            return None
        if not person:
            cu0, cu1, cv0, cv1 = (min(p[0] for p in inside), max(p[0] for p in inside), min(p[1] for p in inside),
                                  max(p[1] for p in inside))
    return {"u0": round(u0, 4), "u1": round(u1, 4), "v0": round(v0, 4), "v1": round(v1, 4),
            "area": round(max(0.0, cu1 - cu0) * max(0.0, cv1 - cv0), 4),
            "depth": round(min(p[2] for p in projected), 3), "uc": round((cu0 + cu1) / 2, 4)}


def _faces(at: list[Any], points: list[tuple[float, float, float]]) -> list[list[Any]]:
    """The faces of the solid ``points`` are the corners of (a footprint at two heights, or an upright panel), each as its
    corners in order, taken from ``at``."""
    low, high = range(0, len(points), 2), range(1, len(points), 2)
    if len(points) == 4:
        return [[at[0], at[1], at[3], at[2]]]
    cx, cy = sum(points[i][0] for i in low) / len(low), sum(points[i][1] for i in low) / len(low)
    ring = sorted(range(len(low)), key=lambda k: math.atan2(points[low[k]][1] - cy, points[low[k]][0] - cx))
    walls = [[at[low[a]], at[low[b]], at[high[b]], at[high[a]]] for a, b in zip(ring, [*ring[1:], ring[0]], strict=True)]
    return [[at[low[k]] for k in ring], [at[high[k]] for k in ring], *walls]


def _inside_frame(pose: dict[str, Any], points: list[tuple[float, float, float]], aspect: float) -> list[tuple[float, float]]:
    """Where the solid with these corners shows in the frame: the screen points of its outline cut at the frame's edges;
    empty when none of it is in the picture."""
    fx, fy = _forward(pose["yaw"])
    rx, ry = _right(pose["yaw"])
    pitch = math.radians(pose.get("pitch") or 0.0)
    cos, sin = math.cos(pitch), math.sin(pitch)
    tan_h = math.tan(math.radians(pose["hfov"]) / 2)
    tan_v = math.tan(math.radians(_vfov(pose["hfov"], aspect)) / 2)
    at = []  # (across, up, depth), the first two in halves of the frame at depth 1
    for x, y, z in points:
        dx, dy, dz = x - pose["x"], y - pose["y"], z - pose["z"]
        level = dx * fx + dy * fy
        at.append(((dx * rx + dy * ry) / tan_h, (dz * cos - level * sin) / tan_v, level * cos + dz * sin))
    edges = ((0.0, 0.0, 1.0, -0.05), (1.0, 0.0, 1.0, 0.0), (-1.0, 0.0, 1.0, 0.0), (0.0, 1.0, 1.0, 0.0), (0.0, -1.0, 1.0, 0.0))
    out: list[tuple[float, float]] = []
    if any(all(a * p[0] + b * p[1] + c * p[2] + d < 0 for p in at) for a, b, c, d in edges):
        return out  # all of it on the far side of one edge
    for shape in _faces(at, points):
        for a, b, c, d in edges:
            kept = []
            for p, q in zip(shape, [*shape[1:], *shape[:1]], strict=True):
                here, there = (a * k[0] + b * k[1] + c * k[2] + d for k in (p, q))
                if here >= 0:
                    kept.append(p)
                if (here >= 0) != (there >= 0):
                    t = here / (here - there)
                    kept.append(tuple(m + (n - m) * t for m, n in zip(p, q, strict=True)))
            shape = kept
            if not shape:
                break
        out.extend((0.5 + p[0] / (2 * p[2]), 0.5 - p[1] / (2 * p[2])) for p in shape)
    return out


def _sees(record: dict[str, Any], pose: dict[str, Any], targets: list[tuple[float, float]],
          doors: dict[str, str]) -> bool:
    return any(not blocked(record, (pose["x"], pose["y"]), t, doors) for t in targets)


def _object_targets(obj: dict[str, Any], thin: bool = False) -> list[tuple[float, float]]:
    """The points of a thing one of which has to be in sight. ``thin`` (a planned place): never a point outside the thing
    itself. 8 cm into a plate 3 cm deep is the other side of its wall, so a corridor's number plate was seen, named and
    drawn inside the room (demo of 2026-12-19)."""
    if obj.get("corners"):  # world builder: the centre and each corner pulled 15% toward it
        cx, cy = _centre(obj)
        return [(cx, cy), *((cx + (float(c[0]) - cx) * 0.85, cy + (float(c[1]) - cy) * 0.85) for c in obj["corners"])]
    x0, y0, x1, y1 = obj["box"]
    dx = dy = 0.08
    if thin:
        dx, dy = min(dx, (x1 - x0) / 2), min(dy, (y1 - y0) / 2)
    return [((x0 + x1) / 2, (y0 + y1) / 2), (x0 + dx, y0 + dy), (x1 - dx, y0 + dy), (x0 + dx, y1 - dy), (x1 - dx, y1 - dy)]


def _opening_points(opening: dict[str, Any], height: float) -> list[tuple[float, float, float]]:
    (ax, ay), (bx, by) = opening["span"]
    return [(ax, ay, 0.0), (bx, by, 0.0), (ax, ay, height), (bx, by, height)]


LEFT_OUT = "leftOut"  # on a thing of the place, for one shot: it stands there, and this picture is not to show it (``rc4_approved_picture``)


def view(record: dict[str, Any], pose: dict[str, Any], placed: dict[str, dict[str, Any]], doors: dict[str, str],
         aspect: float, min_area: float = 0.002, wanted: set[str] | None = None) -> dict[str, Any]:
    """What ``pose`` sees: openings, objects and people with their screen boxes (only those with a line of sight from
    the camera), and each room seen (the camera's own, and any seen through an opening), in screen order. ``wanted``: what
    the Direction names, kept however small it shows (a fire extinguisher far down a corridor)."""
    rooms = _rooms(record)
    camera_room = room_of(record, (pose["x"], pose["y"]))
    items: list[dict[str, Any]] = []
    for o in record.get("openings") or []:
        height = float(o.get("height") or 2.0)
        box = screen_box(pose, _opening_points(o, height), aspect)
        mid = ((o["span"][0][0] + o["span"][1][0]) / 2, (o["span"][0][1] + o["span"][1][1]) / 2)
        if box and box["area"] >= min_area and not _wall_between(record, pose, mid, o):
            items.append({"kind": "opening", "id": o["openingId"], "label": o.get("label") or o["openingId"],
                          "state": doors.get(o["openingId"], "open" if o.get("kind") != "door" else "closed"),
                          "rooms": list(o["rooms"]), "box": box})
    for obj in record.get("objects") or []:
        if obj.get(LEFT_OUT):
            continue
        box = screen_box(pose, _box_points(obj["box"], obj.get("z") or [0.0, 1.0], obj.get("corners")), aspect)
        if box and box["area"] >= (min_area / 10 if obj["objectId"] in (wanted or ()) else min_area) and _sees(record, pose, _object_targets(obj, planned(record)), doors):
            items.append({"kind": "object", "id": obj["objectId"], "label": obj.get("label") or obj["objectId"],
                          "room": obj["room"], "box": box,
                          **({"doorOf": obj["doorOf"]} if obj.get("doorOf") else {})})
    for entity_id, person in placed.items():
        pts = [(person["x"] + dx, person["y"] + dy, h) for dx in (-0.22, 0.22) for dy in (-0.22, 0.22)
               for h in (0.0, person["top"])]
        box = screen_box(pose, pts, aspect, person=True)
        if box and _sees(record, pose, [(person["x"], person["y"])], doors):
            items.append({"kind": "person", "id": entity_id, "label": person["name"], "room": person["room"],
                          "box": box})
    items.sort(key=lambda it: (it["box"]["uc"], it["box"]["depth"]))
    seen_rooms = {camera_room} if camera_room else set()
    for it in items:
        if it["kind"] == "opening" and it["state"] != "closed":
            seen_rooms.update(it["rooms"])
        elif it.get("room"):
            seen_rooms.add(it["room"])
    return {"cameraRoom": camera_room, "items": items,
            "rooms": [r for r in rooms if r in seen_rooms]}


def _wall_between(record: dict[str, Any], pose: dict[str, Any], mid: tuple[float, float],
                  opening: dict[str, Any]) -> bool:
    """True when a wall other than the opening's own stands between the camera and the opening's middle."""
    p = (pose["x"], pose["y"])
    # Stop just short of the opening so its own wall is not counted: 0.3 m from the wall's line, measured across it, so a
    # camera looking along the wall at a steep angle does not count the doorway's own wall as one between (triage F-1:
    # a low shot toward a door lost the door from its own view). At most a metre back along the line of sight.
    dx, dy = mid[0] - p[0], mid[1] - p[1]
    length = math.hypot(dx, dy) or 1.0
    back = 0.3
    span = opening.get("span") or []
    if len(span) == 2:
        (ax, ay), (bx, by) = span
        wall = math.hypot(bx - ax, by - ay)
        if wall > 1e-9:
            across = abs((bx - ax) * (p[1] - ay) - (by - ay) * (p[0] - ax)) / wall  # the camera's distance to the line
            back = min(max(0.3, 0.3 * length / max(across, 1e-6)), 1.0, length * 0.9)
    q = (mid[0] - dx / length * back, mid[1] - dy / length * back)
    return blocked(record, p, q, {})


# --- the camera ----------------------------------------------------------------------------------------------------


def _screen_word(u: float) -> str:
    return "left" if u < SCREEN_BANDS[0] else "right" if u > SCREEN_BANDS[1] else "center"


_DEPTH_RANK = {"fore": 0, "foreground": 0, "mid": 1, "middle": 1, "back": 2, "background": 2}


def solve_camera(record: dict[str, Any], placed: dict[str, dict[str, Any]], camera: dict[str, Any],
                 in_frame: list[dict[str, Any]], doors: dict[str, str], aspect: float, *,
                 camera_room: str | None = None, previous: dict[str, Any] | None = None,
                 max_down: float | None = None, looks: dict[str, tuple[float, float]] | None = None,
                 max_up: float | None = None, whole: bool = False, through: bool = False,
                 roomy: bool = False, named: dict[str, dict[str, Any]] | None = None,
                 lenses: tuple[float, ...] = (1.0,), floor: bool = False, detail: bool = False,
                 back_to: dict[str, Any] | None = None, out_of: list[dict[str, Any]] | None = None, even: bool = False) -> dict[str, Any]:
    """The camera pose that best keeps what staging says: the shot size at the subject (``camera.toward``), each
    person in frame on the named screen side and in the named depth order, nobody behind a wall, the camera inside a
    room (``camera_room`` when staging puts it on one side of a door), and near the previous shot's side of the action.
    Tries 72 directions and, where the room is too small, shorter distances with a wider lens. Deterministic.

    ``max_down`` (fact authority Slice 5, S5-2; None: unchanged): the camera never looks down more steeply than this
    many degrees; where it would, it is lowered (same position, size and subject) until it does not.

    ``max_up`` (None: unchanged): the same for looking up; where it would be steeper, the camera is raised.

    ``whole`` (False: unchanged): a camera that sees only part of someone past a wall or a door's leaf costs more.

    ``through`` (False: unchanged): looks for a place to see someone through an ajar door's gap, so in steps half as wide
    and with the subject a little off the middle too, where the door's leaf can show beside them.

    ``roomy`` (False: unchanged): also tries wider lenses and stands farther back, for a close shot of two people whose size leaves one of them out.

    ``named`` (``rc3_step4_words.named``; None or empty: unchanged): the things of the place the Direction's words put in the
    picture, and the side of it they are on.

    ``lenses`` ((1.0,): unchanged): how much wider than the shot size the lens may be, to show what the words name.

    ``floor`` (False: unchanged): the Direction has the camera at floor height, whatever a low angle usually means.

    ``detail`` (False: unchanged): the words have this close-up on a thing, not on a face (``rc4_shot_agreement.DETAIL``).

    ``back_to`` (None: unchanged): the camera that showed these same people here earlier (``same_view``); one
    that looks another way costs more.

    ``looks`` (``looks_at``; None or empty: unchanged): where each person looks, so the camera stands where their face
    shows, across the doorway when that is where they look.

    ``out_of`` (None or empty: unchanged): doorways the shot is about (``rc4_door_in_picture``): a camera standing in one and
    looking through it costs more, for from there the picture has no door in it.

    ``even`` (False: unchanged): the depths are approved data (stage 5), so two people at the same one are kept about as far off (``_uneven``)."""
    from app.core import rc4_door_in_picture  # noqa: PLC0415 - it reads this module
    size = str(camera.get("size") or "MS").upper()
    angle = str(camera.get("angle") or "eye").lower()
    visible_h = SHOT_HEIGHT.get(size, SHOT_HEIGHT["MS"])
    subjects = [placed[str(f.get("entity_id") or f.get("entityId"))] for f in in_frame
                if str(f.get("entity_id") or f.get("entityId")) in placed]
    toward_id = str(camera.get("toward") or "")
    toward = placed.get(toward_id) or _opening_subject(record, toward_id)
    target = toward or (subjects[0] if subjects else None)
    if target is None:
        return {"solved": False, "reason": UNPLACED}
    weights = [(s, 2.0 if s is target else 1.0) for s in subjects]
    if target not in subjects:
        weights.append((target, 2.0))
    total = sum(w for _, w in weights)
    aim = (sum(s["x"] * w for s, w in weights) / total, sum(s["y"] * w for s, w in weights) / total)
    if target.get("opening"):
        # Eye level is a person's eyes, never 93% of a door's height (a camera near the ceiling, looking down on it).
        standing = [s["top"] for s in subjects if not s["lying"]]
        eye_of = (sum(standing) / len(standing) if standing else STANDARD_HEIGHT) * EYE_FRACTION
    else:
        eye_of = target["top"] * EYE_FRACTION if not target["lying"] else target["top"] + 0.3
    room_h = min((r.get("height") or 2.4) for r in record.get("rooms") or [{"height": 2.4}])
    z = min(ANGLE_HEIGHT.get(angle, eye_of), room_h - 0.15) if angle != "eye" else min(eye_of, room_h - 0.15)
    if target.get("opening") and size in ("ECU", "CU"):
        aim_z = visible_h / 2 + 0.05  # a door in a close-up is its lower part (a foot in the gap)
    elif target.get("opening") and (angle != "eye" or not subjects):
        aim_z = target["top"] / 2  # its middle; an eye-level shot with someone in it looks level, as at a person
    else:
        aim_z = max(0.3, target["top"] - min(visible_h, target["top"]) / 2) if angle != "eye" else z
    if floor and whole and detail and target.get("opening") and (o := _opening_for(record, toward_id)) and o.get("span"):
        # both sides of the doorway: with one of them out of the frame nobody can tell how far the door is open (3-5)
        visible_h = max(visible_h, BOTH_JAMBS * math.dist(*o["span"]) / aspect)
    if floor:
        z = FLOOR_Z
        if whole and detail and target.get("opening"):
            aim_z = z  # level, as it is told: looking up from there it showed the handle and her waist, not the threshold
    base_vfov = _vfov(BASE_HFOV, aspect)
    d0 = (visible_h / 2) / math.tan(math.radians(base_vfov) / 2)
    rooms = _rooms(record)
    best: tuple[float, dict[str, Any]] | None = None
    dense = through or len(lenses) > 1  # half the steps, and a subject a little off the middle too
    turns = (*AIM_TURNS, 0.1, -0.1) if dense else AIM_TURNS
    faces = [s for s in subjects if not s["lying"]] if whole and not floor else []
    lying = {s["entityId"]: lies(record, s) for s in subjects if s["lying"]} if whole else {}
    heights = [(z, 0.0)]
    if len(faces) > 1 and angle == "low":
        # two faces at once: a camera as low as usual has the nearer one's head over the top of the picture
        heights.append((min(s["top"] * EYE_FRACTION for s in faces) - SLIGHTLY_LOW, 0.0))
    if angle == "high" and any(lying.values()):
        heights += [(h, rise) for h, rise in LOWER_STANDS if aim_z + rise + 0.5 < h < z]
    for step, (stand, rise) in ((s, h) for s in range(144 if dense else 72) for h in heights):
        yaw_from = step * (2.5 if dense else 5.0)  # direction from the target to the camera
        out = _forward(yaw_from)
        for scale in (*DISTANCE_SCALES, *FARTHER) if roomy else DISTANCE_SCALES:
            d = max(MIN_DISTANCE, d0 * scale)
            cx, cy = target["x"] + out[0] * d, target["y"] + out[1] * d
            room = room_of(record, (cx, cy))
            if room is None or _dist_to_edges((cx, cy), rooms[room]["polygon"]) < WALL_MARGIN:
                continue
            vfov = math.degrees(2 * math.atan((visible_h / 2) / d))
            lens = min(MAX_HFOV, max(MIN_HFOV, _hfov_for(vfov, aspect)))
            # a planned place: tilted at the one it looks at, not at the middle between them and someone farther off
            flat = d if whole else math.hypot(aim[0] - cx, aim[1] - cy) or d
            cz = stand
            if max_down is not None and aim_z - stand < -flat * math.tan(math.radians(max_down)):
                cz = max(MIN_CAMERA_Z, aim_z + flat * math.tan(math.radians(max_down)))
            elif max_up is not None and aim_z - stand > flat * math.tan(math.radians(max_up)):
                cz = aim_z - flat * math.tan(math.radians(max_up))
            buried = in_a_thing(record, (cx, cy, cz)) if whole else None
            if buried and not floor:
                # a low camera beside a counter is lifted over it, as long as it still looks up
                over = _top_of(record, buried) + LENS_ROOM + 0.01
                if over < aim_z - 0.2 and in_a_thing(record, (cx, cy, over)) is None:
                    cz, buried = over, None
            pitch = math.degrees(math.atan2(aim_z + rise - cz, flat))
            wedged = whole and _in_the_wedge(record, {"x": cx, "y": cy}, doors)
            # the subject centred, or a fifth of the lens to either side (composition)
            for turn, wider in ((t, w) for w in (WIDER if roomy else lenses) for t in turns):
                hfov = min(MAX_HFOV, lens * wider)
                yaw = (_yaw_to((cx, cy), aim) + turn * hfov) % 360.0
                pose = {"x": cx, "y": cy, "z": cz, "yaw": yaw, "hfov": hfov, "pitch": pitch}
                score, notes = _score(record, pose, placed, in_frame, doors, aspect, target, camera_room, room,
                                      previous, d, d0, **({"low": True} if detail and (floor or angle == "low") else {}))
                if detail and target.get("opening"):
                    at = project(pose, (target["x"], target["y"], aim_z), aspect)
                    if at is None or not 0.25 <= at[0] <= 0.75:
                        score, notes = score + 3.0, [*notes, "detail:out"]  # the thing the close-up is of
                if looks:
                    turned, more = _turned_away(pose, placed, in_frame, looks)
                    score, notes = score + turned, notes + more
                if named:
                    # coming back, nothing the words name is given up to keep the view
                    score += _unnamed_cost(record, pose, named, doors, aspect) * (4.0 if back_to else 1.0)
                if whole:
                    cut, more = _cut_off(record, pose, placed, in_frame, doors)
                    score, notes = score + cut, notes + more
                    if wedged:
                        score, notes = score + 8.0, [*notes, "door_leaf"]
                    score += _faceless(pose, faces, target, aspect)
                    if lying:
                        score += _upside_down(pose, in_frame, lying, stand > aim_z + 0.5, aspect)
                        score += LOWER_STAND * heights.index((stand, rise))
                    if buried:
                        score, notes = score + 8.0, [*notes, "in_furniture"]
                    if through and _leafless(record, pose, placed, in_frame, doors, room, aspect):
                        score += 0.5
                if out_of and rc4_door_in_picture.looks_through(out_of, cx, cy, yaw):
                    score, notes = score + rc4_door_in_picture.IN_DOORWAY, [*notes, "in_doorway"]
                if even:
                    score += _uneven(pose, placed, in_frame, aspect)
                    score += 1.5 * sum(n.endswith(":screen") for n in notes)  # nobody's approved side is given up for a thing's
                    if angle == "high":  # "slightly high" was planned looking down 42 degrees at two who stand close (ko_b S02_SH04)
                        score += max(0.0, -pitch - STEEP) / 10
                if wider > 1.0:
                    score += 0.6 * math.log(wider)
                if floor and target.get("opening"):
                    score += 1.5 * _askew(record, pose, target)
                    if whole and detail:
                        score += 3.0 * _screened(record, pose, math.hypot(target["x"] - cx, target["y"] - cy))
                if roomy:
                    score += _crowds(pose, placed, in_frame, target, aspect)
                if back_to:
                    score += SAME_WAY * min(1.0, _yaw_diff(yaw, back_to["yaw"]) / SAME_WAY_DEG)
                key = score + 0.05 * abs(turn) * 5 + 0.001 * step
                if best is None or key < best[0]:
                    best = (key, {**pose, "room": room, "distance": round(d, 3), "notes": notes,
                                  "score": round(score, 3)})
    if best is None:
        return {"solved": False, "reason": "WORLD_NO_CAMERA_ROOM"}
    pose = best[1]
    return {"solved": True, **{k: (round(v, 3) if isinstance(v, float) else v) for k, v in pose.items()}}


# --- someone lying down ------------------------------------------------------------------------------------------------


def _outline(obj: dict[str, Any]) -> list[tuple[float, float]]:
    if obj.get("corners"):
        return [(float(c[0]), float(c[1])) for c in obj["corners"]]
    x0, y0, x1, y1 = obj["box"]
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def lying_on(record: dict[str, Any], person: dict[str, Any] | None) -> dict[str, Any] | None:
    """The bed, sofa or mat a person lying down lies on, or None (the bare floor, or a record that does not hold it)."""
    if not person or not person.get("lying"):
        return None
    return next((o for o in record.get("objects") or [] if o.get("room") == person["room"] and not o.get("doorOf")
                 and 0.0 < float((o.get("z") or [0.0, 1.0])[1]) <= 1.2
                 and point_in_polygon((person["x"], person["y"]), _outline(o))), None)


def lies(record: dict[str, Any], person: dict[str, Any] | None) -> dict[str, Any] | None:
    """How someone lying down lies: ``{"on": the thing, "way": the direction from the feet to the head, "head", "feet":
    points}``. The pillow is at the end of the bed nearer a wall; with both as near, at the one farther from the room's door.
    None when nothing longer than wide is under them: nobody then says which way they lie."""
    thing = lying_on(record, person)
    if thing is None:
        return None
    c = _outline(thing)
    sides = [((c[0][0] + c[1][0]) / 2, (c[0][1] + c[1][1]) / 2), ((c[2][0] + c[3][0]) / 2, (c[2][1] + c[3][1]) / 2),
             ((c[1][0] + c[2][0]) / 2, (c[1][1] + c[2][1]) / 2), ((c[3][0] + c[0][0]) / 2, (c[3][1] + c[0][1]) / 2)] if len(c) == 4 else []
    if not sides:
        return None
    a, b = sides[:2] if math.dist(*sides[:2]) >= math.dist(*sides[2:]) else sides[2:]
    if math.dist(a, b) < 1.2 * (math.dist(*sides[2:]) if (a, b) == tuple(sides[:2]) else math.dist(*sides[:2])):
        return None
    polygon = _rooms(record)[person["room"]]["polygon"]
    near = {end: _dist_to_edges(end, polygon) for end in (a, b)}
    if abs(near[a] - near[b]) > 0.1:
        head = min(near, key=near.get)
    else:
        doors = [((o["span"][0][0] + o["span"][1][0]) / 2, (o["span"][0][1] + o["span"][1][1]) / 2)
                 for o in record.get("openings") or [] if o.get("kind") == "door" and person["room"] in o["rooms"]]
        head = max(near, key=lambda end: (min((math.dist(end, d) for d in doors), default=0.0), end))
    feet = b if head == a else a
    length = math.dist(head, feet)
    return {"on": thing, "way": ((head[0] - feet[0]) / length, (head[1] - feet[1]) / length), "head": head, "feet": feet}


def wall_beside(record: dict[str, Any], person: dict[str, Any] | None, pose: dict[str, Any]) -> str | None:
    """The side (left or right, as this camera sees it) on which the bed someone lies on has a wall along it, where the
    other side is open to the room; None when neither or both have one, and for a camera across the bed."""
    how = lies(record, person)
    if how is None:
        return None
    wx, wy = how["way"]
    fx, fy = _forward(pose["yaw"])
    along = wx * fx + wy * fy
    if abs(along) < 0.5:
        return None
    outline, polygon = _outline(how["on"]), _rooms(record)[person["room"]]["polygon"]
    mid = ((how["head"][0] + how["feet"][0]) / 2, (how["head"][1] + how["feet"][1]) / 2)
    half = max(abs((x - mid[0]) * wy - (y - mid[1]) * wx) for x, y in outline)
    rx, ry = wy, -wx  # to the right of somebody looking from the feet to the head
    if along < 0:
        rx, ry = -rx, -ry
    free = {side: point_in_polygon((mid[0] + k * rx * (half + 0.3), mid[1] + k * ry * (half + 0.3)), polygon)
            for side, k in (("right", 1), ("left", -1))}
    return None if free["left"] == free["right"] else "right" if free["left"] else "left"


HEAD_DOWN = 2.5  # what it costs a camera to look from the head of the bed to its foot: the face upside down
ACROSS = 1.0  # ... and, looking down on them, from the side: the face and the room then lie on their side


LEANS = 0.01  # ... and for each degree past LEAN_FREE that a body seen from above leans in the picture
LEAN_FREE = 10.0
# How a high angle on somebody in bed may stand too, in metres: (how high the camera stands, how far above the middle of
# them it aims). It still looks down on them, and the wall behind the bed comes into the picture over their head.
LOWER_STANDS = ((1.85, 0.2), (1.6, 0.35))
LOWER_STAND = 0.01  # what each of them costs, the first the least


def _lean(pose: dict[str, Any], how: dict[str, Any], aspect: float) -> float | None:
    """How far from straight up the body of somebody lying down runs in the picture, in degrees (to the right positive).
    The request asks for an upright face, and a body that leans 38 degrees cannot have one: the picture then had the bed
    turned straight and the room behind it askew (demo 2026-12-19, shot 2-1)."""
    z = float((how["on"].get("z") or [0.0, 0.5])[1]) + 0.15
    head, chest = (project(pose, (how["head"][0] - how["way"][0] * m, how["head"][1] - how["way"][1] * m, z), aspect)
                   for m in (0.2, 0.75))
    if not head or not chest:
        return None
    return math.degrees(math.atan2((head[0] - chest[0]) * aspect, chest[1] - head[1]))


def _upside_down(pose: dict[str, Any], in_frame: list[dict[str, Any]],
                 lying: dict[str, dict[str, Any] | None], down: bool, aspect: float) -> float:
    """Somebody lying down is seen from the foot of the bed or from beside it, as a person would look at them: from behind
    their head the face is upside down and the whole room the other way round (demo 2026-12-19, shot 2-1)."""
    fx, fy = _forward(pose["yaw"])
    cost = 0.0
    for f in in_frame:
        how = lying.get(str(f.get("entity_id") or f.get("entityId")))
        if how:
            along = how["way"][0] * fx + how["way"][1] * fy
            cost += HEAD_DOWN * max(0.0, -along) + (ACROSS * (1.0 - abs(along)) if down else 0.0)
            lean = _lean(pose, how, aspect) if down else None
            cost += LEANS * max(0.0, abs(lean) - LEAN_FREE) if lean is not None else 0.0
    return cost


SAME_WAY = 1.5  # what a camera that comes back to the same people costs when it looks SAME_WAY_DEG or more another way
SAME_WAY_DEG = 45.0
LENS_ROOM = 0.08  # metres a camera keeps from a thing it stands beside


def in_a_thing(record: dict[str, Any], at: tuple[float, float, float]) -> str | None:
    """The thing a camera at this point would be inside of: a low one beside a kitchen counter stood in its cupboard, and the
    sketch showed nothing but the inside of it. Over a counter, or under a lamp, is no thing's inside."""
    x, y, z = at
    for obj in record.get("objects") or []:
        low, high = (obj.get("z") or [0.0, 1.0])[:2]
        if obj.get("doorOf") or not low - LENS_ROOM < z < high + LENS_ROOM:
            continue
        outline = [(float(c[0]), float(c[1])) for c in obj.get("corners") or []]
        if not outline:
            x0, y0, x1, y1 = obj["box"]
            outline = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        if point_in_polygon((x, y), outline) or _dist_to_edges((x, y), outline) < LENS_ROOM:
            return str(obj["objectId"])
    return None


SLIGHTLY_LOW = 0.2  # metres under the lower face of two


def _faceless(pose: dict[str, Any], people: list[dict[str, Any]], target: dict[str, Any], aspect: float) -> float:
    """What it costs to have someone of the shot in the picture without their face: over the top of it, or below it. Who the
    camera looks at is framed by the shot size already; a door in a close-up (a foot in its gap) shows nobody's face."""
    if target.get("opening"):
        return 0.0
    cost = 0.0
    for person in people:
        face = project(pose, (person["x"], person["y"], person["top"] * EYE_FRACTION), aspect)
        if person is not target and face and 0.0 < face[0] < 1.0 and not 0.06 < face[1] < 0.94:
            cost += 2.0
    return cost


def _top_of(record: dict[str, Any], object_id: str) -> float:
    return next(float((o.get("z") or [0.0, 1.0])[1]) for o in record["objects"] if o["objectId"] == object_id)


def _askew(record: dict[str, Any], pose: dict[str, Any], target: dict[str, Any]) -> float:
    """How far from square a camera looks at a doorway (0 square, 1 along its wall): at floor height its threshold is the
    line the picture stands on."""
    (ax, ay), (bx, by) = _opening_for(record, target["entityId"])["span"]
    fx, fy = _forward(pose["yaw"])
    return abs((bx - ax) * fx + (by - ay) * fy) / (math.hypot(bx - ax, by - ay) or 1.0)


def _screened(record: dict[str, Any], pose: dict[str, Any], to: float) -> float:
    """How much of a floor camera's picture furniture beside it fills, nearer than ``to`` metres (0 to 1): it lay beside the
    kitchen unit, which then stood before the feet at that side (shot 3-5, 2026-12-20)."""
    start = (pose["x"], pose["y"])
    sides = [(a, b) for o in record.get("objects") or [] if (o.get("box") or o.get("corners")) and (o.get("z") or [0.0])[0] <= pose["z"] < (
        o.get("z") or [0.0, 1.0])[-1] for pts in [_outline(o)] for a, b in zip(pts, pts[1:] + pts[:1], strict=True)]
    hit = 0
    for i in range(21):
        ahead = math.tan(math.radians(pose["hfov"]) / 2) * (i / 10 - 1)
        (fx, fy), (rx, ry) = _forward(pose["yaw"]), _right(pose["yaw"])
        end = (start[0] + (fx + rx * ahead) * to, start[1] + (fy + ry * ahead) * to)
        hit += any(_cross_point(start, end, a, b) is not None for a, b in sides)
    return hit / 21


NAMED_UNSEEN = 0.45  # what it costs a camera not to show a thing the Direction's words name; less than half cutting someone off
NAMED_LATER = 0.15  # ... one only the composition names, which tells the whole shot and not its first picture
NAMED_SIDE = 0.9  # and to show it on the other side of the picture than they say


def _unnamed_cost(record: dict[str, Any], pose: dict[str, Any], named: dict[str, dict[str, Any]], doors: dict[str, str],
                  aspect: float) -> float:
    """The picture's background is the one the Direction wrote: a stone wall and a tree behind two children, a front door
    on the left. The nearest camera that also shows those wins among the ones that show the people as staged."""
    cost = 0.0
    for obj in [*(record.get("objects") or []), *(record.get("openings") or [])]:
        key = obj.get("objectId") or obj.get("openingId")
        if key not in named or obj.get(LEFT_OUT):
            continue
        gone = (NAMED_UNSEEN if named[key]["first"] else NAMED_LATER) * named[key].get("weight", 1.0)
        points = _box_points(obj["box"], obj.get("z") or [0.0, 1.0], obj.get("corners")) if obj.get("objectId") \
            else _opening_points(obj, float(obj.get("height") or 2.0))
        box = screen_box(pose, points, aspect)
        if not box or min(box["u1"], 1.0) - max(box["u0"], 0.0) < min(0.04, 0.4 * (box["u1"] - box["u0"])) or (
                box["area"] < 0.01 and (box["v0"] < 0 or box["v1"] > 1)):  # no more than its sill along the top edge
            cost += gone
        elif obj.get("objectId") and not _sees(record, pose, _object_targets(obj, planned(record)), doors):
            cost += gone
        elif named[key]["side"] and (box["uc"] < 0.5) != (named[key]["side"] == "left"):
            cost += max(NAMED_SIDE, gone) if "weight" in named[key] else NAMED_SIDE
    return cost


BOTH_JAMBS = 1.45  # a floor camera's frame at the doorway, in widths of the doorway
FLOOR_Z = 0.12  # metres: a camera the Direction puts at floor height
NAMED_LENSES = {"MLS": (1.0, 1.25, 1.5, 1.8), "LS": (1.0, 1.25, 1.5, 1.8), "FS": (1.0, 1.25, 1.5, 1.8), "WS": (1.0, 1.25, 1.5)}
NAMED_LENS = (1.0, 1.2, 1.5)  # ... and for the closer sizes, which must stay the size they are called
WIDER = (1.0, 1.25, 1.5, 1.8)  # how much wider than the shot size a lens may be to keep both people in (``roomy``)
FARTHER = (2.4, 2.8, 3.2)  # and how much farther back it may stand, over the shoulder of the nearer one


BURIED = 3.0  # ``_crowds``: the one the picture is about is behind somebody's back, or that back fills most of the frame


def _crowds(pose: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]],
            target: dict[str, Any], aspect: float) -> float:
    """What it costs when the nearer of two people fills the frame or stands in front of the one it looks at."""
    at = project(pose, (target["x"], target["y"], target["top"] * 0.6), aspect)
    rx, ry = _right(pose["yaw"])
    cost = 0.0
    for f in in_frame:
        person = placed.get(str(f.get("entity_id") or f.get("entityId")))
        if person is None or person is target:
            continue
        ends = [project(pose, (person["x"] + rx * k, person["y"] + ry * k, person["top"] * 0.6), aspect)
                for k in (-SHOULDER, SHOULDER)]
        if not all(ends) or at is None:
            cost += 4.0
            continue
        left, right = ends[0][0], ends[1][0]
        cost += (3.0 if left < at[0] < right else 0.0) + 4.0 * max(0.0, min(right, 1.0) - max(left, 0.0) - 0.5)
        # a sliver of a back at the edge shows no face
        cost += 2.0 if min(right, 1.0) - max(left, 0.0) < 0.15 else 0.0
    return cost


def _opening_subject(record: dict[str, Any], staging_id: str) -> dict[str, Any] | None:
    """An opening the camera looks toward, as a subject at the middle of its gap (a door is 'toward' in a close-up of
    a foot in the door)."""
    o = _opening_for(record, staging_id) if staging_id else None
    if o is None:
        return None
    (ax, ay), (bx, by) = o["span"]
    return {"entityId": o["openingId"], "name": o.get("label") or o["openingId"], "x": (ax + bx) / 2,
            "y": (ay + by) / 2, "room": o["rooms"][0], "posture": "standing", "height": float(o.get("height") or 2.0),
            "top": float(o.get("height") or 2.0), "lying": False, "opening": True}


def _score(record: dict[str, Any], pose: dict[str, Any], placed: dict[str, dict[str, Any]],
           in_frame: list[dict[str, Any]], doors: dict[str, str], aspect: float, target: dict[str, Any],
           camera_room: str | None, room: str, previous: dict[str, Any] | None, d: float,
           d0: float, low: bool = False) -> tuple[float, list[str]]:
    """``low``: a close-up of a thing near the floor, where of a person only the feet show: they are judged by those."""
    score, notes = 0.0, []
    depths: list[tuple[int, float, str]] = []
    for f in in_frame:
        entity = str(f.get("entity_id") or f.get("entityId"))
        person = placed.get(entity)
        if person is None:
            continue
        mid_h = 0.1 if low else person["top"] * 0.6
        p = project(pose, (person["x"], person["y"], mid_h), aspect)
        if p is None:
            score += 6
            notes.append(f"{entity}:behind")
            continue
        u, _, depth = p
        want = str(f.get("screen") or "")
        edge = str(f.get("depth") or "") in ("fore", "foreground")
        if not (-0.15 if edge else 0.02) <= u <= (1.15 if edge else 0.98):
            score += 2.5
            notes.append(f"{entity}:out")
        if want and _screen_word(u) != want:
            score += 3 if want != "center" else 1.5
            notes.append(f"{entity}:screen")
        if blocked(record, (pose["x"], pose["y"]), (person["x"], person["y"]), doors):
            score += 8 if person is target else 5  # the person the camera looks toward matters most
            notes.append(f"{entity}:blocked")
        rank = _DEPTH_RANK.get(str(f.get("depth") or ""), 1)
        depths.append((rank, depth, entity))
    for i, (ra, da, ea) in enumerate(depths):
        for rb, db, eb in depths[i + 1:]:
            if ra < rb and da >= db or rb < ra and db >= da:
                score += 2
                notes.append(f"{ea}/{eb}:depth")
    if camera_room and room != camera_room:
        score += 4
        notes.append("camera_room")
    score += 0.6 * abs(math.log(d / d0))
    if previous and previous.get("room") == room and previous.get("axis"):
        a, b = previous["axis"]
        if a in placed and b in placed:
            side_now = _side((pose["x"], pose["y"]), placed[a], placed[b])
            if side_now and previous.get("side") and side_now != previous["side"]:
                score += 1.0
                notes.append("axis")
    return score, notes


def _far(people: dict[str, dict[str, Any]], a: str, b: str) -> float:
    return math.dist((people[a]["x"], people[a]["y"]), (people[b]["x"], people[b]["y"])) if a in people and b in people else 0.0


STEEP = 28.0  # degrees: a high angle that looks down more than this shows the tops of heads
EVEN = 1.5  # two people approved as equally far from the camera may be this many times apart in distance for nothing


def _uneven(pose: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]], aspect: float) -> float:
    """What it costs a camera to have one of two people, approved as equally far from it, some times farther off than the other: the
    nearer one's head filled a picture the approved words call a two-shot (free replay ko_a S02_SH06, 2026-12-29)."""
    far: dict[int, list[float]] = {}
    for f in in_frame:
        person = placed.get(str(f.get("entity_id") or f.get("entityId")))
        if person and f.get("depth") in _DEPTH_RANK and (p := project(pose, (person["x"], person["y"], person["top"] * 0.6), aspect)):
            far.setdefault(_DEPTH_RANK[f["depth"]], []).append(max(0.3, p[2]))
    return sum(max(0.0, math.log2(max(d) / min(d) / EVEN)) for d in far.values() if len(d) > 1)


def looks_at(record: dict[str, Any], placed: dict[str, dict[str, Any]], shot: dict[str, Any]) -> dict[str, tuple[float, float]]:
    """Where each person of a planned place looks: the person they look at, else the person or doorway they face.

    Staging knew that Narin, inside, faces the open door and speaks to Eunho in the corridor, yet the camera was put
    behind her, in the room, and her angry face was drawn looking away from him (paid test 2026-12-19, S04_SH02 and
    S04_SH04). Empty for a shot Direction wants from behind, and for who lies down or looks at nothing placed."""
    if shot.get("fromBehind") or not planned(record):
        return {}
    by_zones = doors_by_zones(record, shot)
    out: dict[str, tuple[float, float]] = {}
    for person in shot.get("people") or []:
        entity = str(person.get("entityId"))
        me = placed.get(entity)
        if me is None or me["lying"]:
            continue
        for at in (person.get("gaze"), person.get("facing")):
            at = str(at or "")
            there = (placed.get(at) or _opening_subject(record, at) or _opening_subject(record, by_zones.get(at, ""))
                     if at and at != entity else None)
            if there is not None and math.hypot(there["x"] - me["x"], there["y"] - me["y"]) > 0.05:
                out[entity] = (there["x"], there["y"])
                break
    return out


FACE_SHOWS = 45.0  # within this many degrees of where someone looks, the camera sees both their eyes
TURNED_AWAY = 100.0  # past this many degrees from where someone looks, the camera sees the back of their head


def _turned_away(pose: dict[str, Any], placed: dict[str, dict[str, Any]], in_frame: list[dict[str, Any]],
                 looks: dict[str, tuple[float, float]]) -> tuple[float, list[str]]:
    """What a camera behind someone costs. Only for someone alone in the frame, who is there for their face: two people
    facing each other are seen as their screen sides put them, and one in the foreground may have their back to it."""
    shown = [f for f in in_frame if str(f.get("depth") or "") not in ("fore", "foreground")]
    if len(shown) != 1:
        return 0.0, []
    entity = str(shown[0].get("entity_id") or shown[0].get("entityId"))
    person, at = placed.get(entity), looks.get(entity)
    if person is None or at is None:
        return 0.0, []
    here = (person["x"], person["y"])
    off = _yaw_diff(_yaw_to(here, at), _yaw_to(here, (pose["x"], pose["y"])))
    if off > TURNED_AWAY:
        return 6.0, [f"{entity}:turned_away"]
    return 0.8 * max(0.0, off - FACE_SHOWS) / (TURNED_AWAY - FACE_SHOWS), []


SHOULDER = 0.28  # half a person's width with some air, m: a camera that sees only their middle cuts them


def _in_the_wedge(record: dict[str, Any], pose: dict[str, Any], doors: dict[str, str]) -> bool:
    """Whether the camera stands between the leaf of a door that is only ajar and that door's wall, or inside the leaf:
    nobody fits there, and it saw the whole doorway as if the leaf were gone (S04_SH04, once its hinge was right)."""
    for o in record.get("openings") or []:
        if doors.get(o["openingId"]) != "ajar" or not (leaf := door_leaf(o, record, "ajar")):
            continue
        (hx, hy), tip = leaf
        free = next(p for p in o["span"] if not _close(tuple(p), tuple(o["hinge"])))
        dx, dy = pose["x"] - hx, pose["y"] - hy
        if math.hypot(dx, dy) > math.hypot(tip[0] - hx, tip[1] - hy) + WALL_MARGIN:
            continue
        a, b = (tip[0] - hx, tip[1] - hy), (free[0] - hx, free[1] - hy)
        turn = a[0] * b[1] - a[1] * b[0]  # which way round from the leaf to the wall
        wide = math.hypot(*a)
        from_leaf = (a[0] * dy - a[1] * dx) / wide * (1 if turn > 0 else -1)
        from_wall = (b[0] * dy - b[1] * dx) / wide * (1 if turn > 0 else -1)
        if from_leaf > -WALL_MARGIN and from_wall < 0 and dx * a[0] + dy * a[1] > 0:
            return True
    return False


def leaf_span(record: dict[str, Any], o: dict[str, Any], pose: dict[str, Any], state: str,
              aspect: float = 16 / 9) -> tuple[float, float] | None:
    """How much of the frame's width (0 to 1) an ajar or open door's leaf covers, or None when it is outside the frame."""
    leaf = door_leaf(o, record, state) if o.get("kind") == "door" else None
    if not leaf:
        return None
    (ax, ay), (bx, by) = leaf
    seen = [p[0] for t in range(21) if (p := project(
        pose, (ax + (bx - ax) * t / 20, ay + (by - ay) * t / 20, pose["z"]), aspect)) and 0 <= p[0] <= 1]
    return (min(seen), max(seen)) if len(seen) > 1 else None


LEAF_SHOWN = 0.12  # of the frame's width: a door that is only ajar reads as one when at least this much of its leaf shows


def _leafless(record: dict[str, Any], pose: dict[str, Any], placed: dict[str, dict[str, Any]],
              in_frame: list[dict[str, Any]], doors: dict[str, str], room: str, aspect: float) -> bool:
    """A camera that sees someone through an ajar door and not its leaf: the door was not read as a door at all."""
    for f in in_frame:
        person = placed.get(str(f.get("entity_id") or f.get("entityId")))
        for o in record.get("openings") or []:
            if person and person["room"] != room and set(o["rooms"]) == {room, person["room"]} \
                    and doors.get(o["openingId"]) == "ajar":
                span = leaf_span(record, o, pose, "ajar", aspect)
                return not span or span[1] - span[0] < LEAF_SHOWN
    return False


def _other_side(record: dict[str, Any], placed: dict[str, dict[str, Any]], shot: dict[str, Any],
                in_frame: list[dict[str, Any]], doors: dict[str, str]) -> str | None:
    """The room of the one a person alone in frame looks at across a doorway that is not closed, when staging names no side
    for the camera: theirs is the side to see that face from. From her own side of the door Narin was angry at nobody, in an
    empty room (S04_SH04, drawn 2026-12-19)."""
    if shot.get("fromBehind") or len(in_frame) != 1:
        return None
    entity = str(in_frame[0].get("entity_id") or in_frame[0].get("entityId"))
    me = placed.get(entity)
    tight = str((shot.get("camera") or {}).get("size") or "").upper() in ("ECU", "CU")
    gaze = next((str(p.get("gaze") or "") for p in shot.get("people") or [] if str(p.get("entityId")) == entity), "")
    them = placed.get(gaze)
    if not me or not them or me.get("lying") or them["room"] == me["room"]:
        return None
    states = {doors.get(o["openingId"]) for o in record.get("openings") or []
              if o.get("kind") == "door" and set(o["rooms"]) == {me["room"], them["room"]}}
    if "open" in states or ("ajar" in states and not tight):
        return them["room"]
    # A face that fills the frame, past a door that is only ajar: the leaf would cover half of it. From her own side of it,
    # beside the gap she looks at (S05_SH02: the Direction's words are "inside the front door").
    return me["room"] if "ajar" in states else None


def _cut_off(record: dict[str, Any], pose: dict[str, Any], placed: dict[str, dict[str, Any]],
             in_frame: list[dict[str, Any]], doors: dict[str, str]) -> tuple[float, list[str]]:
    """What a camera costs that sees someone's middle but not their sides: a wall beside a doorway, or the door's own
    leaf, covers half of them (S04_SH02 and S05_SH01 of the 2026-12-19 paid test stood against the door frame)."""
    cost, notes, here = 0.0, [], (pose["x"], pose["y"])
    for f in in_frame:
        entity = str(f.get("entity_id") or f.get("entityId"))
        person = placed.get(entity)
        if person is None or person.get("lying") or blocked(record, here, (person["x"], person["y"]), doors):
            continue
        dx, dy = person["x"] - here[0], person["y"] - here[1]
        far = math.hypot(dx, dy) or 1.0
        sides = [(person["x"] - dy / far * s, person["y"] + dx / far * s) for s in (SHOULDER, -SHOULDER)]
        cut = sum(blocked(record, here, side, doors) for side in sides)
        if cut:
            cost += 2.0 * cut
            notes.append(f"{entity}:cut")
    return cost, notes


def _side(p: tuple[float, float], a: dict[str, Any], b: dict[str, Any]) -> int:
    v = (b["x"] - a["x"]) * (p[1] - a["y"]) - (b["y"] - a["y"]) * (p[0] - a["x"])
    return 1 if v > 0 else -1 if v < 0 else 0


WHOLE_PICTURE_YAW = 40.0  # a whole room picture only for a camera looking within this of the picture's camera
WHOLE_PICTURE_SHARE = 0.6  # ... that sees mostly what the picture shows
LOOK_PICTURE_YAW = 60.0  # a look-only picture of the camera's room: taken looking within this of the camera
BEYOND_PICTURE_YAW = 45.0  # a room seen through a doorway: its picture taken looking within this of the camera

# --- references ----------------------------------------------------------------------------------------------------


def picture_view(record: dict[str, Any], picture: dict[str, Any], aspect: float) -> set[str]:
    """The fixed things (openings, objects) a picture's own camera sees, by the same projection; a picture drawn from
    farther back (``pose["back"]``) shows what that camera sees."""
    pose = {**picture["pose"], "pitch": picture["pose"].get("pitch", 0.0)}
    state = "open"
    if pose.get("back"):
        from app.core import rc3_posed_view

        record, pose = rc3_posed_view.drawn_from(record, picture["room"], pose)
        state = "closed"  # as that tool draws a door, unless asked
    seen = view(record, pose, {}, {o["openingId"]: state for o in record.get("openings") or []}, aspect)
    return {it["id"] for it in seen["items"] if it["kind"] in ("object", "opening")}


def choose_references(record: dict[str, Any], pose: dict[str, Any], seen: dict[str, Any], aspect: float,
                      max_crops: int = 2) -> dict[str, Any]:
    """Which approved pictures show this view. A whole room picture when its camera stood in the same room looking
    within ``WHOLE_PICTURE_YAW`` of this camera and shares most of what this camera sees; otherwise crops of the
    biggest things in view that a picture shows (the door first; a picture of the camera's own room first), at most
    ``max_crops``; for a room seen through an open doorway, its picture taken looking within ``BEYOND_PICTURE_YAW`` of
    this camera (``beyond``); and the rooms in view with no picture (``missing``). Never a picture of a room the camera
    neither stands in nor sees."""
    in_view = {it["id"] for it in seen["items"] if it["kind"] in ("object", "opening")}
    pictures = record.get("pictures") or []
    whole = None
    for pic in pictures:
        if pic.get("room") != seen["cameraRoom"] or pic.get("lookOnly"):
            continue
        overlap = picture_view(record, pic, aspect) & in_view
        # Fact authority (review H2): with nothing fixed in view (a person against a wall), a picture of the same room
        # looking the same way shows what is behind them.
        share = len(overlap) / len(in_view) if in_view else 1.0
        if _yaw_diff(pic["pose"]["yaw"], pose["yaw"]) <= WHOLE_PICTURE_YAW and share >= WHOLE_PICTURE_SHARE:
            whole = {"pictureId": pic["pictureId"], "share": round(share, 3),
                     "yawDiff": round(_yaw_diff(pic["pose"]["yaw"], pose["yaw"]), 1)}
            break
    crops: list[dict[str, Any]] = []
    if whole is None:
        ranked = sorted((it for it in seen["items"] if it["kind"] in ("object", "opening")),
                        key=lambda it: (it["kind"] != "opening", -it["box"]["area"]))
        for it in ranked:
            # A picture taken in the camera's own room first: a door seen from the corridor is its corridor face.
            ordered = sorted(pictures, key=lambda p: p.get("room") != seen["cameraRoom"])
            pic = next((p for p in ordered if it["id"] in (p.get("crops") or {})), None)
            if pic is None:
                continue
            crops.append({"pictureId": pic["pictureId"], "id": it["id"], "label": it["label"],
                          "box": list(pic["crops"][it["id"]])})
            if len(crops) >= max_crops:
                break
    # A look-only picture of the camera's room (walls, floor and light, no fixed thing in it), taken looking within
    # ``LOOK_PICTURE_YAW`` of this camera: when no whole picture was chosen.
    look = None
    if whole is None:
        for pic in pictures:
            if (pic.get("lookOnly") and pic.get("room") == seen["cameraRoom"]
                    and _yaw_diff(pic["pose"]["yaw"], pose["yaw"]) <= LOOK_PICTURE_YAW):
                look = {"pictureId": pic["pictureId"], "yawDiff": round(_yaw_diff(pic["pose"]["yaw"], pose["yaw"]), 1)}
                break
    # A room seen through an open doorway: its picture taken looking the same way, at most one.
    beyond = None
    for room in seen["rooms"]:
        if room == seen["cameraRoom"]:
            continue
        candidates = [p for p in pictures if p.get("room") == room and not p.get("lookOnly")]
        if not candidates:
            continue
        best = min(candidates, key=lambda p: _yaw_diff(p["pose"]["yaw"], pose["yaw"]))
        if _yaw_diff(best["pose"]["yaw"], pose["yaw"]) <= BEYOND_PICTURE_YAW:
            beyond = {"pictureId": best["pictureId"], "room": room,
                      "yawDiff": round(_yaw_diff(best["pose"]["yaw"], pose["yaw"]), 1)}
            break
    pictured_rooms = {p.get("room") for p in pictures} | {r for p in pictures for r in p.get("alsoShows") or []}
    missing = [r for r in seen["rooms"] if r not in pictured_rooms]
    return {"whole": whole, "crops": crops, "look": look, "beyond": beyond, "missing": missing}


# --- text ----------------------------------------------------------------------------------------------------------


def _landmark(fraction: float) -> str:
    best = min(LANDMARKS, key=lambda lm: abs(lm[0] - fraction))
    return best[1]


def _height_relation(top: float, person: dict[str, Any]) -> str:
    h = person["height"]
    if top >= h:
        above = top - h
        return (f"its top is about {round(above * 100 / 5) * 5:.0f} cm above {person['name']}'s head"
                if above >= 0.05 else f"its top is level with {person['name']}'s head")
    return f"it reaches about {person['name']}'s {_landmark(top / h)}"


def _people_relation(a: dict[str, Any], b: dict[str, Any]) -> str:
    diff = a["height"] - b["height"]
    heads = diff / (HEAD * a["height"])
    if heads >= 0.8:
        words = "about a head taller than" if heads < 1.4 else f"about {round(heads)} heads taller than"
    elif heads >= 0.35:
        words = "about half a head taller than"
    else:
        return f"{a['name']} and {b['name']} are about the same height"
    return f"{a['name']} is {words} {b['name']} ({b['name']}'s eyes come to about {a['name']}'s {_landmark(b['height'] * EYE_FRACTION / a['height'])})"


def heights_shown(placed: dict[str, dict[str, Any]], seen: dict[str, Any]) -> list[dict[str, Any]]:
    """The people whose height SCALE states: in view, with a height the record holds, tallest first."""
    in_view_people = {it["id"] for it in seen.get("items") or [] if it["kind"] == "person"}
    return [p for p in sorted(placed.values(), key=lambda p: -p["height"])
            if p["entityId"] in in_view_people and p.get("heightKnown", True)]


def heights_sent(plan: dict[str, Any] | None) -> set[str]:
    """CC-4 (Phase B review M-1): the entity IDs whose height a shot's SCALE block stated (``heights_shown``)."""
    if not isinstance(plan, dict) or not plan.get("scale"):
        return set()
    return {p["entityId"] for p in heights_shown(plan.get("placed") or {}, plan.get("view") or {})}


def scale_lines(record: dict[str, Any], placed: dict[str, dict[str, Any]], seen: dict[str, Any],
                props: list[str] | None = None) -> list[str]:
    """SCALE facts for what is in view: each person's height, the tallest two compared, each door and archway in view,
    and each large object in view in the camera's own room, against the tallest standing person in the shot; hand
    props by their size. Only those, so the block stays short."""
    # Slice 2 (D7): a person whose height the record does not hold is never measured against anything.
    people = sorted((p for p in placed.values() if not p["lying"] and p.get("heightKnown", True)),
                    key=lambda p: -p["height"])
    in_view_people = {it["id"] for it in seen["items"] if it["kind"] == "person"}
    lines: list[str] = []
    shown = heights_shown(placed, seen)
    if shown:
        lines.append("; ".join(f"{p['name']} is about {p['height']:.2f} m tall" for p in shown) + ".")
    if len(shown) >= 2 and not shown[0]["lying"] and not shown[1]["lying"]:
        lines.append(_people_relation(shown[0], shown[1]) + ".")
    tallest = next((p for p in people if p["entityId"] in in_view_people), people[0] if people else None)
    openings = {o["openingId"]: o for o in record.get("openings") or []}
    objects = {o["objectId"]: o for o in record.get("objects") or []}
    for it in seen["items"]:
        if it["kind"] == "opening":
            o = openings[it["id"]]
            h, w = float(o.get("height") or 2.0), _span_length(o)
            line = f"The {it['label']} is about {h:.2f} m tall and {w:.2f} m wide"
            lever = o.get("leverHeight")
            if tallest:
                line += f": {_height_relation(h, tallest)}"
                if lever:
                    line += f"; its handle is at about {tallest['name']}'s {_landmark(float(lever) / tallest['height'])}"
            lines.append(line + ".")
        elif it["kind"] == "object" and it["box"]["area"] >= 0.01 and it.get("room") == seen.get("cameraRoom"):
            # Only the camera's own room: a thing seen through a doorway is far and small, and its line costs words.
            obj = objects[it["id"]]
            if obj.get("scaleNote"):
                lines.append(f"The {it['label']}: {obj['scaleNote']}.")
            elif tallest:
                bottom, top = (float(v) for v in (obj.get("z") or [0, 1]))
                if bottom > 0.2:  # mounted: say where it sits, not a height it does not have
                    lines.append(f"The {it['label']} sits about {bottom:.1f} to {top:.1f} m above the floor: "
                                 f"{_height_relation(top, tallest)}.")
                else:
                    lines.append(f"The {it['label']} is about {top:.2f} m high: {_height_relation(top, tallest)}.")
    for prop_id in props or []:
        prop = next((p for p in record.get("props") or [] if prop_id in (p.get("ids") or [p.get("propId")])), None)
        if prop:
            lines.append(f"The {prop['label']} is {prop['size']}.")
    return lines


def _span_length(opening: dict[str, Any]) -> float:
    (ax, ay), (bx, by) = opening["span"]
    return math.hypot(bx - ax, by - ay)


def pose_of(cam: dict[str, Any]) -> dict[str, Any]:
    return {k: cam.get(k, 0.0) for k in ("x", "y", "z", "yaw", "hfov", "pitch")}


def object_words(record: dict[str, Any], obj: dict[str, Any]) -> str:
    """World builder (W8): an object of an approved layout as the image model is told it: its size, how it stands
    (its back against a wall, or which way its front faces) and, mounted, its height above the floor."""
    size = obj["size"]
    rotation = obj.get("rotation")
    if rotation is None:  # which side is its front is not approved: its footprint, the longer side first
        long, short = max(size["w"], size["d"]), min(size["w"], size["d"])
        parts = [f"{long:.2f} × {short:.2f} m footprint, {size['h']:.2f} m high"]
    else:
        parts = [f"{size['w']:.2f} m wide, {size['d']:.2f} m deep, {size['h']:.2f} m high"]
    bottom = float((obj.get("z") or [0.0])[0])
    if bottom > 0.05:
        parts.append(f"mounted {bottom:.2f} m above the floor")
    if rotation is not None:
        back = obj.get("back") or "back"
        front = obj.get("front") or "front"
        against = _wall_behind(record, obj)
        parts.append(f"its {back} against the {_compass(float(rotation) + 180)} wall" if against
                     else f"its {front} facing {_compass(float(rotation))}")
    return ", ".join(parts)


def _wall_behind(record: dict[str, Any], obj: dict[str, Any]) -> bool:
    """The object's back edge lies within 0.15 m of a wall of its room."""
    corners = obj.get("corners") or []
    if len(corners) != 4:
        return False
    back = ((corners[0][0] + corners[1][0]) / 2, (corners[0][1] + corners[1][1]) / 2)  # corners 0-1: the back edge
    room = next((r for r in record.get("rooms") or [] if r.get("roomId") == obj.get("room")), None)
    if room is None:
        return False
    poly = room["polygon"]
    return any(_point_segment(back, poly[i], poly[(i + 1) % len(poly)]) <= 0.15 for i in range(len(poly)))


def _point_segment(p: Any, a: Any, b: Any) -> float:
    ax, ay, bx, by = float(a[0]), float(a[1]), float(b[0]), float(b[1])
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def door_words(record: dict[str, Any], o: dict[str, Any], pose: dict[str, Any], camera_room: Any) -> str:
    """World builder (W8): a doorway's size, the side its hinge is on as this camera sees it, and which way it opens."""
    rooms = _rooms(record)
    width = _span_length(o)
    out = f"{width:.2f} m wide, {float(o.get('height') or 2.0):.2f} m tall"
    if o.get("kind") == "door" and o.get("hinge"):
        edge = hinge_edge(o, pose)
        if edge:
            out += f", {HINGED} {edge} edge as seen here"
        into = o.get("swingInto")
        if into:
            label = rooms.get(into, {}).get("label") or "the other side"
            out += (f", {OPENING_INTO} {label}, toward the camera" if into == camera_room
                    else f", {OPENING_INTO} {label}, away from the camera")
    return out


def hinge_edge(o: dict[str, Any], pose: dict[str, Any]) -> str | None:
    """The edge of the doorway a door's hinges are on as this camera sees it, "left" or "right"; None when it has none, or
    the camera does not see both edges before it."""
    hinge = o.get("hinge")
    if o.get("kind") != "door" or not hinge:
        return None
    other = o["span"][1] if _same(o["span"][0], hinge) else o["span"][0]
    a, b = project(pose, (float(hinge[0]), float(hinge[1]), 1.0), 16 / 9), \
        project(pose, (float(other[0]), float(other[1]), 1.0), 16 / 9)
    return None if a is None or b is None else "left" if a[0] < b[0] else "right"


def leaf_seen(record: dict[str, Any], o: dict[str, Any], pose: dict[str, Any], state: str,
              aspect: float = 16 / 9) -> dict[str, Any] | None:
    """How this camera sees the leaf of a door that is not closed: ``{"edge": the side of the doorway it is fixed to,
    "way": where it stretches from there (its handle is at that end), "edgeOn": seen along its own plane, "wide": how much
    of the frame's width it covers}``; None for a closed door, one without hinges, or a leaf outside the frame. A wide open
    leaf may stretch away from its doorway, so its handle is not where the closed door has it (demo 2026-12-19: hinges on
    the right, and the handle asked for on the left)."""
    leaf, span = door_leaf(o, record, state) if state != "closed" else None, leaf_span(record, o, pose, state, aspect)
    if not leaf or not span:
        return None
    hinge, other = leaf[0], o["span"][1] if _same(o["span"][0], leaf[0]) else o["span"][0]
    edge = _turns(pose, hinge, (float(other[0]), float(other[1])))
    way = _turns(pose, hinge, leaf[1])
    if not edge or not way:
        return None
    fx, fy = _forward(pose["yaw"])
    back = (leaf[1][0] - hinge[0]) * fx + (leaf[1][1] - hinge[1]) * fy  # how much farther off its free end is than its hinges
    return {"edge": "left" if edge == "right" else "right", "way": way, "wide": span[1] - span[0],
            "edgeOn": span[1] - span[0] < LEAF_EDGE_ON,
            **({"runsBack": True} if back > RUNS_BACK * math.dist(hinge, leaf[1]) and span[1] - span[0] < LEAF_STRIP else {})}


def leaf_face(record: dict[str, Any], o: dict[str, Any], pose: dict[str, Any], state: str) -> str | None:
    """The room whose side of a door this camera sees: the one the side turns to when the door is closed. An open leaf that
    swung into the far room shows, from here, the side that room sees closed, with its own handle and its own colour."""
    leaf, closed = door_leaf(o, record, state), door_leaf(o, record, "closed")
    if not leaf or not closed:
        return None

    def side(line: tuple[Any, Any], at: tuple[float, float]) -> float:
        (ax, ay), (bx, by) = line
        return (bx - ax) * (at[1] - ay) - (by - ay) * (at[0] - ax)

    here = side(leaf, (pose["x"], pose["y"]))
    (ax, ay), (bx, by) = closed
    mid, length = ((ax + bx) / 2, (ay + by) / 2), math.hypot(bx - ax, by - ay) or 1.0
    rooms = _rooms(record)
    for room in o.get("rooms") or []:
        for k in (0.3, -0.3):
            at = (mid[0] - k * (by - ay) / length, mid[1] + k * (bx - ax) / length)
            if room in rooms and point_in_polygon(at, rooms[room]["polygon"]) and here and (side(closed, at) > 0) == (here > 0):
                return str(room)
    return None


def turned_leaves(record: dict[str, Any], plan: dict[str, Any]) -> dict[str, str]:
    """``{opening ID: room}`` of the doors in view that stand open so that this camera sees the side the OTHER room sees when
    they are closed. A picture of the camera's own room shows such a door's wrong side: its handle was copied to the hinges
    (demo 2026-12-19, shot 3-1)."""
    out: dict[str, str] = {}
    if not planned(record) or in_doorway(record, plan):
        return out
    pose, aspect = pose_of(plan["camera"]), plan.get("aspect") or 16 / 9
    for it in plan["view"]["items"]:
        o = _opening_for(record, it["id"]) if it["kind"] == "opening" and it["state"] != "closed" else None
        leaf = leaf_seen(record, o, pose, it["state"], aspect) if o and o.get("kind") == "door" else None
        if not leaf or leaf["edgeOn"]:
            continue
        face = leaf_face(record, o, pose, it["state"])
        if face and face != plan["camera"]["room"]:
            out[it["id"]] = face
    return out


DOOR_MARGIN = 0.06  # of a picture's width, kept clear on each side of a door that is cut out of it
STRIP = 0.4  # a picture cut to less of its width than this no longer shows what a room looks like


def without_doors(record: dict[str, Any], picture: dict[str, Any], doors: Any, aspect: float) -> tuple[float, float] | None:
    """The widest part of a stored picture's width with none of ``doors`` in it: ``(0.0, 1.0)`` when it shows none; None when
    what is left is too little to show the room."""
    pose = {**picture["pose"], "pitch": picture["pose"].get("pitch", 0.0)}
    if pose.get("back"):
        from app.core import rc3_posed_view

        record, pose = rc3_posed_view.drawn_from(record, picture["room"], pose)
    taken = []
    for o in record.get("openings") or []:
        box = screen_box(pose, _opening_points(o, float(o.get("height") or 2.0)), aspect) if o["openingId"] in doors else None
        if box:
            taken.append((max(0.0, box["u0"] - DOOR_MARGIN), min(1.0, box["u1"] + DOOR_MARGIN)))
    if not taken:
        return 0.0, 1.0
    free, at = [], 0.0
    for u0, u1 in sorted(taken):
        free.append((at, u0))
        at = max(at, u1)
    free.append((at, 1.0))
    best = max(free, key=lambda x: x[1] - x[0])
    return best if best[1] - best[0] >= STRIP else None


def face_crops(record: dict[str, Any], plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The cuts of ``plan``'s references with each turned door's own side: taken from a picture of the room that side turns
    to, marked ``face``; one that only a picture of the wrong side shows is left out (the words say what it is like)."""
    turned = turned_leaves(record, plan)
    if not turned:
        return plan["references"]["crops"]
    out = [c for c in plan["references"]["crops"] if c["id"] not in turned]
    labels = {it["id"]: it["label"] for it in plan["view"]["items"]}
    faces = []
    for door, room in turned.items():
        pic = next((p for p in record.get("pictures") or [] if p.get("room") == room and door in (p.get("crops") or {})), None)
        if pic:
            faces.append({"pictureId": pic["pictureId"], "id": door, "label": labels[door], "box": list(pic["crops"][door]),
                          "face": room})
    return [*faces, *out]


RUNS_BACK = 0.7  # of the leaf's length: an open leaf that goes this much away from the camera is foreshortened to a strip
LEAF_STRIP = 0.3  # ... of no more than this much of the frame's width
LEAF_EDGE_ON = 0.04  # of the frame's width: a leaf this narrow is seen along its own plane


def _turns(pose: dict[str, Any], start: tuple[float, float], end: tuple[float, float]) -> str | None:
    """Whether going from ``start`` to ``end`` goes "left" or "right" as this camera sees it, also when an end is behind
    the camera; None along its own line of sight."""
    ax, ay = start[0] - pose["x"], start[1] - pose["y"]
    bx, by = end[0] - start[0], end[1] - start[1]
    turn = ax * by - ay * bx  # positive: counter-clockwise on the plan
    rx, ry = _right(pose["yaw"])
    fx, fy = _forward(pose["yaw"])
    if abs(turn) < 1e-6 * max(1.0, math.hypot(ax, ay) * math.hypot(bx, by)):
        return None
    return "left" if (turn > 0) == (fx * ry - fy * rx < 0) else "right"


def _same(p: Any, q: Any) -> bool:
    return abs(float(p[0]) - float(q[0])) < 1e-6 and abs(float(p[1]) - float(q[1])) < 1e-6


def _compass(yaw: float) -> str:
    return ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")[
        int(((yaw % 360) + 22.5) // 45) % 8]


def across(record: dict[str, Any], plan: dict[str, Any]) -> str | None:
    """The room beyond a doorway that a planned place's shot looks into, at the one it is about; None otherwise."""
    if not planned(record):
        return None
    cam = plan["camera"]["room"]
    return next((p["room"] for p in (plan.get("placed") or {}).values()
                 if p["name"] == plan.get("lookingAt") and p["room"] != cam), None)


DOORWAY_SHARE = 0.85  # this much of the frame's width is the far room: the camera is in its open doorway


def in_doorway(record: dict[str, Any], plan: dict[str, Any]) -> str | None:
    """The far room, when a planned place's camera looks into it from so near an open doorway that the room fills the
    frame: of the door and the near room hardly anything shows, and naming them had them drawn (S04_SH02 of the
    2026-12-19 paid test: door, corridor and room side by side, the room's things on the wrong side). None otherwise,
    and at a door that is only ajar while its leaf shows: such a shot is about that leaf."""
    far, cam = across(record, plan), plan["camera"]
    if not far:
        return None
    for key, state in (plan.get("doors") or {}).items():
        o = _opening_for(record, key) or {}
        if {far, cam["room"]} <= set(o.get("rooms") or []) and state != "open" and (
                state != "ajar" or leaf_span(record, o, pose_of(cam), state, plan.get("aspect") or 16 / 9)):
            return None
    here, rays, hits = (cam["x"], cam["y"]), 21, 0
    for i in range(rays):
        out = _forward(cam["yaw"] + (i / (rays - 1) - 0.5) * cam["hfov"])
        for step in range(1, 120):
            p = (here[0] + out[0] * step * 0.05, here[1] + out[1] * step * 0.05)
            if blocked(record, here, p, plan.get("doors")):
                break
            if room_of(record, p) == far:
                hits += 1
                break
    return far if hits / rays >= DOORWAY_SHARE else None


def camera_words(record: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """Where a shot's camera stands, in a few words for the one who writes the frame's text: its room, whom it looks at,
    the doorway it looks through, and what it sees behind them, left to right."""
    rooms, cam, seen = _rooms(record), plan["camera"], plan["view"]

    def room(key: Any) -> str:
        return _the(str((rooms.get(str(key)) or {}).get("label") or key))

    toward = plan["placed"].get(next((e for e, p in plan["placed"].items() if p["name"] == plan.get("lookingAt")), ""))
    out: dict[str, Any] = {"stands_in": room(cam["room"])}
    if plan.get("lookingAt"):
        out["looks_at"] = plan["lookingAt"]
    if toward and toward["room"] != cam["room"]:
        door = next((it for it in seen["items"] if it["kind"] == "opening" and toward["room"] in (it.get("rooms") or [])), None)
        out["looks_through"] = f"{_the(door['label']) if door else 'the doorway'} into {room(toward['room'])}"
    out["sees"] = [it["label"] for it in seen["items"] if it["kind"] in ("opening", "object") and not it.get("doorOf")]
    far = in_doorway(record, plan)
    if far:
        out["stands_in"] = f"the open doorway of {room(far)}, looking in: that room fills the frame"
        out.pop("looks_through", None)
        out["sees"] = [it["label"] for it in seen["items"] if it["kind"] == "object" and it.get("room") == far]
    return out


def world_block(record: dict[str, Any], plan: dict[str, Any]) -> str:
    """The WORLD and SCALE blocks for the request (in place of SET): where the camera stands and looks, what is in
    view left to right (and through which opening), what is behind it, rooms with no picture, and the sizes."""
    rooms = _rooms(record)
    cam = plan["camera"]
    seen = plan["view"]
    room_label = rooms.get(cam["room"], {}).get("label") or cam["room"]
    near = plan.get("cameraNear")
    lines = ["WORLD (one fixed layout for this place, the same in every shot; positions and sizes from its plan):"]
    near_part = f", {near}" if near else ""
    looking_at = plan.get("lookingAt")
    toward_part = f" toward {looking_at}" if looking_at else ""
    lines.append(f"- Camera: in {_the(room_label)}{near_part}, about {cam['z']:.1f} m above the floor, "
                 f"looking {_compass(cam['yaw'])}{toward_part}.")
    fixed = [it for it in seen["items"] if it["kind"] in ("opening", "object") and not it.get("doorOf")]
    entered = in_doorway(record, plan)
    if entered:  # the camera looks in from the doorway: only the far room is told, as if it stood in it
        there = rooms.get(entered) or {}
        name = _the(there.get("label") or entered)
        fixed = [it for it in fixed if it["kind"] == "object" and it.get("room") == entered]
        made = str(there.get("finishes") or "").rstrip(".")
        lines[-1] = (f"- Camera: in the open doorway of {name}, about {cam['z']:.1f} m above the floor, looking "
                     f"{_compass(cam['yaw'])} into it{toward_part}.")
        lines.append(f"- {_cap(name)}{f' ({made})' if made else ''} fills the frame: its walls and floor are what is behind "
                     "and beside everyone. Draw no open door, no door frame and nothing of "
                     f"{_the(room_label)}: they are beside and behind the camera.")
        look = next((str(o["look"]).rstrip(".") for k in plan.get("doors") or {}
                     if (o := _opening_for(record, k) or {}).get("look") and cam["room"] in (o.get("rooms") or [])), "")
        if look:  # its edge was drawn blue (S04_SH02, second paid round)
            lines.append(f"- If an edge of the doorway shows after all, it has its own colour and material: {look}.")
    if fixed:
        parts = []
        for it in fixed:
            words = it["label"]
            if it["kind"] == "opening":
                o = _opening_for(record, it["id"]) or {}
                state = it["state"]
                door = door_words(record, o, pose_of(cam), seen["cameraRoom"]) if o.get("sized") else ""
                words += f" ({state}" + (f", {o['hingeWords']}" if o.get("hingeWords") else "") + \
                    (f"; {door}" if door else "") + (f"; {o['look']}" if planned(record) and o.get("look") else "") + ")"
                other = [r for r in it["rooms"] if r != seen["cameraRoom"]]
                if state != "closed" and other:
                    words += f"; through it: {_the(rooms.get(other[0], {}).get('label') or other[0])}"
            elif it.get("room") and it["room"] != seen["cameraRoom"] and not entered:
                words += f" (in {_the(rooms.get(it['room'], {}).get('label') or it['room'])}, seen through the opening)"
            else:
                obj = next((o for o in record.get("objects") or [] if o.get("objectId") == it["id"]), None)
                described = object_words(record, obj) if obj and obj.get("size") else ""
                if obj and planned(record) and obj.get("look"):
                    described = f"{obj['look']}; {described}"
                if described:
                    words += f" ({described})"
            parts.append(words)
        lines.append("- In view, left to right: " + "; ".join(parts) + ".")
        for it in fixed if planned(record) else []:
            o = _opening_for(record, it["id"]) if it["kind"] == "opening" else None
            if o and o.get("kind") == "door" and o.get("look"):  # drawn in the far room's pale colours otherwise
                lines.append(f"- The {it['label']} and its frame keep their own colour and material on both faces, whatever "
                             f"the rooms on either side look like: {str(o['look']).rstrip('.')}.")
            edge = next((e for e in ("left", "right") if o and o.get("kind") == "door" and it["state"] == "ajar"
                         and f"{HINGED} {e} edge" in door_words(record, o, pose_of(cam), seen["cameraRoom"])), None)
            if edge:  # "hinged on its left edge" alone came back mirrored (S04_SH04, second paid round)
                free = "right" if edge == "left" else "left"
                lines.append(f"- The {it['label']} is only ajar: its leaf covers the {edge.upper()} part of the doorway, with "
                             f"its handle at the leaf's {free} edge. The narrow opening is at the {free.upper()}, between "
                             f"that edge and the door frame's {free} post; the other room shows only there.")
    far = across(record, plan)
    if far and not entered:  # S04_SH02: her desk and window were drawn out in the corridor, beside her door
        own = [it["label"] for it in fixed if it.get("room") == cam["room"]]
        there = rooms.get(far) or {}
        made = str(there.get("finishes") or "").rstrip(".")  # never its light: that names the window and the bed
        lines.append(f"- Everything of {_the(there.get('label') or far)}{f' ({made})' if made else ''} stays beyond the "
                     f"doorway. On this side of it, around the door, there is only {_the(room_label)}'s own bare wall"
                     + (f" and {', '.join(own)}" if own else "") + ": no furniture, no other door, no window.")
    if builder_record(record):
        # Story-world audit (2026-12-17): the room behind an open door is the same from every camera of the place, and
        # people who face each other across it are drawn at the distance the plan puts them.
        lines.extend(f"- {line}" for line in beyond_lines(record, plan) if not entered or line.startswith("Hidden"))
    behind = plan.get("behind") or []
    if behind:
        lines.append(f"- Behind the camera, so never in this frame: {', '.join(behind)}.")
    if planned(record) and not entered:
        # The prose names the door someone walks to or stands beside, also where this camera does not see it.
        named = {it["label"] for it in fixed} | set(behind)
        out = [o["label"] for o in record.get("openings") or [] if o.get("kind") == "door" and o.get("label")
               and cam["room"] in (o.get("rooms") or []) and o["label"] not in named]
        if out:
            lines.append(f"- Outside this frame, even where the text below names it: {', '.join(out)}. Draw no door.")
    for room_id in plan["references"]["missing"]:
        label = rooms.get(room_id, {}).get("label") or room_id
        room = rooms.get(room_id) or {}
        made = "; ".join(x.rstrip(".") for x in (room.get("finishes"), room.get("light")) if x)  # a place plan's own
        bare = "ground and sky" if room.get("kind") == "outdoor" else "walls, floor, ceiling"
        lines.append(f"- {_cap(_the(label))} has no approved picture{f' ({made})' if made else ''}: keep it plain "
                     f"({bare}); add no door, window, sign or furniture this block does not name.")
    # Fact authority (re-review R-5): a door to a place with no approved record that this camera sees is kept closed
    # (an open one holds the shot before it gets here); nothing beyond it is drawn.
    for label in closed_beyond(record, plan):
        lines.append(f"- The {label} is closed; draw nothing beyond it.")
    where = frame_lines(record, plan)
    if where:
        lines.append("Where things are in THIS frame (from the plan and this camera):")
        lines.extend(f"- {w}" for w in where)
        # Paid validation finding (2026-12-11): a door, a window or tiles were invented on walls this block left unnamed
        # Final review F2: what an approved reference picture shows (a fixture the plan does not model) is kept
        lines.append("- Nothing else stands there: add no building, door, sign or object that is not named above or shown in "
                     "the reference pictures." if (rooms.get(cam["room"]) or {}).get("kind") == "outdoor" else
                     "- Every wall, the floor and the ceiling not named above and not shown in the reference pictures "
                     "are plain, in the room's own finishes: add no door, window, archway, tiles or furniture of your "
                     "own.")
        if planned(record):  # S04_SH04 of the 2026-12-19 paid test came back with circled 1 to 4 at the things listed
            lines.append("- These lists are for you, not for the picture: draw no number, dot, arrow or label from them.")
    scale = plan.get("scale") or []
    if scale:
        lines.append("SCALE (keep these proportions in this frame):")
        lines.extend(f"- {s}" for s in scale)
    return "\n".join(lines)


def _frame_spot(u: float, v: float) -> str:
    """Where a screen point falls, in words (far left, left, middle, right, far right; top, middle, bottom); a point
    outside the frame is named at the edge it leaves."""
    cu, cv = min(max(u, 0.0), 1.0), min(max(v, 0.0), 1.0)
    across = ("far left" if cu < 0.15 else "left" if cu < 0.4 else "middle" if cu <= 0.6 else
              "right" if cu <= 0.85 else "far right")
    up = "top" if cv < 0.35 else "bottom" if cv > 0.65 else "middle"
    words = "centre" if (across, up) == ("middle", "middle") else across if up == "middle" else \
        f"{up}" if across == "middle" else f"{up} {across}"
    return words + (" (out of frame there)" if (u, v) != (cu, cv) else "")


def planned(record: dict[str, Any]) -> bool:
    """A record made from a place plan (``rc3_place_plan``): its words also say how each thing looks, since no approved
    design picture goes with it."""
    return record.get("madeBy") == PLANNED


def builder_record(record: dict[str, Any]) -> bool:
    """A record made from Step 3 place packs (the world builder): its objects carry turned corners or its doorways
    their approved sizes. A prototype record (``rc3WorldModels``) has neither, and its words stay as they were."""
    return any(o.get("corners") for o in record.get("objects") or []) or \
        any(isinstance(o, dict) and o.get("sized")
            for o in [*(record.get("openings") or []), *(record.get("missing") or [])])


def _the(label: str) -> str:
    """'the <label>', or the label alone where it names its owner ("Mina's front door") or a proper name."""
    return label if "'s " in label or label[:1].isupper() else f"the {label}"


def _thing(label: str) -> str:
    """``_the`` for a thing of the place, whose label is no name: "the Single Bed", and "Mina's Bed" as it is."""
    return label if "'s " in label else f"the {label}"


def _cap(words: str) -> str:
    return words[:1].upper() + words[1:]


def frame_lines(record: dict[str, Any], plan: dict[str, Any], aspect: float = 16 / 9) -> list[str]:
    """Paid validation finding (2026-12-11): compass words alone ("its headboard against the north wall") did not place
    things; the model needs them in the camera's own terms. For a world builder record: where each fixed thing in view
    falls in THIS frame, where each end of a thing with a front and a back falls (and which end is nearer), and each
    corner of the camera's room in view. Worked out with the same projection the solver uses."""
    if not builder_record(record):
        return []
    cam = plan["camera"]
    pose = pose_of(cam)
    objects = {o["objectId"]: o for o in record.get("objects") or []}
    out: list[str] = []
    entered = in_doorway(record, plan)
    # Story-world audit: a thing seen through a doorway is placed in the doorway, not in the frame ("the bathroom door:
    # in the bottom of the frame" was drawn as a second door straight ahead).
    through = {t["id"]: (b["label"], t["where"]) for b in beyond(record, plan) for t in b["seen"]}
    for it in (plan.get("view") or {}).get("items") or []:
        box = it.get("box")
        if it["kind"] not in ("object", "opening") or not box or it.get("doorOf") or (
                entered and (it["kind"] == "opening" or it.get("room") != entered)):
            continue  # a doorway's own leaf is the doorway: named once
        vc = (max(box["v0"], 0.0) + min(box["v1"], 1.0)) / 2
        if it["id"] in through and not entered:
            door, where = through[it["id"]]
            out.append(f"{it['label']}: inside the doorway of {_the(door)}, "
                       + ("in its middle" if where == "middle" else f"at its {where} side"))
            continue
        line = f"{it['label']}: in the {_frame_spot(box['uc'], vc)} of the frame"
        if planned(record) and not entered and it["kind"] == "object" and it.get("room") != cam.get("room"):
            line += ", beyond the doorway, never on this side of it"
        o = objects.get(it["id"]) if it["kind"] == "object" else None
        # Final review F1: the ends are named only for an approved facing (a placement with no rotation is described by
        # its footprint; its design's front and back words never imply one)
        if o and o.get("corners") and o.get("rotation") is not None and (o.get("front") or o.get("back")):
            c = o["corners"]
            zm = (float(o["z"][0]) + float(o["z"][1])) / 2
            back = project(pose, ((c[0][0] + c[1][0]) / 2, (c[0][1] + c[1][1]) / 2, zm), aspect)
            front = project(pose, ((c[2][0] + c[3][0]) / 2, (c[2][1] + c[3][1]) / 2, zm), aspect)
            if back and front:
                b_word, f_word = o.get("back") or "back", o.get("front") or "front"
                nearer = b_word if back[2] < front[2] else f_word
                line += (f"; its {b_word} end at the {_frame_spot(back[0], back[1])}, its {f_word} end at the "
                         f"{_frame_spot(front[0], front[1])}; its {nearer} end is nearer the camera")
        out.append(line)
    room = next((r for r in record.get("rooms") or [] if r.get("roomId") == cam.get("room")), None)
    for x, y in (room or {}).get("polygon") or []:
        p = project(pose, (float(x), float(y), 0.0), aspect)
        if p and 0.0 <= p[0] <= 1.0 and not blocked(record, (pose["x"], pose["y"]), (float(x), float(y)), {}):
            out.append(f"a corner of the room (two walls meet, floor to ceiling) at the {_frame_spot(p[0], 0.5)}")
    return out


def closed_beyond(record: dict[str, Any], plan: dict[str, Any], aspect: float = 16 / 9) -> list[str]:
    """The labels of the closed doors to places with no approved record (``record["missing"]``) this camera sees."""
    missing = [m for m in record.get("missing") or [] if isinstance(m, dict) and m.get("kind") == "door"]
    if not missing:
        return []
    cam = plan["camera"]
    pose = {k: cam.get(k, 0.0) for k in ("x", "y", "z", "yaw", "hfov", "pitch")}
    out = []
    for o in missing:
        if (plan.get("doors") or {}).get(o["openingId"]) in ("open", "ajar"):
            continue
        box = screen_box(pose, _opening_points(o, float(o.get("height") or 2.0)), aspect)
        mid = ((o["span"][0][0] + o["span"][1][0]) / 2, (o["span"][0][1] + o["span"][1][1]) / 2)
        if box and box["area"] >= 0.002 and not _wall_between(record, pose, mid, o):
            out.append(str(o.get("label") or "door"))
    return out


# --- what shows through an open doorway, and where the people stand (story-world audit, 2026-12-17) -----------------
#
# Three real keyframes of one corridor drew the room behind its open front door two ways: a bed seen through the door
# (copied from the far room's picture, taken from inside that room, which this camera cannot see) and a second door
# straight ahead (the far room's bathroom door, which stands on that room's side wall and is seen almost from its edge).
# WORLD said only "the bathroom door (in the flat, seen through the opening)". It now says which wall each thing beyond
# a doorway stands on as this camera looks, where in the doorway it falls, and which key things of that room the walls
# beside the doorway hide, so every camera of the place shows the same room behind the same door.

FACING = 0.64  # cos 50 degrees: a wall at least this square to the camera's line faces the camera
EDGE_ON = 0.35  # a side wall turned less than this towards the camera is seen almost from its edge
WALL_NEAR = 0.2  # metres: a thing this close to a wall of its room stands against it
HIDDEN_CATEGORIES = ("furniture", "structural", None)  # what is named when hidden (not lamps or ceiling fixtures)
HIDDEN_MAX = 6
TALK_RANGE = 2.0  # metres: two people this close are within talking distance
WALL_WORDS = {"far": "on its far wall, facing the camera", "left": "on its left-hand wall",
              "right": "on its right-hand wall"}


def wall_side(record: dict[str, Any], obj: dict[str, Any], pose: dict[str, Any]) -> tuple[str | None, bool]:
    """Which wall of its own room a fixed thing stands against, in this camera's terms: ``"far"`` (the wall facing the
    camera), ``"left"`` or ``"right"`` (a side wall as the camera looks), or None (it stands free, or on a wall turned
    away); and whether that wall is seen almost from its edge (a door on it shows as a narrow sliver, never face on)."""
    room = _rooms(record).get(obj.get("room"))
    if not room:
        return None, False
    poly = room["polygon"]
    centre = _centre(obj)
    best: tuple[float, Any, Any] | None = None
    for i in range(len(poly)):
        a, b = tuple(poly[i]), tuple(poly[(i + 1) % len(poly)])
        d = _point_segment(centre, a, b)
        if d <= WALL_NEAR and (best is None or d < best[0]):
            best = (d, a, b)
    if best is None:
        return None, False
    _, a, b = best
    ex, ey = b[0] - a[0], b[1] - a[1]
    length = math.hypot(ex, ey) or 1.0
    nx, ny = -ey / length, ex / length
    mid = ((a[0] + b[0]) / 2 + nx * 0.05, (a[1] + b[1]) / 2 + ny * 0.05)
    if not point_in_polygon(mid, poly):  # the wall's face points into its own room
        nx, ny = -nx, -ny
    fx, fy = _forward(pose["yaw"])
    rx, ry = _right(pose["yaw"])
    facing = -(nx * fx + ny * fy)
    side = nx * rx + ny * ry
    if facing >= FACING:
        return "far", False
    edge_on = abs(facing) < EDGE_ON
    if side >= 0.5:
        return "left", edge_on  # its face looks to the camera's right: the wall is on the left
    if side <= -0.5:
        return "right", edge_on
    return None, edge_on


# --- which way a piece of furniture faces (demo 2026-12-19) ---------------------------------------------------------------
#
# One wardrobe against the right-hand wall was drawn with its doors toward the camera in one picture of the room and toward
# the bed in the other: the request said where it stood and never which way it faced.

FRONT = "doors, drawers or open side"
FRONT_HIGH, FRONT_WIDE, FRONT_DEEP = 0.7, 0.4, 0.2  # metres: a smaller thing has no front worth saying
AGAINST = 0.2  # metres from its wall
WALL_OUT = {"N": (0.0, -1.0), "S": (0.0, 1.0), "E": (-1.0, 0.0), "W": (1.0, 0.0)}  # from a wall into the room
PLAIN_SIDE = 0.3  # the cosine under which a front is seen almost from its edge


def front_way(record: dict[str, Any], obj: dict[str, Any]) -> tuple[float, float] | None:
    """The way the front of a piece of furniture looks, as a direction on the plan: away from the wall it stands against.
    None where nobody can say: it stands free, it is low (a bed, a low table), or it is no furniture or fitting."""
    if not planned(record) or obj.get("category") not in ("furniture", "structural") or obj.get("doorOf"):
        return None
    size, out = obj.get("size") or {}, WALL_OUT.get(str(obj.get("wall") or ""))
    room = _rooms(record).get(obj.get("room"))
    if out is None or not room or room.get("kind") == "outdoor" or float(size.get("h") or 0.0) < FRONT_HIGH:
        return None
    x0, y0, x1, y1 = obj["box"]
    wide, deep = (x1 - x0, y1 - y0) if out[0] == 0.0 else (y1 - y0, x1 - x0)
    if wide < FRONT_WIDE or deep < FRONT_DEEP:
        return None
    back = ((x0 + x1) / 2 - out[0] * deep / 2, (y0 + y1) / 2 - out[1] * deep / 2)
    return out if _dist_to_edges(back, room["polygon"]) <= AGAINST else None


def front_seen(record: dict[str, Any], obj: dict[str, Any], pose: dict[str, Any]) -> dict[str, Any] | None:
    """How this camera sees that front: ``{"way": "camera", "left", "right" or "away", "plain": the face toward the camera
    is its side, not its front}``; None where it has none, or it is turned halfway and there is nothing sure to say."""
    out = front_way(record, obj)
    if out is None:
        return None
    x0, y0, x1, y1 = obj["box"]
    at = ((x0 + x1) / 2 + out[0] * (x1 - x0) / 2, (y0 + y1) / 2 + out[1] * (y1 - y0) / 2)
    dx, dy = at[0] - pose["x"], at[1] - pose["y"]
    far = math.hypot(dx, dy)
    if far < 0.05:
        return None
    shows = -(dx * out[0] + dy * out[1]) / far  # 1: looked at straight on; 0: along it; below: from behind
    rx, ry = _right(pose["yaw"])
    fx, fy = _forward(pose["yaw"])
    side, toward = out[0] * rx + out[1] * ry, -(out[0] * fx + out[1] * fy)
    if toward >= 0.8:
        return {"way": "camera", "plain": False}
    if toward <= -0.8:
        return {"way": "away", "plain": True}
    if abs(side) < 0.6:
        return None
    return {"way": "right" if side > 0 else "left", "plain": shows < PLAIN_SIDE}


def front_words(record: dict[str, Any], obj: dict[str, Any], pose: dict[str, Any]) -> str:
    """``front_seen`` in a request's words, or ""."""
    how = front_seen(record, obj, pose)
    if how is None:
        return ""
    if how["way"] == "camera":
        return f"its front ({FRONT}) faces the camera"
    if how["way"] == "away":
        return f"seen from behind: its front ({FRONT}) faces away and does not show"
    said = f"its front ({FRONT}) faces the {how['way']} of the picture"
    return said + (", so the face toward the camera is its plain side, with no door, drawer or handle on it" if how["plain"] else "")


def square(record: dict[str, Any], plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The furniture in this frame that stands along a wall of the camera's room, the biggest in the picture first: its
    edges run the same way as the walls. A bed was drawn turned in a room whose floor line ran another way (shot 2-1)."""
    if not planned(record):
        return []
    entered = in_doorway(record, plan)
    room = entered or plan["camera"]["room"]
    if (_rooms(record).get(room) or {}).get("kind") == "outdoor":
        return []
    things = {o["objectId"]: o for o in record.get("objects") or []}
    out = []
    for it in plan["view"]["items"]:
        o = things.get(it["id"])
        if it["kind"] == "object" and o and o.get("room") == room and o.get("category") in ("furniture", "structural") \
                and str(o.get("wall") or "") in WALL_OUT and it["box"]["area"] >= SQUARE_AREA:
            out.append((-it["box"]["area"], o["objectId"], o))
    return [o for *_, o in sorted(out, key=lambda x: x[:2])]


SQUARE_AREA = 0.04  # of the picture: smaller, and how it is turned hardly shows


HIDDEN_MARGIN = 0.15  # metres: a thing is named hidden only when no point of it, pushed this far out, is in sight


HIDDEN_GRID = 13  # points along each side of a thing's footprint (with its margin) when testing it hidden
HIDDEN_HEIGHTS = 5  # heights tested at each point, from its bottom to its top


def _clearly_hidden(record: dict[str, Any], pose: dict[str, Any], obj: dict[str, Any], doors: dict[str, str],
                    aspect: float) -> bool:
    """True when no part of ``obj`` is in this camera's sight, with a margin: a grid of ``HIDDEN_GRID`` x
    ``HIDDEN_GRID`` points over its footprint grown ``HIDDEN_MARGIN`` m outwards, each at ``HIDDEN_HEIGHTS`` heights,
    is all behind a wall or outside the frame. A thing the view leaves out by a few centimetres is not named hidden, so
    a picture showing its edge is never called wrong for it. Review H-1 (2026-12-17): the centre and corners alone
    missed a band of a bed the doorway's sight crosses mid-edge (every corner behind the wall), which a correct picture
    then failed for showing."""
    cx, cy = _centre(obj)
    if obj.get("corners") and len(obj["corners"]) == 4:
        corners = [(float(c[0]), float(c[1])) for c in obj["corners"]]
    else:
        x0, y0, x1, y1 = obj["box"]
        corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    pushed = []
    for x, y in corners:
        d = math.hypot(x - cx, y - cy) or 1.0
        pushed.append((x + (x - cx) / d * HIDDEN_MARGIN, y + (y - cy) / d * HIDDEN_MARGIN))
    (ax, ay), (bx, by), (qx, qy), (dx, dy) = pushed
    z = [float(v) for v in obj.get("z") or [0.0, 1.0]]
    heights = [z[0] + (z[-1] - z[0]) * k / (HIDDEN_HEIGHTS - 1) for k in range(HIDDEN_HEIGHTS)]
    eye = (pose["x"], pose["y"])
    n = HIDDEN_GRID - 1
    for i in range(HIDDEN_GRID):
        for j in range(HIDDEN_GRID):
            s, t = i / n, j / n
            point = ((1 - s) * (1 - t) * ax + s * (1 - t) * bx + s * t * qx + (1 - s) * t * dx,
                     (1 - s) * (1 - t) * ay + s * (1 - t) * by + s * t * qy + (1 - s) * t * dy)
            if blocked(record, eye, point, doors):
                continue
            if any(p is not None and -0.02 <= p[0] <= 1.02 and -0.02 <= p[1] <= 1.02
                   for p in (project(pose, (point[0], point[1], h), aspect) for h in heights)):
                return False
    return True


def _footprint(obj: dict[str, Any]) -> float:
    x0, y0, x1, y1 = obj["box"]
    return abs(x1 - x0) * abs(y1 - y0)


def beyond(record: dict[str, Any], plan: dict[str, Any], aspect: float | None = None) -> list[dict[str, Any]]:
    """For each open or ajar doorway in view into another room: ``{openingId, label, room, roomLabel, seen, hidden}``.
    ``seen``: each fixed thing of that room this camera sees through the doorway, with the wall it stands on as the
    camera looks (``wall``: far, left, right or None; ``edgeOn``) and where it falls in the doorway (``where``: left,
    middle, right). ``hidden``: the key things of that room this camera does not see (the walls beside the doorway hide
    them), largest first, at most ``HIDDEN_MAX``. From the record and the solved camera alone: every shot of the place
    gets the same room behind the same door. ``aspect``: the frame's, by default the one the plan was solved for
    (review L-7: a 9:16 frame hides more)."""
    if not isinstance(plan, dict) or not plan.get("camera") or not builder_record(record):
        return []
    aspect = float(aspect or plan.get("aspect") or 16 / 9)
    seen = plan.get("view") or {}
    camera_room = seen.get("cameraRoom")
    rooms = _rooms(record)
    objects = {o["objectId"]: o for o in record.get("objects") or []}
    pose = pose_of(plan["camera"])
    items = seen.get("items") or []
    in_view = {it["id"] for it in items}
    doors = {it["id"]: it["state"] for it in items if it["kind"] == "opening"}
    out: list[dict[str, Any]] = []
    for op in items:
        if op["kind"] != "opening" or op.get("state") == "closed":
            continue
        if (_opening_for(record, op["id"]) or {}).get("kind") == "window":
            continue  # review L-10: a window between two rooms is no doorway to look through
        other = [r for r in op.get("rooms") or [] if r != camera_room]
        if not other:
            continue
        room = other[0]
        box = op.get("box")
        if not box:
            continue  # an opening with no place on screen shows nothing beyond it
        width = max(box["u1"] - box["u0"], 1e-6)
        shown = []
        doors_shown: set[str] = set()
        for it in items:
            if not box["u0"] - 0.02 <= it["box"]["uc"] <= box["u1"] + 0.02 and not (
                    planned(record) and it.get("room") == room and len([o for o in items if o["kind"] == "opening"]) == 1):
                continue  # seen through another opening of that room
            at = (it["box"]["uc"] - box["u0"]) / width
            where = "left" if at < 1 / 3 else "right" if at > 2 / 3 else "middle"
            # Review H-2 (2026-12-17): a recorded door of the far room into a third room, seen through this doorway
            # (by its opening or its leaf), is one of the things that show there; its wall is the opening's own wall.
            door_id = (it["id"] if it["kind"] == "opening" else it.get("doorOf") if it["kind"] == "object" else None)
            if door_id and door_id != op["id"]:
                o = _opening_for(record, door_id)
                if (o is None or room not in (o.get("rooms") or []) or door_id in doors_shown
                        or o.get("kind") == "window"):
                    continue
                xs, ys = [float(p[0]) for p in o["span"]], [float(p[1]) for p in o["span"]]
                side, edge = wall_side(record, {"room": room, "box": [min(xs), min(ys), max(xs), max(ys)]}, pose)
                doors_shown.add(door_id)
                shown.append({"id": door_id, "label": str(o.get("label") or door_id), "wall": side, "edgeOn": edge,
                              "where": where, "door": True})
                continue
            if it["kind"] != "object" or it.get("room") != room or it.get("doorOf") or it["id"] not in objects:
                continue
            side, edge = wall_side(record, objects[it["id"]], pose)
            shown.append({"id": it["id"], "label": it["label"], "wall": side, "edgeOn": edge, "where": where,
                          **({"look": objects[it["id"]].get("look")} if planned(record) else {})})
        hidden = sorted((o for o in record.get("objects") or [] if o.get("room") == room and not o.get("doorOf")
                         and o["objectId"] not in in_view and o.get("category") in (
                             (*HIDDEN_CATEGORIES, "window") if planned(record) else HIDDEN_CATEGORIES)
                         and _clearly_hidden(record, pose, o, doors, aspect)),
                        key=lambda o: (-_footprint(o), str(o["objectId"])))
        out.append({"openingId": op["id"], "label": op["label"], "room": room,
                    "roomLabel": rooms.get(room, {}).get("label") or room, "seen": shown,
                    "hidden": list(dict.fromkeys(str(o.get("label") or o["objectId"]) for o in hidden))[:HIDDEN_MAX]})
    return out


def _seen_words(thing: dict[str, Any]) -> str:
    words = f"the {thing['label']}" + (f" ({thing['look']})" if thing.get("look") else "")
    if thing.get("wall"):
        words += f" {WALL_WORDS[thing['wall']]}"
        if thing.get("edgeOn"):
            words += ", seen almost from its edge (a narrow sliver, never face on)"
    return words + (" in the middle of the doorway" if thing["where"] == "middle"
                    else f" at the {thing['where']} of the doorway")


def beyond_lines(record: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    """WORLD's lines for ``beyond``: what of the far room shows through each open doorway, and what the walls hide."""
    out = []
    for b in beyond(record, plan):
        if b["seen"]:
            out.append(f"Through the {b['label']} only part of {_the(b['roomLabel'])} shows: "
                       + "; ".join(_seen_words(t) for t in b["seen"]) + "; the rest is that room's bare walls and "
                       "floor.")
        else:
            out.append(f"Through the {b['label']} only bare walls and floor of {_the(b['roomLabel'])} show.")
        if b["hidden"]:
            out.append(f"Hidden from this camera by the walls beside the {b['label']}, so in no part of this frame, "
                       f"whatever a picture of {_the(b['roomLabel'])} shows: " + ", ".join(f"the {h}" for h in b["hidden"])
                       + ".")
    return out


def people_apart(record: dict[str, Any], plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Each pair of standing people in view within ``TALK_RANGE`` m: ``{a, b, distance, opening?, fromOpening?}``;
    on either side of a doorway in view, which doorway and how far each stands from it (``fromOpening``: a, b)."""
    placed = plan.get("placed") or {}
    seen = plan.get("view") or {}
    people = [placed[it["id"]] for it in seen.get("items") or [] if it["kind"] == "person" and it["id"] in placed]
    people = [p for p in people if not p.get("lying")]
    openings = [it for it in seen.get("items") or [] if it["kind"] == "opening"]
    out: list[dict[str, Any]] = []
    for i, a in enumerate(people):
        for b in people[i + 1:]:
            d = math.hypot(a["x"] - b["x"], a["y"] - b["y"])
            if d > TALK_RANGE:
                continue
            entry: dict[str, Any] = {"a": a["entityId"], "b": b["entityId"], "aName": a["name"], "bName": b["name"],
                                     "distance": round(d, 2)}
            if a["room"] != b["room"]:
                op = next((o for o in openings if set(o.get("rooms") or []) == {a["room"], b["room"]}), None)
                o = _opening_for(record, op["id"]) if op else None
                if o:
                    span = [tuple(p) for p in o["span"]]
                    entry.update(opening=op["label"], fromOpening=[
                        round(_point_segment((a["x"], a["y"]), *span), 2),
                        round(_point_segment((b["x"], b["y"]), *span), 2)])
            out.append(entry)
    return out


def people_lines(record: dict[str, Any], plan: dict[str, Any], but: set[frozenset[str]] | frozenset[Any] = frozenset()) -> list[str]:
    """WORLD's lines for ``people_apart``: how far apart the people stand, so a face-to-face moment is drawn as one. ``but``: pairs who
    hold each other."""
    rooms = _rooms(record)
    placed = plan.get("placed") or {}
    stepped = plan.get("inDoorway") or {}
    out = []
    for p in people_apart(record, plan):
        if frozenset((p["a"], p["b"])) in but:
            continue
        if stepped.get("entityId") in (p["a"], p["b"]):
            me, other = (p["aName"], p["bName"]) if stepped["entityId"] == p["a"] else (p["bName"], p["aName"])
            if plan.get("inDoorways"):  # said once, with the person (``doorway_lines``)
                out.append(f"{other} is about {p['distance']:.1f} m from {me}, who stands in the doorway.")
                continue
            door = str((_opening_for(record, stepped["openingId"]) or {}).get("label") or "door")
            there = rooms.get(placed[p["b"]]["room"], {}).get("label") or placed[p["b"]]["room"]
            out.append(f"{me} stands in the open doorway of the {door}; {other} right in front, about "
                       f"{p['distance']:.1f} m away, in the {there}.")
            continue
        line = f"{p['aName']} and {p['bName']} stand about {p['distance']:.1f} m apart, within talking distance"
        if p.get("opening"):
            ra = rooms.get(placed[p["a"]]["room"], {}).get("label") or placed[p["a"]]["room"]
            rb = rooms.get(placed[p["b"]]["room"], {}).get("label") or placed[p["b"]]["room"]
            line += (f", on either side of the {p['opening']}: {p['aName']} about {p['fromOpening'][0]:.1f} m from it in "
                     f"the {ra}, {p['bName']} about {p['fromOpening'][1]:.1f} m from it in the {rb}; neither stands "
                     "deep in a room")
        out.append(line + ".")
    return out


BLOCKING_HEAD = "BLOCKING (how far apart the people stand, from the plan; draw them at these distances):"


def blocking_block(record: dict[str, Any], plan: dict[str, Any] | None) -> str | None:
    """The shot's BLOCKING block (``people_lines``), or None: where the people stand from each other is the shot's
    staging, not a fact of the place, so it goes with SHOT and never changes WORLD."""
    if not isinstance(plan, dict) or not plan.get("ok") or not builder_record(record):
        return None
    lines = [f"{plan['placed'][e]['name']} is {where}." for e, where in doorway_lines(record, plan).items()] + people_lines(record, plan)
    return "\n".join([BLOCKING_HEAD, *(f"- {x}" for x in lines)]) if lines else None


WORLD_RULE = ("The room pictures show how the place looks, never where the camera is; where each thing stands and how "
              "big it is come from WORLD, SCALE and the layout guide.")


def without_through(staging: str) -> str:
    """STAGING without its lines of what shows through a doorway, for a planned place: they are told from the side of
    whoever is in frame, and the camera may stand on the other one ("outside front door" was drawn behind someone seen
    from outside, S04_SH02 of the 2026-12-19 paid test). WORLD says it from where the camera really stands."""
    return "\n".join(line for line in staging.split("\n")
                     if not line.startswith(("Through the open doorway of ", "Through the narrow gap of ")))


# What each close size cuts at, for a planned place: its WORLD lists doors and furniture, and a "close-up" beside them was
# drawn from head to knee (S05_SH01 of the 2026-12-19 paid test). Wider sizes need no cut.
SIZE_CUT = {
    "ECU": "only part of the face, filling the frame",
    "CU": "the face fills most of the frame height; the frame cuts at the collar, with no chest, hands or legs in it",
    "MCU": "from the chest up; the frame cuts below the chest, with no hips or legs in it",
    "MS": "from the waist up; the frame cuts at the hips, with no legs in it",
}


def size_line(spec: dict[str, Any] | None) -> str | None:
    """FRAMING's size said as where the frame cuts the person it is on; None with nobody in frame or a wider size."""
    cut = SIZE_CUT.get(str(((spec or {}).get("framing") or {}).get("size") or "").upper())
    if not cut or not (spec or {}).get("visibleCast"):
        return None
    return f"FRAME CUT: {cut}. What stands around them is only what fits beside and behind at that size."


def worn_line(spec: dict[str, Any] | None) -> str | None:
    """What someone in frame wears or holds besides clothes (a bag, a phone), said on a line of
    its own: at the end of the outfit it was forgotten (S04_SH04 lost her bag). Not for a close-up, where it is cut."""
    size = str(((spec or {}).get("framing") or {}).get("size") or "").upper()
    names = {c.get("entityId"): c.get("name") for c in (spec or {}).get("visibleCast") or []}
    if size in ("ECU", "CU"):
        return None
    lines = [f"- {names[p['heldBy']]}: {str(p['description']).strip().rstrip('.')}"
             for p in (spec or {}).get("props") or [] if names.get(p.get("heldBy")) and p.get("description")]
    if not lines:
        return None
    return ("WITH THEM (each must be seen in this frame; where the frame cuts one, the part inside the frame still shows, "
            "such as a bag's strap):\n" + "\n".join(lines))


def item_labels(references: list[dict[str, Any]], labels: list[str], spec: dict[str, Any] | None,
                links: dict[str, str] | None = None) -> list[str]:
    """The labels with each Step 3 item's picture told as what it is: its own name is often only its ID, which never
    reaches the model, so an approved pink phone was drawn green (S02_SH02). ``links``: ``{prop id: item asset id}``."""
    said = {(links or {}).get(p.get("entityId")) or f"ITEM:{p.get('entityId')}": str(p["description"]).strip().rstrip(".")
            for p in (spec or {}).get("props") or [] if p.get("description")}
    refs = [*references, *([{}] * max(0, len(labels) - len(references)))]
    return [f"{said[r['assetId']]}: this exact object; keep its shape, colours and ornaments, whatever the light"
            if r.get("assetId") in said else label for r, label in zip(refs, labels, strict=False)]


def entered_text(text: str, record: dict[str, Any], plan: dict[str, Any]) -> str:
    """The storyboard's prose or STAGING for a camera standing in an open doorway (``in_doorway``): both still asked to
    show the door that WORLD says is beside the camera. Sentences about the door or the near room go, unless they say
    what someone does; who faces the door faces the camera. Any other camera: the text as it is."""
    if not text or not in_doorway(record, plan):
        return text
    near = plan["camera"]["room"]
    doors = [str(o["label"]) for k in plan.get("doors") or {} if (o := _opening_for(record, k) or {}).get("label")
             and near in (o.get("rooms") or [])]
    room = next((str(r.get("label") or "") for r in record.get("rooms") or [] if r.get("roomId") == near), "")
    people = [str(p["name"]) for p in (plan.get("placed") or {}).values() if p.get("name")]
    for door in doors:
        text = text.replace(f"facing {door}", "facing the camera, which stands in the doorway")
    out = []
    for line in text.split("\n"):
        if line.startswith("Place:"):  # where they stand, the hour and the light
            out.append(line)
            continue
        kept = [x for x in re.split(r"(?<=[.!?])\s+", line)
                if x.startswith("Over the shot") or "STAGING" in x or not (any(n and n in x for n in (*doors, room))
                        or (re.search(r"\bdoor\b", x, re.I) and not any(n in x for n in people)))]
        if kept or not line.strip():
            out.append(" ".join(kept))
    return "\n".join(out)


def world_rule(guide_sent: bool) -> str:
    """``WORLD_RULE`` for what this request sends: without a layout guide among its pictures, the rule names none (a
    model told to follow a picture it was not given fills the gap itself)."""
    return WORLD_RULE if guide_sent else WORLD_RULE.replace("come from WORLD, SCALE and the layout guide",
                                                            "come from WORLD and SCALE")


def guide_label(names: dict[str, str], together: bool = False, pairs: list[tuple[str, str]] | None = None) -> str:
    """The layout guide's reference label: what its marks mean, and that only positions and sizes are kept. ``pairs``: the names of who
    touches whom, where more than two figures are in it."""
    who = " ".join(f"{a} and {b} touch each other: draw them so, where the sketch has them." for a, b in pairs or []).rstrip(".")
    figures = "; ".join(f"{colour} figure = {name}" for name, colour in names.items())
    return ("layout guide for this exact camera: grey blocks are the walls, doors and furniture in their true places, "
            f"{f'{figures}, each at true height' if figures else 'with nobody in it'}; copy only positions, sizes and perspective from it, never its flat look "
            "or colours" + (f". {who}" if who and len(names) > 2 else ". The two figures hold each other: draw them so, where the sketch has them"
                            if together else ""))


# --- the plan for one shot -----------------------------------------------------------------------------------------


NEAR_ZONE = 0.8  # metres: a camera is "near" a zone only this close to its point
GUIDE_SIZES = ("MS", "MLS", "LS", "FS", "WS", "EWS")
GUIDE_COLOURS = ("orange", "blue", "green", "purple", "red")


def _frame_findings(record: dict[str, Any], pose: dict[str, Any], placed: dict[str, dict[str, Any]],
                    in_frame: list[dict[str, Any]], doors: dict[str, str],
                    seen: dict[str, Any]) -> list[dict[str, Any]]:
    """What staging says of the people in frame that this camera does not show: someone hidden or outside the frame, or
    on another side of the screen."""
    findings: list[dict[str, Any]] = []
    seen_people = {it["id"]: it for it in seen["items"] if it["kind"] == "person"}
    for f in in_frame:
        entity = str(f.get("entity_id") or f.get("entityId"))
        it = seen_people.get(entity)
        if it is None:
            person = placed.get(entity)
            hidden = person is not None and blocked(record, (pose["x"], pose["y"]), (person["x"], person["y"]), doors)
            findings.append({"code": BLOCKED if hidden else OUT_OF_FRAME, "entityId": entity,
                             "depth": f.get("depth")})
        elif f.get("screen") and _screen_word(it["box"]["uc"]) != f["screen"] and not (
                planned(record) and f["screen"] == "center" and abs(it["box"]["uc"] - 0.5) <= 0.12):
            findings.append({"code": SCREEN_UNSOLVED, "entityId": entity, "want": f["screen"],
                             "got": _screen_word(it["box"]["uc"])})
    return findings


def shot_plan(record: dict[str, Any], shot: dict[str, Any], aspect: float = 16 / 9,
              previous: dict[str, Any] | None = None, max_down: float | None = None,
              back_to: dict[str, Any] | None = None) -> dict[str, Any]:
    """Everything one keyframe needs from the record. ``shot``: ``camera`` (size, angle, toward), ``inFrame``
    ([{entity_id, screen, depth}]), ``people`` ([{entityId, name, zone, zoneLabel, posture}] at the first frame),
    ``doors`` ({staging opening ID: position}), ``doorZones`` ({staging opening ID: {between, labels}}: the two staging
    zones it joins, for a door no record ID names), ``cameraZone`` (a staging zone the camera stands in, when staging
    says), ``props`` (hand-prop IDs held or in view), ``shotId``. ``previous``: the previous shot's plan in the chain.
    Returns ``{ok: False, reason}`` when the record cannot place the shot (the request then stays as it was).
    ``max_down`` (Slice 5, S5-2): the steepest downward pitch the camera may take (``solve_camera``); None: no limit.
    ``back_to`` (None: unchanged): the camera to look the same way as, where it can (``same_view``).
    ``shot["named"]``: the things the Direction's words put in the picture (``rc3_step4_words.named``); ``doorway``: they
    have whoever is inside stand in the open doorway; ``floor``: the camera is at floor height; ``leafFrom``: the side of
    the picture the door's leaf comes from (``rc3_step4_words``). ``stands``: ``by_the_words``."""
    if shot.get("blockers") and planned(record) and not shot.get("atGap"):
        # at the gap, unless the picture then shows its people worse: 3-7 is of two faces, seen from outside, and no foot
        usual = shot_plan(record, {k: v for k, v in shot.items() if k != "blockers"}, aspect, previous, max_down, back_to)
        tried: list[dict[str, Any]] = []
        for inward in IN_THE_GAP:
            tried.append(shot_plan(record, {**shot, "atGap": inward}, aspect, previous, max_down, back_to))
            if tried[-1].get("ok") and tried[-1]["camera"]["score"] <= OTHER_ORDER:
                break  # as good as it gets
        near = min(tried, key=lambda p: p["camera"]["score"] if p.get("ok") else math.inf)
        return near if near.get("ok") and (not usual.get("ok") or (
            near["camera"]["room"] == usual["camera"]["room"] and near["camera"]["score"] <= usual["camera"]["score"] + OTHER_ORDER)) else usual
    problems = validate(record)
    if problems:
        return {"ok": False, "reason": NO_RECORD, "problems": problems}
    placed, unplaced = place_people(record, shot.get("people") or [])
    in_frame = list(shot.get("inFrame") or [])
    missing = [str(f.get("entity_id") or f.get("entityId")) for f in in_frame
               if str(f.get("entity_id") or f.get("entityId")) in unplaced]
    if missing:
        return {"ok": False, "reason": UNPLACED, "unplaced": missing}
    # Somebody who only comes in during the shot is in its frame and has no place yet: with one person there, it is a picture of that one.
    nowhere: list[dict[str, Any]] = []
    if len(in_frame) > 1 and len(there := [f for f in in_frame if str(f.get("entity_id") or f.get("entityId")) in placed]) == 1:
        nowhere, in_frame = [f for f in in_frame if f is not there[0]], there
    doors: dict[str, str] = {}
    # Fact authority (review H1): a doorway of the approved place whose far side has no approved record is listed in
    # ``missing`` (never solved through); its staged state is kept too, so the gate knows whether the shot sees through.
    beyond_record = {"openings": [m for m in record.get("missing") or [] if isinstance(m, dict) and m.get("openingId")]}
    for staging_id, position in (shot.get("doors") or {}).items():
        o = _opening_for(record, staging_id) or _opening_for(beyond_record, staging_id)
        if o is not None:
            doors[o["openingId"]] = door_state(position)
    by_zones = doors_by_zones(record, shot)
    for staging_id, opening_id in by_zones.items():
        # an archway has no leaf to close: it stays open whatever staging calls it
        if staging_id in (shot.get("doors") or {}) and _opening_for(record, opening_id).get("kind") == "door":
            doors.setdefault(opening_id, door_state(shot["doors"][staging_id]))
    for o in record.get("openings") or []:
        doors.setdefault(o["openingId"], "open" if o.get("kind") != "door" else "closed")
    staged_camera = dict(shot.get("camera") or {})
    if staged_camera.get("toward") in by_zones and staged_camera["toward"] not in placed:
        staged_camera["toward"] = by_zones[staged_camera["toward"]]  # the camera looks at that same doorway
    camera_room = None
    if shot.get("cameraZone"):
        z = resolve_zone(record, shot["cameraZone"], shot.get("cameraZoneLabel"))
        camera_room = z["room"] if z else None
    if not camera_room and shot.get("leafFrom") and _opening_for(record, staged_camera.get("toward")):
        camera_room = _leaf_room(record, _opening_for(record, staged_camera["toward"]), shot["leafFrom"])
    if not camera_room and (shot.get("approved") or {}).get("cameraRoom") in _rooms(record):
        camera_room = shot["approved"]["cameraRoom"]  # "a wide view of the stream" was planned from inside the mill (ko_b S02_SH05)
    in_door = _in_the_doorway(record, placed, in_frame, doors) if shot.get("doorway") else None
    approved, doorways, sides, pairs = shot.get("approved"), {}, 0, []
    if approved is not None:  # stage 5: the positions approved in Step 4; what follows may only move them a step
        doorways = {e: o["openingId"] for e, key in (approved.get("doorways") or {}).items()
                    if e in placed and (o := _opening_for(record, key) or _opening_for(record, by_zones.get(key)))}
        placed = in_their_doorways(record, placed, doorways, doors)
        if approved.get("things"):
            placed, sides = at_their_things(record, placed, {e: t for e, t in approved["things"].items() if e not in doorways}, doors,
                                            approved.get("way") or 0, approved.get("was"))
        in_door = next(({"who": e, "openingId": k} for e, k in sorted(doorways.items()) if doors.get(k) == "open"), None)
        framed = {str(f.get("entity_id") or f.get("entityId")) for f in in_frame}
        apart, touching = placed, [p for p in approved.get("touching") or [] if set(p) <= framed]
        placed, pairs = in_each_others_arms(record, placed, touching, {*doorways, *(approved.get("things") or {})}, doors, framed)
    spots = placed

    def allowed(people: dict[str, dict[str, Any]] | None) -> bool:
        return people is not None and (approved is None or near_their_spots(record, people, spots, set((shot.get("blockers") or {}).values()), set(doorways))
                                       and all(_far(people, a, b) <= _far(spots, a, b) + 0.15 for a, b in pairs))
    if in_door and approved is None:
        placed = in_door["placed"]
    elif planned(record) and (back := a_step_back(record, placed, in_frame, doors, previous)) and allowed(back):
        placed = back
    if shot.get("atGap"):
        placed = at_the_gap(record, placed, doors, {(o or {}).get("openingId"): who for key, who in shot["blockers"].items()
                                                    if (o := _opening_for(record, key) or _opening_for(record, by_zones.get(key)))},
                            shot["atGap"])
        if pairs:  # who stands in the gap was taken out of the other's arms (review M3)
            gap = set(shot["blockers"].values()) & set(placed)
            together = in_each_others_arms(record, {**apart, **{e: placed[e] for e in gap}}, touching, {*doorways, *(approved.get("things") or {}), *gap}, doors, framed)
            if together[1]:
                placed, pairs = together
                spots = placed
    prev_axis = None
    if previous and previous.get("ok"):
        prev_axis = {"room": previous["camera"]["room"], "axis": previous.get("axis"), "side": previous.get("side")}
        if planned(record) and not set(previous.get("axis") or []) <= {str(f.get("entity_id") or f.get("entityId")) for f in in_frame}:
            prev_axis = None  # the line between two people is kept only where both are in this picture too
    side_room = _other_side(record, placed, shot, in_frame, doors) if planned(record) and not camera_room else None

    side = camera_room or side_room
    through = planned(record) and "ajar" in doors.values() and any(
        (who := placed.get(str(f.get("entity_id") or f.get("entityId")))) and side and who["room"] != side for f in in_frame)
    roomy = False
    # stage 5: nor does the camera stand in a doorway where somebody of this picture is approved to stand
    with_them = {k for e, k in doorways.items() if any(e == str(f.get("entity_id") or f.get("entityId")) for f in in_frame)}
    out_of = [o for o in record.get("openings") or [] if o["openingId"] in {*(shot.get("outOfDoorway") or []), *with_them}]

    def solve(people: dict[str, dict[str, Any]], lenses: tuple[float, ...] = (1.0,),
              shown: list[dict[str, Any]] | None = None, as_before: dict[str, Any] | None = None) -> dict[str, Any]:
        same_way = back_to or as_before
        framing = in_frame if shown is None else shown
        if pairs:  # who holds somebody at the left is "in the centre" at arm's length: only their order can be kept
            arms = {e for p in pairs for e in p if any(str(f.get("entity_id") or f.get("entityId")) in p and f.get("screen") in ("left", "right") for f in in_frame)}
            framing = [{**f, "screen": None} if f.get("screen") == "center" and str(f.get("entity_id") or f.get("entityId")) in arms else f for f in framing]
        return solve_camera(record, people, staged_camera, framing, doors, aspect, camera_room=camera_room or side_room,
                            previous=prev_axis, **({"max_down": max_down} if max_down is not None else {}),
                            looks=looks_at(record, people, shot), max_up=PLANNED_UP if planned(record) else None,
                            whole=planned(record), through=through, roomy=roomy, named=shot.get("named"), lenses=lenses,
                            floor=bool(shot.get("floor")), detail=bool(staged_camera.get("detail")), **({"back_to": same_way} if same_way else {}),
                            **({"out_of": out_of} if out_of else {}), **({"even": True} if approved is not None else {}))

    camera = solve(placed)
    if side_room and (not camera.get("solved") or _cannot_see(camera)):
        side_room, through = None, False  # nothing to see from there: wherever the camera sees them
        camera = solve(placed)
    if planned(record) and camera_room and len(in_frame) > 1 and any(
            str(n).endswith(":out") for n in camera.get("notes") or []):
        roomy = True
        camera = solve(placed)
    elif planned(record) and len(in_frame) > 1 and camera.get("solved") and not staged_camera.get("detail") and not shot.get("floor"):
        # the nearer one's back fills the frame, or stands before the one it is about: a step back and a wider lens, where that
        # shows both (shot 3-3: the corridor camera stood forty centimetres behind him, and only his coat was in the sketch)
        subject = placed.get(str(staged_camera.get("toward"))) or placed.get(str(in_frame[0].get("entity_id") or in_frame[0].get("entityId")))
        crowded = _crowds(camera, placed, in_frame, subject, aspect) if subject else 0.0
        if crowded >= BURIED:
            roomy = True
            again = solve(placed)
            # ... and never at the cost of where the words have somebody (shot 3-2: it had Eunho left of the middle, not right)
            lost = {n for n in again.get("notes") or [] if str(n).endswith((":screen", ":out", ":blocked", ":behind"))} - set(camera.get("notes") or [])
            if again.get("solved") and not lost and _crowds(again, placed, in_frame, subject, aspect) < crowded:
                camera = again
            else:
                roomy = False

    def misses(found: dict[str, Any], people: dict[str, dict[str, Any]]) -> float:
        """How far a solved camera is from what staging says: its score, whoever it shows wrongly or not at all, and
        a camera another way to stand would send to another room."""
        seen_now = view(record, found, people, doors, aspect)
        return (found["score"] + 3.0 * len(_frame_findings(record, found, people, in_frame, doors, seen_now))
                + (1.0 if found["room"] != usual_room else 0.0))

    fore = far_in_the_foreground(placed, in_frame) if planned(record) else None
    fore_spots = FOREGROUND
    if planned(record) and staged_camera.get("detail") and shot.get("floor") and _opening_for(record, staged_camera.get("toward")):
        # a close-up of a doorway's floor: whoever staging has at one side of it, on the camera's side, has their feet there,
        # not where the camera lies (shot 3-5: it lay ten centimetres from her)
        fore = next((str(f.get("entity_id") or f.get("entityId")) for f in in_frame if f.get("screen") in ("left", "right")
                     and (q := placed.get(str(f.get("entity_id") or f.get("entityId")))) and not q["lying"]
                     and camera.get("solved") and q["room"] == camera["room"]), None)
        fore_spots = AT_A_DETAIL
    if camera.get("solved"):
        usual_room = camera["room"]
        fewest = misses(camera, placed)
        # Review C-7: where the previous shot put the same people, unless that is worse than the usual way to stand
        kept = carried(record, placed, previous, doors)
        kept = kept if allowed(kept) else None
        again = solve(kept) if kept else None
        if again and again.get("solved") and misses(again, kept) <= fewest:
            fewest, placed, camera = misses(again, kept), kept, again
        others = [*arrangements(record, placed, in_frame, doors),
                  *gap_positions(record, placed, in_frame, doors, usual_room),
                  *(by_the_words(record, placed, in_frame, doors, shot["stands"]) if shot.get("stands") else [])]
        if fewest <= OTHER_ORDER or shot.get("atGap"):  # whoever has a foot in a gap stands there
            others = []
        for other in [x for x in others if allowed(x)]:
            again = solve(other)
            if again.get("solved") and misses(again, other) + OTHER_ORDER < fewest:
                fewest, placed, camera = misses(again, other) + OTHER_ORDER, other, again
        if fore and fewest > OTHER_ORDER:
            # the camera that shows the others, standing as they do, and the one in the foreground at its near edge
            screen = next(str(f["screen"]) for f in in_frame if str(f.get("entity_id") or f.get("entityId")) == fore)
            rest = [f for f in in_frame if str(f.get("entity_id") or f.get("entityId")) != fore]
            for way in (kept or placed, placed):
                for again in [c for c in (solve(way, shown=rest), solve(way, (1.0, 1.25, 1.5), shown=rest)) if c.get("solved")]:
                    for other in [x for x in in_the_foreground(record, way, fore, screen, again, doors, aspect, fore_spots) if allowed(x)]:
                        hides = HIDES * _hidden_behind(view(record, again, other, doors, aspect), in_frame)
                        if misses(again, other) + hides + OTHER_ORDER < fewest:
                            fewest, placed, camera = misses(again, other) + hides + OTHER_ORDER, other, again
    if camera_room and shot.get("cameraZone") and z and _cannot_see(camera):
        moved = _into_the_gap(record, placed, in_frame, doors, camera_room, tuple(z["at"]))
        again = solve(moved) if moved and allowed(moved) else camera
        if again.get("solved") and not _cannot_see(again):
            placed, camera = moved, again
    if not camera.get("solved"):
        return {"ok": False, "reason": camera.get("reason"), "placed": placed}
    # From above somebody in bed there is little but the bed: what the composition names behind them is worth a wider lens too
    missed = NAMED_LATER if any(placed[str(f.get("entity_id") or f.get("entityId"))]["lying"] for f in in_frame
                                if str(f.get("entity_id") or f.get("entityId")) in placed) else NAMED_UNSEEN
    if shot.get("named") and not roomy and _unnamed_cost(record, camera, shot["named"], doors, aspect) >= missed:
        # Something the first picture's words name is not in it: a lens a little wider, where that shows more of them
        size = str(staged_camera.get("size") or "MS").upper()
        lenses, usual, best = NAMED_LENSES.get(size, NAMED_LENS), placed, camera["score"]
        ways = _nearer_the_gap(record, usual, in_frame, doors, camera["room"]) if through else \
            _into_the_room(record, usual, in_frame, doors) if size in NAMED_LENSES else []
        for further, other in [(0.0, usual), *((f, w) for f, w in ways if allowed(w))]:
            again = solve(other, lenses[2:] if further else lenses)
            # stepping away from the spot staging names must show clearly more of what the words name
            cost = again["score"] + (0.1 + 0.2 * further if further else 0.0) if again.get("solved") else math.inf
            if cost < best and not (further and _cannot_see(again)):
                best, camera, placed = cost, again, other
    # In each other's arms: where they would stand apart, brought together, the camera looking the same way as it did then
    together = held_close(record, placed, in_frame, doors) if shot.get("together") and planned(record) and approved is None else None
    pairs = [(a, b) for a, b in pairs if _far(placed, a, b) <= max(_far(spots, a, b), ARMS) + 0.15 and _far(placed, a, b) <= HOLDS]
    if pairs:
        together = placed  # they stood so before the camera was chosen
    elif together:
        def shows(found: dict[str, Any]) -> float:
            seen_now = view(record, found, together, doors, aspect)
            wrong = [x for x in _frame_findings(record, found, together, in_frame, doors, seen_now) if x["code"] != SCREEN_UNSOLVED]
            return (3.0 * len(wrong)
                    + HIDES * max(0.0, _hidden_behind(seen_now, in_frame) - 0.5))

        if shows(camera) > 0:  # else the very same camera: only the two have come together
            again = solve(together, as_before=camera)
            camera = again if again.get("solved") and shows(again) < shows(camera) else camera
        placed = together
    lowered = under_the_chin(camera, placed, in_frame, shot["cutAbove"], aspect) if shot.get("cutAbove") and planned(record) else None
    camera = lowered or camera
    if shot.get("stops") and planned(record):
        # the camera as it was chosen: only who is to stop the door stands farther off, where this picture still shows them
        back = clear_of_the_leaf(record, placed, doors, {o["openingId"]: who for key, who in shot["stops"].items()
                                                         if (o := _opening_for(record, key) or _opening_for(record, by_zones.get(key)))})
        wrong = [len([x for x in _frame_findings(record, camera, p, in_frame, doors, view(record, camera, p, doors, aspect))
                      if x["code"] != SCREEN_UNSOLVED]) for p in (placed, back)]
        placed = back if wrong[1] <= wrong[0] and allowed(back) else placed
    pose = {k: camera[k] for k in ("x", "y", "z", "yaw", "hfov", "pitch")}
    seen = view(record, pose, placed, doors, aspect, **({"wanted": set(shot["named"])} if shot.get("named") else {}))
    if planned(record) and in_frame:
        # Who is in the scene but not in this picture is no figure of it: the sketch drew a third person beside the two the
        # request calls the only ones in the picture (shot 1-4).
        shown = {*(str(f.get("entity_id") or f.get("entityId")) for f in in_frame), str(staged_camera.get("toward") or "")}
        seen = {**seen, "items": [it for it in seen["items"] if it["kind"] != "person" or str(it["id"]) in shown]}
    findings = _frame_findings(record, pose, placed, in_frame, doors, seen)
    findings += [{"code": OUT_OF_FRAME, "entityId": str(f.get("entity_id") or f.get("entityId")), "depth": f.get("depth")} for f in nowhere]
    if together:  # side by side in the middle: neither is "on the left" any more, and each still is on their own side of the other
        findings = [x for x in findings if x["code"] != SCREEN_UNSOLVED]
    seen_people = {it["id"]: it for it in seen["items"] if it["kind"] == "person"}
    if camera_room and camera["room"] != camera_room:
        findings.append({"code": CAMERA_ROOM, "want": camera_room, "got": camera["room"]})
    moved = [e for e in moved_since(placed, previous, record)
             if e not in ((in_door or {}).get("who"), ((previous or {}).get("inDoorway") or {}).get("entityId"))]
    if moved:
        # Review C-7: kept where the previous shot put them unless the staging needs otherwise; when it does, said so
        # (a note for the card: between two cuts they change places)
        findings.append({"code": MOVED, "entityIds": moved, "previousShot": previous.get("shotId")})
    refs = choose_references(record, pose, seen, aspect)
    if refs["missing"]:
        findings.append({"code": NO_PICTURE, "rooms": list(refs["missing"])})
    # Fixed things of the camera's room that are big and behind the camera: named so the model does not add them.
    behind = []
    in_view = {it["id"] for it in seen["items"]}
    for obj in record.get("objects") or []:
        if obj["room"] != seen["cameraRoom"] or obj["objectId"] in in_view or not obj.get("landmark"):
            continue
        centre = (*_centre(obj), 0.5)
        p = project({**pose, "hfov": 179.0}, centre, aspect)
        if p is None or not (0 <= p[0] <= 1):
            behind.append(obj.get("label") or obj["objectId"])
    # no line can be drawn to somebody who has no place
    subjects = [e for f in in_frame if (e := str(f.get("entity_id") or f.get("entityId"))) in placed]
    axis = tuple(sorted(subjects)[:2]) if len(subjects) >= 2 else None
    side = _side((pose["x"], pose["y"]), placed[axis[0]], placed[axis[1]]) if axis else None
    toward_id = str(staged_camera.get("toward") or "")
    toward = placed.get(toward_id) or _opening_subject(record, toward_id)
    near = _near_words(record, pose, camera["room"])
    plan = {
        "ok": True, "schema": SCHEMA, "shotId": shot.get("shotId"), "record": _record_id(record),
        "camera": {**pose, "room": camera["room"], "distance": camera["distance"], "score": camera["score"],
                   "notes": camera["notes"]},
        "cameraNear": near, "lookingAt": (f"the {toward['name']}" if toward.get("opening") else toward["name"])
        if toward else None,
        "placed": placed, "doors": doors, "view": seen, "references": refs, "behind": behind,
        "axis": list(axis) if axis else None, "side": side, "findings": findings,
        # review L-7: the frame the plan was solved for, where it is not the usual 16:9 (a 16:9 plan stays as it was)
        **({"aspect": aspect} if abs(aspect - 16 / 9) > 1e-9 else {}),
        **({"inDoorway": {"entityId": in_door["who"], "openingId": in_door["openingId"]}} if in_door else {}),
        **({"inDoorways": doorways} if doorways else {}),
        **({"atThings": {"things": approved["things"], "sides": sides, **({"was": approved["was"]} if approved.get("was") else {})}} if sides else {}),
        **({"held": approved["held"]} if approved and approved.get("held") else {}),  # in somebody's hands: shown there, wherever the place has it
        **({"floor": True} if shot.get("floor") else {}),
        **({"together": True} if together else {}), **({"pairs": [list(p) for p in pairs]} if pairs else {}),
        **({"cutAbove": sorted(shot["cutAbove"])} if lowered else {}),
        **({"unnamed": round(_unnamed_cost(record, camera, shot["named"], doors, aspect), 3)} if shot.get("named") else {}),
    }
    plan["scale"] = scale_lines(record, placed, seen, shot.get("props") or [])
    turned = turned_leaves(record, plan)
    if turned:
        plan["turnedDoors"] = turned
        refs["crops"] = face_crops(record, plan)
    plan["guideColours"] = {placed[e]["name"]: GUIDE_COLOURS[i % len(GUIDE_COLOURS)]
                            for i, e in enumerate(sorted(placed)) if e in seen_people}
    # what stands behind somebody here, but never what the Direction's framing names: that it wants shown
    behind_them = {it["id"]: by for it in seen["items"] if it["kind"] == "object" and (by := behind_somebody(record, plan, it))}
    if partly := {k: by for k, by in behind_them.items() if by[1] < COVERED}:
        plan["partlyBehind"] = partly
    if hidden := {k: by for k, by in behind_them.items() if by[1] >= COVERED and k not in (shot.get("named") or {})}:
        plan["hiddenBy"] = hidden
        plan["references"]["crops"] = [c for c in refs["crops"] if c["id"] not in hidden]
    plan["questions"] = asked(record, plan)
    if in_doorway(record, plan):  # the doorway is beside and behind the camera: not told as a size, not asked about
        labels = [str(o.get("label") or o["openingId"]) for o in record.get("openings") or []]
        plan["scale"] = [x for x in plan["scale"] if not any(n in x for n in labels)]
    # The layout guide only where layout fills the frame: a close-up's guide is mostly one figure and a wall. A planned
    # place's close shot of someone seen through a doorway needs it too: which room is behind them is the whole point.
    # Through a door that is only ajar, only when its leaf and the wall beside its gap both show: from too near, the sketch
    # shows the room alone and no door at all. And where the Direction has the camera on the floor: no words draw that.
    plan["guide"] = str((shot.get("camera") or {}).get("size") or "MS").upper() in GUIDE_SIZES or bool(
        planned(record) and toward and not toward.get("opening") and toward["room"] != camera["room"]
        and ("ajar" not in (plan.get("doors") or {}).values() or _leaf_and_gap(record, pose, plan, aspect))) or bool(
        shot.get("floor") and toward and toward.get("opening")) or bool(
        # a close two-shot in a planned place, with one of its landmarks behind them: which side it is on is drawn, not said
        planned(record) and len(in_frame) > 1 and str((shot.get("camera") or {}).get("size") or "").upper() == "MCU"
        and {o["objectId"] for o in record.get("objects") or [] if o.get("landmark") and o["room"] == camera["room"]}
        & {it["id"] for it in seen["items"] if it["box"]["area"] >= 0.02}) or bool(
        # somebody in bed, from above: which way the bed lies and which wall it stands against is the whole layout
        lying_seen(record, plan) and str((shot.get("camera") or {}).get("size") or "").upper() not in ("ECU", "CU"))
    return plan


OUT_OF_SIGHT = 1.35  # times as wide a lens that does not hold a thing either: it is clearly out of the frame, not just past its edge


def out_of_sight(record: dict[str, Any], plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The furniture and fittings of the room in the picture that are clearly outside this frame, the biggest first."""
    if not planned(record):
        return []
    room = in_doorway(record, plan) or plan["camera"]["room"]
    cam, seen = plan["camera"], {it["id"] for it in plan["view"]["items"]}
    wide = {**pose_of(cam), "hfov": min(120.0, cam["hfov"] * OUT_OF_SIGHT)}
    held = {o.get("label") for o in record.get("objects") or [] if o["objectId"] in (plan.get("held") or ())}  # nor what is called the same
    out = []
    for o in record.get("objects") or []:
        if o.get("room") != room or o["objectId"] in seen or o.get("doorOf") or not o.get("label") or o["label"] in held:
            continue
        z = o.get("z") or [0.0, 1.0]
        if o.get(LEFT_OUT) or screen_box(wide, _box_points(o["box"], z, o.get("corners")), plan.get("aspect") or 16 / 9) is None:
            x0, y0, x1, y1 = o["box"]
            out.append((-(max(x1 - x0, y1 - y0) * max(float(z[1]) - float(z[0]), 0.1)), o))
    return [o for _, o in sorted(out, key=lambda x: (x[0], x[1]["objectId"]))]


def lying_seen(record: dict[str, Any], plan: dict[str, Any]) -> list[dict[str, Any]]:
    """How each person lying down in this frame lies, as this camera sees it: ``{"entityId", "name", "id", "label": the bed,
    "end": where in the depth of the picture the head is ("far", "near", "left", "right"), "wall": the side of the bed
    that stands along a wall, or None}``. Only a planned place, and only where the plan knows which way they lie."""
    if not planned(record):
        return []
    pose, out = pose_of(plan["camera"]), []
    fx, fy = _forward(pose["yaw"])
    rx, ry = _right(pose["yaw"])
    shown = {it["id"] for it in plan["view"]["items"]}
    for key, person in sorted((plan.get("placed") or {}).items()):
        how = lies(record, person) if key in shown and person.get("lying") else None
        if not how or how["on"]["objectId"] not in shown:
            continue
        along = how["way"][0] * fx + how["way"][1] * fy
        across_ = how["way"][0] * rx + how["way"][1] * ry
        end = ("far" if along > 0 else "near") if abs(along) >= 0.5 else "right" if across_ > 0 else "left"
        out.append({"entityId": key, "name": person["name"], "id": how["on"]["objectId"], "label": how["on"].get("label") or "bed",
                    "end": end, "wall": wall_beside(record, person, pose)})
    return out


def lying_line(how: dict[str, Any]) -> str:
    """``lying_seen`` in the request's words."""
    bed = _thing(how["label"])
    where = {"far": f"{how['name']}'s head is at the far end of {bed} and the feet toward the camera, the face upright in the picture",
             "near": f"{how['name']}'s head is at the near end of {bed}", "left": f"{how['name']}'s head is at the left end of {bed}",
             "right": f"{how['name']}'s head is at the right end of {bed}"}[how["end"]]
    if how["wall"]:
        other = "right" if how["wall"] == "left" else "left"
        where += (f"; a wall runs along the {how['wall']} side of {bed}, which stands against it, and the open floor is on its "
                  f"{other}")
    return f"{where}."


MOVED_M = 0.6  # nearer than this, somebody shifted their weight


def stands_elsewhere(plan: dict[str, Any], before: dict[str, Any]) -> dict[str, Any]:
    """``{people, rooms}``: who in this picture stands somewhere else than in the earlier one; ``rooms``: one of them in
    another room. She had stepped back into her flat, and the picture of a moment ago, sent with "what stands behind them
    stays as here too", drew her out in the corridor again (shot 3-3, 2026-12-20). {} when nobody did."""
    now, then = plan.get("placed") or {}, before.get("placed") or {}
    shown = [it["id"] for it in (plan.get("view") or {}).get("items") or [] if it["kind"] == "person" and it["id"] in now and it["id"] in then]
    people = [e for e in shown if now[e].get("room") != then[e].get("room")
              or math.hypot(now[e]["x"] - then[e]["x"], now[e]["y"] - then[e]["y"]) > MOVED_M]
    return {"people": people, "rooms": any(now[e].get("room") != then[e].get("room") for e in people)} if people else {}


def same_view(plan: dict[str, Any], seen_before: dict[str, Any] | None, plan_again: Any) -> dict[str, Any]:
    """The plan of a shot that comes back to the same people at the same spots (``comes_back_to``), with what lies behind
    them as it was. The bed and the window were behind her, and when the film came back to her she stood in front of a
    kitchen corner: a viewer thought of another room (paid test 2026-12-19). ``seen_before``: the earlier shot's plan;
    ``plan_again(camera)``: this shot planned once more, looking the same way as ``camera``. Taken only where it shows
    everything staging and the Direction's words ask for just as well as ``plan``."""
    if not plan.get("ok") or not (seen_before or {}).get("ok"):
        return plan
    if moved := stands_elsewhere(plan, seen_before):  # behind them is another place now: no reason to look the old way either
        return {**plan, "movedSince": {"shotId": seen_before.get("shotId"), **moved}}
    then = seen_before["camera"]

    def away(p: dict[str, Any]) -> float:  # from the other side of a door everything behind them is another
        return _yaw_diff(p["camera"]["yaw"], then["yaw"]) if p["camera"]["room"] == then["room"] else 180.0

    turned = away(plan)

    def short(p: dict[str, Any]) -> tuple[float, int]:
        return p.get("unnamed") or 0.0, len(p["camera"]["notes"]) + len(p["findings"])

    back = plan_again(then) if turned > 1.0 else {}
    if back.get("ok") and away(back) < min(turned, SAME_WAY_DEG) and all(
            a <= b for a, b in zip(short(back), short(plan), strict=True)):
        plan, turned = back, away(back)
    return {**plan, "sameViewAs": {"shotId": seen_before.get("shotId"), "turned": round(turned, 1)}} if turned < SAME_WAY_DEG else plan


def asked(record: dict[str, Any], plan: dict[str, Any]) -> list[dict[str, Any]]:
    """``qa_questions`` without those about a doorway the camera stands in."""
    questions = qa_questions(record, plan)
    if in_doorway(record, plan):
        labels = [str(o.get("label") or o["openingId"]) for o in record.get("openings") or []]
        questions = [q for q in questions if not any(n in q["question"] for n in labels)]
    return questions


def _leaf_and_gap(record: dict[str, Any], pose: dict[str, Any], plan: dict[str, Any], aspect: float) -> bool:
    """Whether an ajar door reads as one in the sketch: part of its leaf shows, and the frame is not all leaf and far room."""
    for it in plan["view"]["items"]:
        o = _opening_for(record, it["id"]) if it["kind"] == "opening" and it["state"] == "ajar" else None
        span = leaf_span(record, o, pose, "ajar", aspect) if o else None
        if span and span[1] - span[0] >= LEAF_SHOWN and (it["box"]["u0"] >= 0.2 or it["box"]["u1"] <= 0.8):
            return True
    return False


def _record_id(record: dict[str, Any]) -> dict[str, Any]:
    return {"placeKey": record.get("placeKey"), "version": record.get("version"), "status": record.get("status")}


def _near_words(record: dict[str, Any], pose: dict[str, Any], room: str) -> str | None:
    """'near <zone label>' for the record zone closest to the camera, within ``NEAR_ZONE`` m, in the camera's room."""
    best = None
    for z in record.get("zones") or []:
        if z.get("room") != room or not z.get("label"):
            continue
        d = math.hypot(z["at"][0] - pose["x"], z["at"][1] - pose["y"])
        if d <= NEAR_ZONE and (best is None or d < best[0]):
            best = (d, z["label"])
    return f"near the {best[1]}" if best else None


def qa_questions(record: dict[str, Any], plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Soft yes/no questions the keyframe check can ask: the layout (each opening's side of the frame, what the
    opening shows) and the scale (the tallest two people, each door against the tallest person)."""
    out: list[dict[str, Any]] = []
    seen = plan["view"]
    rooms = _rooms(record)
    for it in seen["items"]:
        if it["kind"] == "opening" and it["box"]["area"] >= 0.02:
            side = _screen_word(it["box"]["uc"])
            out.append({"kind": "place", "severity": "soft",
                        "question": f"Is the {it['label']} on the {side} of the frame?" if side != "center"
                        else f"Is the {it['label']} near the middle of the frame?",
                        "expect": "yes", "correction": f"Put the {it['label']} on the {side} of the frame."})
            other = [r for r in it["rooms"] if r != seen["cameraRoom"]]
            if it["state"] != "closed" and other:
                label = rooms.get(other[0], {}).get("label") or other[0]
                out.append({"kind": "place", "severity": "soft",
                            "question": f"Does the open {it['label']} show the {label} beyond it?",
                            "expect": "yes", "correction": f"Show the {label} through the {it['label']}."})
    if builder_record(record):
        # Story-world audit (2026-12-17): the room behind a doorway, and two people facing each other across it.
        for b in beyond(record, plan):
            for label in b["hidden"][:2]:
                out.append({"kind": "place", "severity": "soft",
                            "question": f"Can the {label} of the {b['roomLabel']} be seen through the {b['label']}?",
                            "expect": "no", "correction": f"The {label} is hidden by the walls beside the {b['label']}: "
                                                          "leave it out of the frame."})
        for p in people_apart(record, plan):
            where = f", on either side of the {p['opening']}" if p.get("opening") else ""
            out.append({"kind": "story", "severity": "soft",
                        "question": f"Do {p['aName']} and {p['bName']} stand close to each other (about "
                                    f"{p['distance']:.1f} m apart{where}), near enough to talk face to face?",
                        "expect": "yes", "correction": f"Draw {p['aName']} and {p['bName']} about {p['distance']:.1f} m "
                                                       f"apart{where}, neither deep inside a room."})
    if planned(record):
        out += plan_checks(record, plan)
    if plan.get("doorSeen") or plan.get("doorHand"):
        from app.core import rc4_door_in_picture  # noqa: PLC0415 - it reads this module

        out += rc4_door_in_picture.check(plan)
    people = [p for p in plan["placed"].values() if not p["lying"] and not (p["height"] != STANDARD_HEIGHT and p.get("heightKnown") is False)]
    shown = {it["id"] for it in seen["items"] if it["kind"] == "person"}
    people = sorted((p for p in people if p["entityId"] in shown), key=lambda p: -p["height"])
    if len(people) >= 2 and people[0]["height"] - people[1]["height"] >= 0.12:
        a, b = people[0], people[1]
        out.append({"kind": "place", "severity": "soft",
                    "question": f"Is {a['name']} clearly taller than {b['name']}?", "expect": "yes",
                    "correction": f"{a['name']} is about {a['height']:.2f} m and {b['name']} about {b['height']:.2f} m."})
    if people:
        tallest = people[0]
        for it in seen["items"]:
            if it["kind"] == "opening" and _opening_for(record, it["id"]).get("kind") == "door":
                h = float(_opening_for(record, it["id"]).get("height") or 2.0)
                if h > tallest["height"]:
                    out.append({"kind": "place", "severity": "soft",
                                "question": f"Is the {it['label']} taller than {tallest['name']}?", "expect": "yes",
                                "correction": f"The {it['label']} is about {h:.2f} m tall; {tallest['name']} about "
                                              f"{tallest['height']:.2f} m."})
    return out


def out_of_frame(record: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    """The names of the doorways, windows and people this camera does not see: the check asks nothing about them."""
    seen = {it["id"] for it in plan["view"]["items"]} | set(plan.get("held") or ())
    things = [*((o["openingId"], o) for o in record.get("openings") or []), *((o["objectId"], o) for o in record.get("objects") or [])]
    return [str(o["label"]) for key, o in things if key not in seen and o.get("label")] \
        + [str(p["name"]) for k, p in plan["placed"].items() if k not in seen and p.get("name")]


PLAN_CHECK = "place_plan"  # the one kind of layout check that may ask for the automatic redraw (``rc3_visual_qa_redraw_kinds``)


def far_behind(plan: dict[str, Any], it: dict[str, Any]) -> str | None:
    """The people a thing stands well behind in this picture, or None: at least twice as far from the camera and no less than
    2.5 m behind the farthest of them, so it is small there. Told only "in the middle", a bench came up beside them."""
    people = [p for p in plan["view"]["items"] if p["kind"] == "person"]
    if not people or it["box"]["u1"] - it["box"]["u0"] > 0.35:
        return None
    last = max(p["box"]["depth"] for p in people)
    if it["box"]["depth"] < max(2 * last, last + 2.5):
        return None
    names = [str(p["label"]) for p in people if p.get("label")] if len(people) < 3 else []
    return " and ".join(names) or "the people"


COVERED = 0.75  # of a thing: more than this behind somebody, and the little that would show is left out with the rest
PARTLY = 0.2  # less than this, and they only touch


def behind_somebody(record: dict[str, Any], plan: dict[str, Any], it: dict[str, Any]) -> tuple[str, float] | None:
    """``(whom, how much of it)`` when a thing of the place stands behind one person of this picture. Told only which side it
    is on, the drawing brought the bench out from behind her to show it (shot 1-3, 2026-12-20)."""
    if not planned(record):
        return None
    cam, aspect, b = plan["camera"], plan.get("aspect") or 16 / 9, it["box"]
    u0, u1, v0, v1 = max(0.0, b["u0"]), min(1.0, b["u1"]), max(0.0, b["v0"]), min(1.0, b["v1"])
    if u1 <= u0 or v1 <= v0 or b["u1"] - b["u0"] > 0.35:  # what fills the picture's back shows at both sides of them
        return None
    spots = [(u0 + (u1 - u0) * (i + 0.5) / 12, v0 + (v1 - v0) * (j + 0.5) / 8) for i in range(12) for j in range(8)]
    best: tuple[str, float] | None = None
    for s in plan["view"]["items"]:
        p = plan["placed"].get(s["id"]) if s["kind"] == "person" else None
        if not p or p["lying"] or s["box"]["depth"] > b["depth"] - 0.4:
            continue
        at = [project(pose_of(cam), (p["x"], p["y"], p["top"] - p["height"] * down), aspect) for down in (HEAD / 2, HEAD * 1.3)]
        if not all(at):
            continue
        metre = 1 / (2 * at[1][2] * math.tan(math.radians(cam["hfov"]) / 2))  # of the picture's width
        (hu, hv), (bu, bv) = (a[:2] for a in at)
        head, body = 0.08 * p["height"] * metre, 0.12 * p["height"] * metre  # the sketch's own figure, with hair
        hits = sum(math.hypot(u - hu, (v - hv) / aspect) <= head or (abs(u - bu) <= body and v >= bv) for u, v in spots) / len(spots)
        if hits >= PARTLY and (best is None or hits > best[1]):
            best = (str(p.get("name") or s.get("label") or "somebody"), round(hits, 2))
    return best


def beside_a_door(record: dict[str, Any], plan: dict[str, Any]) -> list[dict[str, Any]]:
    """``[{who, label, height, others}]``: whoever stands within 2 m of a door of this picture that is taller than they are,
    the tallest first. Their own height may be a guess; that nobody here is taller than the door is the plan's."""
    if not planned(record) or plan.get("floor") or in_doorway(record, plan):
        return []
    placed, seen, out = plan["placed"], plan["view"]["items"], []
    for it in seen:
        o = _opening_for(record, it["id"]) if it["kind"] == "opening" and it["box"]["area"] >= 0.02 else None
        if not o or o.get("kind") != "door":
            continue
        near = [p for s in seen if s["kind"] == "person" and (p := placed.get(s["id"])) and not p["lying"]
                and p["height"] < float(o.get("height") or 2.0) - 0.05 and _point_segment((p["x"], p["y"]), *(tuple(q) for q in o["span"])) <= 2.0]
        if near:
            tall = max(near, key=lambda p: (p["height"], p["entityId"]))
            out.append({"who": tall["name"], "label": it["label"], "height": float(o.get("height") or 2.0), "others": len(near) > 1})
    return out


def plan_checks(record: dict[str, Any], plan: dict[str, Any], most: int = 2) -> list[dict[str, Any]]:
    """The three mistakes that break a planned place (owner decision 2026-12-19), each hard: an open door hinged or
    opening the wrong way, a landmark missing or on the wrong side, and a door or window the place does not have."""
    seen, cam, entered = plan["view"], plan["camera"], in_doorway(record, plan)
    if entered:  # the far room fills the frame: its things are asked about, the doorway is not in view
        seen = {**seen, "cameraRoom": entered, "items": [it for it in seen["items"] if it["kind"] != "opening"
                                                         and it.get("room") in (None, entered)]}
    marks = {o["objectId"]: o for o in record.get("objects") or [] if o.get("landmark")}

    def ask(question: str, expect: str, correction: str) -> dict[str, Any]:
        return {"kind": PLAN_CHECK, "severity": "hard", "question": question, "expect": expect, "correction": correction}

    out: list[dict[str, Any]] = []
    for it in seen["items"]:
        o = _opening_for(record, it["id"]) if it["kind"] == "opening" and it["state"] != "closed" else None
        if not o or o.get("kind") != "door" or not o.get("hinge") or it["box"]["area"] < 0.02:
            continue
        leaf = leaf_seen(record, o, cam, it["state"], plan.get("aspect") or 16 / 9)
        if it["state"] == "open" and leaf and leaf.get("runsBack") and planned(record):
            free = "right" if leaf["edge"] == "left" else "left"
            out.append(ask(f"Does the open leaf of the {it['label']} run back, away from the camera, from the {leaf['edge']} side of the doorway, so "
                           f"that no door leaf stands across the doorway and the way through is open to its {free} side? Answer yes too when "
                           "the leaf is not seen.", "yes",
                           f"The open leaf of the {it['label']} runs back, away from the camera, from the {leaf['edge']} side of the doorway: draw "
                           f"it as a narrow slanted strip there, never flat across the doorway, and leave the opening clear to its {free} side."))
            continue
        if it["state"] == "open" and (not leaf or leaf["wide"] < LEAF_SHOWN):
            continue  # its leaf is out of the picture or no more than an edge in it: there is nothing to answer from
        if it["state"] == "open":
            out.append(ask(f"Does the open leaf of the {it['label']} hang from the {leaf['edge']} side of its doorway and "
                           f"stretch to the {leaf['way']} from there, with the handle at its {leaf['way']}, free end?", "yes",
                           f"Hang the open leaf of the {it['label']} from the {leaf['edge']} side of its doorway, stretching to the "
                           f"{leaf['way']}, with the handle at its {leaf['way']}, free end and none near the hinges."))
            continue
        # seen from beside the door, along its wall: "toward the camera" is no plain answer there
        if not (plan.get("inDoorway") or plan.get("floor")):
            words = door_words(record, o, cam, seen["cameraRoom"])
            edge = next((e for e in ("left", "right") if f"{HINGED} {e} edge" in words), None)
            if edge:
                way = "toward the camera" if words.endswith("toward the camera") else "away from the camera"
                out.append(ask(f"Is the {it['label']} hinged on its {edge} edge as seen here and opening {way}?", "yes",
                               f"Hinge the {it['label']} on its {edge} edge as seen here, opening {way}."))
    big = sorted((it for it in seen["items"] if it["kind"] == "object" and it["id"] in marks
                  and it["room"] == seen["cameraRoom"] and it["box"]["area"] >= 0.02), key=lambda it: -it["box"]["area"])
    for it in big[:most]:
        if hidden := (plan.get("hiddenBy") or {}).get(it["id"]):
            if it["id"] in (plan.get("held") or ()):
                continue  # the request has it in their hands: some of it may well show
            out.append(ask(f"Does the {it['label']} stand out in the open, clear of {hidden[0]}?", "no",
                           f"The {it['label']} is behind {hidden[0]} from here: never show it out in the open beside them."))
            continue
        side = _screen_word(it["box"]["uc"])
        where = f"on the {side} of the frame" if side != "center" else "near the middle of the frame"
        if partly := (plan.get("partlyBehind") or {}).get(it["id"]):
            # half covered, what shows is on one side of them: which side of them, and not of the frame, is nobody's mistake
            where = f"right beside or partly behind {partly[0]}"
        if far := far_behind(plan, it):
            where += f", small and well behind {far}"
        out.append(ask(f"Is the {it['label']} visible {where}?", "yes", f"Show the {it['label']} {where}."))
    out += [ask(f"Judged by the {door['label']} (about {door['height']:.1f} m high) and by {'the others' if door['others'] else 'the room'}, is "
                f"{door['who']} drawn as an impossibly big person, one who would stand taller than that doorway?", "no",
                f"Draw {door['who']} at a natural size: shorter than the {door['label']}.") | {"unsure_ok": True} for door in beside_a_door(record, plan)[:1]]
    for how in lying_seen(record, plan):
        if how["wall"]:
            other = "right" if how["wall"] == "left" else "left"
            out.append(ask(f"Does {_thing(how['label'])} stand with its {how['wall']} side along a wall, and is its {other} side open to "
                           "the room?", "yes", f"Stand {_thing(how['label'])} with its {how['wall']} side along the wall and the open "
                                               f"floor on its {other}."))
        if how["end"] == "far":
            out.append(ask(f"Is {how['name']}'s head at the far end of {_thing(how['label'])}, with the face upright in the picture and "
                           "not upside down?", "yes", f"Draw {how['name']} with the head at the far end of {_thing(how['label'])} and the "
                                                      "face upright, seen from the foot of it."))
    things_here = {o["objectId"]: o for o in record.get("objects") or []}
    fronts = sorted((it for it in seen["items"] if it["kind"] == "object" and it.get("room") == seen["cameraRoom"]
                     and it["box"]["area"] >= 0.02), key=lambda it: -it["box"]["area"])
    for it, how in [(it, how) for it in fronts if (how := front_seen(record, things_here[it["id"]], cam))
                    and how["way"] in ("left", "right")][:most]:
        thing = _thing(it["label"])
        out.append(ask(f"Does the front of {thing} (its {FRONT}) face the {how['way']} of the picture, and not the camera? Answer yes "
                       "too when its front cannot be seen.", "yes",
                       f"Turn {thing} so that {front_words(record, things_here[it['id']], cam)}."))
    for o in square(record, plan)[:1]:  # not yet measured on real pictures: a note for the person, no redraw
        thing = _thing(o["label"])
        out.append({**ask(f"Does {thing} stand straight along the wall, its edges running the same way as that wall and the line where "
                          "the wall meets the floor, and not turned at an angle in the room?", "yes",
                          f"Stand {thing} straight along its wall: its edges run the same way as the wall and the floor line."),
                    "severity": "soft"})
    windows = {o["objectId"] for o in record.get("objects") or [] if o.get("category") == "window"}
    names = list(dict.fromkeys(it["label"] for it in seen["items"] if it["kind"] == "opening" or it["id"] in windows))
    # A door that stands open in the camera's room may show at the edge of a frame that holds no more than someone's face
    # and shoulders, above all when they hold it: never a second door.
    # So may the frame of the doorway the camera stands in, beside who stands there (shot 3-3, 2026-12-20).
    near = [o for o in record.get("openings") or [] if o.get("kind") == "door" and cam.get("room") in (o.get("rooms") or [])
            and (plan.get("doors") or {}).get(o["openingId"], "closed") != "closed" or o["openingId"] in (plan.get("held") or ())]
    names += [n for n in dict.fromkeys(str(o.get("label") or o["openingId"]) for o in near) if n not in names]
    names += [n for n in dict.fromkeys(str(o.get("label") or o["objectId"]) for o in record.get("objects") or [] if o["objectId"] in windows & set(plan.get("held") or ()))
              if n not in names]
    # A window that really shows in a doorway's gap is no extra one, however little of it is in view (``rc4_background``).
    names += [n for n in dict.fromkeys(t["label"] for gap in plan.get("gaps") or [] for t in gap["things"] if t["id"] in windows) if n not in names]
    out.append(ask(f"Is there any door or window in the picture other than the {', the '.join(names)}?" if names
                   else "Is there any door or window in the picture?", "no",
                   f"Draw no door or window other than the {', the '.join(names)}." if names
                   else "Draw no door and no window: none is in view here."))
    # A place's own things drawn where they are not: a table with the kitchen's sink stood beside the bed (shot 2-1, drawn
    # 2026-12-19), and nothing asked about it.
    away = [f"the {o['label']}" for o in out_of_sight(record, plan) if o.get("category") not in ("window", "light", "small")
            and max(o["box"][2] - o["box"][0], o["box"][3] - o["box"][1]) >= 0.5][:4]
    if away:
        things = " or ".join([", ".join(away[:-1]), away[-1]] if len(away) > 1 else away)
        like = "one of them, or that mixes them" if len(away) > 1 else "it"
        out.append(ask(f"Does any part of {things} show in the picture? Count a thing that looks like {like}; not what a person "
                       "holds.", "no",
                       f"Draw nothing like {things}: the camera does not see that part of the room; only bare floor and wall there."))
    # Numbers and labels drawn beside things, as on a diagram: the lettering question asks about captions and bubbles only.
    out.append(ask("Is there any number, arrow or label drawn over the picture, as on a diagram?", "no",
                   "Draw the scene only: no number, arrow or label beside anything."))
    return out


# --- the chain of keyframes across a scene boundary ----------------------------------------------------------------


def _continuing(direction: dict[str, Any] | None, shot_id: Any) -> str | None:
    from app.core import rc3_storyboard

    return rc3_storyboard.continuing_shot(direction, shot_id)


def chain_starts(direction: dict[str, Any] | None, shot_ids: list[str]) -> list[str]:
    """The shots that start a keyframe chain: each scene's first shot, except one whose scene goes on in the same
    place as the scene before (it waits for that scene's last shot, so it can follow its frame)."""
    from app.core import rc3_storyboard

    starts = rc3_storyboard.scene_starts(direction, shot_ids)
    return [s for s in starts if _continuing(direction, s) not in shot_ids]


def chain_next(direction: dict[str, Any] | None, shot_id: Any) -> str | None:
    """The shot drawn after ``shot_id``: the next shot of its scene, else the next scene's first shot when that scene
    goes on in the same place (``rc3_storyboard.continuing_shot`` names ``shot_id``)."""
    from app.core import rc3_storyboard

    _, after = rc3_storyboard.scene_neighbours(direction, shot_id)
    if after:
        return after
    shots = (direction or {}).get("shots") or []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    if index is None or index + 1 >= len(shots):
        return None
    nxt = shots[index + 1].get("shot_id")
    return nxt if _continuing(direction, nxt) == shot_id else None


def chain_previous(direction: dict[str, Any] | None, shot_id: Any) -> str | None:
    from app.core import rc3_storyboard

    before, _ = rc3_storyboard.scene_neighbours(direction, shot_id)
    return before or _continuing(direction, shot_id)


def comes_back_to(direction: dict[str, Any] | None, shot_id: Any, inputs_of: Any) -> str | None:
    """The first shot of this unbroken stretch of the story (shot after shot of a scene, and on into the next scene at the
    same place) that shows the same people, at the same spots and looked at from the same zone, as ``shot_id`` does, with
    at least one other shot between. The shot right before is no coming back: a cut within one view turns the camera on
    purpose. ``inputs_of(shot_id)``: ``shot_inputs``. None when there is none."""
    def what(inputs: dict[str, Any] | None) -> Any:
        frame = {str(f.get("entity_id") or f.get("entityId")) for f in (inputs or {}).get("inFrame") or []}
        where = {str(p.get("entityId")): (p.get("zone"), p.get("posture")) for p in (inputs or {}).get("people") or []}
        if not frame or not all(where.get(e, (None,))[0] for e in frame):
            return None
        return (frozenset((e, *where[e]) for e in frame), str(((inputs or {}).get("camera") or {}).get("toward") or ""),
                inputs.get("cameraZone"), bool(inputs.get("fromBehind")))

    now, found, at, step = what(inputs_of(shot_id)), None, chain_previous(direction, shot_id), 1
    seen = {shot_id}
    if now is None:
        return None
    other = False  # a shot of something else has come between
    while at and at not in seen and step <= SAME_VIEW_WITHIN:
        seen.add(at)
        same = what(inputs_of(at)) == now
        if same and other:
            found = at
        other = other or not same
        at, step = chain_previous(direction, at), step + 1
    return found


SAME_VIEW_WITHIN = 12  # shots back that a viewer still remembers what was behind somebody


def previous_label(plan: dict[str, Any] | None, previous: dict[str, Any] | None) -> str | None:
    """The previous frame's label when the two cameras see different places: its background is another view, so only
    its people, clothes and held things carry. None when both cameras see the same room the same way."""
    if not plan or not previous or not plan.get("ok") or not previous.get("ok"):
        return None
    a, b = plan["camera"], previous["camera"]
    if a["room"] != b["room"] or _yaw_diff(a["yaw"], b["yaw"]) > 100:
        return ("previous shot, taken from another side: keep its people, clothes and held things; its background is "
                "another view of the place, not this one")
    return None


# --- the storyboard check ($0) -------------------------------------------------------------------------------------


def storyboard_report(record: dict[str, Any], plans: list[dict[str, Any]]) -> dict[str, Any]:
    """Cross-shot checks over the plans of one place, in shot order: every shot read the same record version; each
    door keeps its hinge and swing (one record); a camera that sees a room with no picture is never sent another
    room's whole picture; each person keeps one height; screen sides as staging; the previous frame is labelled when
    the view changes. Returns ``{findings, perShot}``."""
    findings: list[dict[str, Any]] = []
    versions = {(p.get("record") or {}).get("version") for p in plans if p.get("ok")}
    if len(versions) > 1:
        findings.append({"code": "WORLD_RECORD_VERSIONS", "versions": sorted(map(str, versions))})
    heights: dict[str, set[float]] = {}
    per_shot = []
    for p in plans:
        if not p.get("ok"):
            per_shot.append({"shotId": p.get("shotId"), "ok": False, "reason": p.get("reason")})
            continue
        for e, person in p["placed"].items():
            heights.setdefault(e, set()).add(person["height"])
        whole = p["references"]["whole"]
        if whole and p["camera"]["room"] not in {pic["room"] for pic in record.get("pictures") or []
                                                 if pic["pictureId"] == whole["pictureId"]}:
            findings.append({"code": "WORLD_WRONG_ROOM_PICTURE", "shotId": p["shotId"]})
        per_shot.append({"shotId": p["shotId"], "ok": True, "room": p["camera"]["room"],
                         "findings": [f["code"] for f in p["findings"]]})
    for e, hs in heights.items():
        if len(hs) > 1:
            findings.append({"code": "WORLD_HEIGHT_CHANGED", "entityId": e})
    return {"findings": findings, "perShot": per_shot}


# --- reading a shot from the verified state engine -----------------------------------------------------------------


_SAYS_WINDOW = re.compile(r"\bwindows?\b|창문|유리창", re.I)
_SAYS_DOOR = re.compile(r"\bdoor|(?<!창)문", re.I)
_PLACED = re.compile(r"[,;:(]|\b(?:beside|between|next\s+to|near|by|in|on|at|of|to|from|with|above|below|opposite)\b", re.I)
_WINDOW_KO = re.compile(r"창(?:문)?$")


def _only_window(description: str) -> bool:
    """An opening described as a window: the thing it is ("window beside the door", "문 옆 창문"), not what is near it."""
    head = _PLACED.split(description.strip(" ."))[0].strip()
    return bool(_WINDOW_KO.search(head) or (_SAYS_WINDOW.search(head) and not _SAYS_DOOR.search(head)))


_FROM_BEHIND = re.compile(r"뒷모습|뒤통수|등\s*뒤에서|등을\s*보[이인]|"
                          # seen from behind, never what comes "from behind the door"
                          r"from behind(?!\s+(?:(?:the|a|an|this|that|its)\s+(?!(?:\w+\s+)?(?:man|woman|boy|girl|child|couple|two|pair)\b)"
                          r"|(?:her|his|their)\s+(?!(?:head|back|shoulders?)\b)[a-z]))|"
                          r"back of (?:the|his|her|their|[A-Z가-힣][\w-]*['’]s) head|"
                          r"back (?:is |are )?(?:turned )?to(?:ward|wards)? (?:the )?(?:camera|lens|viewer|us\b)|\b(?:rear|back) view\b", re.I)


# "Over Eunho's shoulder, the back of his head in the left foreground": the one in front is seen from behind so that the
# other one's face shows ("어깨 너머 … 뒷머리가 걸리고"): nobody's back is what the shot is for.
_OVER_SHOULDER = re.compile(r"\bover\b[^.;]{0,40}?\bshoulders?\b|\bOTS\b", re.I)


def _asks_for_a_back(text: str) -> bool:
    return any(not (m.group(0).lower().startswith("back of") and _OVER_SHOULDER.search(text)) for m in _FROM_BEHIND.finditer(text))


def _wants_the_back(direction_doc: dict[str, Any] | None, shot_id: str) -> bool:
    """Whether Direction's own words for the shot's frame ask for someone's back."""
    shots = ((direction_doc or {}).get("direction") or {}).get("shots") or []
    shot = next((s for s in shots if isinstance(s, dict) and s.get("shot_id") == shot_id), {})
    return any(_asks_for_a_back(str(shot.get(k) or "")) for k in ("composition", "entry_state"))


def shot_inputs(direction_doc: dict[str, Any] | None, shot_id: str,
                handoff: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """The ``shot`` argument of ``shot_plan`` from the shot's stamped graph: its camera and in-frame list (staging),
    each present person's zone, posture and facing at the first frame and each door's position (the verified walk,
    ``rc3_scene_graph.walk``, dispatched to the v2 walk: the same state STAGING prints), staging's zone descriptions,
    and the camera's zone when CD-105's
    hand-off facts put the camera on one side of a door (``handoff['camera']['zone']``). None for a shot no stamped
    graph holds (the request then stays as it was). Reads only; never a model call."""
    from app.core import rc3_scene_graph as sg

    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is None or not sg._stamped(graph):
        return None
    scene = sg._scene(graph)
    shots = scene.get("shots") or []
    index = next(i for i, s in enumerate(shots) if s.get("shot_id") == shot_id)
    states, _ = sg.walk(graph)  # dispatched: the v2 walk of a stamped graph, never staging's raw entry
    state = states[index]
    shot = shots[index]
    labels = {zid: (z or {}).get("description") or (z or {}).get("label") for zid, z in sg._zones(scene).items()}
    gazes = {p.get("entity_id"): p.get("gaze") for p in shot.get("performances") or [] if isinstance(p, dict)}
    people = []
    for entity_id, c in (state.get("characters") or {}).items():
        if not c.get("present", True) or not c.get("zone"):
            continue
        people.append({"entityId": entity_id, "name": c.get("name"), "zone": c["zone"],
                       "zoneLabel": labels.get(c["zone"]), "posture": c.get("posture"), "facing": c.get("facing"),
                       "gaze": gazes.get(entity_id)})
    doors = {oid: (o or {}).get("position") for oid, o in (state.get("openingsV2") or {}).items()}
    if not doors:
        doors = dict(state.get("openings") or {})
    blockers = {oid: o["blockedBy"] for oid, o in (state.get("openingsV2") or {}).items() if (o or {}).get("blockedBy")}
    after = (states[index + 1].get("openingsV2") or {}) if index + 1 < len(states) else {}
    stops = {oid: o["blockedBy"] for oid, o in after.items() if (o or {}).get("blockedBy") and oid not in blockers}
    door_zones = {}
    for oid, o in sg._openings(scene).items():
        between = list((o or {}).get("between") or [])
        said = str((o or {}).get("description") or "")
        if _only_window(said):
            continue  # a window between two zones is not their doorway
        door_zones[oid] = {"between": between, "labels": [labels.get(z) for z in between]}
    props = sorted(pid for pid, p in (state.get("props") or {}).items() if (p or {}).get("holder"))
    stand = (shot.get("camera") or {}).get("stand")
    camera_zone = ((handoff or {}).get("camera") or {}).get("zone") or (stand if stand in labels else None)
    # Someone a door the shot opens still hides at its first frame is no subject of it; a camera toward them looks at
    # that door (``rc3_state_v2._unseen_at_start``).
    unseen = {e: c["unseenBehind"] for e, c in (state.get("characters") or {}).items() if c.get("unseenBehind")}
    camera = dict(shot.get("camera") or {})
    if camera.get("toward") in unseen:
        camera["toward"] = unseen[camera["toward"]]
    return {"shotId": shot_id, "sceneId": scene.get("scene_id"), "camera": camera,
            "inFrame": [dict(f) for f in shot.get("in_frame") or [] if f.get("entity_id") not in unseen], "people": people, "doors": doors,
            "doorZones": door_zones, "fromBehind": _wants_the_back(direction_doc, shot_id),
            "cameraZone": camera_zone, "cameraZoneLabel": labels.get(camera_zone), "props": props,
            **({"blockers": blockers} if blockers else {}), **({"stops": stops} if stops else {})}
