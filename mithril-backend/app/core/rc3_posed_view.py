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
GUIDE_LABEL = "the draft to finish: flat blocks, already in the right camera"
LOOK_LABEL = "the place's look, seen from a different camera"
SAME, NEXT, NONE = "same", "next", "none"  # what image 2 shows: this place, the place next to it, or there is none
NEXT_LABEL = "the place on the other side of the door: only for the style and the door itself"
_PROPOSED = "posed_view"
_INSET, _STEP, _TURN = 0.15, 0.25, 15  # candidate cameras: this far from a wall, this far apart (m), this turn (degrees)
_SIDE = 0.9
# A picture taken closer to the wall it looks at than ``_NEAR`` shows a bare surface, and the image model falls back on
# the look picture's camera (paid test B-1, a corridor 1.3 m deep): the wall behind the camera is taken away, as on a
# film set, and the picture is drawn from ``_FULL`` away.
_NEAR, _FULL = 2.0, 3.2
_SQUARE = math.cos(math.radians(20.0))  # the camera looks at most this far off square to the wall taken away
_SMALL = 0.0005  # the least share of the frame a thing named in the words has (a ceiling lamp far off); less is a speck
_SLIVER = 0.4  # a thing with less than this share of its width in the frame is a sliver: nobody can tell what it is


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


def plan(record: dict[str, Any], room_id: str, pose: Any, doors: Any = None, *, film_set: bool = False) -> dict[str, Any]:
    """The empty place from one camera, in the shape ``rc3_world_guide.render`` and the WORLD words read. ``pose`` is
    the camera asked for; ``camera`` is where the picture is drawn from: the same, or straight back from it through the
    wall behind (``stage``, the layout with that wall moved back) when the wall it looks at is too near to show.
    ``film_set`` (the place plan's own two pictures): what stands behind that wall, or hangs on it, goes with it."""
    at, states = checked_pose(record, room_id, pose), checked_doors(record, doors)
    stage, camera, back = _stepped_back(record, room_id, at, film_set=film_set)
    return {"pose": {**at, **({"back": round(back, 3), **({"filmSet": True} if film_set else {})} if back else {})}, "camera": {**camera, "room": room_id},
            "doors": states, "placed": {}, "stage": stage,
            "view": wm.view(stage, camera, {}, states, ASPECT, _SMALL)}


def _reach(polygon: list[list[float]], at: dict[str, float], yaw: float) -> tuple[float, int] | None:
    """How far it is from the camera to the first wall straight ahead at ``yaw``, and which wall (its first corner)."""
    (fx, fy), best = wm._forward(yaw), None
    for i, (ax, ay) in enumerate(polygon):
        bx, by = polygon[(i + 1) % len(polygon)]
        ex, ey = bx - ax, by - ay
        across = fx * ey - fy * ex
        if abs(across) < 1e-9:
            continue
        far = ((ax - at["x"]) * ey - (ay - at["y"]) * ex) / across
        along = ((ax - at["x"]) * fy - (ay - at["y"]) * fx) / across
        if far > 0 and -1e-9 <= along <= 1 + 1e-9 and (best is None or far < best[0]):
            best = (far, i)
    return best


def _stepped_back(record: dict[str, Any], room_id: str, at: dict[str, float], step: float | None = None, *,
                  film_set: bool = False) -> tuple[dict[str, Any], dict[str, float], float]:
    """``(layout, camera, how far back)`` to draw from: unchanged (0) unless the wall ahead is nearer than ``_NEAR``.
    Then the camera goes straight back until it is ``_FULL`` away, and the wall behind it goes with it: everything the
    asked camera sees stays exactly where the approved layout has it, and the side walls show what they hold. ``step``:
    the distance a stored picture was drawn from.

    Only where that is true: the camera looks nearly square to the wall behind it, that wall's neighbours run straight
    back, the way back is free of the room's own walls and of other rooms, and nothing that stood behind the asked camera
    would stand in the picture. Otherwise unchanged. With ``film_set`` the rooms on that way back and everything behind the
    asked camera are taken away instead, as on a film set: a narrow corridor has a room on one side and a window on the
    other, so neither of its walls could be shown without it."""
    room = next(r for r in record["rooms"] if r["roomId"] == room_id)
    polygon = [[float(x), float(y)] for x, y in room["polygon"]]
    stay = (record, at, 0.0)
    ahead, behind = _reach(polygon, at, at["yaw"]), _reach(polygon, at, at["yaw"] + 180.0)
    if ahead is None or behind is None or (step is None and ahead[0] >= _NEAR):
        return stay
    (fx, fy), step, wall = wm._forward(at["yaw"]), step or _FULL - ahead[0], behind[1]
    after = (wall + 1) % len(polygon)
    (ax, ay), (bx, by) = polygon[wall], polygon[after]
    length = math.hypot(bx - ax, by - ay)
    tx, ty = (bx - ax) / length, (by - ay) / length
    nx, ny = ty, -tx
    if nx * fx + ny * fy > 0:
        nx, ny = -nx, -ny  # away from the room, as the camera goes
    if -(nx * fx + ny * fy) < _SQUARE:
        return stay
    for corner, other in ((polygon[wall], polygon[wall - 1]), (polygon[after], polygon[(after + 1) % len(polygon)])):
        ex, ey = other[0] - corner[0], other[1] - corner[1]
        if abs(ex * tx + ey * ty) > 0.05 * math.hypot(ex, ey) or ex * nx + ey * ny > 0:
            return stay
    out = step * -(nx * fx + ny * fy) + _INSET  # the wall stays just behind the camera
    moved = [list(p) for p in polygon]
    for i in (wall, after):
        moved[i] = [polygon[i][0] + nx * out, polygon[i][1] + ny * out]
    camera = {**at, "x": at["x"] - fx * step, "y": at["y"] - fy * step}
    strip = [polygon[wall], polygon[after], moved[wall], moved[after]]
    across, deep = max(2, math.ceil(length / 0.1)), max(2, math.ceil(out / 0.1))
    own = any(wm.point_in_polygon((ax + tx * length * (i + 0.5) / across + nx * out * (k + 0.5) / deep,
                                   ay + ty * length * (i + 0.5) / across + ny * out * (k + 0.5) / deep), polygon)
              for i in range(across) for k in range(deep))
    way = {r["roomId"] for r in record["rooms"] if r["roomId"] != room_id and _overlap(strip, r["polygon"])}
    if own or not wm.point_in_polygon((camera["x"], camera["y"]), moved) or (way and not film_set):
        return stay

    def on_the_wall(span: list[Any]) -> bool:
        return all(abs((p[0] - ax) * nx + (p[1] - ay) * ny) < 0.05 and -0.05 <= (p[0] - ax) * tx + (p[1] - ay) * ty
                   <= length + 0.05 for p in span)

    def behind_it(obj: dict[str, Any]) -> bool:
        """(Mostly) behind the asked camera: it would stand between the camera, now farther back, and the scene."""
        x0, y0, x1, y1 = obj["box"]
        return ((x0 + x1) / 2 - at["x"]) * fx + ((y0 + y1) / 2 - at["y"]) * fy <= 0

    gone = {o["objectId"] for o in record.get("objects") or [] if o["room"] == room_id and behind_it(o)
            and not o.get("doorOf")}
    gone |= {o["objectId"] for o in record.get("objects") or [] if o["room"] in way}
    stage = {**record,
             "rooms": [{**r, "polygon": moved} if r["roomId"] == room_id else r for r in record["rooms"] if r["roomId"] not in way],
             "openings": [o for o in record.get("openings") or [] if not way & set(o["rooms"])
                          and (room_id not in o["rooms"] or not on_the_wall(o["span"]))]}
    if not film_set and any(it["id"] in gone for it in wm.view(stage, camera, {}, {}, ASPECT)["items"]):
        return stay
    return {**stage, "objects": [o for o in record.get("objects") or [] if o["objectId"] not in gone]}, camera, step


def drawn_from(record: dict[str, Any], room_id: str, pose: dict[str, float]) -> tuple[dict[str, Any], dict[str, float]]:
    """``(layout, camera)`` a stored picture of this layout was drawn from (``pose["back"]``, as ``posed_request`` keeps
    it); the pose itself where the layout no longer allows it."""
    stage, camera, _ = _stepped_back(record, room_id, {k: v for k, v in pose.items() if k not in ("back", "filmSet")},
                                     pose["back"], film_set=bool(pose.get("filmSet")))
    return stage, camera


def _overlap(points: list[list[float]], polygon: list[list[float]]) -> bool:
    """Whether the boxes round two shapes share more than an edge (rooms are drawn along the axes)."""
    def box(shape: list[list[float]]) -> tuple[float, float, float, float]:
        xs, ys = [p[0] for p in shape], [p[1] for p in shape]
        return min(xs), min(ys), max(xs), max(ys)

    a, b = box(points), box(polygon)
    return min(a[2], b[2]) - max(a[0], b[0]) > 0.02 and min(a[3], b[3]) - max(a[1], b[1]) > 0.02


def guide(record: dict[str, Any], view_plan: dict[str, Any]) -> bytes:
    return rc3_world_guide.render(view_plan.get("stage") or record, view_plan, GUIDE_SIZE)


def _handle(record: dict[str, Any], opening_id: str, view_plan: dict[str, Any]) -> str:
    """The side a planned door's handle and hinges are on, which nothing in the draft shows."""
    o = next((o for o in (view_plan.get("stage") or record).get("openings") or [] if o["openingId"] == opening_id), None)
    side = handle_words(record, o, view_plan["camera"]) if o and wm.planned(record) else None
    return f"; its handle is on the {side.upper()}, its hinges on the {'left' if side == 'right' else 'right'}" if side else ""


def _things(record: dict[str, Any], view_plan: dict[str, Any]) -> tuple[list[str], list[str]]:
    """``(in view left to right, not in view)``: the camera's room's fixed things, each door once. One that the draft
    shows as a speck is in neither: the words never deny what image 1 shows."""
    room = view_plan["camera"]["room"]
    shown = wm.view(view_plan.get("stage") or record, view_plan["camera"], {}, view_plan["doors"], ASPECT, 0.0)["items"]
    seen = {it["id"] for it in shown} | {it["doorOf"] for it in shown if it.get("doorOf")}
    inside, outside = [], []
    for it in view_plan["view"]["items"]:
        if it["kind"] == "opening":
            state = it["state"]
            # how a planned door looks (``look``, only in a place plan's record), so both its sides are drawn the same
            look = next((str(o.get("look") or "") for o in record.get("openings") or [] if o["openingId"] == it["id"]), "")
            made = f"; {look}" if look else ""
            inside.append(f"{it['label']} (a doorway, {state}{made})" if _is_arch(record, it["id"]) else
                          f"{it['label']} (a door, {state}{made}{_handle(record, it['id'], view_plan)})")
        elif not it.get("doorOf"):
            obj = next(o for o in record["objects"] if o["objectId"] == it["id"])
            words = [wm.object_words(record, obj) if obj.get("size") else "", str(obj.get("look") or ""),
                     wm.front_words(record, obj, wm.pose_of(view_plan["camera"]))]
            said = "; ".join(w for w in words if w)
            inside.append(f"{it['label']}{f' ({said})' if said else ''}")
    for o in record.get("openings") or []:
        if room in o["rooms"] and o["openingId"] not in seen:
            outside.append(str(o.get("label") or "door"))
    for o in record.get("objects") or []:
        if o["room"] == room and not o.get("doorOf") and o["objectId"] not in seen:
            outside.append(str(o.get("label") or "object"))
    return inside, outside


_LOOKS = {
    SAME: "IMAGE 2 IS THE LOOK ONLY: the same place from a DIFFERENT camera. Take from it the materials, the colours, "
          "the light and the drawing style, and how the things named below are made. Do not take its camera, its "
          "composition, or anything it shows that is not named below.",
    NEXT: "IMAGE 2 IS THE PLACE ON THE OTHER SIDE OF THE DOOR. Take from it only the drawing style and how the door "
          "between the two places is made (its colour, its handle). Never its walls, its light, its furniture or its "
          "camera: this is another place.",
    NONE: "",
}


def _is_arch(record: dict[str, Any], opening_id: str) -> bool:
    return any(o["openingId"] == opening_id and o.get("kind") != "door" for o in record.get("openings") or [])


FOLLOWS = 0.6  # ``follows``: paid test B-1's pictures in the right camera scored 0.69 to 0.98, the others 0.10 to 0.41


def follows(guide_png: bytes, picture: bytes) -> float:
    """How much of the layout guide's lines the picture has, 0 to 1: for each point on a guide line, a line of the same
    direction within a few pixels. It says whether the picture has the asked camera; it cannot say that nothing was
    added, so a person still looks. Pure pixels, no model."""
    import io

    import numpy as np
    from PIL import Image

    width, height, reach = 640, 360, 5

    def slopes(data: bytes) -> tuple[Any, Any, Any]:
        with Image.open(io.BytesIO(data)) as image:
            a = np.asarray(image.convert("L").resize((width, height), Image.BOX), dtype=float)
        a = np.pad(a, 1, "edge")
        rows, cols = (a[:-2] + 2 * a[1:-1] + a[2:]) / 4, (a[:, :-2] + 2 * a[:, 1:-1] + a[:, 2:]) / 4
        gx, gy = rows[:, 2:] - rows[:, :-2], cols[2:] - cols[:-2]
        return gx, gy, np.hypot(gx, gy)

    gx, gy, size = slopes(guide_png)
    px, py, drawn = slopes(picture)
    ys, xs = np.nonzero(size > 12)
    inner = (xs > 8) & (xs < width - 9) & (ys > 8) & (ys < height - 9)
    ys, xs = ys[inner], xs[inner]
    if not len(xs):
        return 1.0  # a bare guide says nothing about the camera
    nx, ny = gx[ys, xs] / size[ys, xs], gy[ys, xs] / size[ys, xs]
    best = np.zeros(len(xs))
    for step in range(-reach, reach + 1):
        x = np.clip((xs + nx * step).round().astype(int), 0, width - 1)
        y = np.clip((ys + ny * step).round().astype(int), 0, height - 1)
        along = np.abs(px[y, x] * nx + py[y, x] * ny)
        best = np.maximum(best, np.where(along > 0.9 * np.maximum(drawn[y, x], 1e-6), along, 0.0))
    return round(float((best > 12).mean()), 2)


HANDLE_HEIGHT = (0.8, 1.25)  # metres above the floor: where a door's handle or keypad is
HANDLE_CLEAR = 1.6  # the side with the handle has at least this many times the detail of the other


def handle_side(picture: bytes, box: list[int], height: float) -> str | None:
    """Which side of a closed door its handle is on in a drawn picture (``box``: the doorway; ``height`` in metres), or None
    when neither side clearly has one. A door's leaf is flat but for its handle. Pure pixels, no model."""
    import io

    import numpy as np
    from PIL import Image

    with Image.open(io.BytesIO(picture)) as image:
        a = np.asarray(image.convert("L"), dtype=float)
    x0, y0, x1, y1 = box
    wide, tall = x1 - x0, y1 - y0
    if wide < 30 or tall < 60:
        return None
    rows = a[int(y1 - tall * HANDLE_HEIGHT[1] / height):int(y1 - tall * HANDLE_HEIGHT[0] / height)]

    def detail(low: float, high: float) -> float:
        part = rows[:, int(x0 + wide * low):int(x0 + wide * high)]
        # across the rows only: the frame and the leaf's edge are upright lines and change nothing from row to row
        return float(np.abs(np.diff(part, axis=0)).mean()) if part.size and part.shape[0] > 2 else 0.0

    left, right = detail(0.06, 0.38), detail(0.62, 0.94)
    if max(left, right) < 0.5:
        return None
    return "left" if left > right * HANDLE_CLEAR else "right" if right > left * HANDLE_CLEAR else None


def door_colour(picture: bytes, box: list[int]) -> str:
    """The colour a door is drawn in, in plain words ("light warm grey"): the middle of its leaf, above the handle."""
    import colorsys
    import io

    import numpy as np
    from PIL import Image

    x0, y0, x1, y1 = box
    wide, tall = x1 - x0, y1 - y0
    with Image.open(io.BytesIO(picture)) as image:
        a = np.asarray(image.convert("RGB").crop((int(x0 + wide * 0.3), int(y0 + tall * 0.2), int(x0 + wide * 0.7),
                                                  int(y0 + tall * 0.5))), dtype=float)
    r, g, b = (float(v) for v in np.median(a.reshape(-1, 3), axis=0) / 255)
    hue, light, full = colorsys.rgb_to_hls(r, g, b)
    chroma = max(r, g, b) - min(r, g, b)
    depth = "dark" if light < 0.35 else "mid" if light < 0.6 else "light"
    if chroma < 0.16:
        tone = "warm " if r - b > 0.025 else "cool " if b - r > 0.025 else ""
        return "white" if light > 0.93 else "black" if light < 0.12 else f"{depth} {tone}grey"
    names = ((15, "red"), (40, "brown" if light < 0.55 else "beige"), (70, "yellow"), (165, "green"), (255, "blue"),
             (290, "purple"), (345, "pink"), (361, "red"))
    return f"{depth} {next(n for top, n in names if hue * 360 < top)}"


def doors_drawn(record: dict[str, Any], view_plan: dict[str, Any], picture: bytes, boxes: dict[str, list[int]]
                ) -> dict[str, dict[str, Any]]:
    """``{door: {handle, agrees, colour}}`` for each closed door wholly in a drawn picture: the side its handle is on (when
    it can be told), its colour, and whether the handle is away from the plan's hinges. Two pictures of one door had it
    open on the side the plan has its hinges, so a shot's words said left and its picture said right (S04_SH04 of the
    2026-12-19 paid test)."""
    out: dict[str, dict[str, Any]] = {}
    stage = view_plan.get("stage") or record
    for it in view_plan["view"]["items"]:
        o = next((o for o in stage.get("openings") or [] if o["openingId"] == it["id"]), None) if it["kind"] == "opening" else None
        b = it.get("box") or {}
        if not o or o.get("kind") != "door" or not o.get("hinge") or it["state"] != "closed" or it["id"] not in boxes \
                or b["u0"] < 0 or b["u1"] > 1:
            continue
        side = handle_side(picture, boxes[it["id"]], float(o.get("height") or 2.1))
        hinge = handle_words(stage, o, view_plan["camera"])
        out[it["id"]] = {"colour": door_colour(picture, boxes[it["id"]]),
                         **({"handle": side, "agrees": side == hinge} if side and hinge else {})}
    return out


def handle_words(record: dict[str, Any], o: dict[str, Any], camera: dict[str, Any]) -> str | None:
    """The side of a door its handle is on as this camera sees it: across from its hinges."""
    said = wm.door_words(record, o, wm.pose_of(camera), camera.get("room"))
    return "right" if f"{wm.HINGED} left edge" in said else "left" if f"{wm.HINGED} right edge" in said else None


def prompt(record: dict[str, Any], view_plan: dict[str, Any], *, style: str = "", finishes: str = "",
           description: str = "", look: str = SAME) -> str:
    """The words sent with image 1 (the layout) and image 2 (the look). Every statement about the place is read from
    the approved record; ``description`` is the person's own note and never overrules the layout."""
    cam = view_plan["camera"]
    room = next(r for r in record["rooms"] if r["roomId"] == cam["room"])
    inside, outside = _things(record, view_plan)
    open_air = room.get("kind") == "outdoor"
    lines = [f"{style.rstrip('.')}." if style.strip() else "",
             f"Finish image 1: the draft of one background picture, the empty {room['label']}.",
             "IMAGE 1 IS THE DRAFT TO FINISH: flat grey blocks, already in the right camera. Paint over it and keep its "
             "composition: every line of image 1 " + ("(the horizon and the outline of each thing)" if open_air else
             "(where walls meet, the edge of the ceiling, the sides of each door and piece of furniture)") + " stays at the same place in the frame and at the same size, cut off by the frame where "
             "image 1 cuts it off. Replace its greys and outlines with finished surfaces.",
             _LOOKS[look],
             f"Camera: about {cam['z']:.1f} m above the floor, looking {wm._compass(cam['yaw'])}."]
    if inside:
        lines += ["In this picture, left to right: " + "; ".join(inside) + "."]
    else:
        lines += ["In this picture there is only open ground and sky." if open_air else
                  "In this picture there are only plain walls, the floor and the ceiling."]
    lines += [f"- {w}" for w in wm.frame_lines(view_plan.get("stage") or record, view_plan, ASPECT)]
    if outside:
        lines.append(f"NOT in this picture, because the camera looks away from them: {', '.join(outside)}.")
    if finishes.strip():
        lines.append(f"Finishes: {finishes.strip().rstrip('.')}.")
    if description.strip():
        lines.append(f"Note: {description.strip().rstrip('.')}. Where this note and image 1 differ, image 1 is right.")
    doors = sum(1 for it in view_plan["view"]["items"] if it["kind"] == "opening" and not _is_arch(record, it["id"]))
    lines.append("It is outdoors: above the horizon is the sky, and the ground goes on past the frame. Add no building, wall, "
                 "fence, door or large thing that is not named above." if open_air else
                 "Every wall that image 1 shows bare stays bare: add no door, window, archway or furniture that is not "
                 "named above" + ("" if inside or doors else "; this picture has none") + ".")
    lines.append("Nobody is in the picture: no people, no characters, no animals, no text or lettering.")
    return "\n".join(line for line in lines if line)


# --- which cameras the shots need ------------------------------------------------------------------------------------


def _shows(record: dict[str, Any], need: dict[str, Any], room_id: str, pose: dict[str, float]) -> bool:
    """Would a picture of ``room_id`` taken from ``pose`` serve this shot? Read with the gate's own rule."""
    back = _stepped_back(record, room_id, pose)[2]
    picture = {"pictureId": _PROPOSED, "room": room_id, "pose": {**pose, **({"back": back} if back else {})},
               "crops": {}, "lookOnly": False}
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


def _slivers(record: dict[str, Any], room_id: str, pose: dict[str, float]) -> int:
    """How many fixed things of the room the frame cuts down to a sliver: the image model reads one as something else
    (paid test B-1: the edge of a door became a new corner with the whole door beside it)."""
    stage, camera, _ = _stepped_back(record, room_id, pose)
    # One that stays too near the wall it looks at shows a bare surface: as bad as a sliver.
    count = int(stage is record and _near_wall(record, room_id, pose))
    for it in wm.view(stage, camera, {}, checked_doors(stage, None), ASPECT)["items"]:
        box = it["box"]
        if it.get("doorOf") or box["u1"] <= box["u0"]:
            continue
        count += (min(box["u1"], 1.0) - max(box["u0"], 0.0)) / (box["u1"] - box["u0"]) < _SLIVER
    return count


def _near_wall(record: dict[str, Any], room_id: str, pose: dict[str, float]) -> bool:
    ahead = _reach(next(r for r in record["rooms"] if r["roomId"] == room_id)["polygon"], pose, pose["yaw"])
    return ahead is not None and ahead[0] < _NEAR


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
    shots, then looking the most nearly as they do, then cutting the fewest things down to a sliver, then standing best
    (``_room_around``: it shows the most of the room). A shot no picture can serve is left out; the caller says so."""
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
                scored.append((pose, {n["shotId"] for n in served}, _slivers(record, room_id, pose),
                               _room_around(rooms[room_id], pose)))
        while left and scored:
            def rank(entry: tuple[dict[str, float], set[str], int, float]) -> tuple[Any, ...]:
                pose, served, slivers, stands = entry
                mine = [n for n in left if n["shotId"] in served]
                off = sum(wm._yaw_diff(pose["yaw"], n["camera"]["yaw"]) for n in mine) / max(1, len(mine))
                return (-len(mine), round(off / _TURN), slivers, -round(stands, 1), off, pose["x"], pose["y"], pose["yaw"])

            pose, served, *_ = min(scored, key=rank)
            mine = [n["shotId"] for n in left if n["shotId"] in served]
            if not mine:
                break
            out.append({"room": room_id, "pose": pose, "shots": mine})
            left = [n for n in left if n["shotId"] not in served]
    return out
