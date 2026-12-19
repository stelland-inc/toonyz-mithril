"""What is asked about a drawn picture of a place, read from the place's own plan (Step 3, 2026-12-20;
``rc3_room_check_enabled``). ``app/services/rc3_room_check.py`` makes the call.

Until now a room picture was only compared with its draft line by line (``rc3_posed_view.follows``), which says that the
camera is right and nothing about the things in it: a wardrobe whose doors face the camera where the plan has its plain
side there, or a bed turned in the room, passed, was approved, and every storyboard picture took it over. Every question
is made from the plan with the same projection the picture was asked for with; no story, place or thing is named here, and
nothing is read from the language a thing is named in. Pure: no I/O, no settings.
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_posed_view as posed
from app.core import rc3_world_model as wm
from app.prompts.rc3_room_check import schema

VERSION = "rc3.room_check.v1"
STAGE = "rc3_room_check"
# How a picture stands against its plan: as the plan says; something differs; not looked at (the check could not run); or
# drawn from another camera than the one asked for, twice, so there is nothing to compare.
OK, DIFFERS, UNCHECKED, MISSED = "ok", "differs", "unchecked", "missed"
THERE, HANDLE, FRONT, STRAIGHT, LOOK, MORE_DOORS, MORE_THINGS, LIVING, MARKS = (
    "there", "handle", "front", "straight", "look", "more_doors", "more_things", "living", "marks")
MOST_THERE, MOST_EACH, MOST_LOOKS = 12, 3, 4
SHOWN = 0.03  # of the picture's width and height: a thing that shows less is not asked about
LEAST_PART = 0.15  # of the thing: one cut off by the frame to less than this is asked about only when it still shows big
BIG = 0.02  # of the picture: big enough to tell how a thing is made
HIDDEN = 0.35  # a thing with less than this of it in front of the others is not asked about
MIDDLE = (0.42, 0.58)
_FIXED = ("furniture", "structural", "window")
_GRID = 12


def _clamped(box: dict[str, Any]) -> tuple[float, float, float, float]:
    return max(box["u0"], 0.0), max(box["v0"], 0.0), min(box["u1"], 1.0), min(box["v1"], 1.0)


def _part(box: dict[str, Any]) -> tuple[float, float]:
    """``(how much of the picture it fills, how much of the thing is inside the frame)``."""
    u0, v0, u1, v1 = _clamped(box)
    inside = max(u1 - u0, 0.0) * max(v1 - v0, 0.0)
    whole = max((box["u1"] - box["u0"]) * (box["v1"] - box["v0"]), 1e-9)
    return inside, inside / whole


def _asked(box: dict[str, Any]) -> bool:
    u0, v0, u1, v1 = _clamped(box)
    fills, part = _part(box)
    return u1 - u0 >= SHOWN and v1 - v0 >= SHOWN and (part >= LEAST_PART or fills >= BIG)


def _half(u: float) -> str:
    return "left" if u < MIDDLE[0] else "right" if u > MIDDLE[1] else "middle"


def _free(it: dict[str, Any], items: list[dict[str, Any]]) -> tuple[float, str | None]:
    """``(how much of a thing no nearer thing stands before, the half of the picture it is in)``. The half is None where
    what shows of it is elsewhere than the thing as a whole: nothing sure can be asked about its side."""
    u0, v0, u1, v1 = _clamped(it["box"])
    nearer = [_clamped(o["box"]) for o in items if o["kind"] == "object" and o["id"] != it["id"] and o.get("doorOf") != it["id"]
              and o["box"]["depth"] < it["box"]["depth"] - 0.05]
    open_us = []
    for i in range(_GRID):
        for k in range(_GRID):
            u, v = u0 + (u1 - u0) * (i + 0.5) / _GRID, v0 + (v1 - v0) * (k + 0.5) / _GRID
            if not any(a <= u <= c and b <= v <= d for a, b, c, d in nearer):
                open_us.append(u)
    if not open_us:
        return 0.0, None
    side, whole = _half(sum(open_us) / len(open_us)), _half((u0 + u1) / 2)
    return len(open_us) / _GRID ** 2, side if side == whole and u1 - u0 < 0.6 else None


def _along(stage: dict[str, Any], obj: dict[str, Any], camera: dict[str, Any]) -> str:
    """The wall a thing stands along, as this camera sees it: "the left wall", "the wall at the back" or "its wall"."""
    out = wm.WALL_OUT[str(obj["wall"])]
    (rx, ry), (fx, fy) = wm._right(camera["yaw"]), wm._forward(camera["yaw"])
    side, toward = out[0] * rx + out[1] * ry, -(out[0] * fx + out[1] * fy)
    return "the left wall" if side > 0.8 else "the right wall" if side < -0.8 else "the wall at the back" if toward > 0.8 else "its wall"


def _names(labels: list[str]) -> str:
    return ", ".join(wm._thing(n) for n in dict.fromkeys(labels))


def questions(record: dict[str, Any], view_plan: dict[str, Any]) -> list[dict[str, Any]]:
    """What must be so in the picture of one room from one camera (``view_plan``: ``rc3_posed_view.plan``), as yes/no
    questions: ``[{id, kind, thing, hard, question, expect, correction}]``. ``thing``: its two names, or None. ``hard``:
    wrong, the picture is drawn once more; the others are only told to the person."""
    stage, camera = view_plan.get("stage") or record, view_plan["camera"]
    room = next(r for r in record["rooms"] if r["roomId"] == camera["room"])
    open_air = room.get("kind") == "outdoor"
    things = {o["objectId"]: o for o in stage.get("objects") or []}
    doors = {o["openingId"]: o for o in stage.get("openings") or []}
    items = view_plan["view"]["items"]
    mine = {o["id"] for o in (record.get("plan") or {}).get("openings") or [] if o.get("basis") == "user"}
    out: list[dict[str, Any]] = []

    def ask(kind: str, entry: dict[str, Any] | None, question: str, expect: str, correction: str, hard: bool = True) -> None:
        name = {"ko": entry.get("labelKo") or entry["label"], "en": entry["label"]} if entry else None
        out.append({"id": f"q{len(out) + 1}", "kind": kind, "thing": name, "hard": hard, "question": question,
                    "expect": expect, "correction": correction})

    here = []
    for it in items:
        entry = doors.get(it["id"]) if it["kind"] == "opening" else things.get(it["id"])
        if not entry or not entry.get("label") or it.get("doorOf") or not _asked(it["box"]) \
                or (it["kind"] == "object" and it.get("room") != camera["room"]):
            continue
        free, side = _free(it, items)
        if free >= HIDDEN:
            here.append((it, entry, side))
    here.sort(key=lambda x: -_part(x[0]["box"])[0])
    for it, entry, side in here[:MOST_THERE]:
        thing = wm._thing(entry["label"])
        where = {"left": " in the left half of the picture", "right": " in the right half of the picture",
                 "middle": " near the middle of the picture, between its left and right thirds"}.get(side or "", "")
        shut = ", and is it closed" if it["kind"] == "opening" and entry.get("kind") == "door" and it["state"] == "closed" else ""
        hard = it["kind"] == "opening" or bool(entry.get("landmark")) or entry.get("category") in _FIXED
        ask(THERE, entry, f"Is {thing} drawn{where}{shut}?", "yes", f"Draw {thing}{where}{', closed' if shut else ''}, exactly where image 1 has it.", hard)
    for it, entry, _ in here:
        if it["kind"] == "opening" and it["id"] in mine and it["state"] == "closed" and it["box"]["u0"] >= 0 and it["box"]["u1"] <= 1 \
                and (hand := posed.handle_words(stage, entry, camera)):
            other = "right" if hand == "left" else "left"
            ask(HANDLE, entry, f"Is the handle of {wm._thing(entry['label'])} on its {hand} side, as seen in the picture?", "yes",
                f"The handle of {wm._thing(entry['label'])} is on its {hand} side and its hinges are on its {other} side.")
    whole = [(it, entry) for it, entry, _ in here if it["kind"] == "object" and _part(it["box"])[0] >= BIG and _part(it["box"])[1] >= LEAST_PART]
    fronts = [(entry, how) for _, entry in whole if (how := wm.front_seen(stage, entry, camera))]
    for entry, how in fronts[:MOST_EACH]:
        thing, fix = wm._thing(entry["label"]), f"Turn {wm._thing(entry['label'])} so that {wm.front_words(stage, entry, camera)}."
        if how["plain"]:
            # What can be seen is asked, never what would have to be worked out: the plain face, not the hidden front.
            ask(FRONT, entry, f"Is the face of {thing} that is turned toward the camera a plain side, with no doors, drawers, shelves or handles on it?",
                "yes", fix)
        elif how["way"] == "camera":
            ask(FRONT, entry, f"Is the front of {thing} (its {wm.FRONT}) turned toward the camera?", "yes", fix)
        else:
            ask(FRONT, entry, f"Is the front of {thing} (its {wm.FRONT}) turned toward the {how['way']} side of the picture, and not straight at the camera?",
                "yes", fix)
    shown = {it["id"] for it, _ in whole}
    for entry in [o for o in wm.square(stage, view_plan) if o["objectId"] in shown][:MOST_EACH]:
        thing, wall = wm._thing(entry["label"]), _along(stage, entry, camera)
        ask(STRAIGHT, entry, f"Does {thing} stand square to {wall}, its edges running along the lines of the room, and not turned at an angle to "
                             "that wall? A loose part of it, such as a chair, may stand another way.", "yes",
            f"Stand {thing} square to {wall}, its edges running along the lines of the room and not turned at an angle, as in image 1.")
    aside = {entry["objectId"]: how["way"] for entry, how in fronts if how["way"] != "camera"}
    made = [(entry, str(entry.get("look") or "").strip(" .")) for it, entry, _ in here if _part(it["box"])[0] >= BIG]
    for entry, look in [m for m in made if m[1]][:MOST_LOOKS]:
        thing = wm._thing(entry["label"])
        # A wardrobe seen from its side was said to lack its doors and handles (paid test of 2026-12-20): they are on its front.
        turned = f" Its front is turned toward the {aside[entry['objectId']]} side of the picture: doors, drawers and handles " \
                 "that are hard to see or missing from here are no mistake." if entry.get("objectId") in aside else ""
        ask(LOOK, entry, f"Is {thing} made as these words say: “{look[:200]}”? Answer no when a colour, a material, a shape or a number in them is plainly "
                         "drawn another way; what the picture does not show is no mistake." + turned, "yes", f"Draw {thing} as it is: {look[:200]}.", hard=False)

    # Everything the draft shows, however little of it: a thing at the edge of the picture is no extra one.
    every = wm.view(stage, camera, {}, view_plan["doors"], posed.ASPECT, 0.0)["items"]
    named = [it["label"] for it in every if it["kind"] == "opening" or (things.get(it["id"]) or {}).get("category") == "window"]
    if not open_air:
        ask(MORE_DOORS, None, f"Is there any door, window or archway in the picture other than {_names(named)}, or one of them a second time?" if named
            else "Is there any door, window or archway in the picture?", "no",
            f"Draw no door, window or archway other than {_names(named)}, each once." if named else "Draw no door, window or archway: this picture has none.")
    kept = [it["label"] for it in every if it["kind"] == "opening" or not it.get("doorOf")]
    gone = [o for o in record.get("objects") or [] if o["room"] == camera["room"] and o["objectId"] not in things and not o.get("doorOf")]
    away = [o["label"] for o in [*gone, *wm.out_of_sight(stage, view_plan)] if o.get("label") and o.get("category") not in ("window", "light", "small")
            and max(o["box"][2] - o["box"][0], o["box"][3] - o["box"][1]) >= 0.5][:4]
    large = "building, wall, fence, door or piece of furniture" if open_air else "piece of furniture or other large thing"
    lie = "Trees, plants, hills, sky and ground do not count." if open_air else \
        "Things that lie on or in a listed one, curtains, rugs and sockets do not count."
    unseen = f" {wm._cap(_names(away))}: behind the camera or out of its view, so drawn here {'they count' if len(set(away)) > 1 else 'it counts'}." if away else ""
    ask(MORE_THINGS, None, (f"Is there any {large} in the picture that is not one of these: {_names(kept)}? One of these drawn a second time counts too. "
                            if kept else f"Is there any {large} in the picture? ") + lie + unseen, "no",
        (f"Draw no {large} other than {_names(kept)}, each once." if kept else f"Draw no {large}.")
        + (f" Nothing of {_names(away)} shows: the camera does not see that part." if away else ""))
    ask(LIVING, None, "Is there any person or animal in the picture? A statue, a toy or a picture of one does not count.", "no",
        "Nobody is in the picture: no person and no animal.")
    ask(MARKS, None, "Is there any arrow, measure, caption or label drawn over the picture, as on a diagram? Lettering that belongs to a thing, such as a sign "
                     "or a number plate, does not count.", "no", "Draw no arrow, measure, caption or label over the picture.")
    return out


def payload(record: dict[str, Any], view_plan: dict[str, Any], asked: list[dict[str, Any]]) -> dict[str, Any]:
    """What the model is sent besides the picture: the questions, without what is expected."""
    room = next(r for r in record["rooms"] if r["roomId"] == view_plan["camera"]["room"])
    return {"place": room["label"], "questions": [{"id": q["id"], "question": q["question"]} for q in asked]}


def reply_errors(reply: Any, asked: list[dict[str, Any]]) -> list[str]:
    from jsonschema import Draft202012Validator  # noqa: PLC0415

    found = ["SCHEMA:" + str(e.json_path) for e in Draft202012Validator(schema()).iter_errors(reply)]
    if not found and sorted(a["id"] for a in reply["answers"]) != sorted(q["id"] for q in asked):
        found.append("ANSWERS:every question once")
    return found


def judged(asked: list[dict[str, Any]], reply: dict[str, Any]) -> dict[str, Any]:
    """``{version, status, asked, findings, costUsd}`` of a picture that was looked at. ``findings``: ``[{kind, thing,
    hard, seen, fix}]``, what differs; one that nobody could tell of a thing that matters carries ``unsure`` and never asks
    for another picture: the person is told to look."""
    answers, findings = {a["id"]: a for a in reply["answers"]}, []
    for q in asked:
        a = answers[q["id"]]
        if a["answer"] == q["expect"] or (a["answer"] == "unsure" and not q["hard"]):
            continue
        findings.append({"kind": q["kind"], "thing": q["thing"], "hard": q["hard"] and a["answer"] != "unsure",
                         **({"unsure": True} if a["answer"] == "unsure" else {}), "seen": a["seen"][:300], "fix": q["correction"]})
    return {"version": VERSION, "status": DIFFERS if findings else OK, "asked": len(asked), "findings": findings, "costUsd": 0.0}


def not_looked(error: str, cost: float = 0.0) -> dict[str, Any]:
    return {"version": VERSION, "status": UNCHECKED, "asked": 0, "findings": [], "error": error[:300], "costUsd": cost}


def missed() -> dict[str, Any]:
    """A picture that has another camera than the one asked for: its things cannot be compared, and no call is made."""
    return {"version": VERSION, "status": MISSED, "asked": 0, "findings": [], "costUsd": 0.0}


def wrong(check: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The findings a picture is drawn again for."""
    return [f for f in (check or {}).get("findings") or [] if f.get("hard")]


def rank(check: dict[str, Any], match: float) -> tuple[Any, ...]:
    """Which of two pictures of one view is kept: the greater. One with the asked camera before one without; then one that was
    looked at, with the least that asks for another picture; then the least that differs at all; then the draft's lines."""
    seen = check["status"] in (OK, DIFFERS)
    return (check["status"] != MISSED, seen, -len(wrong(check)), -len(check["findings"]), match)


def again(check: dict[str, Any]) -> str:
    """What a second request says more than the first one: what was wrong in the picture before."""
    fixes = list(dict.fromkeys(f["fix"] for f in wrong(check)))
    return "\nTHE PICTURE DRAWN BEFORE THIS ONE GOT THIS WRONG. This time it must be so:\n" + "\n".join(f"- {f}" for f in fixes) if fixes else ""


def for_page(check: Any) -> dict[str, Any] | None:
    """A picture's check as the place's card shows it: how it stands, and what differs, with the things' two names."""
    if not isinstance(check, dict) or check.get("status") not in (OK, DIFFERS, UNCHECKED, MISSED):
        return None
    return {"status": check["status"], "findings": [{"kind": f["kind"], "thing": f.get("thing"), "unsure": bool(f.get("unsure"))}
                                                    for f in check.get("findings") or []]}
