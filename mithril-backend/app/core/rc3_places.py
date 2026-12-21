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
import re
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
# CD-109 C (``rc3_step45_consistency_enabled``): replaces SET_RULE for a shot whose camera or zone is beyond the place
# (the outside SET): the picture of the room is not the set around the camera.
OUTSIDE_SET_RULE = (
    "The camera is outside this place: draw the space around the camera as the SET and STAGING give it. Any picture "
    "of the room behind the door shows only what the open doorway reveals; never draw that room around the camera. "
    "Where the camera stands and what is in frame come from FRAMING."
)
# CD-109 D: replaces SET_RULE for a split shot at an open door with no camera side (the threshold SET).
THRESHOLD_SET_RULE = (
    "The camera is at the doorway: draw only the door, its frame and the space on each side of it as the SET gives "
    "them; any picture of the room is for the look of its door and entryway, not a view to copy. Where the camera "
    "stands and what is in frame come from FRAMING."
)
# W-3 (2026-11-19): a clip has no FRAMING; its opening frame (the keyframe) places the camera, and the set holds still.
CLIP_SET_RULE = (
    "The set stays as the opening frame shows it for the whole clip: keep each fixed element where it is, with the "
    "look the SET gives it, and add no door, window or large furniture the set does not have."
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


# W-2 (2026-11-19): the solver's unknowns the placed SET may resolve itself. Every other unknown keeps the plain block.
FALLBACK_CODES = ("target_outside_room", "target_unrecognised", "angle_pov")
_EXTERIOR = "ext_"
_ID_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+")


def _inside_zone(zone: Any) -> str | None:
    """The room zone a zone stands for: a space beyond a boundary door (``ext_<zoneId>``, ``derive_room``) is placed
    at that boundary zone; any other zone as it is."""
    if not isinstance(zone, str) or not zone:
        return None
    return (zone[len(_EXTERIOR):] or None) if zone.startswith(_EXTERIOR) else zone


def doorway_wall(spec: dict[str, Any] | None, record: dict[str, Any] | None) -> dict[str, Any] | None:
    """W-2 (2026-11-19; GLOBAL_ROOM_CONTINUITY_TRACE §6, ROOT_CAUSE_MATRIX RC-5): the wall a camera faces when the
    solver left it unknown at a doorway, from the shot spec and the place record (the sources the placed SET reads).
    Direction #7's shots 07-11 were unknown (``target_outside_room``, "toward A and B", POV), so they kept the plain
    block.

    Someone beyond the door counts at the door's own zone; a target that names several characters counts each of
    them; an object or zone target counts at its wall; every character in frame counts too. All of them must be at one
    wall, else None. The camera is outside when everyone in the foreground stands beyond the door (as
    ``rc3_state_v2._camera_side``), else inside. ``{"wall": far|left|right|behind, "outside": bool}``."""
    if not spec or not record:
        return None
    zones = spec.get("zones") or {}
    cast = [c for c in spec.get("visibleCast") or [] if isinstance(c, dict)]

    def wall_of(zone: Any) -> str | None:
        inside = _inside_zone(zone)
        return wall_for_zone(record, f"{inside} {zones.get(inside) or ''}") if inside else None

    walls: list[str | None] = [wall_of(c.get("zone")) for c in cast if c.get("zone")]
    toward = (spec.get("framing") or {}).get("toward")
    if isinstance(toward, str) and toward.strip():
        named = [c for c in cast if toward in (c.get("name"), c.get("entityId"))]
        named += [c for c in cast if c.get("entityId") in set(_ID_TOKEN.findall(toward)) and c not in named]
        if named:
            walls += [wall_of(c.get("zone")) for c in named]
        elif toward in zones or toward.startswith(_EXTERIOR):
            walls.append(wall_of(toward))
        else:
            walls.append(wall_for_zone(record, toward))
    found = set(walls)
    if len(found) != 1 or None in found:
        return None
    fore = [c for c in cast if c.get("depth") == "fore"]
    outside = bool(fore) and all(str(c.get("zone") or "").startswith(_EXTERIOR) for c in fore)
    return {"wall": found.pop(), "outside": outside}


def outside_set_block(record: dict[str, Any] | None, wall: str | None) -> str | None:
    """W-2: the SET block for a camera outside the room, facing its door from beyond: the door (each element named a
    door on ``wall``) with its look, and the rule that the room shows only through the open doorway. None without such a
    door: the caller keeps the plain block."""
    doors = [e for e in (record or {}).get("elements") or []
             if e.get("wall") == wall and "door" in str(e.get("element") or "").lower()]
    if not doors:
        return None
    looks = "; ".join(f"{e['element']} ({e['identity']})" if e.get("identity") else str(e["element"]) for e in doors)
    return "\n".join([
        "SET (the camera is outside this place, facing its door; keep how it looks):",
        f"- In front of the camera: {looks}.",
        "- Of the room itself, only what the open doorway shows may appear; draw no other part of it.",
    ])


_ROOM_ONLY_THROUGH_DOORWAY = "- Of the room itself, only what the open doorway shows may appear; draw no other part of it."


def beyond_set_block(record: dict[str, Any] | None, door: str | None, camera: bool, doorway: bool = False,
                     ajar: bool = False) -> str:
    """CD-105 F-5b: the SET block for a shot beyond a roomless place (``rc3_handoff_carry.facts_for_shot``'s ``set``):
    the place's door and the rule that the room shows only through the open doorway. ``camera``: the camera stands
    beyond the place, so W-2's outside block (``outside_set_block``) for the record's door element that best matches
    ``door`` (staging's name for it) by words; otherwise the shot's zone is beyond the place and the camera's side is
    unknown, so a block that does not say where the camera is. ``doorway`` (review R-2): the camera stands inside at
    the door, looking out through it at people beyond it, so the door and its frame and only the doorway's edge of the
    room; ``ajar`` (spot-check S-3): they stand beyond the door's narrow gap, as STAGING says. No door element, or two
    equally matching: the block without a door line."""
    doors = [e for e in (record or {}).get("elements") or []
             if "door" in str(e.get("element") or "").lower()]
    words = _words(door)
    scored = [(len(words & _words(f"{e.get('element')} {e.get('identity')}")), e) for e in doors]
    top = max((score for score, _e in scored), default=0)
    best = [e for score, e in scored if score == top]
    element = best[0] if len(best) == 1 else None
    if doorway:
        lines = ["SET (the camera stands inside this place at its door, looking out through it; keep how the door looks):"]
        if element:
            look = f"{element['element']} ({element['identity']})" if element.get("identity") else str(element["element"])
            lines.append(f"- The door and its frame: {look}.")
        gap = "the narrow gap of the door" if ajar else "the open door"
        return "\n".join([*lines, f"- The people in frame stand beyond {gap}, outside this place; of the room, only the "
                                   "edge of the doorway in front of the camera may appear."])
    if camera:
        placed = outside_set_block({"elements": [element]}, element.get("wall")) if element else None
        return placed or "\n".join(["SET (the camera is outside this place, facing its door; keep how it looks):",
                                    _ROOM_ONLY_THROUGH_DOORWAY])
    lines = ["SET (this shot is outside this place, beyond its door; keep how the door looks):"]
    if element:
        look = f"{element['element']} ({element['identity']})" if element.get("identity") else str(element["element"])
        lines.append(f"- Its door: {look}.")
    return "\n".join([*lines, _ROOM_ONLY_THROUGH_DOORWAY])


_ABSOLUTE_GROUPS = (
    ("far", "On the far wall (the wall the background picture faces)"),
    ("left", "On the left wall (as the background picture sees it)"),
    ("right", "On the right wall (as the background picture sees it)"),
)


def walls_set_block(record: dict[str, Any] | None) -> str | None:
    """CD-109 B: the SET block for a camera whose wall is not known, each fixed element under its wall as the place
    record names it (the walls of the master picture's camera: ``far``, ``left``, ``right``, ``behind``), so every
    shot of the room says the same layout. None without elements: the caller keeps the plain block."""
    groups: dict[str, list[str]] = {"far": [], "left": [], "right": [], "behind": [], "unknown": []}
    for e in (record or {}).get("elements") or []:
        name = str(e.get("element") or "").strip()
        if not name:
            continue
        look = f"{name} ({e['identity']})" if e.get("identity") else name
        groups[e.get("wall") if e.get("wall") in groups else "unknown"].append(look)
    if not any(groups.values()):
        return None
    lines = ["SET (this place's fixed elements and the wall each stands against; the walls never change, wherever the "
             "camera is; keep how each looks):"]
    lines += [f"- {label}: {'; '.join(groups[wall])}." for wall, label in _ABSOLUTE_GROUPS if groups[wall]]
    if groups["behind"]:
        lines.append(f"- On the wall opposite the far wall: {'; '.join(groups['behind'])}.")
    if groups["unknown"]:
        lines.append(f"- Elsewhere in the room: {'; '.join(groups['unknown'])}.")
    lines.append("Draw each fixed element only on its own wall, as seen from where the camera stands.")
    return "\n".join(lines)


def words_room_set(record: dict[str, Any] | None,
                   spec: dict[str, Any] | None) -> tuple[str | None, dict[str, Any] | None]:
    """CD-109 B (S02_SH01 and S02_SH02 of the 2026-12-09 demo: one room, two layouts): with no Bible room (no solved
    or doorway wall) and no outside SET, the wall the camera faces from the shot spec's words (``faced_wall``, the
    wall the plate choice reads) places the set for this camera (``placed_set_block``; ``how`` source ``words``);
    when no wall is found, the walls as the record names them (``walls_set_block``; source ``words:walls``). Either
    way each fixed element keeps its wall in every shot. ``(None, None)`` without elements."""
    from app.core.rc3_environments import WALL_TO_COMPASS

    wall = faced_wall(spec, record)
    compass = WALL_TO_COMPASS.get(wall) if wall else None
    block = placed_set_block(record, compass) if compass else None
    if block:
        return block, {"faced": compass, "source": "words", "outside": False}
    block = walls_set_block(record)
    return (block, {"faced": None, "source": "words:walls", "outside": False}) if block else (None, None)


def threshold_set_block(record: dict[str, Any] | None, threshold: dict[str, Any]) -> str:
    """CD-109 D: the SET block for a split shot at an open or ajar door with no camera side
    (``rc3_handoff_carry.facts_for_shot``'s ``threshold``): the door and its frame (the record's door element that
    best matches staging's name, as ``beyond_set_block`` picks it), the space on each side of it in staging's words,
    and nothing else of the room's interior."""
    doors = [e for e in (record or {}).get("elements") or [] if "door" in str(e.get("element") or "").lower()]
    words = _words(threshold.get("door"))
    scored = [(len(words & _words(f"{e.get('element')} {e.get('identity')}")), e) for e in doors]
    top = max((score for score, _e in scored), default=0)
    best = [e for score, e in scored if score == top]
    element = best[0] if len(best) == 1 else None
    gap = "standing ajar" if threshold.get("position") == "ajar" else "open"
    lines = [f"SET (this shot is at the doorway, the door {gap}: the door and its frame and the space on each side of "
             "it, nothing else; keep how the door looks):"]
    if element:
        look = f"{element['element']} ({element['identity']})" if element.get("identity") else str(element["element"])
        lines.append(f"- The door and its frame: {look}.")
    for side in threshold.get("sides") or []:
        where = f"on the {side['screen']} of the door" if side.get("screen") else "on one side of the door"
        kind = "outside this place" if side.get("outside") else "inside this place"
        lines.append(f"- {where[0].upper()}{where[1:]} ({kind}): {side.get('zone')}.")
    lines.append("- Of the room's interior, nothing beyond the space just inside the doorway may appear.")
    return "\n".join(lines)


def room_set(record: dict[str, Any] | None, camera_shadow: dict[str, Any] | None,
             spec: dict[str, Any] | None,
             beyond: dict[str, Any] | None = None, words: bool = False) -> tuple[str | None, dict[str, Any] | None]:
    """W-1/W-2 (2026-11-19): the placed SET block for a keyframe and how its wall was found, or ``(None, None)`` (the
    caller keeps the plain block). The solver's wall first (W-1); for a doorway unknown (``FALLBACK_CODES``) the
    doorway rule (W-2): inside, the set grouped by wall; outside, the door alone. ``how``:
    ``{"faced", "source": "solver"|"doorway:<code>", "outside"}``.

    ``beyond`` (CD-105 F-5b, ``rc3_handoff_carry_enabled``): a roomless shot whose camera or zone is beyond the place
    (``{camera, door}``). Where neither rule above placed the camera, the outside block (``beyond_set_block``), with
    ``how`` ``{"faced": None, "source": "roomless:camera"|"roomless:zone", "outside": True}``. None: as before.

    ``words`` (CD-109 B, ``rc3_step45_consistency_enabled``): where neither the solver, nor a doorway unknown, nor
    ``beyond`` placed the set, ``words_room_set``. False: as before."""
    from app.core.rc3_environments import WALL_TO_COMPASS

    faced = solved_faced_wall(camera_shadow)
    if faced:
        block = placed_set_block(record, faced)
        return (block, {"faced": faced, "source": "solver", "outside": False}) if block else (None, None)
    shot_state = (camera_shadow or {}).get("shotState") if isinstance(camera_shadow, dict) else None
    code = ((shot_state or {}).get("unknown") or {}).get("code") if isinstance(shot_state, dict) else None
    if (camera_shadow or {}).get("status") != "unknown" or code not in FALLBACK_CODES:
        placed = _beyond(record, beyond)
        return words_room_set(record, spec) if words and placed == (None, None) else placed
    found = doorway_wall(spec, record)
    if not found:
        return None, None
    compass = WALL_TO_COMPASS.get(found["wall"])
    how = {"faced": compass, "source": f"doorway:{code}", "outside": found["outside"]}
    block = outside_set_block(record, found["wall"]) if found["outside"] else placed_set_block(record, compass)
    return (block, how) if block else (None, None)


def _beyond(record: dict[str, Any] | None, beyond: dict[str, Any] | None) -> tuple[str | None, dict[str, Any] | None]:
    """CD-105 F-5b: ``room_set``'s answer for a shot beyond a roomless place, or ``(None, None)`` without one."""
    if not beyond:
        return None, None
    camera, doorway = bool(beyond.get("camera")), bool(beyond.get("doorway"))
    source = "roomless:doorway" if doorway else ("roomless:camera" if camera else "roomless:zone")
    return (beyond_set_block(record, beyond.get("door"), camera, doorway=doorway, ajar=bool(beyond.get("ajar"))),
            {"faced": None, "source": source, "outside": True})


def keyframe_backgrounds(frame: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """W-3 (2026-11-19; ROOT_CAUSE_MATRIX K1, RC-8): ``{assetId: {"imageRef", "view"}}``, the picture each background
    of the keyframe was drawn with, from the frame's ``references``: the plate facing the camera's wall, a zone view,
    or the master. A clip was sent the direction's master (the wide ``medium`` picture) whatever its keyframe used, so
    the bed-wall shots' clips saw another room layout than their opening frame."""
    out: dict[str, dict[str, Any]] = {}
    for r in (frame or {}).get("references") or []:
        if not isinstance(r, dict) or r.get("role") != "background":
            continue
        asset_id, image = r.get("assetId"), r.get("imageRef")
        if asset_id and image and asset_id not in out:
            out[asset_id] = {"imageRef": image, "view": r.get("view")}
    return out


def clip_room_set(record: dict[str, Any] | None, frame: dict[str, Any] | None,
                  beyond: dict[str, Any] | None = None) -> tuple[str | None, dict[str, Any] | None]:
    """W-3: the SET block a clip is sent, the one its keyframe was drawn with, and how; ``(None, None)`` when the
    keyframe had none (drawn before place sets, or no record with elements). The clip continues the keyframe, so a
    block that would contradict its picture is never sent:
    - the keyframe's SET was placed (its ``roomSet``): the same placed block, rebuilt from the frame's own camera record
      and shot spec; ``how`` is that ``roomSet`` plus ``"set": "placed"``. If the place record changed since, so that
      it no longer places the same way, the plain block (``"set": "plain", "reason": "keyframe_set_changed"``);
    - otherwise the plain block (``"set": "plain"``).
    ``beyond`` (CD-105 F-5b): ``room_set``'s, so a keyframe drawn with the outside SET of a roomless place lends it."""
    frame = frame or {}
    if "placeSet" not in frame:
        return None, None
    plain = set_block(record)
    if not plain:
        return None, None
    stored = frame.get("roomSet")
    if not isinstance(stored, dict) or not stored:
        return plain, {"set": "plain"}
    # CD-109 B: a keyframe placed by its words (only with rc3_step45_consistency_enabled) is placed the same way again.
    words = str(stored.get("source") or "").startswith("words")
    block, how = room_set(record, frame.get("cameraShadow"), frame.get("shotSpec"), beyond=beyond,
                          **({"words": True} if words else {}))
    if block and how == stored:
        return block, {**how, "set": "placed"}
    return plain, {"set": "plain", "reason": "keyframe_set_changed"}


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


def pick_plate(views: list[dict[str, Any]], wall: str | None, skip_stale: bool = False) -> dict[str, Any] | None:
    """The PD's view tagged as facing ``wall`` that passed its people check, or None.

    ``far`` is the master picture itself, so it never needs a plate. R0.4 (``skip_stale``, with reference integrity
    on): a plate drawn from an earlier master (``pd_views``' ``stale``) is never picked.
    """
    if not wall or wall == "far":
        return None
    return next((v for v in views if v.get("faces") == wall and v.get("peopleCheck") != FAIL and v.get("imageRef")
                 and not (skip_stale and v.get("stale"))), None)


def stale_plates(views: list[dict[str, Any]], wall: str | None) -> list[str]:
    """R0.4: the names of the plates facing ``wall`` that were drawn from an earlier master."""
    if not wall or wall == "far":
        return []
    return [str(v.get("name")) for v in views if v.get("faces") == wall and v.get("stale")]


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


def people_status(check: dict[str, Any] | None, *, warn: bool) -> str | None:
    """Whether a cached check keeps its picture from being used; None for no check. ``warn`` (#1120 D12): only people
    drawn in fail it, never an element drawn twice. Read through here so checks cached before are read right."""
    if not check:
        return None
    if not warn:
        return check.get("status")
    return FAIL if (check.get("people") or 0) > 0 else PASS
