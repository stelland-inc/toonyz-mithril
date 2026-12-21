"""The last picture of a clip, for a clip whose ending words alone do not bring about (Step 6 story audit, 2026-12-19;
``rc4_end_picture_enabled``, with ``rc4_story_in_clips_enabled`` and first-frame mode).

The video model is sent the picture a clip opens on and told the rest. Told twice, in the approved words, that a door never
shuts because a shoe comes into its gap from outside, it shut the door and put the shoe in front of it. So where somebody
comes in during the shot, or somebody stops a door, the picture the approved ending describes is drawn first, as a change of
the clip's own first picture, is checked, and goes along as the clip's last frame.

Pure: no I/O, no settings, no model call. Nothing here reads a story: only a shot's approved words, its staging and its place.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from app.core import rc3_frame_prompt, rc3_step4_words, rc4_clip_story, rc4_close_look, rc4_object_look

VERSION = "rc4.endpicture.v1"
WRONG = "END_PICTURE_WRONG"
NOT_DRAWN = "END_PICTURE_NOT_DRAWN"
DRAWS = 2  # the first draw and one more, told what was wrong with it
LAST_FRAME_LINE = ("The second picture given is the clip's last frame: end exactly on it. What happens between the two pictures "
                   "comes from the STORY, once and in its order, and passes through nothing that contradicts either picture.")
ONE_THING = ("{names}, which comes into view during the clip, is the very thing of that last frame from the first moment any of it shows: "
             "its back, its edges and its front have the same colours and material. No other one is seen before it.")
# Told only that it is stopped, the door shut to a hand's width first and stood wide again at the end (shot 3-5, 2026-12-20).
NO_FURTHER = "The door that is stopped closes just as far as the second picture shows it, no further at any moment, and stays so."
# The words had the door's lower edge strike the top of the shoe, the close look wanted the shoe beside the edge: the one check
# refused what the other asked for, so eight draws in two runs were all refused (shot 3-5, 2026-12-20).
MEETS = "However the approved words put their meeting (over, under, on top of, at the lower edge), it is drawn like this and no other way"
HELD = ("This shot ends on something that words alone did not bring about in a clip, so its last picture was drawn first, and it "
        "does not show the approved ending ({why}). No clip was rendered. Make the clip again to draw that picture anew.")
FAILED = "The last picture of this clip could not be drawn ({why}). No clip was rendered; make the clip again."


# Whose eyes the camera is reaches into the picture: told the sleeve in words only, the clip drew a bare arm (shot 1-4, 2026-12-20).
REACHING = ("The hand and forearm that have come in from the edge of the picture are {name}'s, who sees this from where the camera is: "
            "no other part of {name} shows. What {name} wears covers that arm as far as it covers an arm, in its own colour: {wears}.")


# Owner review of clips 3-3, 3-4 and 3-8 (2026-12-20, ``rc4_end_picture_long_enabled``): the room held in every clip sent a
# last picture and broke in the three longest clips (11, 13 and 15 s), sent none: some way in, the video model jumped and drew
# the room again from the words (the sink and the window became a plain wall, a door came onto a papered wall). A clip this long
# also gets a last picture, drawn from its first, so the room is held at both ends.
LONG_SEC = 10.0
ROOM_HOLDS = ("The place of the last frame is the place of the first: every wall, window, door and piece of furniture between them "
              "is the same and stays where it is, also while the camera moves.")


# Owner review of clip 3-4 2026-12-20 (``rc4_end_picture_closer_enabled``): an edit of the first picture keeps its framing,
# so where the approved camera moves closer, the check of the last picture found the move missing every time and stopped the
# clip (four draws, $0.32, no clip), while the room in it was right. Such a last picture is drawn as framed, and then cut
# closer around what the camera moves to, as the end of that move frames it.
CLOSER = re.compile(r"다가(?:가|간|갑|갔|온|와|오)|줌\s*인|좁혀|\bpush(?:es|ing)?\s+in\b|\bdolly(?:ing|ies)?\s+in\b|\bzoom(?:s|ing)?\s+in\b"
                    r"|\b(?:moves?|moving|comes?|coming|creeps?|creeping|drifts?|drifting|pushes|pushing)\s+(?:slowly\s+|gently\s+)?(?:in\s+)?closer\b"
                    r"|\bcloses?\s+in\b", re.I)
AWAY = re.compile(r"물러|멀어|줌\s*아웃|빠진다|빠지며|\bpull(?:s|ing)?\s+(?:back|out)\b|\bdolly(?:ing|ies)?\s+(?:out|back)\b"
                  r"|\bzoom(?:s|ing)?\s+out\b|\bmoves?\s+(?:back|away)\b", re.I)
GENTLE = re.compile(r"아주\s*천천히|살짝|조금|약간|미세|\bslightly\b|\ba little\b|\bvery slowly\b|\bbarely\b|\bsubtly\b", re.I)
ZOOM, GENTLE_ZOOM = 1.5, 1.25  # how much closer the end of the move is: the picture's width over the cut's width
ROOM_AROUND = 1.25  # what the camera moves to fills at most 1 / this of the cut, so it is never cut off
LEAST_ZOOM = 1.1  # closer than this is no move a viewer sees: the picture is not cut
HEADROOM = 0.42  # where in the cut, from its top, the middle of what the camera moves to comes to be


def closer(direction_doc: dict[str, Any] | None, shot_id: str) -> str | None:
    """The approved camera words of a shot whose camera moves closer, or None (no such move, or the words also move it away)."""
    words = rc4_clip_story._clean(rc3_step4_words.shot_of(direction_doc, shot_id).get("camera_movement"))
    return words if words and CLOSER.search(words) and not AWAY.search(words) else None


def zoom(words: str) -> float:
    """How much closer the camera ends: a little where the words say it moves only a little or very slowly."""
    return GENTLE_ZOOM if GENTLE.search(words or "") else ZOOM


def cut(box: list[int] | None, width: int, height: int, by: float) -> tuple[int, int, int, int] | None:
    """The part of a ``width`` x ``height`` picture the camera ends on, ``(left, top, right, bottom)`` in pixels, with the
    picture's own shape: ``by`` times closer, around ``box`` (``[ymin, xmin, ymax, xmax]``, 0 to 1000; None: the middle, as a
    camera that moves straight ahead), never so close that what is in ``box`` is cut off, and inside the picture. None when
    that is too little to be a move."""
    cx, cy, fit, aimed = width / 2, height / 2, by, False
    if box:
        y0, x0, y1, x1 = box
        bw, bh = (x1 - x0) / 1000 * width, (y1 - y0) / 1000 * height
        if bw > 0 and bh > 0:
            cx, cy, aimed = (x0 + x1) / 2000 * width, (y0 + y1) / 2000 * height, True
            fit = min(by, width / (bw * ROOM_AROUND), height / (bh * ROOM_AROUND))
    if fit < LEAST_ZOOM:
        return None
    w, h = width / fit, height / fit
    left = min(max(cx - w / 2, 0.0), width - w)
    top = min(max(cy - h * (HEADROOM if aimed else 0.5), 0.0), height - h)
    return round(left), round(top), round(left + w), round(top + h)


def needed(direction_doc: dict[str, Any] | None, shot_id: str, found: dict[str, list[dict[str, str]]],
           hands: list[dict[str, Any]] | None = None, long: bool = False) -> bool:
    """Whether this clip gets a last picture: its approved words say how it ends, and somebody comes in or something is taken
    out during it (the picture it opens on cannot say how that looks), a door is stopped, or a dressed arm reaches in from
    where the camera is (``hands``: ``rc4_clip_story.reaching_in``), or it is long (``long``: see ``LONG_SEC``)."""
    ending = str(rc3_step4_words.shot_of(direction_doc, shot_id).get("exit_state") or "").strip()
    return bool(ending) and bool(long or found["people"] or found["items"] or hands
                                 or rc4_clip_story.stopped_doors(direction_doc, shot_id))


def is_long(duration_sec: Any) -> bool:
    """Whether a clip of this many seconds is long enough to lose its room without a last picture."""
    try:
        return float(duration_sec or 0.0) >= LONG_SEC
    except (TypeError, ValueError):
        return False


def last_frame_line(found: dict[str, list[dict[str, str]]], stopped: bool = False, long: bool = False) -> str:
    """What the clip is told of its last picture, and that what it shows for the first time was that thing all along: the video
    model knew a phone from its last frame only, and took another out of the bag (paid test, 2026-12-19). ``long``: that the
    place is the same at both ends."""
    names = [rc4_clip_story._the(i["name"]) for i in found["items"]]
    said = " and ".join(names)
    return " ".join([LAST_FRAME_LINE, *([ROOM_HOLDS] if long else []), *([NO_FURTHER] if stopped else []),
                     *([ONE_THING.format(names=said[:1].upper() + said[1:])] if names else []), rc4_clip_story.SOLID])


def prompt(direction_doc: dict[str, Any] | None, shot_id: str, *, names: dict[str, str], said: dict[str, str],
           found: dict[str, list[dict[str, str]]], beyond: dict[str, dict[str, str]], doors: list[str],
           look: str | None, wrong: list[str] | None = None, objects: list[str] | None = None,
           hands: list[dict[str, Any]] | None = None) -> str:
    """The request that changes the clip's first picture into its last one. ``wrong``: what the draw before got wrong.
    ``objects``: what is taken out during the shot and has a picture of its own here."""
    shot, clean = rc3_step4_words.shot_of(direction_doc, shot_id), rc4_clip_story._clean
    out = ["The attached picture to edit is the FIRST picture of one film shot. Draw the LAST picture of the same shot, a few "
           "seconds later.",
           "KEEP exactly as in the first picture: the camera, the framing and the lens; every wall, the floor, the light; every door's "
           "frame, the edge it hangs on and the side it opens to; every thing in the room, its place, shape and colour; the drawing style."]
    if clean(shot.get("camera_movement")):
        out.append(f"CAMERA, as approved (where it moves, it has made that move by now, and nothing else about it changes): “{clean(shot['camera_movement'])}”")
    same = rc4_clip_story.called([(said[w], names[w]) for w in names if said.get(w) and said[w] != names[w]])
    out.append("WHAT HAS HAPPENED BY NOW, in the approved words:" + (f" (Names: {'; '.join(same)}.)" if same else ""))
    out += [f"- {names.get(str(a.get('actor_ref'))) or 'Someone'}: “{clean(a['instruction'])}”" for a in shot.get("acting") or []
            if isinstance(a, dict) and clean(a.get("instruction"))]
    out.append(f"THE PICTURE TO DRAW is this last moment, held still: “{clean(shot.get('exit_state'))}”")
    if clean(shot.get("composition")):
        out.append(f"How the approved direction lays the shot out: “{clean(shot['composition'])}”")
    out += [rc4_clip_story.comes_through(p["name"], beyond[p["id"]]) for p in found["people"] if p["id"] in beyond]
    out += [line for line in doors if rc4_clip_story.ONE_WAY not in line and rc4_clip_story.LAST_MOMENT not in line]  # how it moves is nothing a picture shows
    out += [REACHING.format(name=h["name"], wears=h["wears"]) for h in hands or []]
    out += [f"In the picture by now: {name}. It is the very thing of the picture “{rc4_object_look.label(name)}”: the same shape, "
            "colours and material, at its natural size." for name in objects or []]
    out += [f"It must be so, whatever else is drawn: {m}. {MEETS}." for m in must_be(direction_doc, shot_id, doors)]
    out.append(rc4_clip_story.SOLID)
    if look:
        out.append(f"{look}\nOnly the part of a person that this framing holds is drawn.")
    if wrong:
        out.append("THE LAST TRY WAS WRONG. Put this right: " + "; ".join(wrong) + ".")
    out.append("Nothing else has changed. One single picture: no second panel, no arrow, no lettering. " + rc3_frame_prompt.NO_EFFECT_MARKS)
    return "\n".join(out)


def must_be(direction_doc: dict[str, Any] | None, shot_id: str, doors: list[str]) -> list[str]:
    """What must be so of a door somebody stops: how its edge and what stops it meet (the request and the close look)."""
    return rc4_close_look.stopped(doors, bool(rc4_clip_story.stopped_doors(direction_doc, shot_id)))


def questions(direction_doc: dict[str, Any] | None, shot_id: str, found: dict[str, list[dict[str, str]]],
              beyond: dict[str, dict[str, str]], doors: list[str], objects: list[str] | None = None,
              hands: list[dict[str, Any]] | None = None, close: bool = False) -> list[dict[str, Any]]:
    """What the drawn picture is asked, beside the first picture: each answer that is not the expected one sends it back.
    ``close``: the picture is looked at from close by next, which puts right how a door and what stops it touch. A picture
    that was right but for a covered corner was drawn anew from nothing, and worse (shot 3-5, 2026-12-20)."""
    def ask(kind: str, question: str, expect: str, correction: str) -> dict[str, Any]:
        return {"kind": kind, "severity": "hard", "question": question, "expect": expect, "correction": correction}

    the, clean = rc4_clip_story._the, rc4_clip_story._clean
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    ending, moves = clean(shot.get("exit_state")), clean(shot.get("camera_movement"))
    meets = "".join(f" {MEETS}: {m}. A picture with that is a yes, also when only the tip of it touches or the gap is wide."
                    for m in must_be(direction_doc, shot_id, doors))
    leaf = ""
    if close and meets:
        leaf = "".join(f" It must also be so: {s}." for line in doors if rc4_clip_story.NEVER_SHUT in line and (s := rc4_clip_story.slants(line)))
        meets = (f"{leaf} How closely a door and what stops it touch is looked at later: what stops it may cover a little of its corner, reach a "
                 "little under it or stand a little away from it. That alone is never a no.")
    out = [ask("end_ending", f"Does the checked picture show this moment, as far as its framing can show it: “{ending}”?{meets}", "yes",
               f"show the approved last moment.{leaf}".rstrip(".") if leaf else "show the approved last moment"),
           ask("end_place", f"Compare it with the image “{rc4_clip_story.FIRST_PICTURE}”. Is it the same place from the same camera: the same "
               "walls, floor, light and things, and each door in the same frame, hanging on the same edge? (A door may stand more or less open.)"
               + (f" The camera has made its approved move by now, and what that changes of the view is right: “{moves}”" if moves else ""),
               "yes", "keep the place and the camera of the first picture")]
    for p in found["people"]:
        if p["id"] in beyond:
            door = the(beyond[p["id"]]["door"])
            out.append(ask("end_side", f"Does {p['name']}, or the part of them that shows, reach in from the other side of {door}, through its "
                           "opening, rather than stand on the camera's side in front of it?", "yes",
                           f"{p['name']} reaches in from beyond {door}, through its opening, never in front of it"))
    for h in hands or []:
        out.append(ask("end_sleeve", f"Look at the arm that reaches in from the edge of the checked picture. Does it wear what {h['name']} wears, in "
                       f"the same colour, as far down the arm as those clothes go ({h['wears']})? (Yes too where they leave that part of the "
                       "arm bare, or where only a hand shows.)", "yes", f"the arm that reaches in wears what {h['name']} wears: {h['wears']}"))
    for name in objects or []:
        label = rc4_object_look.label(name)
        out.append(ask("end_object", f"Look at {the(name)} in the checked picture and at the image “{label}”. Is it the same thing, with the same "
                       "main colour and the same kind of shape? (unsure if it is too small or turned away to tell)", "yes",
                       f"{the(name)} has the shape and the colours of its own picture"))
    for line in doors:
        if rc4_clip_story.NEVER_SHUT in line:
            door = the(line.split(":")[0])
            out.append(ask("end_shut", f"Is {door} fully shut in its frame, with no gap?", "no", f"{door} is not shut: what stops it keeps a gap open"))
    return [{"id": f"q{i + 1}", **q} for i, q in enumerate(out)]



def digest(first_picture: str, text: str, references: list[str]) -> str:
    """What a drawn last picture was made from: a later render uses it again only while this is the same."""
    return hashlib.sha256(json.dumps([VERSION, first_picture, text, references], ensure_ascii=False).encode()).hexdigest()


def usable(record: dict[str, Any] | None, made_from: str) -> bool:
    """Whether a clip's earlier last picture can be sent again: made from the same things, and found right."""
    return bool(record and record.get("imageUrl") and record.get("madeFrom") == made_from and not record.get("wrong"))
