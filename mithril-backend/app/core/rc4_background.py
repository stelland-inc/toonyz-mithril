"""What really stands in the background of a planned picture, thing by thing (owner, 2026-12-19: "our system should be able
to recognise the details of a background"; ``rc4_clip_joins_enabled``).

The place plan knows every fixed thing and where the camera stands, but the request named a thing seen through a door that
is only ajar when the middle of its box fell in the free third of the doorway, and then said every other wall was plain. A
bed that showed almost whole behind a woman was left out, and the same request denied it (paid test, shot 4-4). And nothing
compared a picture's background with the picture of the same view before it.

Here each thing is sampled point by point: what a wall or a door's leaf hides, what the frame cuts, and what a person in
front hides. From that come the words of the request (``lines``) and the questions asked of the picture (``questions``).

Pure: no I/O, no settings, no model call; nothing here reads a story, only a place record and a solved plan.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from app.core import rc3_world_model as wm

GRID = 12  # steps along each side of a thing's footprint
HEIGHTS = 5
SHOWN = 0.03  # of the frame's width: less of a thing than this is not said to show, unless the words name it
ASKED = 0.06  # ... and from this much on, a picture without it is a wrong picture
ASKED_SHARE = 0.2  # of the thing itself
ASKED_MOST = 3
SHALLOW = 2.5  # metres behind a doorway: a wall nearer than this on both sides, and no deep room shows through it
CUT = 0.15  # of the thing: this much behind a leaf or a wall, and it is said to be cut off
HEAD, SHOULDERS, HEAD_HIGH = 0.12, 0.24, 0.28  # metres: how wide a person hides what is behind them, and how high a head is
EARLIER = "earlier picture of this place"  # the label the check sees the earlier picture under


def _corners(obj: dict[str, Any]) -> list[tuple[float, float]]:
    if obj.get("corners") and len(obj["corners"]) == 4:
        return [(float(c[0]), float(c[1])) for c in obj["corners"]]
    x0, y0, x1, y1 = obj["box"]
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def _in_front(pose: dict[str, Any], point: tuple[float, float, float], people: list[dict[str, Any]]) -> str | None:
    """Who stands between the camera and ``point``, by name."""
    dx, dy = point[0] - pose["x"], point[1] - pose["y"]
    far = math.hypot(dx, dy) or 1e-6
    for p in people:
        px, py = p["x"] - pose["x"], p["y"] - pose["y"]
        along = (px * dx + py * dy) / far
        if not 0.05 < along < far - 0.1:
            continue
        height = pose["z"] + (point[2] - pose["z"]) * along / far
        top = float(p.get("top") or 0)
        wide = SHOULDERS if height < top - HEAD_HIGH else HEAD
        if height <= top and abs(px * dy - py * dx) / far <= wide:
            return str(p.get("name") or "")
    return None


def shown(record: dict[str, Any], plan: dict[str, Any], obj: dict[str, Any], aspect: float | None = None,
          through: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """How much of ``obj`` this plan's camera sees: ``{share, clear, u0, u1, behind, cut}`` or None for nothing. ``share``
    of the thing in sight, ``clear`` of it with nobody in front, ``u0``/``u1`` how wide that is in the frame, ``behind`` who
    hides a part of it, ``cut``: a wall or a door's leaf does. ``through``: only what shows through this opening."""
    pose, doors = wm.pose_of(plan["camera"]), plan.get("doors") or {}
    aspect = float(aspect or plan.get("aspect") or 16 / 9)
    # only whoever this picture shows can stand in front of it: somebody who comes in later hides nothing yet
    drawn = {str(it["id"]) for it in (plan.get("view") or {}).get("items") or [] if it.get("kind") == "person"}
    people = [p for e, p in (plan.get("placed") or {}).items() if not p.get("lying") and (e in drawn or "view" not in plan)]
    a, b, c, d = _corners(obj)
    z = [float(v) for v in obj.get("z") or [0.0, 1.0]]
    heights = [z[0] + (z[-1] - z[0]) * k / (HEIGHTS - 1) for k in range(HEIGHTS)]
    total = seen = hidden = 0
    clear: list[float] = []
    behind: dict[str, int] = {}
    span = [tuple(p) for p in through["span"]] if through else None
    for i in range(GRID + 1):
        for j in range(GRID + 1):
            s, t = 0.02 + 0.96 * i / GRID, 0.02 + 0.96 * j / GRID  # just inside: a point on the wall it stands against is hidden by nothing
            x = (1 - s) * (1 - t) * a[0] + s * (1 - t) * b[0] + s * t * c[0] + (1 - s) * t * d[0]
            y = (1 - s) * (1 - t) * a[1] + s * (1 - t) * b[1] + s * t * c[1] + (1 - s) * t * d[1]
            points = [(h, p) for h in heights if (p := wm.project(pose, (x, y, h), aspect)) and 0 <= p[0] <= 1 and 0 <= p[1] <= 1]
            total += HEIGHTS
            if not points:
                continue
            at = (x, y)
            if wm.blocked(record, (pose["x"], pose["y"]), at, doors) or (
                    span and wm._cross_point((pose["x"], pose["y"]), at, span[0], span[1]) is None):
                hidden += len(points)
                continue
            for h, p in points:
                seen += 1
                who = _in_front(pose, (x, y, h), people)
                if who is None:
                    clear.append(p[0])
                else:
                    behind[who] = behind.get(who, 0) + 1
    if not seen:
        return None
    return {"share": seen / total, "clear": len(clear) / total, "u0": min(clear, default=0.0), "u1": max(clear, default=0.0),
            "behind": [who for who, n in behind.items() if who and n >= 0.1 * seen], "cut": hidden >= CUT * (seen + hidden)}


def front_through(record: dict[str, Any], plan: dict[str, Any], obj: dict[str, Any], opening: dict[str, Any]) -> str | None:
    """What ``wm.front_words`` gets wrong of a thing seen through a doorway: its front looks toward the camera, but the doorway
    lets only its end show. A kitchen was drawn with all its doors and drawers along a room that went on behind it, where the
    plan has its bare end against the near wall (shot 3-1, 2026-12-20). None where some of the front does show, or it has none."""
    out = wm.front_way(record, obj)
    if out is None or (wm.front_seen(record, obj, wm.pose_of(plan["camera"])) or {}).get("way") == "away":
        return None
    pose, (x0, y0, x1, y1) = wm.pose_of(plan["camera"]), obj["box"]
    eye, (a, b) = (pose["x"], pose["y"]), (tuple(p) for p in opening["span"])
    face = [(x0 if out[0] < 0 else x1, y0 + (y1 - y0) * k / 20) if out[0] else (x0 + (x1 - x0) * k / 20, y0 if out[1] < 0 else y1)
            for k in range(1, 20)]
    for x, y in face:
        p = wm.project(pose, (x, y, pose["z"]), float(plan.get("aspect") or 16 / 9))
        if (x - eye[0]) * out[0] + (y - eye[1]) * out[1] < 0 and p and 0 <= p[0] <= 1 and wm._cross_point(eye, (x, y), a, b):
            return None
    rx, ry = wm._right(pose["yaw"])
    return (f"only its plain end shows, with no door, drawer or handle on it: its front ({wm.FRONT}) faces to the "
            f"{'right' if out[0] * rx + out[1] * ry > 0 else 'left'}, along the wall, and does not show through the opening")


def _wall_at(record: dict[str, Any], pose: dict[str, Any], far: dict[str, Any], across: tuple[float, float]) -> tuple[str, float] | None:
    """``(which wall of the room beyond ends the camera's look past ``across``, how far away)``: "far", "left" or "right"
    as this camera looks."""
    fx, fy = across[0] - pose["x"], across[1] - pose["y"]
    length = math.hypot(fx, fy)
    if length < 1e-6:
        return None
    start = (across[0] + fx / length * 0.02, across[1] + fy / length * 0.02)
    end = (start[0] + fx / length * 50, start[1] + fy / length * 50)
    poly, hits = far.get("polygon") or [], []
    for i in range(len(poly)):
        a, b = tuple(poly[i]), tuple(poly[(i + 1) % len(poly)])
        if p := wm._cross_point(start, end, a, b):
            hits.append((math.hypot(p[0] - pose["x"], p[1] - pose["y"]), a, b))
    if not hits:
        return None
    away, a, b = min(hits)
    nx, ny = -(b[1] - a[1]), b[0] - a[0]
    size = math.hypot(nx, ny) or 1.0
    nx, ny = nx / size, ny / size
    if nx * fx + ny * fy > 0:  # the wall's face looks back at the camera
        nx, ny = -nx, -ny
    rx, ry = wm._right(pose["yaw"])
    gx, gy = wm._forward(pose["yaw"])
    side = nx * rx + ny * ry
    return ("far" if -(nx * gx + ny * gy) >= abs(side) else "left" if side > 0 else "right"), away


def gaps(record: dict[str, Any], plan: dict[str, Any], aspect: float | None = None) -> list[dict[str, Any]]:
    """Each doorway the camera looks through into another room, with all that really shows in it:
    ``{openingId, label, state, room, roomLabel, leaf, inView, things}``. A doorway that the camera stands so near to that its own
    frame is out of the picture counts too: whoever stands beyond it is seen through it."""
    camera = plan.get("camera") or {}
    room = (plan.get("view") or {}).get("cameraRoom") or camera.get("room")
    if not wm.planned(record) or not room or wm.in_doorway(record, plan):
        return []
    aspect = float(aspect or plan.get("aspect") or 16 / 9)
    rooms, pose, doors = wm._rooms(record), wm.pose_of(camera), plan.get("doors") or {}
    items = {it["id"]: it for it in plan["view"]["items"]}
    out = []
    for o in record.get("openings") or []:
        state = doors.get(o["openingId"], "open" if o.get("kind") != "door" else "closed")
        if o.get("kind") == "window" or state == "closed" or room not in (o.get("rooms") or []):
            continue
        far = next((r for r in o["rooms"] if r != room), None)
        if not far:
            continue
        a, b = (tuple(p) for p in o["span"])
        line = [(a[0] + (b[0] - a[0]) * t / 40, a[1] + (b[1] - a[1]) * t / 40) for t in range(41)]
        # a step beyond the doorway's own line, so its wall is not counted and the leaf is
        centre = wm._centre({"box": [*a, *b]})
        away = (centre[0] - pose["x"], centre[1] - pose["y"])
        length = math.hypot(*away) or 1.0
        free = [(p[0], q) for q in line if (p := wm.project(pose, (*q, pose["z"]), aspect)) and 0 <= p[0] <= 1
                and not wm.blocked(record, (pose["x"], pose["y"]), (q[0] + away[0] / length * 0.05, q[1] + away[1] / length * 0.05), doors)]
        if not free:
            continue
        (lo, at_lo), (hi, at_hi) = min(free), max(free)
        things = []
        for obj in record.get("objects") or []:
            if obj.get("room") != far or obj.get("doorOf") or obj.get(wm.LEFT_OUT):
                continue
            how = shown(record, plan, obj, aspect, o)
            if not how:
                continue
            at = ((how["u0"] + how["u1"]) / 2 - lo) / max(hi - lo, 1e-6)
            wall, edge = wm.wall_side(record, obj, pose)
            things.append({"id": obj["objectId"], "label": str(obj.get("label") or obj["objectId"]), "look": obj.get("look"),
                           "wall": wall, "edgeOn": edge, "where": "left" if at < 1 / 3 else "right" if at > 2 / 3 else "middle",
                           "front": wm.front_words(record, obj, pose), "way": (wm.front_seen(record, obj, pose) or {}).get("way"), **how,
                           **({"front": end, "way": None, "endOnly": True} if (end := front_through(record, {**plan, "aspect": aspect}, obj, o)) else {})})
        people = [it["label"] for it in items.values() if it["kind"] == "person" and it.get("room") == far]
        walls = {k: w for k, at in (("left", at_lo), ("right", at_hi)) if (w := _wall_at(record, pose, rooms.get(far) or {}, at))}
        out.append({"openingId": o["openingId"], "label": str(o.get("label") or o["openingId"]), "state": state, "room": far,
                    "roomLabel": str((rooms.get(far) or {}).get("label") or far), "inView": o["openingId"] in items,
                    "leaf": wm.leaf_span(record, o, pose, state, aspect) if o.get("kind") == "door" else None,
                    "people": people, "wide": hi - lo,
                    "walls": walls,
                    "deep": max((w[1] - math.hypot(at[0] - pose["x"], at[1] - pose["y"]) for k, at in (("left", at_lo), ("right", at_hi))
                                 if (w := walls.get(k))), default=None) if len(walls) == 2 else None,
                    "things": sorted(things, key=lambda t: t["u0"])})
    return out


def far_room(record: dict[str, Any], plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The question whether the room that shows through a doorway is the approved one: its walls and its floor, where enough of
    it shows to tell. A thing in it is asked about by name (``questions``); a bare stretch of it was asked about by nobody,
    and two pictures of one open door had two different rooms behind it (demo of 2026-12-19)."""
    rooms, out = wm._rooms(record), []
    for gap in plan.get("gaps") or []:
        made = str((rooms.get(gap["room"]) or {}).get("finishes") or "").strip().rstrip(".")
        if not made or not gap["inView"] or gap.get("wide", 0.0) < ASKED or gap["people"]:
            continue
        there = wm._the(gap["roomLabel"])
        out.append({"kind": wm.PLAN_CHECK, "severity": "hard", "expect": "yes",
                    "question": f"Look only at what shows through the {gap['label']}. Could it be {there}, as approved ({made})? (Answer "
                                "yes when too little of it shows to tell.)",
                    "correction": f"Through the {gap['label']} show {there}: {made}."})
    return out[:1]


def told(gap: dict[str, Any], named: set[str] | None = None) -> list[dict[str, Any]]:
    """The things of ``gap`` the request names: enough of them shows, or the Direction's words name them."""
    return [t for t in gap["things"] if t["u1"] - t["u0"] >= SHOWN or (t["clear"] > 0 and t["id"] in (named or ()))]


def _words(thing: dict[str, Any], pictured: bool) -> str:
    look = str(thing.get("look") or "").rstrip(".")
    words = f"the {thing['label']}" + (f" ({look})" if look and not pictured and not thing["edgeOn"] else "")
    if thing.get("wall") and thing["wall"] in wm.WALL_WORDS:
        words += f" {wm.WALL_WORDS[thing['wall']].replace(', facing the camera', '')}"
        if thing["edgeOn"]:
            words += ", seen almost from its edge (a narrow sliver, never face on)"
    words += " in the middle of the opening" if thing["where"] == "middle" else f" at the {thing['where']} of the opening"
    if thing["cut"]:
        words += ", only the part that the doorway lets show"
    if thing.get("front"):
        words += f", {thing['front']}"
    if thing["behind"]:
        words += f", partly behind {' and '.join(thing['behind'])}"
    return words


def shallow(gap: dict[str, Any]) -> bool:
    """Whether a near wall ends the look through this doorway on both its sides."""
    return gap.get("deep") is not None and gap["deep"] < SHALLOW


def goes_on(gap: dict[str, Any]) -> str:
    """How far the room beyond a doorway goes on, at each side of what shows of it: a wall of its own was drawn right beside
    the wardrobe, and the room was a narrow passage (shot 3-6, 2026-12-20). "" where its side walls do show."""
    if gap.get("wide", 0.0) < ASKED:
        return ""
    if shallow(gap):
        return (f" This look through the opening is a short one: it ends on a wall of that room no more than about {max(gap['deep'], 0.5):.1f} m "
                "behind the opening, which fills all of it behind what is named. No deeper part of the room shows: no far end, no "
                "corner farther off, no floor running away into the distance.")
    open_sides = [(side, wall[1]) for side, wall in (gap.get("walls") or {}).items() if wall[0] == "far"]
    if not open_sides:
        return ""
    sides = " or the ".join(s for s, _ in open_sides)
    return (f" The room is wide: no side wall of it shows at the {sides} of the opening; there the floor goes on to its far wall, about "
            f"{max(d for _, d in open_sides):.0f} m from the camera.")


def lines(record: dict[str, Any], plan: dict[str, Any], pictured: set[str],
          named: set[str] | None = None, door_look: Callable[[dict[str, Any]], str] | None = None) -> list[str]:
    """The request's lines about what shows through each doorway. ``pictured``, ``named``: as
    ``rc3_frame_prompt.place_lines``; ``door_look``: how it says a door looks."""
    rooms, out = wm._rooms(record), []
    for gap in plan.get("gaps") or []:
        opening = wm._opening_for(record, gap["openingId"]) or {}
        if not gap["inView"]:
            leaf = gap["leaf"]
            look = door_look(opening) if door_look else ""
            where = " and ".join(gap["people"]) or f"{wm._the(gap['roomLabel'])}"
            edge = None if not leaf else "left" if (leaf[0] + leaf[1]) / 2 < 0.5 else "right"
            out.append(f"- {where} {'are' if len(gap['people']) > 1 else 'is'} seen from this room through the {gap['label']}, {gap['state']}"
                       + (f"; its leaf shows at the {edge} of the frame{f' ({look})' if look else ''}" if edge else "") + ".")
        far = rooms.get(gap["room"]) or {}
        made = str(far.get("finishes") or "").strip().rstrip(".")
        things = "; ".join(_words(t, t["id"] in pictured) for t in told(gap, named))
        out.append(f"- Through the {gap['label']}, and only there, {'a narrow strip' if gap['state'] == 'ajar' else 'part'} of "
                   f"{wm._the(gap['roomLabel'])} shows{f' ({made})' if made else ''}: {things or 'bare walls and floor'}."
                   + (" Draw every one of them; each stays in its place." if things else "")
                   + (goes_on(gap) if far.get("kind") != "outdoor" else ""))
    return out


def closing(doors: bool) -> str:
    """The line that keeps the rest empty, without denying what the lines above name."""
    return f"- Apart from what is named here, the walls are plain: no {'other ' if doors else ''}door, window or furniture."


def in_sight(record: dict[str, Any], plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """``{object ID: how it shows}`` of every fixed thing this plan shows. ``sure``: a right picture must show it (enough of
    it, with nobody in front)."""
    camera_room = (plan.get("view") or {}).get("cameraRoom")
    in_view = {it["id"] for it in (plan.get("view") or {}).get("items") or [] if it["kind"] == "object"}
    entered = wm.in_doorway(record, plan)
    out = {t["id"]: t for gap in plan.get("gaps") or [] for t in gap["things"]}
    for obj in record.get("objects") or []:
        if obj["objectId"] in in_view and not obj.get("doorOf") and obj.get("room") == (entered or camera_room):
            how = shown(record, plan, obj)
            if how:
                out[obj["objectId"]] = {"id": obj["objectId"], "label": str(obj.get("label") or obj["objectId"]), **how}
    return {k: {**t, "sure": t["u1"] - t["u0"] >= ASKED and t["clear"] >= ASKED_SHARE}
            for k, t in out.items() if t["u1"] - t["u0"] >= SHOWN}


def questions(record: dict[str, Any], plan: dict[str, Any], earlier: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """What the check asks about the background, thing by thing. One the picture must show is asked hard (``wm.PLAN_CHECK``:
    it may ask for the one redraw); one that somebody mostly hides is only reported.
    ``earlier``: the plan of the earlier picture that goes to the check under ``EARLIER``."""
    now = in_sight(record, plan)
    then = in_sight(record, earlier) if earlier else {}
    widest = sorted(now.values(), key=lambda t: (not t["sure"], t["u0"] - t["u1"]))

    def ask(question: str, correction: str, sure: bool) -> dict[str, Any]:
        return {"kind": wm.PLAN_CHECK if sure else "place", "severity": "hard" if sure else "soft", "question": question,
                "expect": "yes", "correction": correction}

    out = []
    both = [t for t in widest if t["id"] in then][:ASKED_MOST]
    for t in both:
        out.append(ask(
            f"Find the {t['label']} in the image labelled “{EARLIER}”. Does the checked picture show the same one, whole or in "
            "part, with the same shape and colours? (The camera may stand a little elsewhere. Answer yes when the earlier image "
            "does not show it.)", f"Show the {t['label']} in the background, the same as in the earlier picture of this place.", t["sure"]))
    beyond = {t["id"]: gap for gap in plan.get("gaps") or [] for t in gap["things"]}
    for gap in plan.get("gaps") or []:
        if not gap["inView"] or gap.get("wide", 0.0) < ASKED or gap["people"] or not shallow(gap):
            continue
        end = next((t for t in gap["things"] if t.get("endOnly") and now.get(t["id"], {}).get("sure")), None)
        there = wm._the(gap["roomLabel"])
        out.append({"kind": wm.PLAN_CHECK, "severity": "hard", "expect": "no",
                    "question": f"Look only at what shows through the {gap['label']}. Does {there} go on deep behind it there: a floor running back, "
                                "or a far corner several metres away" + (f", or the whole front of the {end['label']}, with its doors or drawers" if end else "")
                                + "? (Answer no when a near wall ends the look, or when too little of it shows to tell.)",
                    "correction": f"Through the {gap['label']} a wall of {there} stands near, about {max(gap['deep'], 0.5):.1f} m behind the opening, and no deeper "
                                  "part of the room shows" + (f"; of the {end['label']} only its plain end shows" if end else "") + "."})
    for t in [t for t in widest if t["sure"] and t.get("way") in ("left", "right")][:1]:
        thing = wm._thing(t["label"])
        out.append(ask(f"Does the front of {thing} (its {wm.FRONT}) face the {t['way']} of the picture, and not the camera? Answer yes too "
                       "when its front cannot be seen.", f"Turn {thing} so that {t['front']}.", True))
    for t in [t for t in widest if t["sure"] and t["id"] in beyond and t not in both][:ASKED_MOST - len(both)]:
        label = beyond[t["id"]]["label"]
        out.append(ask(f"Does the {t['label']} show, whole or in part, through the {label}?",
                       f"Show the {t['label']} through the {label}.", True))
    return out + far_room(record, plan)
