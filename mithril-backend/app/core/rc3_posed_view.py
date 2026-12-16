"""A place's picture drawn from one exact camera (mandate 2026-12-17, Guardians ep.1 fix B). Pure: no I/O, no settings.

The background-view tool sent the image model one reference, the place's main picture, and asked for "another part of
the same place", keeping "its front door exactly as in the reference". The model kept the main picture's camera too: a
studio view asked from the entrance still looked north at the window, and both views gained a door the place does not
have. A view drawn here gets its camera from the approved place record instead: the empty room is drawn as flat blocks
from that camera (``rc3_world_guide``, the same projection the keyframes use) and is the layout; the main picture is
only the look; and the words name what is in the frame, what is not, and that nothing else is.

``propose`` works out which cameras the shots need: the fewest pictures that clear the gate's "no approved picture looks
this way" holds, tested with the rule the gate itself reads (``rc3_world_model.choose_references``).
"""

from __future__ import annotations

import math
from typing import Any

from app.core import rc3_world_guide
from app.core import rc3_world_model as wm

ASPECT = 16 / 9
GUIDE_SIZE = (1280, 720)
EYE, HFOV = 1.5, 75.0
HFOV_RANGE, PITCH_RANGE, HEIGHT_RANGE = (30.0, 100.0), (-30.0, 30.0), (0.3, 2.2)
STATES = ("closed", "ajar", "open")
GUIDE_LABEL = "the layout: flat blocks drawn from the exact camera"
LOOK_LABEL = "the place's look, seen from a different camera"
_PROPOSED = "posed_view"
_INSET, _STEP, _TURN = 0.15, 0.25, 15  # candidate cameras: this far from a wall, this far apart (m), this turn (degrees)
_SIDE = 0.9


class PoseError(ValueError):
    """A camera the approved layout cannot give a picture; ``code`` is the reason."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _finite(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def checked_pose(record: dict[str, Any], room_id: str, pose: Any) -> dict[str, float]:
    """``pose`` as the solver reads it (metres, degrees clockwise from north), standing inside ``room_id``."""
    if not isinstance(pose, dict) or not all(_finite(pose.get(k)) for k in ("x", "y", "yaw")):
        raise PoseError("bad_pose", "Give the camera's x and y (metres) and the way it looks (degrees)")
    out = {"x": float(pose["x"]), "y": float(pose["y"]), "yaw": float(pose["yaw"]) % 360.0}
    for key, default, (low, high) in (("z", EYE, HEIGHT_RANGE), ("hfov", HFOV, HFOV_RANGE),
                                      ("pitch", 0.0, PITCH_RANGE)):
        value = pose.get(key)
        value = default if value is None else value
        if not _finite(value) or not low <= value <= high:
            raise PoseError("bad_pose", f"The camera's {key} must be between {low:g} and {high:g}")
        out[key] = float(value)
    room = next((r for r in record.get("rooms") or [] if r.get("roomId") == room_id), None)
    if room is None or not wm.point_in_polygon((out["x"], out["y"]), room["polygon"]):
        raise PoseError("outside_room", f"That camera does not stand inside the {(room or {}).get('label') or 'place'}")
    return out


def checked_doors(record: dict[str, Any], doors: Any) -> dict[str, str]:
    """Every doorway's state for the picture: closed unless asked. A doorway to a place with no approved record is not
    in the layout, so nobody can ask to open it."""
    asked = doors or {}
    known = {o["openingId"]: "closed" if o.get("kind") == "door" else "open" for o in record.get("openings") or []}
    if not isinstance(asked, dict) or any(k not in known or v not in STATES for k, v in asked.items()):
        raise PoseError("bad_door", "A door named for the view is not a doorway of the approved layout, or its state is "
                                    "not closed, ajar or open")
    return {**known, **asked}


def plan(record: dict[str, Any], room_id: str, pose: Any, doors: Any = None) -> dict[str, Any]:
    """The empty place from one camera, in the shape ``rc3_world_guide.render`` and the WORLD words read."""
    at, states = checked_pose(record, room_id, pose), checked_doors(record, doors)
    return {"camera": {**at, "room": room_id}, "doors": states, "placed": {},
            "view": wm.view(record, at, {}, states, ASPECT)}


def guide(record: dict[str, Any], view_plan: dict[str, Any]) -> bytes:
    return rc3_world_guide.render(record, view_plan, GUIDE_SIZE)


def _things(record: dict[str, Any], view_plan: dict[str, Any]) -> tuple[list[str], list[str]]:
    """``(in view left to right, not in view)``: the camera's room's fixed things, each door once."""
    room = view_plan["camera"]["room"]
    seen = {it["id"] for it in view_plan["view"]["items"]}
    seen |= {it["doorOf"] for it in view_plan["view"]["items"] if it.get("doorOf")}
    inside, outside = [], []
    for it in view_plan["view"]["items"]:
        if it["kind"] == "opening":
            state = it["state"]
            inside.append(f"{it['label']} (a doorway, {state})" if _is_arch(record, it["id"]) else
                          f"{it['label']} (a door, {state})")
        elif not it.get("doorOf"):
            obj = next(o for o in record["objects"] if o["objectId"] == it["id"])
            words = [wm.object_words(record, obj) if obj.get("size") else "", str(obj.get("look") or "")]
            said = "; ".join(w for w in words if w)
            inside.append(f"{it['label']}{f' ({said})' if said else ''}")
    for o in record.get("openings") or []:
        if room in o["rooms"] and o["openingId"] not in seen:
            outside.append(str(o.get("label") or "door"))
    for o in record.get("objects") or []:
        if o["room"] == room and not o.get("doorOf") and o["objectId"] not in seen:
            outside.append(str(o.get("label") or "object"))
    return inside, outside


def _is_arch(record: dict[str, Any], opening_id: str) -> bool:
    return any(o["openingId"] == opening_id and o.get("kind") != "door" for o in record.get("openings") or [])


def prompt(record: dict[str, Any], view_plan: dict[str, Any], *, style: str = "", finishes: str = "",
           description: str = "") -> str:
    """The words sent with image 1 (the layout) and image 2 (the look). Every statement about the place is read from
    the approved record; ``description`` is the person's own note and never overrules the layout."""
    cam = view_plan["camera"]
    room = next(r for r in record["rooms"] if r["roomId"] == cam["room"])
    inside, outside = _things(record, view_plan)
    lines = [f"{style.rstrip('.')}." if style.strip() else "",
             f"Draw the empty {room['label']} from one exact camera, as a finished picture.",
             "IMAGE 1 IS THE LAYOUT: the same place in flat grey blocks, drawn from this exact camera. The picture has "
             "image 1's camera: every wall, corner, edge of the ceiling, door and piece of furniture is where image 1 "
             "has it, at image 1's size, cut off by the frame where image 1 cuts it off. Never copy its greys, its "
             "outlines or its bare blocks.",
             "IMAGE 2 IS THE LOOK ONLY: the same place from a DIFFERENT camera. Take from it the materials, the colours, "
             "the light and the drawing style, and how the things named below are made. Do not take its camera, its "
             "composition, or anything it shows that is not named below.",
             f"Camera: about {cam['z']:.1f} m above the floor, looking {wm._compass(cam['yaw'])}."]
    if inside:
        lines += ["In this picture, left to right: " + "; ".join(inside) + "."]
    else:
        lines += ["In this picture there are only plain walls, the floor and the ceiling."]
    lines += [f"- {w}" for w in wm.frame_lines(record, view_plan, ASPECT)]
    if outside:
        lines.append(f"NOT in this picture, because the camera looks away from them: {', '.join(outside)}.")
    if finishes.strip():
        lines.append(f"Finishes: {finishes.strip().rstrip('.')}.")
    if description.strip():
        lines.append(f"Note: {description.strip().rstrip('.')}. Where this note and image 1 differ, image 1 is right.")
    doors = sum(1 for it in view_plan["view"]["items"] if it["kind"] == "opening" and not _is_arch(record, it["id"]))
    lines.append("Every wall that image 1 shows bare stays bare: add no door, window, archway or furniture that is not "
                 "named above" + ("" if inside or doors else "; this picture has none") + ".")
    lines.append("Nobody is in the picture: no people, no characters, no animals, no text or lettering.")
    return "\n".join(line for line in lines if line)


# --- which cameras the shots need ------------------------------------------------------------------------------------


def _shows(record: dict[str, Any], need: dict[str, Any], room_id: str, pose: dict[str, float]) -> bool:
    """Would a picture of ``room_id`` taken from ``pose`` serve this shot? Read with the gate's own rule."""
    picture = {"pictureId": _PROPOSED, "room": room_id, "pose": pose, "crops": {}, "lookOnly": False}
    refs = wm.choose_references({**record, "pictures": [*(record.get("pictures") or []), picture]}, need["camera"],
                                need["view"], need.get("aspect") or ASPECT)
    if need["view"].get("cameraRoom") == room_id:
        return (refs.get("whole") or {}).get("pictureId") == _PROPOSED
    return (refs.get("beyond") or {}).get("pictureId") == _PROPOSED


def _candidates(room: dict[str, Any]) -> list[dict[str, float]]:
    xs, ys = [float(p[0]) for p in room["polygon"]], [float(p[1]) for p in room["polygon"]]

    def steps(low: float, high: float) -> list[float]:
        low, high = low + _INSET, high - _INSET
        if high <= low:
            return [round((low + high) / 2, 3)]
        n = max(1, math.ceil((high - low) / _STEP))
        return [round(low + (high - low) * i / n, 3) for i in range(n + 1)]

    return [{"x": x, "y": y, "z": EYE, "yaw": float(yaw), "hfov": HFOV, "pitch": 0.0}
            for x in steps(min(xs), max(xs)) for y in steps(min(ys), max(ys))
            if wm.point_in_polygon((x, y), room["polygon"]) for yaw in range(0, 360, _TURN)]


def _room_around(room: dict[str, Any], pose: dict[str, float]) -> float:
    """How well a camera stands: the distance to the wall it looks at, and its distance to the nearer side wall (what
    hangs on a wall the camera hugs is seen edge-on), in metres; the side counts double, up to ``_SIDE``."""
    def reach(yaw: float, most: float) -> float:
        fx, fy = wm._forward(yaw)
        out = 0.0
        while out < most and wm.point_in_polygon((pose["x"] + fx * out, pose["y"] + fy * out), room["polygon"]):
            out += 0.1
        return out

    return reach(pose["yaw"], 12.0) + 2 * min(reach(pose["yaw"] - 90, _SIDE), reach(pose["yaw"] + 90, _SIDE))


def propose(record: dict[str, Any], needs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The fewest pictures that serve ``needs`` (``[{shotId, room, camera, view}]``: a shot sees ``room`` with no
    approved picture of it looking this way): ``[{room, pose, shots}]``. Greedy per room: the camera serving the most
    shots, then looking the most nearly as they do, then standing best (``_room_around``: it shows the most of the room). A shot no picture can serve is left out; the caller says so."""
    out: list[dict[str, Any]] = []
    rooms = {r["roomId"]: r for r in record.get("rooms") or []}
    for room_id in dict.fromkeys(n["room"] for n in needs):
        if room_id not in rooms:
            continue
        left = [n for n in needs if n["room"] == room_id]
        scored = []
        for pose in _candidates(rooms[room_id]):
            # cheap first: no shot is served by a picture looking more than the widest allowed angle away
            near = [n for n in left if wm._yaw_diff(pose["yaw"], n["camera"]["yaw"]) <= wm.BEYOND_PICTURE_YAW]
            served = [n for n in near if _shows(record, n, room_id, pose)]
            if served:
                scored.append((pose, {n["shotId"] for n in served}, _room_around(rooms[room_id], pose)))
        while left and scored:
            def rank(entry: tuple[dict[str, float], set[str], float]) -> tuple[Any, ...]:
                pose, served, stands = entry
                mine = [n for n in left if n["shotId"] in served]
                off = sum(wm._yaw_diff(pose["yaw"], n["camera"]["yaw"]) for n in mine) / max(1, len(mine))
                return (-len(mine), round(off / _TURN), -round(stands, 1), off, pose["x"], pose["y"], pose["yaw"])

            pose, served, _ = min(scored, key=rank)
            mine = [n["shotId"] for n in left if n["shotId"] in served]
            if not mine:
                break
            out.append({"room": room_id, "pose": pose, "shots": mine})
            left = [n for n in left if n["shotId"] not in served]
    return out
