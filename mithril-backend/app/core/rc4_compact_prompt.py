"""A short video text for Seedance, in one language and in the order its maker documents (rc4_compact_prompt_enabled).

Research of 2026-12-20 (docs/audit/demo-sabangsin-2026-12-19/riset-seedance): BytePlus recommends no more than 1,000 English
words ("may ignore details" above that), concise text without repetition, the subject, action, place, light, camera, style
and constraints in that order, positive constraints (there is no negative prompt), slow continuous movements, and dialogue as
``Name says: "..."``. Korean is a prompt language of Seedance 2.5/2.6 only. The long text sent so far told the approved
Korean direction word for word and again in English (4,500-8,300 characters), never named the look or size of a door the
picture did not show (the model drew a wooden door four times too wide), moved a door with nobody's hand on it (3-5), and
let a listener laugh with an open mouth over another's line (1-1).

This text is built from the same approved facts: the shot told in English (``providerPrompt``, written from the approved
direction), who is in frame and where, their look, the approved place and its doors with their sizes, and the lines.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

VERSION = "rc4.compact.v1"

# Sentences of the English shot text that this text says once, in its own place (sound, length, dialogue, lettering).
_BOILERPLATE = re.compile(
    r"^(?:Planned shot length|Use the planned|Dialogue is supplied separately|No dialogue or on-screen text|No on-screen text"
    r"|Audio cues|In the separate mix|Sound cues|For the separate mix)\b", re.I)
_SOUND = re.compile(r"^(?:Audio cues(?: for the separate mix)?|In the separate mix|Sound cues|For the separate mix)[:,]?\s*", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"“])")
_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_IN_FRAME = re.compile(r"^In frame: (?P<name>.+?) (?:at (?P<side>screen (?:left|right|centre|center))|in the (?P<mid>cent(?:er|re)))\b",
                       re.M)
_LOOK_HEAD = re.compile(r"^(?P<name>[^:\n]+): (?P<said>.+)$")
# The look words that tell a person apart at a glance, in this order (BytePlus: "2-3 clear and stable static features").
_FEATURES = ("age", "hair colour", "hairstyle", "build")
ADULT_SHOULDERS_M = 0.45
SLOW = "Every movement is smooth and continuous, at a natural speed, and happens once: nothing jerks, repeats or turns back."
ONE_SHOT = "One continuous shot from a single camera, with no cuts."
NO_TEXT = "No captions, subtitles, speech bubbles or any lettering on screen."
KEEP = "Keep every face, hairstyle and outfit, and the drawing style, as the first frame shows them."


@dataclass(frozen=True)
class Person:
    name: str
    side: str | None = None
    features: tuple[str, ...] = ()
    wearing: str = ""
    hidden: str | None = None  # "behind": seen from behind; "face": eyes and nose hidden; "all": no face at all
    mouth_seen: bool = True


@dataclass(frozen=True)
class Line:
    speaker: str
    text: str


@dataclass(frozen=True)
class Parts:
    shot: str
    people: tuple[Person, ...] = ()
    place: str = ""
    beyond: str = ""
    doors: tuple[dict, ...] = ()
    lines: tuple[Line, ...] = ()
    silent: bool = False  # the lines are laid afterwards, over closed mouths
    end_frame: bool = False
    first_frame: bool = True
    sound: str = ""
    extra: tuple[str, ...] = field(default_factory=tuple)


def split_shot(english: str | None) -> tuple[str, str]:
    """The English shot text without what this text says in its own place, and its sound sentence."""
    kept, sound = [], ""
    for s in _SENTENCE.split(str(english or "").strip()):
        s = s.strip()
        if not s:
            continue
        if _SOUND.match(s):
            sound = _SOUND.sub("", s).rstrip(".")
            continue
        if not _BOILERPLATE.match(s):
            kept.append(s)
    return " ".join(kept), sound


def people_from(staging: str | None, look: str | None, unseen: dict[str, dict[str, str]] | None) -> tuple[Person, ...]:
    """Who is in frame, where, and what tells them apart, from the STAGING and LOOK blocks this clip already made."""
    looks: dict[str, tuple[tuple[str, ...], str]] = {}
    current = None
    for raw in str(look or "").splitlines():
        line = raw.strip()
        if line.lower().startswith("wearing ") and current:
            looks[current] = (looks[current][0], line[len("wearing "):].rstrip("."))
            continue
        m = _LOOK_HEAD.match(line)
        if not m:
            continue
        current = m["name"].strip()
        parts = [x.strip() for x in m["said"].split("; ")]
        said = {k: x[len(k) + 1:].strip() for x in parts for k in _FEATURES if x.lower().startswith(k + " ")}
        wearing = next((x[len("wearing "):].rstrip(".") for x in parts if x.lower().startswith("wearing ")), "")
        gender = parts[0] if parts and parts[0] in ("male", "female") else ""
        feats = []
        if said.get("age"):
            feats.append(f"{gender + ', ' if gender else ''}{said['age']}")
        if said.get("hair colour"):
            feats.append(f"{said['hair colour']} hair" + (f", {said['hairstyle']}" if said.get("hairstyle") else ""))
        elif said.get("hairstyle"):
            feats.append(said["hairstyle"])
        if said.get("build"):
            feats.append(said["build"])
        looks[current] = (tuple(feats[:3]), wearing)
    hidden = {}
    for f in (unseen or {}).values():
        hidden[f.get("name")] = "behind" if f.get("behind") else "face" if f.get("mouth") else "all"
    out = []
    for m in _IN_FRAME.finditer(str(staging or "")):
        name = m["name"].strip()
        feats, wearing = looks.get(name, ((), ""))
        how = hidden.get(name)
        side = m["side"] or "centre of the frame"
        out.append(Person(name, side, feats, wearing, how, mouth_seen=how not in ("behind", "all")))
    return tuple(out)


def _door_size(width: float | None, height: float | None) -> str:
    if not width:
        return ""
    n = max(1, round(width / ADULT_SHOULDERS_M))
    across = "as wide as one adult's shoulders" if n == 1 else f"as wide as {n} adults standing shoulder to shoulder"
    tall = ""
    if height:
        tall = (", about as tall as an adult" if height <= 1.9 else ", a little taller than a tall adult" if height <= 2.2
                else ", much taller than an adult")
    return f"about {width:.1f} m wide{f' and {height:.2f} m tall'.replace('.00 ', ' ') if height else ''} ({across}{tall})"


def door_sentence(d: dict) -> str:
    """One door, from the approved place: look, size, hinges and swing, and, when it moves, one hand and one smooth swing."""
    name = d["name"]
    look = d.get("look") or "door"
    size = _door_size(d.get("width"), d.get("height"))
    bits = [f"The {name} is a single {look[:1].lower()}{look[1:]}" if not name.lower().startswith("the ") else
            f"{name} is a single {look[:1].lower()}{look[1:]}"]
    if size:
        bits.append(size)
    if d.get("edge") and d.get("opens"):
        bits.append(f"hinged on its {d['edge']} edge as seen here, opening {d['opens']}")
    text = ", ".join(bits) + "."
    if d.get("only"):
        text += " It is the only door here."
    if d.get("way"):
        moved = d.get("movedBy")
        text += (f" It {d['way']} only while a hand seen in the picture moves it by its handle"
                 f"{f' (it is closed by {moved})' if moved and d['way'] == 'closes' else ''},"
                 " in one smooth, steady swing in one direction, and then it rests.")
    if d.get("gap"):
        text += " A narrow gap stays open to the end."
    return text


def place_words(record: dict | None, camera: dict | None, doors: tuple[dict, ...] | list[dict] = ()) -> tuple[str, str]:
    """The room the camera is in, and the room seen through a door that is not shut, each with its finishes and light."""
    if not record or not camera:
        return "", ""
    rooms = {r.get("roomId"): r for r in record.get("rooms") or []}
    here = str(camera.get("room") or "")

    def said(room_id: str) -> str:
        r = rooms.get(room_id) or {}
        made = str(r.get("finishes") or "").strip().rstrip(".")
        light = str(r.get("light") or "").strip().rstrip(".")
        return f"{r.get('label') or room_id}{f' ({made})' if made else ''}{f'; light: {light}' if light else ''}"

    far = next((r for d in doors if d.get("state") != "closed" for r in d.get("rooms") or [] if r != here and r in rooms), None)
    return (said(here) if here in rooms else ""), (said(far) if far else "")


def _language(text: str) -> str:
    return "Korean" if _HANGUL.search(text) else "English"


def compose(p: Parts) -> str:
    """The short text: the frame, the shot, who, where, doors, the lines and their listeners, sound, and the rules."""
    out = []
    if p.first_frame:
        out.append(f"Start exactly from the first frame{' and end exactly on the last frame' if p.end_frame else ''}. {KEEP}")
    out.append(p.shot.strip())
    if p.people:
        out.append("Characters:")
        for who in p.people:
            parts = [x for x in (", ".join(who.features), f"wearing {who.wearing}" if who.wearing else "") if x]
            line = f"- {who.name}{f' ({who.side})' if who.side else ''}: {'; '.join(parts)}." if parts else f"- {who.name}{f' ({who.side})' if who.side else ''}."
            if who.hidden == "behind":
                line += f" Seen only from behind for the whole clip: the back of {who.name}'s head, shoulders and clothes."
            elif who.hidden == "face":
                line += f" {who.name}'s eyes and nose stay hidden for the whole clip, exactly as the first frame hides them; only the mouth shows."
            elif who.hidden == "all":
                line += f" {who.name}'s face stays hidden for the whole clip, exactly as the first frame hides it."
            out.append(line)
    if p.place:
        out.append(f"Place: {p.place}.{f' Beyond the door: {p.beyond}.' if p.beyond else ''} The walls, floor, furniture and light "
                   "stay exactly as the first frame shows them.")
    out.extend(door_sentence(d) for d in p.doors)
    if p.lines and not p.silent:
        out.append("Dialogue, in this order:")
        seen = [w.name for w in p.people if w.mouth_seen]
        for line in p.lines:
            others = [n for n in seen if n != line.speaker]
            listen = f" While {line.speaker} speaks, {' and '.join(others)} listen{'s' if len(others) == 1 else ''} with lips closed." if others else ""
            out.append(f"- {line.speaker} says in {_language(line.text)}: \"{line.text}\"{listen}")
    else:
        out.append("Nobody speaks in this clip: every mouth stays gently closed.")
    out.extend(x for x in p.extra if x)
    out.append(sound_line(p.sound, bool(p.lines) and not p.silent))
    out.append(f"{SLOW} {ONE_SHOT} {NO_TEXT}")
    return "\n".join(x for x in out if x)


def sound_line(sound: str, lines: bool) -> str:
    base = sound.strip().rstrip(".") if sound else "natural sound effects and ambience of the scene"
    return f"Sound: {base}. No music.{' No speech other than the lines above.' if lines else ' No speech.'}"


def words(text: str) -> int:
    return len(re.findall(r"[A-Za-z]+|[\uac00-\ud7a3]+", text))
