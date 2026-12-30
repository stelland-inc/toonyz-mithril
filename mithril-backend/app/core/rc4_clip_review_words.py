"""The owner's review of clips 3-3, 3-4 and 3-5 (2026-12-20), in the long clip text (``rc4_clip_review_words_enabled``).

1. The door was drawn out of proportion: an opening four times as wide as its leaf (3-3).
2. Doors that are in no plan: two wooden doors in a steel-doored corridor (3-4). The text named the Studio Front Door
   and never said what it looks like or how big it is, and the first picture, taken from its doorway, did not show it.
3. The door swung to and fro before Eunho's foot stopped it (3-5). The approved words have Narin push it shut from
   inside, while the door opens into the corridor, so from inside it is pulled shut: the text said both.
4. A listener's lips moved over the other's line.

Their first paid remake (2026-12-20) showed three more: the video model cut to another angle where the approved ending
could not be seen from the first picture, and in that new angle drew a door, a wall and clothes that are in no approved
picture (3-3, 3-4); and the door of 3-5 shut, opened again and only then met Eunho's shoe, because nothing said when the
shoe comes. ``TAKE`` opens the text with the one camera, and ``held_lines`` give a door somebody stops its timing in
seconds: the foot or hand is in the gap before the door gets there. And 3-7 held three seconds after its line that looked
like a still picture in dead silence: ``QUIET`` closes the text with people who stay alive and a room that is never silent.

With the switch on, the clip text says every door of the shot by its look and its size in metres and against people,
how it hangs and swings as the camera sees it, that it is the only door where it is, and that a door that moves does
so once, one way; that whoever the words have push a door shut from the side it is pulled shut from pulls it, once;
that a camera standing in a doorway has that door's frame around it; and that only the one who speaks moves their lips.
Off: not one character of the clip text changes. Facts come from the approved place and the approved Direction
(``rc4_clip_story.door_facts``, ``rc3_world_model.shot_inputs``); nothing is assumed.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_step4_words, rc4_clip_story, rc4_doorway_words, rc4_end_picture
from app.core import rc3_world_model as wm

VERSION = "rc4.clipreview.v1"
ADULT_SHOULDERS_M = 0.45
HEAD = "DOORS (from the approved place; they keep this look, size and hinge side in every frame, and no other door appears):"
LIPS = ("Lips: only the one who speaks moves their lips, in time with their own words; everyone else in the picture keeps "
        "their lips still while they listen, without speaking or mouthing words.")
TAKE = ("ONE UNBROKEN TAKE: the whole clip is filmed by the camera of the first picture, without a single cut. It never jumps "
        "to another angle, to a closer or wider view, or to the other side of the place. Whatever the words say is seen at the "
        "end is seen from this same camera, which moves only as the approved camera words say, in one smooth, unbroken move; "
        "where they say nothing of a move, it stays where it is and the people's own movement brings the ending into view.")
QUIET = ("In every moment without words, everyone in the picture stays alive, as people do while they wait or listen: "
         "they breathe, blink and shift their weight a little, and nothing else happens beyond what the words above say. "
         "The sound is never dead silence: the place's quiet room tone, and soft breathing when someone is close, go on to "
         "the last frame.")
HELD_SHARE = 0.5  # the share of the clip a stopped door swings for, before the foot or hand is in its gap
# Owner review of clip 1-2 (2026-12-20, ``rc4_backlight_words_enabled``): the approved words have the backlight surge dark
# twice over the boy, whose face is buried in it; the owner reads that as the light covering him. The video model darkened
# and brightened the whole picture instead: a flicker.
BACKLIGHT = ("BACKLIGHT (역광), as the approved words have it: bright light behind a person, shining toward the camera. It shows "
             "only as glare and haze around that person, which hides their face in brightness. Where the words say it surges, "
             "wavers or darkens, only that glare around them swells and fades again. The brightness of the whole picture stays "
             "the same from the first frame to the last: no flicker, no darkening of the picture or of its edges, and no change "
             "of the light anywhere else.")
_BACKLIGHT = re.compile(r"역광|\bback\s*-?\s*l(?:ight|it)", re.I)
_PUSH_SHUT = re.compile(r"밀어\s*(?:서\s*)?닫|\bpush(?:es|ing)?\b[^.]{0,40}\b(?:clos|shut)", re.I)


def size_words(width: float | None, height: float | None) -> str:
    """A door's size in metres and against people: "about 0.9 m wide and 2.05 m tall (as wide as 2 adults ...)"."""
    if not width:
        return ""
    n = max(1, round(width / ADULT_SHOULDERS_M))
    across = "as wide as one adult's shoulders" if n == 1 else f"as wide as {n} adults standing shoulder to shoulder"
    tall = ""
    if height:
        tall = (", about as tall as an adult" if height <= 1.9 else ", a little taller than a tall adult" if height <= 2.2
                else ", much taller than an adult")
    high = f" and {height:.2f}".rstrip("0").rstrip(".") + " m tall" if height else ""
    return f"about {width:.1f} m wide{high} ({across}{tall})"


def door_line(d: dict[str, Any]) -> str:
    """One door of ``rc4_clip_story.door_facts``: look, size, hinges and swing, only door, and one swing when it moves."""
    name, look = str(d["name"]), str(d.get("look") or "door")
    bits = [f"- {name[:1].upper()}{name[1:]}: a single {look[:1].lower()}{look[1:]}"]
    if size := size_words(d.get("width"), d.get("height")):
        bits.append(size)
    if d.get("edge") and d.get("opens"):
        bits.append(f"hinged on its {d['edge']} edge as seen here, opening {d['opens']}")
    text = ", ".join(bits) + "."
    if d.get("width"):
        text += " Its doorway is exactly as wide as its one leaf."
    if d.get("only"):
        text += " It is the only door here."
    if d.get("way"):
        text += f" It {d['way']} once, in one smooth, steady swing in one direction, and then rests: it never swings back or to and fro."
    if d.get("gap"):
        text += " A narrow gap stays open to the end."
    return text


def pull_lines(direction_doc: dict[str, Any] | None, shot_id: str, record: dict[str, Any], doors: list[dict[str, Any]]) -> list[str]:
    """Whoever the approved words have push a door shut from the room it opens away from pulls it shut: pushing there
    would open it wider, and the video model swung it to and fro (3-5, 2026-12-20). From the room it opens into, a push
    is right, and nothing is said."""
    words = rc3_step4_words.shot_of(direction_doc, shot_id)
    inputs = wm.shot_inputs(direction_doc, shot_id, None) or {}
    people = {str(p.get("entityId")): p for p in inputs.get("people") or []}
    rooms = {r["roomId"]: r.get("label") for r in record.get("rooms") or []}
    by_name = {str(o.get("label") or ""): o for o in record.get("openings") or []}
    out = []
    for d in doors:
        o = by_name.get(str(d["name"]))
        if not o or d.get("slides") or d.get("way") != "closes" or not o.get("swingInto"):
            continue
        near = next((r for r in o.get("rooms") or [] if r != o["swingInto"]), None)
        for a in words.get("acting") or []:
            who = people.get(str((a or {}).get("actor_ref")))
            if not who or not _PUSH_SHUT.search(str(a.get("instruction") or "")):
                continue
            zone = wm.resolve_zone(record, who.get("zone"), who.get("zoneLabel")) or {}
            if near and zone.get("room") == near:
                name = who.get("name") or "they"
                out.append(f"- {name} is in {wm._the(str(rooms.get(near) or near))}, the side the {d['name']} is pulled shut "
                           f"from: {name} shuts it by pulling it toward {name} by its handle, in one pull. Where the words "
                           f"say {name} pushes it, they mean this one pull.")
    return out


def held_lines(direction_doc: dict[str, Any] | None, shot_id: str, doors: list[dict[str, Any]],
               clip_sec: float | None) -> list[str]:
    """A door somebody stops, with its timing in seconds: it swings for the first half of the clip, the foot or hand is in
    the gap by then, and the door rests against it to the end. Told it came "at the last moment", the clip shut the door,
    opened it again and only then set the foot in the gap (3-5, 2026-12-20, twice)."""
    if not clip_sec or clip_sec <= 0:
        return []
    stops = rc4_clip_story.who_stops(direction_doc, shot_id)
    inputs = wm.shot_inputs(direction_doc, shot_id, None) or {}
    names = {str(p.get("entityId")): p.get("name") for p in inputs.get("people") or []}
    out = []
    for key, who in stops.items():
        d = next((x for x in doors if x.get("held") and x.get("key") == key), None)
        name = names.get(str(who))
        if not d or not name:
            continue
        t = f"{clip_sec * HELD_SHARE:.1f}".rstrip("0").rstrip(".")
        door = f"the {d['name']}"
        out.append(f"- Timing of {door} over the clip's {clip_sec:g} s: it swings only for the first {t} s, from where the "
                   f"first picture shows it until a gap about as wide as {name}'s shoe is left. {name}'s foot or hand is in "
                   f"that gap by {t} s, before {door} gets there, so its edge meets the side of it, stops, and rests against "
                   f"it to the last frame. The gap never gets narrower than that: {door} never touches its frame, never "
                   f"shuts and never opens again. Where other words say this comes at the last moment, that moment is at "
                   f"{t} s.")
    return out


def camera_in_doorway(record: dict[str, Any], camera: dict[str, Any] | None, doors: list[dict[str, Any]]) -> list[str]:
    """A camera planned in a doorway, from where the doorway is around and behind it: its frame is there all the same,
    one door wide. The first pictures of 3-3 and 3-4 showed no door, and the video model built a wide one (2026-12-20)."""
    if not camera or not all(k in camera for k in ("x", "y", "yaw", "hfov", "room")):
        return []
    named = [d for d in doors if d.get("width")]
    if len(named) != 1:
        return []
    d = named[0]
    o = next((x for x in record.get("openings") or [] if str(x.get("label") or "") == str(d["name"])), None)
    far = next((r for r in (o or {}).get("rooms") or [] if r != camera["room"]), None)
    if not o or not far or camera["room"] not in o.get("rooms", []):
        return []
    # the world model's own test, looking into the room beyond this door with the door as it stands at the start
    looking = {"camera": camera, "placed": {"far": {"name": "far", "room": far}}, "lookingAt": "far", "aspect": 16 / 9,
               "doors": {o["openingId"]: d.get("state") or "open"}}
    if not wm.in_doorway(record, looking):
        return []
    return [f"- The camera stands in the doorway of the {d['name']}: its frame is right around the camera, so at most "
            f"one edge of it shows at a side of the picture, and what lies beyond is seen through that one "
            f"{d['width']:.1f} m opening, never a wider one."]


def opened_by_the_words(shot: dict[str, Any], doors: list[dict[str, Any]]) -> bool:
    """Whether the approved words a clip is sent have a door opened, which staging may not have: a person edits the words. By
    the act itself in any of them, or by an ending in which a door stands open that is shut as the shot begins (or wide open,
    where it is ajar)."""
    told = [shot.get(f) for f in ("entry_state", "exit_state", "camera_movement", "audio_intent")]
    told += [a.get("instruction") for a in shot.get("acting") or [] if isinstance(a, dict)]
    if any(rc4_doorway_words.opened_in(str(t or "")) for t in told):
        return True
    at_first = {d["state"] for d in doors}
    return any(s.state == rc4_doorway_words.OPEN and ("closed" in at_first or "ajar" in at_first and s.width == rc4_doorway_words.WIDE)
               for s in rc4_doorway_words.said_doors(str(shot.get("exit_state") or "")))


def nothing_new_in_view(direction_doc: dict[str, Any] | None, shot_id: str, record: dict[str, Any] | None,
                        camera: dict[str, Any] | None) -> bool:
    """Whether a shot with a door shows nothing of its place that its first picture does not (``rc4_clip_out_of_picture_enabled``):
    the camera's room has a door, no door is opened in the shot, and the camera stays, or comes closer from within the
    doorway (from further off it sees more of the room beyond as it comes). The staged move and the approved camera words must
    both say so, and neither staging nor the words may have a door opened: the words are what the clip is sent, and a person
    can edit them. A staging, place or camera that is not known: False. Known limit (review 2026-12-30): an outdoor room with
    a door counts, though no such shot was tested."""
    doors = rc4_clip_story.door_facts(direction_doc, shot_id, record, camera)
    move, opened = rc4_clip_story.staged_move(direction_doc, shot_id)
    words = rc3_step4_words.shot_of(direction_doc, shot_id)
    ends = rc4_end_picture.camera_ends(words.get("camera_movement"))
    if move not in ("static", "dolly_in") or ends == rc4_end_picture.ELSEWHERE:
        return False
    if opened or any(d["way"] == "opens" for d in doors) or not any((camera or {}).get("room") in d["rooms"] for d in doors):
        return False
    if opened_by_the_words(words, doors):
        return False
    return (move == "static" and ends == rc4_end_picture.STAYS) or bool(camera_in_doorway(record, camera, doors))


def block(direction_doc: dict[str, Any] | None, shot_id: str, record: dict[str, Any] | None,
          camera: dict[str, Any] | None, clip_sec: float | None = None, in_picture_only: bool = False) -> str | None:
    """The DOORS block of a clip text, or None when the shot has no door of the approved place. ``in_picture_only``: a door
    that does not move and whose doorway the camera stands in is behind it, so it is not described (3-4, 2026-12-30: it was
    drawn in the room); that its frame is around the camera is still said."""
    if not record:
        return None
    doors = rc4_clip_story.door_facts(direction_doc, shot_id, record, camera)
    if not doors:
        return None
    around = camera_in_doorway(record, camera, doors)
    behind = in_picture_only and around  # said of the one door here whose width is known
    lines = [door_line(d) for d in doors if not (behind and d.get("width") and not d.get("way") and not d.get("held"))]
    lines += around + pull_lines(direction_doc, shot_id, record, doors)
    lines += held_lines(direction_doc, shot_id, doors, clip_sec)
    return "\n".join([HEAD, *lines])


def backlight(direction_doc: dict[str, Any] | None, shot_id: str) -> str | None:
    """``BACKLIGHT`` for a shot whose approved words (its framing, camera, opening, ending, focus or acting) name a
    backlight; None for any other."""
    shot = rc3_step4_words.shot_of(direction_doc, shot_id)
    said = [shot.get(k) for k in ("composition", "camera_movement", "entry_state", "exit_state", "focus")]
    said += [a.get("instruction") for a in shot.get("acting") or [] if isinstance(a, dict)]
    return BACKLIGHT if any(isinstance(x, str) and _BACKLIGHT.search(x) for x in said) else None
