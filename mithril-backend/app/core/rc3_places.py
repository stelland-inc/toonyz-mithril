"""Audit P1.4 (RC-04): a place is a set, not one camera-relative picture. Pure: no I/O.

Every room shot of the 2026-11-14 run reproduced the background's wide composition (VIS-15), and
angles the background does not show were invented: the door changed type and colour (VIS-16). Four
signals told the image model to copy the picture: ``KEEP_THE_PLACE``, place cards with screen
positions, a place check that flagged anything the picture did not show, and the previous-shot note.
No code-written framing outranked them.

**The place record** is camera-independent: each fixed element of the place, how it looks (material,
colour, design, never where it is in a picture), and which wall it is on. Walls are named from the
master picture's camera:

- ``far``: the wall it faces;
- ``left`` and ``right``: the side walls;
- ``behind``: the wall behind its camera, which only the PD can fill in.

A vision pass writes the record, and the PD edits it.

**Plates are picked by geometry.** The zone the camera looks towards is mapped to a wall, and a plate
tagged as facing that wall is sent. Word overlap stays the fallback. The FRAMING line leads the prompt,
and the set block names the elements without positions.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.core.rc3_zone_views import _words

WALLS = ("far", "left", "right", "behind")
SEEN = ("far", "left", "right")  # what the master picture can show
MAX_ELEMENTS = 30
MAX_ZONES = 20

PASS, FAIL = "pass", "fail"

# Replaces KEEP_THE_PLACE (rc3_shot_rules) when place sets are on: keep what the place is made of, not
# how the background picture framed it.
SET_RULE = (
    "The background picture is the set, not the frame: keep the materials, colours and look of its fixed "
    "elements, and add no door, window or large furniture the set does not have. Where the camera stands "
    "and what is in frame come from FRAMING."
)


def record_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["elements", "light"],
        "properties": {
            "elements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["element", "identity", "wall"],
                    "properties": {
                        "element": {"type": "string"},
                        "identity": {"type": "string"},
                        "wall": {"type": "string", "enum": list(SEEN)},
                    },
                },
            },
            "light": {"type": "string"},
        },
    }


def record_errors(reply: Any) -> list[str]:
    if not isinstance(reply, dict) or not isinstance(reply.get("elements"), list):
        return ["SCHEMA:$.elements"]
    return [
        f"SCHEMA:$.elements[{i}]" for i, e in enumerate(reply["elements"])
        if not isinstance(e, dict) or not isinstance(e.get("element"), str) or e.get("wall") not in WALLS
    ]


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def clean_record(raw: Any) -> tuple[dict[str, Any], list[str]]:
    """A place record from the vision pass or the PD: elements, zone-to-wall links, light."""
    if not isinstance(raw, dict):
        return {}, ["NOT_AN_OBJECT"]
    errors: list[str] = []
    elements = []
    for e in (raw.get("elements") or [])[:MAX_ELEMENTS]:
        element = _text((e or {}).get("element"), 40)
        if not element or (e or {}).get("wall") not in WALLS:
            errors.append("ELEMENT_INVALID")
            continue
        elements.append({"element": element, "identity": _text(e.get("identity"), 200), "wall": e["wall"]})
    zones = {}
    for label, wall in list((raw.get("zones") or {}).items())[:MAX_ZONES]:
        label = _text(label, 80)
        if not label or wall not in WALLS:
            errors.append("ZONE_INVALID")
            continue
        zones[label] = wall
    return {"elements": elements, "zones": zones, "light": _text(raw.get("light"), 200)}, errors


def digest(record: dict[str, Any] | None) -> str:
    return hashlib.sha1(repr(sorted((record or {}).items())).encode()).hexdigest()[:16]


def set_block(record: dict[str, Any] | None) -> str | None:
    """The SET block: each fixed element and how it looks. No positions: FRAMING decides those."""
    elements = (record or {}).get("elements") or []
    lines = [f"- {e['element']}: {e['identity']}" if e.get("identity") else f"- {e['element']}" for e in elements]
    if not lines:
        return None
    return "\n".join(["SET (this place's fixed elements; keep how each looks, wherever the camera is):", *lines])


_CLOCKWISE = ("N", "E", "S", "W")


def camera_walls(faced: str | None) -> dict[str, str] | None:
    """W-1 (2026-11-19): the compass wall on each side of a camera that faces ``faced``: ``faced``, ``right`` (the
    next wall clockwise), ``behind`` and ``left``. Facing W, N is on the right and S on the left. None for anything
    but N, E, S or W."""
    if faced not in _CLOCKWISE:
        return None
    i = _CLOCKWISE.index(faced)
    return {"faced": faced, "right": _CLOCKWISE[(i + 1) % 4], "behind": _CLOCKWISE[(i + 2) % 4],
            "left": _CLOCKWISE[(i + 3) % 4]}


def solved_faced_wall(camera_shadow: dict[str, Any] | None) -> str | None:
    """W-1: the compass wall a solved camera faces, from the frame's ``cameraShadow`` record (E3-3); None when the
    solver did not place the camera (unknown, no room, error) or no record was made."""
    if not isinstance(camera_shadow, dict) or camera_shadow.get("status") != "solved":
        return None
    walls = ((camera_shadow.get("shotState") or {}).get("walls")) or {}
    return walls.get("faced") if walls.get("faced") in _CLOCKWISE else None


_PLACED_GROUPS = (
    ("faced", "On the wall the camera faces"),
    ("right", "On the side wall to the right"),
    ("left", "On the side wall to the left"),
)


def placed_set_block(record: dict[str, Any] | None, faced: str | None) -> str | None:
    """W-1 (2026-11-19; GLOBAL_ROOM_CONTINUITY_TRACE RC-4, ROOT_CAUSE_MATRIX B2/C2/D3): the SET block for a camera the
    solver placed, each fixed element under the wall it stands against as this camera sees it, and what stands behind
    the camera named as not in the picture. The plain block lists every element with no position, so the model laid
    the room out anew for each camera: the bed-wall shot drew the desk the room has behind that camera, and the door on
    the wrong side.

    The record's walls (``far``/``left``/``right``/``behind``, named from the master picture's camera) are put on the
    compass as the Background Bible put them (``rc3_environments.WALL_TO_COMPASS``: far N, left W, right E, behind S),
    the convention the solver's ``faced`` wall uses. An element with no wall is listed as "Elsewhere in the room".
    None without a record or a compass ``faced`` wall: the caller keeps the plain block."""
    from app.core.rc3_environments import WALL_TO_COMPASS

    walls = camera_walls(faced)
    elements = (record or {}).get("elements") or []
    if not walls or not elements:
        return None
    side_of = {wall: side for side, wall in walls.items()}
    groups: dict[str, list[str]] = {"faced": [], "right": [], "left": [], "behind": [], "unknown": []}
    for e in elements:
        name = str(e.get("element") or "").strip()
        if not name:
            continue
        look = f"{name} ({e['identity']})" if e.get("identity") else name
        side = side_of.get(WALL_TO_COMPASS.get(str(e.get("wall") or "")), "unknown")
        groups[side].append(name if side == "behind" else look)
    lines = ["SET (this place's fixed elements, placed for this camera; keep how each looks):"]
    lines += [f"- {label}: {'; '.join(groups[side])}." for side, label in _PLACED_GROUPS if groups[side]]
    if groups["unknown"]:
        lines.append(f"- Elsewhere in the room: {'; '.join(groups['unknown'])}.")
    if groups["behind"]:
        lines.append(f"- Behind the camera, so not in this picture: {'; '.join(groups['behind'])}.")
    lines.append("Draw each fixed element only on the wall this set gives it, and nothing that is behind the camera.")
    return "\n".join(lines)


def place_question_list(record: dict[str, Any] | None) -> str | None:
    """The elements the place check compares against, in one line."""
    names = [e["element"] for e in (record or {}).get("elements") or [] if e.get("element")]
    return ", ".join(names) if names else None


def wall_for_zone(record: dict[str, Any] | None, zone_text: str | None) -> str | None:
    """The wall a zone is at: the PD's zone links first, then the element whose words it shares most."""
    if not record or not zone_text:
        return None
    words = _words(zone_text)
    if not words:
        return None
    best: tuple[int, str | None] = (0, None)
    tie = False
    for label, wall in (record.get("zones") or {}).items():
        score = len(words & _words(label))
        if score > best[0]:
            best, tie = (score, wall), False
        elif score and score == best[0] and wall != best[1]:
            tie = True
    if best[1] and not tie:
        return best[1]
    best, tie = (0, None), False
    for e in record.get("elements") or []:
        score = len(words & _words(f"{e.get('element')} {e.get('identity')}"))
        if score > best[0]:
            best, tie = (score, e.get("wall")), False
        elif score and score == best[0] and e.get("wall") != best[1]:
            tie = True
    return None if tie else best[1]


def faced_wall(spec: dict[str, Any] | None, record: dict[str, Any] | None) -> str | None:
    """The wall the shot's camera faces: the wall at the zone of whoever (or wherever) it looks towards."""
    if not spec or not record:
        return None
    toward = (spec.get("framing") or {}).get("toward")
    cast = spec.get("visibleCast") or []
    if len({c.get("zone") for c in cast if c.get("zone")}) > 1:
        # Sandbox QA 2026-11-15 (SH009): a shot across an opening (one inside, one in the hallway) shows
        # the opening, not one wall; the word match keeps the picture that shows it.
        return None
    target = next((c for c in cast if toward and c.get("name") == toward), None)
    if target is None and toward:
        # Sandbox QA 2026-11-15 (SH006): the camera looks at an object or opening ("o_door"), so the
        # wall is the one that element is on.
        wall = wall_for_zone(record, str(toward))
        if wall:
            return wall
    target = target or (cast[0] if cast else None)
    zone = (target or {}).get("zone") or (spec.get("place") or {}).get("zone")
    if not zone:
        return None
    zones = spec.get("zones") or {}
    return wall_for_zone(record, f"{zone} {zones.get(zone) or ''}")


def pick_plate(views: list[dict[str, Any]], wall: str | None) -> dict[str, Any] | None:
    """The PD's view tagged as facing ``wall`` that passed its people check, or None.

    ``far`` is the master picture itself, so it never needs a plate.
    """
    if not wall or wall == "far":
        return None
    return next((v for v in views if v.get("faces") == wall and v.get("peopleCheck") != FAIL and v.get("imageRef")), None)


# --- people check (VIS-02) -----------------------------------------------------------------------

def element_names(record: dict[str, Any] | None) -> list[str]:
    """The record's fixed elements by name, once each, in record order."""
    return list(dict.fromkeys(e["element"] for e in (record or {}).get("elements") or [] if e.get("element")))


def people_key(image_ref: str, record: dict[str, Any] | None = None) -> str:
    """By image, and by the record's elements: a changed record checks the image again."""
    names = "|".join(sorted(e.get("element", "") for e in (record or {}).get("elements") or []))
    return hashlib.sha1(f"people|{image_ref}|{names}".encode()).hexdigest()[:32]


def people_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "required": ["people", "where", "counts"],
        "properties": {
            "people": {"type": "integer"},
            "where": {"type": "string"},
            "counts": {
                "type": "array",
                "items": {"type": "object", "required": ["element", "count"],
                          "properties": {"element": {"type": "string"}, "count": {"type": "integer"}}},
            },
        },
    }


def duplicates(counts: Any, record: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Sandbox QA 2026-11-15: a plate drew two beds where the place has one. An element the picture
    shows more often than the record has it is a duplicate."""
    expected: dict[str, int] = {}
    for e in (record or {}).get("elements") or []:
        expected[e["element"]] = expected.get(e["element"], 0) + 1
    out = []
    for item in counts if isinstance(counts, list) else []:
        name, count = str((item or {}).get("element") or ""), (item or {}).get("count")
        if name in expected and isinstance(count, int) and count > expected[name]:
            out.append({"element": name, "count": count, "expected": expected[name]})
    return out


def people_errors(reply: Any) -> list[str]:
    if not isinstance(reply, dict) or not isinstance(reply.get("people"), int):
        return ["SCHEMA:$.people"]
    return []


def people_result(reply: dict[str, Any], record: dict[str, Any] | None = None) -> dict[str, Any]:
    """The check of one background or plate: people drawn in, and fixed elements drawn twice."""
    count = max(0, int(reply.get("people") or 0))
    doubled = duplicates(reply.get("counts"), record)
    return {"people": count, "where": _text(reply.get("where"), 200), "duplicates": doubled,
            "status": PASS if count == 0 and not doubled else FAIL}
