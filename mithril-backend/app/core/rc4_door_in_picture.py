"""A door the shot is about is in its first picture (P3 of the Seedance research, 2026-12-20; ``rc4_door_in_picture_enabled``).

The video model goes by the picture a clip opens on more than by any words. 3-3 and 3-4 were planned with the camera in the
front doorway, so the picture showed no door at all (from there the doorway is beside and behind the camera, and the request
does not name it), while one person stood on each side of it and one of them stepped through. Seedance then drew a door of
its own: an opening four times too wide, two wooden doors, a steel slab in the middle of the room he walked through.

So a door takes part in a shot when it moves, is held, or has somebody in the picture on each side of it. Such a door is in
the picture: a camera standing in its doorway is planned again elsewhere, where the door and its frame show, and the check
asks that the drawing shows it. Where its mover is in the picture and the picture reaches its handle, their hand is on it.

Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.core import rc3_step4_words, rc4_clip_story
from app.core import rc3_world_model as wm

VERSION = "rc4.doorinpicture.v1"
UNSEEN = "WORLD_DOOR_UNSEEN"  # a finding: no camera that shows the door keeps the rest of the staging
IN_DOORWAY = 6.0  # what standing in such a door's doorway costs a camera (``solve_camera``): more than one person cut off
TUBE = 1.8  # metres in front of and behind a doorway where a camera that looks through it stands "in" it
THROUGH = math.cos(math.radians(50))  # looking within 50 degrees of straight through the doorway
HANDLE_SEEN = 1.1  # metres: a picture whose top at the door is lower than this shows no handle (a floor close-up)
_DOOR_WORD = re.compile(r"\bdoor\b|\bhandle\b|문(?:을|이|은|의|고리|손잡이)|현관문|손잡이", re.I)


def taking_part(direction_doc: dict[str, Any] | None, shot_id: str, record: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    """The opening IDs of the doors this shot is about: each moves or is held in it (``rc4_clip_story.door_facts``), or has
    somebody in the picture on each of its two sides. [] for a place nobody planned."""
    if not wm.planned(record) or not plan.get("ok"):
        return []
    by_name = {str(o.get("label") or "").strip(): o for o in record.get("openings") or [] if o.get("kind", "door") == "door"}
    out = [by_name[d["name"]]["openingId"] for d in rc4_clip_story.door_facts(direction_doc, shot_id, record, None)
           if (d["way"] or d["held"]) and d["name"] in by_name]
    rooms = {p["room"] for it in plan["view"]["items"] if it["kind"] == "person" and (p := plan["placed"].get(it["id"]))}
    out += [o["openingId"] for o in by_name.values() if len(set(o.get("rooms") or []) & rooms) == 2]
    return sorted(set(out))


def looks_through(openings: list[dict[str, Any]], x: float, y: float, yaw: float) -> bool:
    """Whether a camera at ``(x, y)`` looking ``yaw`` stands in front of or behind one of these doorways, within its width,
    and looks through it: from there the doorway is around and behind the camera, and the picture has no door in it."""
    ahead = (math.sin(math.radians(yaw)), math.cos(math.radians(yaw)))
    for o in openings:
        (ax, ay), (bx, by) = (tuple(p) for p in o.get("span") or [[0, 0], [0, 0]])
        width = math.hypot(bx - ax, by - ay)
        if width <= 0:
            continue
        along = ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / width
        normal = (-(by - ay) / width, (bx - ax) / width)
        off = (x - ax) * normal[0] + (y - ay) * normal[1]
        toward = -math.copysign(1.0, off) * (ahead[0] * normal[0] + ahead[1] * normal[1])
        if -0.2 <= along <= width + 0.2 and abs(off) <= TUBE and toward >= THROUGH:
            return True
    return False


def shows(plan: dict[str, Any], opening_id: str) -> bool:
    """Whether the planned picture has this doorway in it, more than a sliver at its edge."""
    return any(it["kind"] == "opening" and it["id"] == opening_id and it["box"]["area"] >= 0.02 for it in plan["view"]["items"])


def keep_in_view(record: dict[str, Any], direction_doc: dict[str, Any] | None, shot_id: str, plan: dict[str, Any],
                 again: Any) -> dict[str, Any]:
    """``plan`` with ``doorSeen`` (the doors this shot is about) and, where one has its mover in the picture, ``doorHand``.
    A plan whose camera stands in such a doorway, or does not show the door, is solved ``again(ids)`` with the doorway to
    stay out of and the door to show; kept as it was, with a finding, when that plan is no better."""
    ids = taking_part(direction_doc, shot_id, record, plan)
    if not ids:
        return plan
    if wm.in_doorway(record, plan) or not all(shows(plan, i) for i in ids):
        other = again(ids)
        if other.get("ok") and not wm.in_doorway(record, other) and all(shows(other, i) for i in ids):
            plan = other
        else:
            return {**plan, "findings": [*(plan.get("findings") or []), {"code": UNSEEN, "openingIds": ids}]}
    plan = {**plan, "doorSeen": ids}
    if hand := door_hand(record, direction_doc, shot_id, plan, ids):
        plan["doorHand"] = hand
    return plan


def door_hand(record: dict[str, Any], direction_doc: dict[str, Any] | None, shot_id: str, plan: dict[str, Any],
              ids: list[str]) -> dict[str, str] | None:
    """``{id, label, who, verb}``: the one person in the picture whose approved acting moves a door that moves in this shot,
    where the picture reaches that door's handle. None otherwise: a floor close-up shows no handle, and nobody's hand is put
    on a door the words do not have them move."""
    if plan.get("floor"):
        return None
    moving = {d["name"]: d["way"] for d in rc4_clip_story.door_facts(direction_doc, shot_id, record, None) if d["way"]}
    doors = [o for o in record.get("openings") or [] if o["openingId"] in ids and str(o.get("label") or "").strip() in moving]
    if len(doors) != 1 or not reaches_handle(record, plan, doors[0]):
        return None
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    seen = {it["id"] for it in plan["view"]["items"] if it["kind"] == "person"}
    movers = {str(a.get("actor_ref")) for a in shot.get("acting") or []
              if isinstance(a, dict) and _DOOR_WORD.search(str(a.get("instruction") or "")) and str(a.get("actor_ref")) in seen}
    if len(movers) != 1:
        return None
    who = plan["placed"][next(iter(movers))]["name"]
    label = str(doors[0]["label"]).strip()
    return {"id": doors[0]["openingId"], "label": label, "who": who,
            "verb": "close" if moving[label] == "closes" else "open"}


def reaches_handle(record: dict[str, Any], plan: dict[str, Any], o: dict[str, Any]) -> bool:
    """Whether the planned picture reaches up to the door's handle at the doorway: its top edge there is above ``HANDLE_SEEN``."""
    cam = plan["camera"]
    (ax, ay), (bx, by) = (tuple(p) for p in o.get("span") or [[0, 0], [0, 0]])
    mid = ((ax + bx) / 2, (ay + by) / 2)
    at = wm.project(wm.pose_of(cam), (mid[0], mid[1], HANDLE_SEEN), plan.get("aspect") or 16 / 9)
    return at is not None and 0.0 <= at[1] <= 1.0


def hand_words(hand: dict[str, str]) -> str:
    """What the drawing is told of the hand on the door, after that door's own line."""
    return f"{hand['who']}'s hand already holds its handle, about to {hand['verb']} it"


def check(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """The hard layout questions (``wm.PLAN_CHECK``, so a drawing that fails is drawn again): each door the shot is about is in
    the picture, and the hand that moves one is on its handle."""
    out = []
    for it in plan["view"]["items"]:
        if it["kind"] != "opening" or it["id"] not in (plan.get("doorSeen") or []) or it["box"]["area"] < 0.02:
            continue
        where = f"on the {wm._screen_word(it['box']['uc'])} of the frame" if wm._screen_word(it["box"]["uc"]) != "center" \
            else "near the middle of the frame"
        out.append({"kind": wm.PLAN_CHECK, "severity": "hard", "expect": "yes",
                    "question": f"Can the {it['label']} be seen {where}, at least its doorway's frame and its leaf where it is open?",
                    "correction": f"Show the {it['label']} {where}: its doorway's frame and, where it is open, its leaf, as the place plan has it."})
    if hand := plan.get("doorHand"):
        out.append({"kind": wm.PLAN_CHECK, "severity": "hard", "expect": "yes", "unsure_ok": True,
                    "question": f"Is {hand['who']}'s hand on the handle of the {hand['label']}?",
                    "correction": f"Put {hand['who']}'s hand on the handle of the {hand['label']}, about to {hand['verb']} it."})
    return out
