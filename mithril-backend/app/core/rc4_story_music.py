"""The music follows the story (Step 6 story audit, 2026-12-19, part 3; ``rc4_story_music_enabled``).

Until now a scene's music came from the face of the person most often in it ("calm" under the climax), and every scene
began another piece, though one moment often runs over several scenes. Here the music is read from what the person
approved in Step 4: each scene's tension (``reading.scenes[].tension``) and each shot's own sound note (``audio_intent``).

- One piece runs for as long as the story stays at one place and time (``rc4_clip_joins.going_on``), and changes inside
  where the notes or the tension change. The provider is given those parts with their exact lengths.
- Where a note says the music or the background stops, it is silent: over the shot when the note opens on it, at the
  shot's end when the note closes on it. The ambience stops too when the note says the whole background does. The silence
  is made in the mix, not asked of the music model.
- No model reads or rewords the notes. Their sound words are looked up in ``_WORDS`` (Korean and English): the provider
  reads its styles in English. A note with none of these words leaves the tension alone to speak.

Pure: no I/O, no settings, no model call.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.core import rc4_clip_joins

VERSION = "rc4.music.v1"
MODEL = "music_v2_5"  # ``composition_plan.chunks`` (music_v1 takes another shape, and is removed on 2027-01-31)

# The provider's limits for one plan (elevenlabs.io/docs, read 2026-12-19).
MIN_PART_SEC, MAX_PART_SEC, MAX_PARTS, MAX_PIECE_SEC = 3.0, 120.0, 30, 600.0
END_SILENCE_SEC = 0.6  # a shot whose sound is cut off at its end
HARD_FADE_SEC = 0.15  # where the music is cut off or comes back, against 1 s elsewhere
MAX_MOODS = 5
TAIL_SEC = 5.0  # played past the end of what is needed: a track comes to its own close, and that was heard 4 s too early

ALWAYS = ("instrumental underscore for an animated drama", "one continuous piece with one recurring theme",
          "sparse, low in the mix, leaves room for spoken dialogue")
GOES_ON = ("the same theme goes on at the same strength", "steady, the piece is not over")
NO_END = ("ending", "final cadence", "fade out")
NEVER = ("vocals", "choir", "lyrics", "spoken words", "sound effects")
# Per clip (2026-12-21): the first episode's music stayed the same from start to end.
ALWAYS_CLIP = ("instrumental score for an animated drama", "one recurring theme, varied to follow the picture",
               "clear dynamics that rise and fall with the story")
FLAT = ("monotonous", "unchanging loop", "the same level throughout")
TENSION = {1: ("Calm", "at rest, no tension"), 2: ("Light", "light, little tension"),
           3: ("Rising", "tension begins to rise"), 4: ("High tension", "high tension, driving pulse"),
           5: ("Peak", "the peak of the tension, gripping")}

_SOUND, _MOOD = "sound", "mood"
_WORDS: tuple[tuple[str, str, re.Pattern[str]], ...] = tuple((kind, style, re.compile(words, re.I)) for kind, style, words in (
    (_SOUND, "soft strings", r"현악|바이올린|첼로|\bstrings?\b(?! of\b)|\bviolins?\b|\bcellos?\b"),
    (_SOUND, "solo piano", r"피아노|\bpiano\b"),
    (_SOUND, "music box", r"오르골|\bmusic box\b"),
    (_SOUND, "percussion", r"타악|드럼|북소리|\bpercussion\b|\bdrum(?:s|beats?)?\b(?! (?:on|against|his|her|their|the)\b)"),
    (_SOUND, "very low sustained drone", r"저음|\bdrone\b|\blow(?:-pitched)? (?:rumble|hum|bass|notes?|tones?)\b|\b(?:sub-?)?bass\b"),
    (_SOUND, "almost silent, very few notes", r"정적에 가까|고요|적막|\b(?:near(?:ly)?|almost|close to)[- ](?:(?:total|complete) )?silen\w*|\bhush(?:ed)?\b|\bstillness\b"),
    (_MOOD, "dreamy", r"몽환|꿈결|아련|\bdream(?:y|-?like)\b|\bethereal\b|\bwistful\b"),
    (_MOOD, "gentle", r"잔잔|평온|평화로|\bgentl[ey]\b|\bpeaceful\b|\bserene\b|\btranquil\b|\bcalm\b(?= (?:\w+ )?(?:music|melody|piano|strings|tune|score|theme|mood|atmosphere|air|rhythm)\b)"),
    (_MOOD, "warm", r"따스|따뜻|포근|\bwarm(?:th|ly)?\b"),
    (_MOOD, "lively and light-footed", r"경쾌|발랄|활기|\blively\b|\bupbeat\b|\bbouncy\b|\bcheerful(?:ly)?\b|\blight-?hearted(?:ly)?\b|\bbrisk(?:ly)?\b"),
    (_MOOD, "busy everyday rhythm", r"분주|\bbustl(?:e|ing)\b|\bbusy\b"),
    (_MOOD, "urgent", r"다급|급박|긴박|\burgent(?:ly)?\b|\burgency\b|\bfrantic(?:ally)?\b|\bhurried(?:ly)?\b"),
    (_MOOD, "tense", r"긴장|팽팽|\btens(?:e|ion|ely)\b|\bsuspense\w*|\btaut\b"),
    (_MOOD, "cold and uneasy", r"서늘|싸늘|오싹|스산|섬뜩|\bchill(?:y|ing)\b|\beerie\b|\buneas[ey]\b|\bunsettling\b|\bcreepy\b"),
    (_MOOD, "ominous", r"불길|공포|두려|\bominous\b|\bdread\b|\bterror\b|\bfear(?:ful)?\b|\bforeboding\b|\bsinister\b|\bhorror\b"),
    (_MOOD, "mysterious", r"신비|수수께끼|\bmyster(?:y|ious)\b|\bmystical\b|\benigmatic\b"),
    (_MOOD, "fluttering, romantic", r"설렘|설레|로맨틱|\bromantic\b|\bheart[- ]?flutter\w*|\bflutter(?:ing)? (?:of )?(?:(?:a|the|her|his) )?(?:heart|excitement|anticipation|love)\b"),
    (_MOOD, "sorrowful", r"슬픔|슬프|슬픈|애잔|쓸쓸|애틋|\bsad(?:ness)?\b|\bmournful\b|\bmelanchol\w*|\bsorrow\w*|\blonely\b|\bloneliness\b|\bplaintive\b|\bpoignant\b"),
    (_MOOD, "comic and playful", r"코믹|익살|우스꽝|\bcomic(?:al)?\b|\bcomedic\b|\bplayful(?:ly)?\b|\bwhimsical\b"),
    (_MOOD, "grand and uplifting", r"웅장|장엄|벅찬|벅차|\btriumphant\b|\bmajestic\b|\bepic\b|\bgrand\b(?! piano)|\bsoaring\b|\buplifting\b"),
    (_MOOD, "spine-tingling", r"전율|\bthrill\w*|\bspine-?(?:tingling|chilling)\b|\bgoose ?bumps\b|\bshivers? down\b"),
))

# Owner review of the first exported episode (2026-12-21, ``rc4_music_per_clip_enabled``): the music was flat, as it
# heard only each scene's one tension and a few words. Per clip it also hears these, from the shot's sound note, its
# beat and its purpose, so it can turn with each shot.
_CLIP_WORDS: tuple[tuple[str, str, re.Pattern[str]], ...] = tuple((kind, style, re.compile(words, re.I)) for kind, style, words in (
    (_SOUND, "builds slowly", r"고조|점점\s*(?:커|높아|거세)|차오르|\bbuild(?:s|ing)?(?: up| slowly)?\b|\bswell(?:s|ing)?\b|\bcrescendo\b"),
    (_SOUND, "a sudden sharp accent", r"쿵|쾅|철컥|확\s*(?:끌어|당기|밀|잡)|\bslam\w*|\bthud\w*|\bjolt\w*|\bcrash\w*"),
    (_SOUND, "a soft heartbeat pulse", r"심장|두근|고동|\bheart ?beats?\b|\bpulse\b"),
    (_MOOD, "intimate and hushed", r"속삭|귓가|\bwhisper\w*|\bintimate\b"),
    (_MOOD, "shocked, breath held", r"경악|충격|굳(?:는|어|은|었)|얼어붙|숨을\s*(?:죽|삼키|멈|헉)|소름|\bshock\w*|\bstunned\b|\bfroze(?:n)?\b|\bgasp\w*"),
    (_MOOD, "angry and sharp", r"격앙|분노|화를|화난|따지|\bangr(?:y|ily)\b|\banger\b|\bfurious\b|\boutrage\w*"),
    (_MOOD, "resolute and firm", r"단호|결연|\bresolute\w*|\bfirm(?:ly)?\b|\bdetermined\b"),
    (_MOOD, "menacing", r"위협|위험|경고|\bthreat\w*|\bmenac\w*|\bdanger\w*|\bwarning\b"),
    (_MOOD, "nostalgic", r"그리움|그립|추억|어린\s*시절|\bnostalg\w*|\bchildhood\b"),
    (_MOOD, "bewildered", r"당황|혼란|어리둥절|더듬|\bconfus\w*|\bbewilder\w*|\bpuzzled\b"),
))

# Words that only sound like a stop ("without a break").
_UNBROKEN = re.compile(r"끊김\s*없이|끊임\s*없이|쉴\s*새\s*없이|\bnon-?stop\b|\bwithout (?:a )?(?:break|pause|stopping)\b", re.I)
# What a note says goes away: only what it says after that is still heard.
_ENDS = re.compile(
    r"(?:끊|멈추|멈춘|멈췄|멎|사라지|사라진|사라져|빠져|빠진|빠지|잦아들|잦아든|풀리|풀린|가라앉|걷히|없이|없는|없다|없어)[가-힣]*|"
    r"\b(?:stops?|stopped|cuts? (?:out|off)|drops? (?:out|away)|fades? (?:out|away)|dies|falls silent|is gone|is cut(?: off| short)?|goes (?:silent|quiet)|"
    r"ceases?|vanish(?:es)?|disappears?|subsides?|recedes?|halts?|dissolves?|(?<=tension )(?:eases|lifts|breaks|loosens|melts|releases))\b", re.I)
# English says what is not heard before it names it: "soft piano without percussion", "no strings", "is no longer tense".
_NOT_HEARD = re.compile(r"\b(?:without|with no|no more|no|not|nor|neither|never)\b(?! (?:longer|only)\b)[^.!?,;]*", re.I)
_NO_LONGER = re.compile(r"[^.!?,;]*\bno longer\b[^.!?,;]*", re.I)
_CLAUSE = re.compile(r"[.!?,;]|(?<=[고며]) |(?<=다가) |(?<=뒤) |(?<=직후) |(?<=가운데) |\b(?:and|then|while|as|but)\b")
# The music itself, or all sound, stops (a voice, a footstep or an alarm that stops says nothing of the music).
_MUSIC = (r"배경\s*(?:음악?|소리)|음악|선율|멜로디|반주|배경의\s*[가-힣]*\s*리듬|리듬|모든\s*(?:소리|소음|음향)|"
          r"\b(?:music|score|underscore|melody|rhythm|background (?:sounds?|noises?)|all (?:the |other )?(?:sounds?|noises?)|every(?:thing| (?:other )?sound))\b")
# Only its particle and words for how it stops may stand between the two: in "only music, and no lines" or "the music
# plays as the footsteps stop" something else ends.
_HOW = (r"(?:이|가|은|는|도|을|를)?\s*(?:(?:뚝|툭|갑자기|돌연|완전히|모두|전부|점점|서서히|천천히|일제히|일순간|일순|순간|순식간에|한순간에|단번에|잠시)\s*)*"
        r"(?:(?:is|has|suddenly|abruptly|completely|entirely|slowly|gradually|momentarily|briefly|instantly|all|then|also)\s+)*")
_STOP_WORDS = (r"(?:끊|멈추|멈춘|멈췄|멎|사라|빠져|빠진|빠지|없이|없는|없다|\bstops?\b|\bstopped\b|\bcuts? (?:out|off)\b|"
    r"\bdrops? (?:out|away)\b|\bfalls? silent\b|\b(?:is )?gone\b|\bgo(?:es)? (?:silent|quiet)\b|\bfalls? away\b|\bceases?\b|\bhalts?\b|"
    r"\bvanish(?:es)?\b|\bdisappears?\b|\bis cut(?: off| short| out)?\b)[가-힣]*|"
    r"완전한\s*(?:정적|침묵)|무음|\b(?:no (?:background )?music|without (?:any )?(?:background )?music|(?:complete|dead|total|utter|absolute) silence)\b")
_STOPS = re.compile(rf"(?:{_MUSIC}){_HOW}{_STOP_WORDS}", re.I)
# Per clip (2026-12-21): "배경 음악이 전혀 없는" (no background music at all) is a stop too; 3-7's music was not stopped.
_HOW_CLIP = _HOW.replace("(?:뚝|", "(?:전혀|하나도|일절|아예|뚝|", 1)
_STOPS_CLIP = re.compile(rf"(?:{_MUSIC}){_HOW_CLIP}{_STOP_WORDS}", re.I)
# ... and not the music alone.
_ALL_SOUND = re.compile(r"배경\s*(?:음(?!악)|소리)|모든\s*(?:소리|소음|음향)|정적|침묵|무음|\bsilence\b|\bbackground (?:sound|noise)|\b(?:all|every)", re.I)
_STARTS = re.compile(rf"(?:{_MUSIC})[^.!?,]{{0,20}}?(?:시작|깔|흐르|흐른|들어오|이어|\bbegins?\b|\bstarts?\b|\bplays?\b|\benters?\b|\breturns?\b|\bcomes? (?:back )?in\b|\bresumes?\b|\bfades? in\b)", re.I)


def _clean(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _heard(note: str) -> str:
    """The note without what it says goes away."""
    kept = []
    for clause in _CLAUSE.split(_NOT_HEARD.sub(" ", _NO_LONGER.sub(" ", _UNBROKEN.sub(" ", note)))):
        ends = list(_ENDS.finditer(clause or ""))
        kept.append(clause[ends[-1].end():] if ends else clause or "")
    return " . ".join(kept)


def _styles(text: str, kinds: tuple[str, ...], clip: bool = False) -> list[str]:
    """The styles whose words are in the text, in the order it says them (``clip``: the per-clip words too)."""
    found = [(m.start(), style) for kind, style, words in (*_WORDS, *(_CLIP_WORDS if clip else ()))
             if kind in kinds and (m := words.search(text))]
    return [style for _, style in sorted(found)]


def moods(note: str, effect: str = "", purpose: str = "", clip: bool = False) -> list[str]:
    """A shot's styles: what its sound note says is heard, then what the viewer should feel (its last two words for it:
    such a line usually says what the feeling turns from first). ``clip``: the per-clip words too, and the last two of the
    shot's purpose."""
    styles = _styles(_heard(note), (_SOUND, _MOOD), clip) + _styles(_clean(effect), (_MOOD,), clip)[-2:]
    if clip:
        styles += _styles(_clean(purpose), (_MOOD,), clip)[-2:]
    return list(dict.fromkeys(styles))[:MAX_MOODS]


def silence(note: str, clip: bool = False) -> tuple[str, bool] | None:
    """Where the note says the music stops, and whether the whole background stops with it: ``("shot", ...)``, over the
    shot; ``("end", ...)``, cut off as it ends; None: the music plays."""
    text = _UNBROKEN.sub(" ", note)
    stops = list((_STOPS_CLIP if clip else _STOPS).finditer(text))
    if not stops:
        return None
    after = text[stops[-1].end():]
    if _STARTS.search(after) or _styles(_heard(after), (_SOUND,)):
        return None  # something else is heard in its place
    return ("shot" if stops[-1].start() < len(text) / 2 else "end", bool(_ALL_SOUND.search(stops[-1].group())))


def notes(direction_doc: dict[str, Any] | None, clip: bool = False) -> dict[str, dict[str, Any]]:
    """``{shot: {scene, tension, moods, silence}}`` from the approved Direction; {} when it does not say how tense its
    scenes are (an older Direction keeps the music it had). ``clip``: each shot read with the per-clip words."""
    doc = direction_doc or {}
    reading = doc.get("reading") if isinstance(doc.get("reading"), dict) else {}
    tension = {s.get("scene_id"): s["tension"] for s in reading.get("scenes") or [] if isinstance(s, dict)
               and isinstance(s.get("tension"), int) and not isinstance(s["tension"], bool) and s["tension"] in TENSION}
    shots = [s for s in (doc.get("direction") or {}).get("shots") or [] if isinstance(s, dict) and s.get("shot_id")]
    if not shots or any(s.get("scene_id") not in tension for s in shots):
        return {}
    effects = {m.get("beat_id"): _clean(m.get("effect")) for m in reading.get("must_land") or [] if isinstance(m, dict)}
    out: dict[str, dict[str, Any]] = {}
    scene, last = None, []
    for shot in shots:
        note = _clean(shot.get("audio_intent"))
        felt = " / ".join(effects[b] for b in shot.get("primary_beat_ids") or [] if effects.get(b))
        said = moods(note, felt, _clean(shot.get("purpose")), clip) if clip else moods(note, felt)
        if shot["scene_id"] != scene:
            scene, last = shot["scene_id"], []
        last = said or last  # a note about noises only: the scene's music goes on as it was
        out[shot["shot_id"]] = {"scene": scene, "tension": tension[scene], "moods": last,
                                "silence": silence(note, clip) if clip else silence(note)}
    return out


def _runs_on(direction_doc: dict[str, Any], script: dict[str, Any] | None, overrides: dict[str, Any] | None,
             said: dict[str, dict[str, Any]]) -> set[tuple[str, str]]:
    """The pairs of scenes where the second goes straight on from the first."""
    return {(said[before]["scene"], said[shot]["scene"])
            for shot, before in rc4_clip_joins.going_on(direction_doc, script, overrides).items()
            if said[before]["scene"] != said[shot]["scene"]}


def _merge_short(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """No part shorter than the provider makes, and no more parts than it takes: the shortest joins the part before it
    (the first one, the part after), and the longer of the two says how it sounds."""
    parts = [dict(p) for p in parts]
    def asked() -> int:  # what ``composition`` will ask for: a long part is cut, and the last may be up to 1 s longer
        return sum(math.ceil((p["length"] + 1) / MAX_PART_SEC) for p in parts)

    while len(parts) > 1:
        at = min(range(len(parts)), key=lambda i: parts[i]["length"])
        if parts[at]["length"] >= MIN_PART_SEC and asked() <= MAX_PARTS:
            break
        a = max(at - 1, 0)
        first, second = parts[a], parts[a + 1]
        keep = first if first["length"] >= second["length"] else second
        parts[a:a + 2] = [{**keep, "start": first["start"], "length": first["length"] + second["length"]}]
    return parts


def silences(said: dict[str, dict[str, Any]], shot_ids: list[str], durations: list[float]) -> list[dict[str, Any]]:
    """``[{shot, start, end, all}]``: where the cut is silent, in its seconds. ``all``: the ambience too."""
    out, t = [], 0.0
    for index, (shot_id, length) in enumerate(zip(shot_ids, durations, strict=True)):
        where, everything = (said.get(shot_id) or {}).get("silence") or (None, False)
        # A clip split in two is one shot: its silence at the end is at the end of the last of them.
        split = index + 1 < len(shot_ids) and shot_ids[index + 1] == shot_id
        if where == "shot" or (where == "end" and not split):
            start = t if where == "shot" else t + length - min(END_SILENCE_SEC, length / 2)
            out.append({"shot": shot_id, "start": start, "end": t + length, "all": everything})
        t += length
    return out


def heard(start: float, length: float, silent: list[dict[str, Any]]) -> list[tuple[float, float]]:
    """A sound's span without the silences."""
    at, end, out = start, start + length, []
    for gap in silent:
        if gap["end"] <= at or gap["start"] >= end:
            continue
        if gap["start"] - at > 1e-6:
            out.append((at, gap["start"]))
        at = max(at, gap["end"])
    if end - at > 1e-6:
        out.append((at, end))
    return out


def pieces(direction_doc: dict[str, Any] | None, script: dict[str, Any] | None, overrides: dict[str, Any] | None,
           shot_ids: list[str], durations: list[float], *, whole: bool = False, clip: bool = False) -> list[dict[str, Any]] | None:
    """The music of a cut whose clips are ``shot_ids``, each on screen for its seconds: ``[{start, length, parts: [{start,
    length, tension, moods}]}]``, times from the start of the cut (a part's from its piece's). None when the Direction
    has no tensions. ``whole``: one piece over the whole cut (a track made by hand). ``clip``: every shot is a part of its
    own, read with the per-clip words (a clip split in two stays one part)."""
    doc = direction_doc or {}
    said = notes(doc, clip) if clip else notes(doc)
    if not said:
        return None
    on = _runs_on(doc, script, overrides, said)
    out: list[dict[str, Any]] = []
    scene: str | None = None  # of the clip before; None after a clip outside the plan
    t = 0.0
    for shot_id, length in zip(shot_ids, durations, strict=True):
        shot = said.get(shot_id)
        if shot is None:
            if whole and out:  # the part before it goes on under it
                out[-1]["length"] += length
                out[-1]["parts"][-1]["length"] += length
            scene = None
            t += length
            continue
        goes_on = bool(out) and (whole or (
            scene is not None and (shot["scene"] == scene or (scene, shot["scene"]) in on)
            and out[-1]["length"] + length <= MAX_PIECE_SEC))
        if not goes_on:
            start = 0.0 if whole else t
            out.append({"start": start, "length": t - start, "parts": []})
        piece, scene = out[-1], shot["scene"]
        part, parts = {"tension": shot["tension"], "moods": shot["moods"]}, piece["parts"]
        if clip:
            part["shot"] = shot_id
        if parts and {k: parts[-1].get(k) for k in part} == part:
            parts[-1]["length"] += length
        else:
            at = piece["length"] if parts else 0.0
            parts.append({"start": at, "length": piece["length"] - at + length, **part})
        piece["length"] += length
        t += length
    for piece in out:
        piece["parts"] = _merge_short(piece["parts"])
    return out


def spans(piece: dict[str, Any], silent: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The piece as it is laid: each stretch that is heard, from where in the file it plays, and how long it fades
    (None: the mix's own second, where no silence meets it)."""
    edges = {t for gap in silent for t in (gap["start"], gap["end"])}
    return [{"start": round(a, 3), "length": round(b - a, 3), "from": round(a - piece["start"], 3),
             "fade": HARD_FADE_SEC if edges & {a, b} else None}
            for a, b in heard(piece["start"], piece["length"], silent)]


def _change(before: int | None, now: int) -> str:
    if before is None:
        return "opens the piece"
    return "the same theme grows more intense" if now > before else "the same theme eases" if now < before else "the same theme goes on"


def _turn(before: dict[str, Any] | None, now: dict[str, Any]) -> str:
    """Per clip: how a part comes in after the one before it."""
    if before is None:
        return "opens the piece"
    if now["tension"] != before["tension"]:
        return "the theme grows more intense" if now["tension"] > before["tension"] else "the theme eases back"
    return "a new shot: the music turns with it" if now["moods"] != before["moods"] else "a new shot: the same feeling, a new phrase"


def composition(piece: dict[str, Any], length_sec: float | None = None, clip: bool = False) -> dict[str, Any]:
    """The provider's ``composition_plan`` of one piece. ``length_sec``: the file's whole length when it is longer. Its
    parts change on half seconds and it ends on a whole one, so a small trim does not buy the piece again (the mix cuts
    the file to its length). A few seconds more than needed are asked for (``TAIL_SEC``), so the close a track comes to by
    itself falls after the cut: the paid test's music had faded out 4 s before its film was over (2026-12-19). ``clip``:
    the music is asked to follow the picture: each part's own words come first and say how it turns from the part before,
    and nothing asks it to stay sparse or the same."""
    total = min(math.ceil(round(max(length_sec or 0.0, piece["length"], MIN_PART_SEC), 3)), int(MAX_PIECE_SEC))
    starts = [math.floor(p["start"] * 2 + 0.5) / 2 for p in piece["parts"]]
    parts = [{**p, "length": end - start} for p, start, end in zip(piece["parts"], starts, [*starts[1:], total], strict=True)]
    chunks: list[dict[str, Any]] = []
    before: int | None = None
    last: dict[str, Any] | None = None
    for part in parts:
        name, feel = TENSION[part["tension"]]
        if clip:
            ms = round(part["length"] * 1000)
            cuts = max(1, math.ceil(part["length"] / MAX_PART_SEC))
            for i in range(cuts):
                chunks.append({
                    "text": f"[{name}]",
                    "duration_ms": ms // cuts + (ms % cuts if i == cuts - 1 else 0),
                    "positive_styles": [*part["moods"], _turn(last, part) if i == 0 else "it goes on and develops",
                                        feel, *ALWAYS_CLIP],
                    "negative_styles": [*NEVER, *FLAT],
                })
            before, last = part["tension"], part
            continue
        ms = round(part["length"] * 1000)
        cuts = max(1, math.ceil(part["length"] / MAX_PART_SEC))
        for i in range(cuts):
            chunks.append({
                "text": f"[{name}]",
                "duration_ms": ms // cuts + (ms % cuts if i == cuts - 1 else 0),
                "positive_styles": [*ALWAYS, feel, *part["moods"],
                                    _change(before, part["tension"]) if i == 0 else "the same theme goes on"],
                "negative_styles": list(NEVER),
            })
            before = part["tension"]
    if total + TAIL_SEC > MAX_PIECE_SEC:
        return {"chunks": chunks}
    if len(chunks) == MAX_PARTS:  # no room for a part of its own: the last one goes on longer
        if chunks[-1]["duration_ms"] + TAIL_SEC * 1000 <= MAX_PART_SEC * 1000:
            chunks[-1]["duration_ms"] += round(TAIL_SEC * 1000)
    else:
        name, feel = TENSION[before or 1]
        chunks.append({"text": f"[{name}]", "duration_ms": round(TAIL_SEC * 1000),
                       "positive_styles": [*(ALWAYS_CLIP if clip else ALWAYS), feel, *parts[-1]["moods"], *GOES_ON],
                       "negative_styles": [*NEVER, *NO_END]})
    return {"chunks": chunks}


def length_sec(plan: dict[str, Any]) -> float:
    return sum(c["duration_ms"] for c in plan["chunks"]) / 1000


def line(parts: list[dict[str, Any]]) -> str:
    """The music in one line, for the page and the records."""
    said = [", ".join([TENSION[p["tension"]][1], *p["moods"]]) for p in parts]
    return " → ".join(dict.fromkeys(said))


def report(found: list[dict[str, Any]], silent: list[dict[str, Any]]) -> dict[str, Any]:
    """What a cut records of its music."""
    return {"version": VERSION, "silentShots": list(dict.fromkeys(gap["shot"] for gap in silent)), "pieces": [
        {"startSec": round(p["start"], 2), "lengthSec": round(p["length"], 2),
         "parts": [{"startSec": round(p["start"] + x["start"], 2), "tension": x["tension"], "moods": x["moods"]}
                   for x in p["parts"]]} for p in found]}
