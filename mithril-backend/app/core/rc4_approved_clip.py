"""A clip that follows the positions approved in Step 4 (spatial ownership, stage 6; ``rc4_clip_from_approved_enabled``, off).

The clip opens on its shot's first picture, and stage 5 draws that picture from the approved positions. The clip's own text was still
read from staging and from Direction's sentences once more: on seven invented stories it told 25 of 94 shots otherwise than their picture
(2026-12-29). Here picture and clip read one record (``rc4_approved_picture.of_shot``): who is there when the clip opens, where, how the
doors are, and who only comes in later. The opening is replaced, not added to. What happens stays staging's events, in their order, without
those the picture shows already; Direction's own ending is still sent, and one short line says again only what changes and what both sides
agree on: a door, who has left, a posture. Never a place: the names of staging's zones say it worse than Direction does.

Only for a shot whose picture was drawn as approved (``drawn``). Every other shot, and every older story, is told as before. Pure."""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_first_picture as first
from app.core import rc3_scene_graph as sg
from app.core import (
    rc3_state_review,
    rc3_step4_words,
    rc4_approved_picture,
    rc4_clip_story,
    rc4_direction_positions,
    rc4_shot_agreement,
    rc4_staging_versions,
)
from app.core import rc4_intent_mismatch as compared
from app.core.rc3_handoff_carry import AJAR_GLOSS, OPEN_POSITIONS, short_door

KEY = "approvedClips"  # on the loaded Direction: {shot_id: ``of_shot``}; never stored
SCHEMA = "rc4.approved_clip.v1"
HOLD = "CLIP_NOT_AS_APPROVED"
PICTURE_FIRST = "CLIP_WAITS_FOR_PICTURE"  # its own picture, or the one of the shot it goes straight on from, is not ready
REFUSED = "picture_not_ready"  # the same, as the reason a clip is not queued

_COMES_BY = ("enter", "appear", "cross", "move")


def enabled(settings: Any) -> bool:
    """Only where the pictures are drawn from the approved positions too (stage 5), where the app knows from which positions each was drawn
    (stage 2F), and where the clip is told its shot's own words, which say who comes in later."""
    return bool(settings.rc4_clip_from_approved_enabled and rc4_approved_picture.enabled(settings) and rc4_staging_versions.on(settings)
                and settings.rc3_scene_graph_enabled and settings.rc4_story_in_clips_enabled)


def drawn(frame: dict[str, Any] | None) -> str | None:
    """How the frame's current picture was drawn: ``AS_APPROVED``; ``HELD`` where the last try to draw it so was stopped, or what is
    recorded is of another picture; None for one drawn the older way. A picture whose place nobody planned was asked for by the same
    approved positions, in words alone: only the layout that would show them beforehand is missing. A person approves it as every other, and a
    clip told the older way knew neither who comes in later nor how it ends (every shot of the two stored stories without a plan)."""
    mark = (frame or {}).get("approvedPicture")
    if not isinstance(mark, dict):
        return None
    unplanned = mark.get("status") == rc4_approved_picture.NOT_USED and mark.get("why") == rc4_approved_picture.NO_PLAN
    if mark.get("status") == rc4_approved_picture.NOT_USED and not unplanned:
        return None
    if (unplanned or mark.get("status") == rc4_approved_picture.AS_APPROVED) and mark.get("imageKey") and mark["imageKey"] == (frame or {}).get("imageKey"):
        return rc4_approved_picture.AS_APPROVED
    if unplanned:
        return None  # a picture chosen again since: no try was stopped
    return rc4_approved_picture.HELD


# --- the record of one shot -------------------------------------------------------------------------------------------


def of_shot(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, Any] | None:
    """``{picture, later, stay, others, comesBy, doorNames, ends}`` from the Direction as it is stored; None where the shot has no approved picture.

    ``later``: who is not in the first picture and is seen in the shot, whether Direction says so or staging hides them behind a door;
    ``stay``: those of them who are there when it ends, by both sides, and no door is shut before them then; ``comesBy``: ``{who: door}`` where staging records it; ``ends``: ``[{what, who | door, value}]``, only what is another at the end than
    in the first picture and what Direction and staging were found to say alike."""
    picture = rc4_approved_picture.of_shot(direction_doc, shot_id)
    graph = sg._current_graph_with(direction_doc, shot_id)
    if picture is None or graph is None:
        return None
    scene = sg._scene(graph)
    index = next(k for k, s in enumerate(scene["shots"]) if str(s.get("shot_id")) == shot_id)
    staged = scene["shots"][index]
    states = compared.walked(sg.up_to_shot(graph, index))
    start, end = states[index], states[index + 1]
    later = [*picture["later"], *(w for w in picture["hidden"] if w not in picture["later"])]
    others = sorted(set(start.get("characters") or {}) - set(picture["people"]) - set(later))  # of the scene, and not in this shot
    picture_facts = {f["who"]: f for f in compared.of_shot(direction_doc, shot_id) or [] if f["what"] == compared.IN_PICTURE and f["when"] == compared.START}
    ending = (rc4_direction_positions.of_shot(direction_doc, shot_id) or {}).get(rc4_direction_positions.END) or {}
    here = {str(p.get("who")) for p in ending.get("people") or [] if p.get("here") is True}
    stay = [w for w in later if w in here and _in_sight(w, picture, start, end, sg._openings(scene))]
    return {"picture": picture, "later": later, "stay": stay, "others": others,
            "unseen": [w for w in others if _never_comes(w, staged, w in here and _in_sight(w, picture, start, end, sg._openings(scene)), picture_facts)], "comesBy": _doors_in(staged, later, start, picture["hidden"], sg._openings(scene)),
            "doorNames": rc3_state_review.door_names(graph),
            "ends": _ends(compared.of_shot(direction_doc, shot_id) or [], picture, later, start, end)}


def _never_comes(who: str, staged: dict[str, Any], seen_last: bool, facts: dict[str, dict[str, Any]]) -> bool:
    """Whether nothing of either side has somebody, who is in no list of the picture, come into the shot: staging lets them do nothing that
    brings them there, they are not in sight when it ends, and both say that they are not in the picture."""
    comes = any(str(e.get("actor")) == who and e.get("verb") in (*_COMES_BY, "open") for e in staged.get("events") or [])
    return not comes and not seen_last and facts.get(who, {}).get("status") == compared.AGREE


_OUT_OF_SIGHT = re.compile(
    r"(?:화면|프레임|시야)\s*(?:밖|바깥)|보이지\s*않|안\s*보이|목소리만|소리만|기척|발소리|실루엣|그림자(?!\s*(?:속|진|가\s*진))|혼자|홀로|(?:만|뿐)\s*(?:보이|보인|남)"
    r"|\b(?:off|out\s+of|outside)[- ]?(?:the\s+)?(?:screen|frame|shot|view|sight|camera|picture)\b|\b(?:unseen|alone|offscreen|invisible)\b"
    r"|\b(?:not|no\s+longer)\s+(?:seen|visible|in\s+(?:the\s+)?(?:frame|shot|view|picture|sight))\b|\bonly\b.{0,40}\b(?:heard|voice|visible)\b|\bvoice\s+only\b|\b(?:silhouettes?|footsteps?)\b|(?<!in )(?<!in the )\bshadows?\b", re.I)


def _in_sight(who: str, picture: dict[str, Any], start: dict[str, Any], end: dict[str, Any], openings: dict[str, Any]) -> bool:
    """Whether somebody is there when the shot ends and no shut door can be before them: they stand where somebody of the first picture has
    stood all along, or one gets there from that person by open doors alone; or no door leads there from that person at all (another part of
    the same room) and none beside them is shut. "There" is also said of who is just outside, behind a door that shut again."""
    was, now = start.get("characters") or {}, end.get("characters") or {}
    zone = (now.get(who) or {}).get("zone")
    if not (now.get(who) or {}).get("present") or not zone:
        return False
    reached = {z for p in picture["people"] if (now.get(p) or {}).get("present") and (z := (now.get(p) or {}).get("zone")) and z == (was.get(p) or {}).get("zone")}
    states = end.get("openings") or {}
    ways = [(set((o or {}).get("between") or []), states.get(k) in OPEN_POSITIONS) for k, o in openings.items()]

    def from_them(doors: list[set[str]]) -> set[str]:
        out = set(reached)
        while more := {z for sides in doors if sides & out for z in sides} - out:
            out |= more
        return out

    if zone in from_them([sides for sides, is_open in ways if is_open]):
        return True
    return zone not in from_them([sides for sides, _ in ways]) and not any(zone in sides and not is_open for sides, is_open in ways)


def _doors_in(staged: dict[str, Any], later: list[str], start: dict[str, Any], hidden: list[str], openings: dict[str, Any]) -> dict[str, str]:
    """``{who: the opening they come in by}``, where staging records it: the act names it, or they open it themselves on their way in."""
    out: dict[str, str] = {}
    for who in later:
        opened: str | None = None
        if who in hidden and (behind := ((start.get("characters") or {}).get(who) or {}).get("unseenBehind")) in openings:
            out[who] = str(behind)
            continue
        there = bool(((start.get("characters") or {}).get(who) or {}).get("present"))
        for e in staged.get("events") or []:
            if str(e.get("actor")) != who or e.get(first.AT_CUT) is True:
                continue
            if e.get("verb") == "open" and e.get("target") in openings:
                opened = str(e["target"])
            elif e.get("verb") in _COMES_BY:
                if e.get("target") in openings:
                    out[who] = str(e["target"])
                elif opened and not there:
                    out[who] = opened
                break
    return out


def _ends(facts: list[dict[str, Any]], picture: dict[str, Any], later: list[str], start: dict[str, Any], end: dict[str, Any]) -> list[dict[str, Any]]:
    agreed = {(f["what"], f["who"]) for f in facts if f["when"] == compared.END and f["status"] == compared.AGREE}
    was, now = start.get("characters") or {}, end.get("characters") or {}
    out: list[dict[str, Any]] = []
    for door, state in (end.get("openings") or {}).items():
        if (compared.DOOR, door) in agreed and state and state != picture["doors"].get(str(door)):
            out.append({"what": "door", "door": str(door), "value": str(state)})
    for who in [*picture["people"], *later]:
        a, b = was.get(who) or {}, now.get(who) or {}
        if not b.get("present"):
            if who in picture["people"] and (compared.PRESENT, who) in agreed:
                out.append({"what": "left", "who": who, "value": None})
        elif b.get("posture") and (compared.POSTURE, who) in agreed and b["posture"] != (a.get("posture") if a.get("present") else None):
            if a.get("present") or b["posture"] != "standing":  # somebody who comes in stands: nothing to say again
                out.append({"what": "posture", "who": who, "value": str(b["posture"])})
    return out


# --- on the loaded Direction ------------------------------------------------------------------------------------------


def loaded(direction_doc: dict[str, Any] | None, storyboard_doc: dict[str, Any] | None, said_names: dict[str, str] | None,
           frames: list[dict[str, Any]]) -> dict[str, Any] | None:
    """``rc4_shot_agreement.loaded`` for the clip and the model that writes its instruction, with the approved record of every shot whose
    picture was drawn as approved. The others are read as before."""
    shots = {str(f.get("shotId")) for f in frames if drawn(f) == rc4_approved_picture.AS_APPROVED}
    clips = {k: clip for k in shots if (clip := of_shot(direction_doc, k))}
    made = rc4_shot_agreement.loaded(direction_doc, storyboard_doc, said_names, approved=set(clips))
    if not isinstance(made, dict) or not clips:
        return made
    ends = {k: rc4_clip_story._clean(rc3_step4_words.shot_of(direction_doc, k).get("exit_state")) for k in clips}
    # The last picture is drawn from, and checked against, the words of the last moment: who they do not name may not be in it, nor
    # anybody for sure where they say that somebody is out of sight, only heard, or alone.
    return {**made, KEY: {k: {**clip, "order": [str(w) for w in sg.in_frame_of(made, k) or []],
                              "unseen": [w for w in clip["unseen"] if (name := (said_names or {}).get(w)) and not rc4_clip_story._named(ends[k], [name])],
                              "stay": [w for w in clip["stay"] if not _OUT_OF_SIGHT.search(ends[k]) and (name := (said_names or {}).get(w)) and rc4_clip_story._named(ends[k], [name])]}
                          for k, clip in clips.items()}}


def in_the_last_picture(direction_doc: dict[str, Any] | None, shot_id: str) -> set[str]:
    """Who comes in later and is still there, in sight and named by the approved last moment, when the shot ends. The clip's last picture is drawn with their sheet, so the clip can open on
    its first picture itself and end on that one: asked for with a sheet it was sent both the picture and the sheet as mere references, and
    no last picture (stage 6D, 2026-12-29). Who is gone or
    shut out again by then, or is not surely in it, shows in neither picture for sure, and still needs their sheet."""
    return set((of(direction_doc, shot_id) or {}).get("stay") or [])


def late_sheets(direction_doc: dict[str, Any] | None, sources: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """``{shot_id: [CHAR asset]}``: who comes in during each approved shot and has a drawn sheet."""
    return {k: found for k, clip in ((direction_doc or {}).get(KEY) or {}).items()
            if (found := [a for w in clip["later"] if (sources.get(a := f"CHAR:{w}") or {}).get("imageRef")])}


def never_seen(direction_doc: dict[str, Any] | None, shot_id: str) -> set[str]:
    """Who is of the scene and surely not in this shot (``_never_comes``), nor named by its last moment: behind a wall all the while. Asked for with their sheet, a clip of a still camera no longer opened on its approved picture (a stored story, 2026-12-29)."""
    return set((of(direction_doc, shot_id) or {}).get("unseen") or [])


def seen_early(clip: dict[str, Any] | None, found: dict[str, list[dict[str, str]]]) -> dict[str, list[dict[str, str]]]:
    """Whom a picture must not show yet, for ``rc4_clip_story.hold``: not who stands behind a shut door in it. Its request may name them as
    the words do though it asks for a shut door, a person approved the picture as it is, and drawing it again changes nothing."""
    behind = (clip or {}).get("picture", {}).get("hidden") or []
    return {**found, "people": [p for p in found["people"] if p["id"] not in behind]} if behind else found


def of(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, Any] | None:
    return ((direction_doc or {}).get(KEY) or {}).get(shot_id)


def opened(direction_doc: dict[str, Any]) -> dict[str, Any]:
    """The loaded Direction whose approved shots open on their pictures: what a picture shows as done comes before the cut, so the clip is
    not asked for it again. Who comes in later stays in the shot: the clip tells of them, and that they are not there yet."""
    pictures = direction_doc.get(rc4_approved_picture.KEY)
    if not pictures:
        return direction_doc
    out = rc4_approved_picture.opened({**direction_doc, rc4_approved_picture.KEY: {k: {**p, "later": []} for k, p in pictures.items()}})
    return {**out, rc4_approved_picture.KEY: pictures}


def comes_later(clip: dict[str, Any], found: dict[str, list[dict[str, str]]], english: dict[str, str], said: dict[str, str]) -> dict[str, list[dict[str, str]]]:
    """``rc4_clip_story.later``'s answer with the people the approved record has come in later, in place of those read from the words."""
    out = {**found, "people": [{"id": w, "name": english.get(w) or said.get(w) or w} for w in clip["later"]]}
    waits = [p for p in out.pop(rc4_clip_story.WAITS, []) if p["id"] in clip["picture"]["people"]]
    return {**out, **({rc4_clip_story.WAITS: waits} if waits else {})}


def later_in(direction_doc: dict[str, Any] | None, shot_id: str, found: dict[str, list[dict[str, str]]], english: dict[str, str],
             said: dict[str, str]) -> dict[str, list[dict[str, str]]]:
    """``comes_later`` for a shot with an approved record; ``found`` itself for any other."""
    clip = of(direction_doc, shot_id)
    return comes_later(clip, found, english, said) if clip else found


# --- the clip's text --------------------------------------------------------------------------------------------------


def _begins(name: str) -> str:
    return name[:1].upper() + name[1:]


def _names_door(line: str, name: str) -> bool:
    return line.startswith(f"{_begins(name)} is ") or line.startswith(f"{_begins(name)} (")


_IN_FRAME = re.compile(r"^In frame: (.*)$")


def whose(lines: list[str], clip: dict[str, Any], names: dict[str, str]) -> dict[int, str]:
    """``{line: who}`` for the lines of STAGING that tell of somebody in the frame, each person once. The longest name that begins the line
    is meant ("Min Jun" is not "Min"); of two people called the same, the one staged first has the first line."""
    ours = [*clip["picture"]["people"], *clip["later"]]
    order = {w: i for i, w in enumerate(clip.get("order") or [])}
    called = {w: str(names.get(w) or w) for w in [*ours, *names]}
    out: dict[int, str] = {}
    for i, line in enumerate(lines):
        if not (m := _IN_FRAME.match(line)):
            continue
        fits = [w for w, n in called.items() if n and re.match(re.escape(n) + r"(?=[ ,.]|$)", m[1])]
        longest = max((len(called[w]) for w in fits), default=0)
        fits = [w for w in fits if len(called[w]) == longest and w not in out.values()]
        if fits:
            out[i] = min(fits, key=lambda w: (w not in ours, order.get(w, len(order))))
    return out


def _doors_told(lines: list[str], names: list[str]) -> dict[str, list[int]]:
    """``{door name: its lines about the start}``; more than one line where two doors are called the same."""
    out: dict[str, list[int]] = {}
    for i, line in enumerate(lines):
        if " at the start" in line and (fits := [n for n in names if _names_door(line, n)]):
            out.setdefault(max(fits, key=len), []).append(i)
    return out


_AJAR_NOW = re.compile(re.escape(AJAR_GLOSS) + r"|\bajar\b")


def staging(text: str | None, clip: dict[str, Any], names: dict[str, str]) -> str | None:
    """STAGING with what it cannot say of the approved picture: a door that stands half open and not a narrow gap, and how the shot ends; and
    with the picture's own side and depth where the words of the shot moved somebody a step."""
    if not text:
        return text
    lines = text.split("\n")
    for i, who in whose(lines, clip, names).items():
        if who in clip["picture"]["people"]:
            lines[i] = _as_framed(lines[i], str(names.get(who) or who), clip["picture"]["people"][who])
    text = "\n".join(lines)
    half = [clip["doorNames"][d] for d in clip["picture"]["halfOpen"] if d in clip["doorNames"]]
    glossed = AJAR_GLOSS in text
    if half:
        for name, at in _doors_told(lines, list(clip["doorNames"].values())).items():
            for i in [i for i in at if _state(lines[i]) == "ajar"][:half.count(name)]:
                lines[i] = _AJAR_NOW.sub("half open", lines[i], count=1)
        for i, line in enumerate(lines):
            if line.startswith("Through the narrow gap of ") and (len(half) == len(_ajar(clip)) or any(n.lower() in line.lower() for n in half)):
                lines[i] = line.replace("Through the narrow gap of ", "Through the half open ", 1).replace("half open the ", "half open ", 1)
        if glossed and AJAR_GLOSS not in "\n".join(lines):  # the gloss was on the half open one: the next narrow gap gets it
            for i, line in enumerate(lines):
                if " at the start" in line and re.search(r"\bis ajar\b", line):
                    lines[i] = re.sub(r"\bajar\b", lambda _: AJAR_GLOSS, line, count=1)
                    break
    lines = _once(lines)
    if said := ending(clip, names):
        at = next((i for i, line in enumerate(lines) if line == "Nobody else is in the frame."), len(lines))
        lines.insert(at, said)
    return "\n".join(lines)


def _as_framed(line: str, name: str, p: dict[str, Any]) -> str:
    words, rest = [], line[len(f"In frame: {name}"):].lstrip(" ").removeprefix(", ")
    for own, key in ((sg._SCREEN, "side"), (sg._DEPTH, "depth")):
        told = next((w for w in own.values() if rest.startswith(w)), "")
        rest = rest[len(told):].removeprefix(", ") if told else rest
        words += [w] if (w := own.get(p[key]) or told) else []
    where = ", ".join(words)
    return f"In frame: {name}{f' {where}' if where else ''}{'' if rest in ('', '.') else ', '}{rest}"


def _state(line: str) -> str | None:
    """How a door line says the door is: the last word of it, for the door's look before it may say "closed" too."""
    said = re.findall(r" is (half open|ajar|closed|open)\b", line.split(" at the start")[0].replace(AJAR_GLOSS, "ajar"))
    return said[-1] if said else None


def _once(lines: list[str]) -> list[str]:
    """The place is said once: who is out of the frame, or what lies about, in that very place is not given it again."""
    place = next((line[len("Place: "):].split(";")[0].rstrip(".") for line in lines if line.startswith("Place: ")), "")
    if not place:
        return lines
    return [line.replace(f" ({place})", "") if line.startswith(("Not in frame: ", "Also in the place: ")) else line for line in lines]


def _ajar(clip: dict[str, Any]) -> list[str]:
    return [d for d, s in clip["picture"]["doors"].items() if s == "ajar" and d in clip["doorNames"]]


def ending(clip: dict[str, Any], names: dict[str, str]) -> str | None:
    """One line: what is another at the end than when the clip opens, where both sides agree on it."""
    short = short_door({d: n for d, n in clip["doorNames"].items() if d in clip["picture"]["doors"]})
    said = []
    for e in clip["ends"]:
        who = short.get(e["door"]) or clip["doorNames"].get(e["door"]) if e["what"] == "door" else names.get(e["who"])
        if who:
            said.append(f"{who} {'has left' if e['what'] == 'left' else 'has fallen' if e['value'] == 'fallen' else 'is ' + e['value']}")
    return f"At the end: {'; '.join(said)}." if said else None


def facts(rows: list[dict[str, Any]], direction_doc: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The facts the model that writes the instruction is given (``rc4_clip_story.facts_as_approved``), with the side and depth of everybody
    in the approved picture and the doors that stand half open."""
    out = []
    for row in rows:
        clip = of(direction_doc, str(row.get("shot_id")))
        start = row.get("start_frame")
        if clip and isinstance(start, dict):
            people = clip["picture"]["people"]
            start = {**start, "in_frame": [{**w, "screen": p["side"], "depth": p["depth"]} if (p := people.get(str(w.get("ref")))) else w
                                           for w in start.get("in_frame") or []]}
            row = {**row, "start_frame": start}
        half = clip["picture"]["halfOpen"] if clip else []
        if not half or not isinstance(start, dict):
            out.append(row)
            continue
        everyone = len(half) == len(_ajar(clip or {}))
        doors = [{**d, "position": "half open"} if d.get("position") in ("ajar", AJAR_GLOSS) and (
            everyone or any(_same_door(d, (clip or {})["doorNames"].get(k)) for k in half)) else d for d in start.get("doors") or []]
        out.append({**row, "start_frame": {**start, "doors": doors}})
    return out


def _same_door(row: dict[str, Any], name: str | None) -> bool:
    return bool(name) and name.lower() in {str(row.get(k) or "").lower() for k in ("door", "looks_like")}


# --- before anything is paid ------------------------------------------------------------------------------------------


_SCREEN = {"left": sg._SCREEN["left"], "center": sg._SCREEN["center"], "right": sg._SCREEN["right"]}


def differs(text: str | None, clip: dict[str, Any], names: dict[str, str]) -> list[dict[str, Any]]:
    """``[{code, hold, who | door, approved, told}]``: where the finished text shows another opening than the approved picture. Read from
    the text itself, not from how it was made. One step aside in the frame is recorded and holds nothing."""
    out: list[dict[str, Any]] = []
    if not text:
        return out
    picture, lines = clip["picture"], text.split("\n")
    theirs = whose(lines, clip, names)
    line_of = {who: lines[i] for i, who in theirs.items()}

    def add(code: str, hold: bool, **what: Any) -> None:
        out.append({"code": code, "hold": hold, **what})
    for who, p in picture["people"].items():
        line = line_of.get(who)
        if line is None or rc4_clip_story.NOT_YET in line:
            add("person_missing", True, who=who)
            continue
        rest = line[len(f"In frame: {names.get(who) or who} "):]  # where the line begins: a place's own name may say "in the center" too
        told = next((side for side, words in _SCREEN.items() if rest.startswith(words)), None)
        if p["side"] in _SCREEN and told and told != p["side"]:
            add("one_step_aside" if "center" in (told, p["side"]) else "sides_swapped", "center" not in (told, p["side"]), who=who, approved=p["side"], told=told)
    for who in clip["later"]:
        line = line_of.get(who)
        if line is not None and rc4_clip_story.NOT_YET not in line:
            add("person_too_early", True, who=who)
    for i, line in enumerate(lines):
        if _IN_FRAME.match(line) and (theirs.get(i) not in picture["people"] and theirs.get(i) not in clip["later"]):
            add("person_not_in_it", True, who=None, told=line[len("In frame: "):].split(",")[0])
    told_doors = _doors_told(lines, list(clip["doorNames"].values()))
    for name, at in told_doors.items():
        doors = [d for d in picture["doors"] if clip["doorNames"].get(d) == name]
        want = ["half open" if d in picture["halfOpen"] else picture["doors"][d] for d in doors]
        now = [s for i in at if (s := _state(lines[i]))]
        if doors and all(want) and len(set(want)) == 1 and (other := next((s for s in now if s != want[0]), None)) and len(now) <= len(want):
            add("door_state", True, door=doors[0], approved=want[0], told=other)  # all of that name stand alike
            continue
        if len(want) != len(now) or not all(want):
            continue  # a door of the same name that is not in the record: which of them is meant is not known
        wrong = []  # doors called the same are compared together, whichever line is whose
        for door, state in zip(doors, want, strict=True):
            if state in now:
                now.remove(state)
            else:
                wrong.append((door, state))
        for (door, state), other in zip(wrong, now, strict=True):
            add("door_state", True, door=door, approved=state, told=other)
    return out


def held(found: list[dict[str, Any]]) -> bool:
    return any(f["hold"] for f in found)


def named(found: list[dict[str, Any]], clip: dict[str, Any], names: dict[str, str]) -> list[dict[str, Any]]:
    """The findings with the names a page may show."""
    return [{**f, **({"whoName": names.get(f["who"]) or f["who"]} if f.get("who") else {}),
             **({"doorName": clip["doorNames"].get(f["door"])} if f.get("door") else {})} for f in found]


def message(found: list[dict[str, Any]]) -> str:
    what = "; ".join(dict.fromkeys(f"{f.get('whoName') or f.get('doorName') or f.get('told') or 'the shot'}: {f['code'].replace('_', ' ')}" for f in found if f["hold"]))
    return (f"{HOLD}: the clip's text would open otherwise than its approved picture ({what}). Nothing was rendered or charged. "
            "Check the positions of this shot in Step 4.")


def waits_message(shot_ids: list[str]) -> str:
    return (f"{PICTURE_FIRST}: the picture of {', '.join(shot_ids)} is not ready, and this clip opens on it or goes straight on from it. "
            "Draw or approve that picture, then make the clip. Nothing was rendered or charged.")


def ready(storyboard_doc: dict[str, Any], frames: list[dict[str, Any]], asset_sources: dict[str, Any] | None = None, *,
          doubles_only: frozenset[str] = frozenset(), staged: dict[str, Any] | None = None) -> set[str]:
    """The shots whose picture a clip may open on: approved, drawn from what is approved now, and not one whose last try to draw it as
    approved was stopped."""
    from app.core import rc3_video

    return {str(f.get("shotId")) for f in frames if drawn(f) != rc4_approved_picture.HELD and rc3_video.frame_approved(
        f, storyboard_doc, asset_sources, doubles_only=doubles_only, staged=staged)}


def record(clip: dict[str, Any], found: list[dict[str, Any]], names: dict[str, str], instruction: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """What the clip's document keeps: who comes in later and whence, how it ends, what the guard found, and what the instruction sent
    with it says otherwise (``contradicts``: told on the page, holds nothing)."""
    called = {w: names.get(w) or w for w in clip["later"]}
    return {"schema": SCHEMA, "later": [{"id": w, "name": called[w], "by": clip["doorNames"].get(clip["comesBy"].get(w) or "")} for w in clip["later"]],
            "ending": ending(clip, names), "found": found, "instruction": instruction or []}


def opens_after(plan_doc: dict[str, Any] | None, shot_id: str) -> str | None:
    """The shot this one goes straight on from: what the plan recorded (``goingOn``), so page and server read one answer; without that
    record, the shot before it in the plan."""
    going_on = (plan_doc or {}).get("goingOn")
    if isinstance(going_on, dict):
        return going_on.get(shot_id)
    ids = [j["shot_ids"][0] for j in ((plan_doc or {}).get("plan") or {}).get("jobs") or []]
    at = ids.index(shot_id) if shot_id in ids else 0
    return ids[at - 1] if at else None


def waits_for(plan_doc: dict[str, Any] | None, shot_id: str, ready: set[str]) -> list[str]:
    """The pictures this clip waits for: its own and that of the shot it goes straight on from. Nobody else's holds it."""
    return [s for s in dict.fromkeys([shot_id, opens_after(plan_doc, shot_id)]) if s and s not in ready]


# --- after the clip is made -------------------------------------------------------------------------------------------


def questions(clip: dict[str, Any], names: dict[str, str], beyond: dict[str, Any]) -> list[dict[str, Any]]:
    """Asked beside ``rc4_clip_story.what_must_happen``: whether who comes in later is not there yet, and whence they come where that is
    known and not asked already (``beyond``). Shown to the person; nothing is made again for it."""
    def ask(kind: str, question: str, expect: str, correction: str) -> dict[str, Any]:
        return {"kind": kind, "severity": "soft", "question": question, "expect": expect, "correction": correction,
                "dimension": "story", "impact": "critical"}
    out = []
    for who in clip["later"]:
        name = names.get(who) or who
        out.append(ask("not_there_yet", f"Look at the very first moment of the clip. Is {name}, or any part of them, already to be seen in it?", "no",
                       f"{name} is not to be seen when the clip opens"))
        door = clip["doorNames"].get(clip["comesBy"].get(who) or "")
        if door and who not in beyond:
            out.append(ask("comes_by", f"When {name} first comes into the picture, do they come by {rc4_clip_story._the(door)}?", "yes",
                           f"{name} comes in by {rc4_clip_story._the(door)}"))
    return out


# --- an instruction somebody wrote themselves -------------------------------------------------------------------------


def warnings(direction_doc: dict[str, Any], run: dict[str, Any] | None, frames: list[dict[str, Any]], generation: dict[str, Any],
             plan: dict[str, Any], shot_ids: list[str]) -> dict[str, dict[str, Any] | None]:
    """``{shot_id: {imageKey, found: contradicts(...)}}`` for the shots whose instruction was just edited or put back; None for one that says
    nothing wrong, or whose picture was not drawn as approved. ``imageKey``: of another picture it says nothing."""
    from app.core import rc3_script

    said = rc3_script.entity_names((run or {}).get("storyPack") or {})
    as_drawn = {str(f.get("shotId")): f.get("imageKey") for f in frames if drawn(f) == rc4_approved_picture.AS_APPROVED}
    texts = {j.get("job_id"): str(j.get("provider_prompt") or "") for j in generation.get("jobs") or []}
    out: dict[str, dict[str, Any] | None] = {}
    for job in plan.get("jobs") or []:
        if (shot_id := str(job["shot_ids"][0])) not in shot_ids:
            continue
        clip = of_shot(direction_doc, shot_id) if shot_id in as_drawn else None
        found = contradicts(texts.get(job.get("job_id")), clip, {**said, **sg.names_for_shot(direction_doc, shot_id)}) if clip else []
        out[shot_id] = {"imageKey": as_drawn[shot_id], "found": found} if found else None
    return out


_DOOR_SAID = r"(?:is|stands|stays|remains)\s+(?:(?:wide|half|fully|firmly|already|still|slightly)\s+)?(open|closed|shut|ajar)\b"
_THERE = r"(?:is|stands|sits|lies|kneels|leans|crouches)\b(?!\s+(?:not|never|off|out|outside|no longer|unseen|hidden|heard|absent|about to|nowhere))"
_ACTS = r"(?:walks|runs|steps|turns|reaches|looks|enters)\b(?!\s+(?:not|off|out|away))"


def contradicts(prompt: str | None, clip: dict[str, Any], names: dict[str, str]) -> list[dict[str, Any]]:
    """What a clip instruction a person changed says otherwise than the approved positions. Sure cases only, and only told: their words
    are never written over. Somebody of the scene seen in the shot who is not in it, somebody standing there in the first sentence who only
    comes in later, and a door in a state it has at neither end."""
    out: list[dict[str, Any]] = []
    text = str(prompt or "")
    opening = re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0]

    def seen(who: str, where: str, how: str) -> bool:
        if not names.get(who) or list(names.values()).count(names[who]) > 1:  # two of one name: which of them is meant is not known
            return False
        for longer in sorted({n for n in names.values() if n and names[who] in n and n != names[who]}, key=len, reverse=True):
            where = where.replace(longer, "somebody")  # "Min Jun is" does not say "Jun is"
        return re.search(rf"(?<!\w){re.escape(names[who])}\s+{how}", where) is not None
    out += [{"code": "person_not_in_it", "who": w, "whoName": names[w]} for w in clip["others"] if seen(w, text, f"(?:{_THERE}|{_ACTS})")]
    out += [{"code": "person_too_early", "who": w, "whoName": names[w]} for w in clip["later"] if seen(w, opening, _THERE)]
    ends = {e["door"]: e["value"] for e in clip["ends"] if e["what"] == "door"}
    for door, state in clip["picture"]["doors"].items():
        if not (name := clip["doorNames"].get(door)):
            continue
        for m in re.finditer(rf"(?<!\w){re.escape(name)}\s+{_DOOR_SAID}", text, re.I):
            told = "closed" if m.group(1).lower() in ("closed", "shut") else "open"
            have = {"closed" if s == "closed" else "open" for s in (state, ends.get(door)) if s}
            if told not in have:
                out.append({"code": "door_state", "door": door, "doorName": name, "approved": state, "told": told})
                break
    return out
