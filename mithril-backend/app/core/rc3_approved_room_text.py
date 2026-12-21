"""C-05 (S3-309, S3-305): the room text of keyframes and clips, built from the approved room, wall by wall. Pure: no I/O.

Today a keyframe's SET block (and its clip's, W-3) names the fixed elements of the **place record**, a read of the drawn
background picture (``rc3_places``). S3-309 makes the approved room version (contract K-4,
``rc3_bible_room_records.approved_room``) the source instead; S3-305 says it by wall. Until a room is approved, today's
text stays (K-4: "not approved" means today's room text).

**Which rooms are used** (``usable``; decision CD-36, option A): only a K-4 read in state ``approved`` that says its walls
follow the Background Bible's convention (``wallConvention: "bible_faced"``: the room's N, E, S, W are the Bible's
compass, ``far`` N, ``left`` W, ``right`` E, ``behind`` S, ``rc3_environments.WALL_TO_COMPASS``). That is the convention
the camera solver's ``faced`` wall and W-2's doorway rule use, so a wall of the room and a wall of the camera are the
same wall. Anything else, malformed reads included, is refused with a reason, and the caller keeps today's text: fail
closed. Nothing here reads Bible bindings or the importer.

**What is said** (S3-305), for a camera facing wall F (``approved_set_block``): the objects of F under "the wall the
camera faces", those of the next wall clockwise "to the right" and of the previous one "to the left", each with its
colour and look, and where stated its third along the wall and its mount; the objects of the opposite wall by name only,
"behind the camera, so not in this picture"; objects with no wall "elsewhere in the room"; then each count constraint.
Each physical object is one entry (the record keeps one per object), so the list is exact. Only a value a later step may
use is printed (a story fact or a design, ``value``); a suggestion's words never are. A doorway camera outside the room
gets only the approved doors on that wall (``approved_outside_block``); a camera with no wall gets the room wall by wall
(``approved_walls_block``).
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from app.core.rc3_places import FALLBACK_CODES, camera_walls, doorway_wall, solved_faced_wall

# K-4's read schema (``rc3_bible_room_records.READ_SCHEMA``), named here: no request builder imports the room-record
# modules (Stream B's guard, ``tests/test_rc3_bible_room_switch.py``); a test pins the two equal.
READ_SCHEMA = "rc4.room_record.read.v1"
WALL_CONVENTION_KEY = "wallConvention"
BIBLE_FACED = "bible_faced"
WALLS = ("N", "E", "S", "W")
OPENING_KINDS = ("door", "doorway")
_BIBLE_TO_ROOM = {"far": "N", "left": "W", "right": "E", "behind": "S"}  # rc3_environments.WALL_TO_COMPASS
_TEXT_LIMIT = 200

SLOT_WORDS = {
    "left": "at the left", "centre": "in the middle", "right": "at the right",
    "left centre": "from the left to the middle", "centre right": "from the middle to the right",
    "left centre right": "across the whole wall",
}
MOUNT_WORDS = {"floor": "on the floor", "wall-low": "low on the wall", "wall-high": "high on the wall",
               "ceiling": "on the ceiling"}
_PLACED_GROUPS = (
    ("faced", "On the wall the camera faces"),
    ("right", "On the side wall to the right"),
    ("left", "On the side wall to the left"),
)
SIDES_NOTE = "Left and right along a wall are as seen facing that wall from inside the room."
# CD-109 E (``rc3_step45_consistency_enabled``): a door's hinge side and swing, as K-4 states them (D8-3). Printed only
# while ``DOOR_SWING`` holds a dict (the keyframe worker sets it around its one call with the switch on); the dict then
# records ``doors`` (doors printed) and ``withSwing`` (those printed with a hinge or a swing). Default None: as before.
HINGE_WORDS = {"left": "hinged on the left as seen from inside the room",
               "right": "hinged on the right as seen from inside the room"}
OPENS_WORDS = {"inward": "swings into the room", "outward": "swings out of the room", "sliding": "slides open"}
DOOR_SWING: ContextVar[dict[str, int] | None] = ContextVar("rc3_door_swing", default=None)


def _swing(obj: dict[str, Any]) -> str | None:
    """CD-109 E: "hinged on the left as seen from inside the room, swings into the room" for a door whose hinge or
    swing is a usable value, else None; counted in ``DOOR_SWING``."""
    seen = DOOR_SWING.get()
    if seen is None or _code(obj.get("kind")) != "door":
        return None
    words = ", ".join(w for w in (HINGE_WORDS.get(_code(obj.get("hinge")) or ""),
                                  OPENS_WORDS.get(_code(obj.get("opens")) or "")) if w)
    seen["doors"] = seen.get("doors", 0) + 1
    if words:
        seen["withSwing"] = seen.get("withSwing", 0) + 1
    return words or None


def _short(value: Any) -> str:
    return " ".join(str(value).split())[:40]


def _words(shown: Any) -> str | None:
    """The usable words of a K-4 value (``{"value": {"en", "ko"}, ...}``): English when given, else Korean."""
    value = shown.get("value") if isinstance(shown, dict) else None
    if not isinstance(value, dict):
        return None
    for language in ("en", "ko"):
        text = " ".join(str(value.get(language) or "").split())[:_TEXT_LIMIT]
        if text:
            return text
    return None


def _code(shown: Any) -> str | None:
    """The usable code of a K-4 coded value, or None (unknown, or only suggested)."""
    value = shown.get("value") if isinstance(shown, dict) else None
    return value if isinstance(value, str) and value else None


def _objects(room: dict[str, Any]) -> list[dict[str, Any]]:
    return [o for w in WALLS for o in room["walls"][w]["objects"]] + list(room.get("unplaced") or [])


def usable(read: Any) -> tuple[dict[str, Any] | None, str | None]:
    """``(room, None)`` when the K-4 read may be used, else ``(None, reason)``. Never raises."""
    if not isinstance(read, dict) or read.get("schema") != READ_SCHEMA:
        return None, "not_a_read"
    if read.get("state") != "approved":
        return None, f"state:{_short(read.get('state'))}"
    convention = read.get(WALL_CONVENTION_KEY)
    if convention is None:
        return None, "no_wall_convention"
    if convention != BIBLE_FACED:
        return None, f"wall_convention:{_short(convention)}"
    if not isinstance(read.get("roomKey"), str) or not read["roomKey"] or type(read.get("version")) is not int:
        return None, "shape"
    walls = read.get("walls")
    if not isinstance(walls, dict) or any(
            not isinstance(walls.get(w), dict) or not isinstance(walls[w].get("objects"), list) for w in WALLS):
        return None, "shape"
    if not isinstance(read.get("unplaced", []), list) or not isinstance(read.get("constraints", []), list):
        return None, "shape"
    objects = _objects(read)
    if any(not isinstance(o, dict) or not _words(o.get("name")) for o in objects):
        return None, "object_not_decided"
    if not objects:
        return None, "no_objects"
    return read, None


def object_text(obj: dict[str, Any]) -> str:
    """``name (colour, look; slot, mount)``, each part only when it is a usable value. CD-109 E: with ``DOOR_SWING``
    set, a door's hinge and swing follow (``name (colour; slot; hinged on the left …, swings into the room)``)."""
    looks = ", ".join(w for w in (_words(obj.get("colour")), _words(obj.get("look"))) if w)
    where = ", ".join(w for w in (SLOT_WORDS.get(_code(obj.get("slot")) or ""),
                                  MOUNT_WORDS.get(_code(obj.get("mount")) or "")) if w)
    inner = "; ".join(x for x in (looks, where, _swing(obj)) if x)
    name = _words(obj.get("name")) or ""
    return f"{name} ({inner})" if inner else name


def _has_slot(objects: list[dict[str, Any]]) -> bool:
    return any(_code(o.get("slot")) in SLOT_WORDS for o in objects)


def count_line(room: dict[str, Any]) -> str | None:
    """``- How many: air conditioner, exactly 1; …`` from the room's count constraints, each named by its objects."""
    names: dict[str, str] = {}
    for obj in _objects(room):
        names.setdefault(str(obj.get("kindKey")), _words(obj.get("name")) or "")
    parts = []
    for c in room.get("constraints") or []:
        if not isinstance(c, dict) or c.get("type") != "count" or type(c.get("equals")) is not int:
            continue
        name = names.get(str(c.get("kindKey")))
        if name:
            parts.append(f"{name}, exactly {c['equals']}")
    return f"- How many: {'; '.join(parts)}." if parts else None


def _tail(room: dict[str, Any], shown: list[dict[str, Any]], rule: str) -> list[str]:
    lines = []
    count = count_line(room)
    if count:
        lines.append(count)
    if _has_slot(shown):
        lines.append(SIDES_NOTE)
    lines.append(rule)
    return lines


def approved_set_block(room: dict[str, Any], faced: str | None) -> str | None:
    """The SET block for a camera facing the room's wall ``faced`` (N, E, S or W), or None for any other wall."""
    walls = camera_walls(faced)
    if not walls:
        return None
    side_of = {wall: side for side, wall in walls.items()}
    groups: dict[str, list[str]] = {"faced": [], "right": [], "left": [], "behind": []}
    shown: list[dict[str, Any]] = []
    for wall in WALLS:
        side = side_of[wall]
        for obj in room["walls"][wall]["objects"]:
            if side == "behind":
                groups[side].append(_words(obj.get("name")) or "")
            else:
                groups[side].append(object_text(obj))
                shown.append(obj)
    elsewhere = [object_text(o) for o in room.get("unplaced") or []]
    lines = ["SET (this place's fixed objects, from the approved room, placed for this camera; keep how each looks):"]
    lines += [f"- {label}: {'; '.join(groups[side])}." for side, label in _PLACED_GROUPS if groups[side]]
    if elsewhere:
        lines.append(f"- Elsewhere in the room: {'; '.join(elsewhere)}.")
    if groups["behind"]:
        lines.append(f"- Behind the camera, so not in this picture: {'; '.join(groups['behind'])}.")
    return "\n".join(lines + _tail(room, shown + list(room.get("unplaced") or []), (
        "Draw each fixed object only on the wall this set gives it, nothing that is behind the camera, and no fixed "
        "object the set does not list.")))


def approved_outside_block(room: dict[str, Any], wall: str | None) -> str | None:
    """A camera outside the room facing ``wall``: the approved doors and doorways on that wall, or None without one."""
    if wall not in WALLS:
        return None
    doors = [o for o in room["walls"][wall]["objects"] if _code(o.get("kind")) in OPENING_KINDS]
    if not doors:
        return None
    return "\n".join([
        "SET (the camera is outside this place, facing its door; keep how it looks):",
        f"- In front of the camera: {'; '.join(object_text(o) for o in doors)}.",
        "- Of the room itself, only what the open doorway shows may appear; draw no other part of it.",
    ])


def approved_walls_block(room: dict[str, Any]) -> str:
    """A camera with no known wall: the room wall by wall, each by its label (else its letter)."""
    lines = ["SET (this place's fixed objects by wall, from the approved room; keep how each looks, wherever the "
             "camera is):"]
    shown: list[dict[str, Any]] = []
    for wall in WALLS:
        objects = room["walls"][wall]["objects"]
        if objects:
            label = _words(room["walls"][wall].get("label"))
            lines.append(f"- {'On the ' + label if label else 'On wall ' + wall}: "
                         f"{'; '.join(object_text(o) for o in objects)}.")
            shown += objects
    elsewhere = [object_text(o) for o in room.get("unplaced") or []]
    if elsewhere:
        lines.append(f"- Elsewhere in the room: {'; '.join(elsewhere)}.")
    return "\n".join(lines + _tail(room, shown + list(room.get("unplaced") or []),
                                   "Keep each fixed object on its wall, and add no fixed object the set does not list."))


def approved_room_set(room: dict[str, Any], camera_shadow: dict[str, Any] | None, spec: dict[str, Any] | None,
                      record: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
    """The approved room's SET block for one keyframe and how it was placed (``set``: ``placed``, ``outside`` or
    ``walls``; ``faced``; ``source``: ``solver``, ``doorway:<code>`` or None; ``outside``). The camera's wall is found
    as W-1 / W-2 find it: the solver's first, then for a doorway unknown W-2's doorway rule on the place record
    (``record``, which only says where the camera stands, never what the room holds); otherwise the room by wall."""
    faced = solved_faced_wall(camera_shadow)
    if faced:
        block = approved_set_block(room, faced)
        if block:
            return block, {"set": "placed", "faced": faced, "source": "solver", "outside": False}
    shadow = camera_shadow if isinstance(camera_shadow, dict) else {}
    shot_state = shadow.get("shotState") if isinstance(shadow.get("shotState"), dict) else {}
    unknown = shot_state.get("unknown") if isinstance(shot_state.get("unknown"), dict) else {}
    code = unknown.get("code")
    if not faced and shadow.get("status") == "unknown" and code in FALLBACK_CODES:
        found = doorway_wall(spec, record)
        wall = _BIBLE_TO_ROOM.get((found or {}).get("wall"))
        if wall:
            how = {"faced": wall, "source": f"doorway:{code}", "outside": bool(found["outside"])}
            block = approved_outside_block(room, wall) if found["outside"] else approved_set_block(room, wall)
            if block:
                return block, {"set": "outside" if found["outside"] else "placed", **how}
    return approved_walls_block(room), {"set": "walls", "faced": None, "source": None, "outside": False}


def clip_approved_set(room: dict[str, Any], frame: dict[str, Any] | None,
                      record: dict[str, Any] | None) -> tuple[str | None, str | None]:
    """W-3 for an approved room: ``(block, None)``, the block the keyframe was drawn with, rebuilt from the frame's own
    camera record and shot spec; or ``(None, reason)`` when it can no longer be the same block (``room_changed``: another
    room or version; ``placed_differently``)."""
    stored = (frame or {}).get("approvedRoom") or {}
    if room.get("roomKey") != stored.get("roomKey") or room.get("version") != stored.get("version"):
        return None, "room_changed"
    block, how = approved_room_set(room, (frame or {}).get("cameraShadow"), (frame or {}).get("shotSpec"), record)
    if any(how[k] != stored.get(k) for k in how):
        return None, "placed_differently"
    return block, None
