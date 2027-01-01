"""What the viewer should feel, shot by shot, and the music each feeling asks for (owner, 2027-01-01: a war, a fear, tears of
being moved, a loss, joy and anger each want their own music; ``rc4_music_feelings_enabled``, with ``rc4_music_songs_enabled``).

The approved Direction says how tense a scene is, 1 to 5, and tells its feelings in free sentences. Tension alone cannot choose
the music: a battle, a quarrel at a door and a noise in the dark are all "5", and all came out as the same low strings at 96 beats
a minute, which the owner heard as a war song. So one text call reads the approved story and names one feeling of a fixed list for
each shot, with the words of the story it took it from; a feeling without such words does not count (``taken``). What the music
then does is written here, not by a model.

Where the recipes come from: which cues carry a feeling most (mode, then tempo, register, dynamics, articulation, timbre: Eerola,
Friberg and Bresin 2013); the music that goes away for some seconds before the height of a battle (Sasaki, Hayashi and Yamada
2018, on Attack on Titan; ``rc4_music_sections`` does the silences); being moved as sadness and joy at once. The rest (which
instrument, how dense, what never) is ordinary scoring practice and not measured here.

A note of the approved Direction that names an instrument or a dynamic wins over the recipe (``never``).

Pure: no I/O, no settings, no model."""

from __future__ import annotations

import re
from typing import Any, NamedTuple

VERSION = "rc4.feelings.v1"
STAGE = "rc4_music_feelings"
MIN_SPLIT_SEC = 8.0  # a feeling far from the one before gets its own song without a pause between them, if both last this long
LEAST_SHARE = 0.5  # of the shots whose feeling stands on the story's words; under it the reading is not used


class Feeling(NamedTuple):
    means: str  # for the reader: what tells it from its neighbours
    name: str  # the tag of a section
    tempo: str
    mode: str
    lead: str  # when no note names an instrument
    said: tuple[str, ...]
    height: str  # what the music does where the story is at its height
    never: tuple[str, ...]


STILL = "slow and free, no steady beat"
PULSE = ("steady pulse", "repeating short strokes", "driving rhythm")  # what a feeling without a beat came back with all the same
NO_FIGHT = ("drums", "percussion", "marching rhythm", "battle music", "epic trailer music", "brass", "full orchestra")
FEELINGS: dict[str, Feeling] = {
    "battle": Feeling(
        "People fight with force: war, a duel, an attack, blows or powers. Not a quarrel in words, not someone only threatened.",
        "Battle", "about 144 BPM, driving", "minor", "low strings and low brass",
        ("a fight for life", "fast repeated low string figures over deep drums", "short brass calls", "the ground shakes"),
        "everything plays at full force", ("gentle piano", "music box", "playful", "relaxed")),
    "chase": Feeling(
        "Someone runs, hides in a hurry or races against time, and the viewer urges them on. Nobody is fighting yet.",
        "Chase", "about 132 BPM, always pushing on", "minor", "short quick strings",
        ("breathless, no time left", "light quick pulse in the strings", "a soft ticking under it"),
        "the pulse gets tighter and higher, never a battle", ("heavy drums", "choir", "heroic brass", "battle music", "slow", "relaxed")),
    "disaster": Feeling(
        "Everything breaks in plain sight: a fire, a crash, a flood, a place or a plan falling to pieces. Nobody fights; one can only watch or run in.",
        "Disaster", "about 88 BPM, heavy", "minor", "low strings rising in waves",
        ("the ground gives way", "deep strings that swell and fall like waves", "a warning high above them", "wide and terrible, not heroic"),
        "one great wave after another", ("marching rhythm", "heroic brass", "triumphant", "playful", "relaxed", "sweet melody")),
    "fear": Feeling(
        "Something may be there: dread, horror, hiding, a danger one does not see or is waiting for. The viewer holds their breath.",
        "Dread", STILL, "minor", "a low sustained drone and one thin high string",
        ("cold and empty", "single far tones that clash softly", "long gaps in which one listens", "nothing resolves"),
        "one thin high tone tightens, then almost nothing", (*NO_FIGHT, "melody", "warm harmony", "heroic")),
    "suspense": Feeling(
        "Two people face each other, or a secret may come out: distrust, a threat in words, a standoff. The danger is a person in plain sight.",
        "Quiet suspense", STILL, "minor", "a few low strings",
        ("a small group playing close and quietly, unease between two people", "one held low note that will not settle"),
        "holds tighter and quieter, never louder", NO_FIGHT),
    "mystery": Feeling(
        "Something strange that the viewer wants to understand: a riddle, a sign, magic at its first glimpse. More curious than afraid.",
        "Mystery", STILL, "minor", "a harp and soft bells",
        ("a question left open", "a few clear notes far apart", "a light shimmer behind them"),
        "the shimmer widens, the question stays open", ("drums", "battle music", "epic trailer music", "sad piano", "cheerful")),
    "shock": Feeling(
        "The moment a blow lands and nobody can react yet: terrible or stunning news, frozen. What follows it is another feeling.",
        "Held breath", STILL, "minor", "one single high string",
        ("one held tone and nothing else", "time stands still"),
        "stays on the one tone", (*NO_FIGHT, "melody", "rhythm", "swelling strings", "piano")),
    "loss": Feeling(
        "Sad because something is gone and will not come back: death, a parting for good, ruin, guilt for what cannot be undone. No comfort in it.",
        "Loss", "about 52 BPM, with long pauses", "minor", "a solo cello alone",
        ("bare and quiet", "one instrument alone", "falling phrases that break off", "empty space after each phrase", "sad, never pitiful"),
        "becomes emptier, not louder", (*NO_FIGHT, "swelling strings", "hopeful", "uplifting", "sentimental", "lush harmony", "comforting")),
    "hurt": Feeling(
        "A sore place inside that is still open: shame, regret, an old wound, being misunderstood, a sad thing told quietly. It can still be put right.",
        "Hurt", "about 58 BPM, hesitant", "minor", "a soft piano, close by",
        ("a few hesitant notes", "short phrases that ask and get no answer", "close and private", "tender, not dark"),
        "one phrase almost breaks, then holds back", (*NO_FIGHT, "swelling strings", "dark drone", "triumphant", "cheerful")),
    "moved": Feeling(
        "Tears because something good reaches a sore place: kindness, forgiveness, a sacrifice understood, a reunion, thanks. Sad and glad at once.",
        "Moved", "about 66 BPM", "major", "a soft piano that warm strings join",
        ("sad and thankful at once", "begins with a few piano notes", "warm strings join one by one", "a rising line, a touch of minor in the chords"),
        "opens slowly, warm and broad", ("drums", "funeral", "dark drone", "battle music", "dissonance", "pitiful")),
    "longing": Feeling(
        "Missing someone or a time that is far away: memories, a dream of childhood, loneliness, love that waits. Soft, not broken.",
        "Longing", "about 63 BPM", "major", "a solo piano",
        ("wistful, looking back", "a simple tender melody", "a little space around each phrase", "distant and warm"),
        "the melody rises once and falls back", ("drums", "battle music", "brass", "dark drone", "dissonance", "cheerful")),
    "romance": Feeling(
        "Two hearts come closer: a flutter, a confession, a touch. The viewer smiles and holds still.",
        "Tender", "about 72 BPM", "major", "a solo piano",
        ("intimate and warm", "light piano with soft strings", "a melody that waits before its last note"),
        "blooms softly", ("drums", "battle music", "brass", "dark drone", "dissonance", "comic")),
    "calm": Feeling(
        "Ordinary life, safety, rest; nothing is wrong at the moment. Also the quiet when everything is over and well.",
        "Everyday", "about 84 BPM, easy", "major", "an acoustic guitar and light woodwinds",
        ("plain and warm", "a small group in a sunny room"),
        "stays easy, a little fuller", ("heavy drums", "battle music", "epic trailer music", "dark drone", "dissonance", "sad")),
    "relief": Feeling(
        "It is over and they are safe: breath comes back after danger or worry. The air clears; nobody cheers yet.",
        "Relief", "about 70 BPM, breathing out", "major", "warm low strings and a soft piano",
        ("the first warm chord after the danger", "long breaths", "simple and open"),
        "one wide warm chord, then rest", ("drums", "battle music", "dark drone", "dissonance", "triumphant brass")),
    "joy": Feeling(
        "Happy out loud: winning, playing, good news, friends together, a festival.",
        "Joy", "about 124 BPM, bouncing", "major", "bright strings and woodwinds",
        ("happy and open", "light dancing rhythm", "a melody that jumps upward", "hand claps and light percussion"),
        "bursts out, bright and full", ("minor key", "dark drone", "battle music", "slow", "sad", "dissonance")),
    "comic": Feeling(
        "It is funny: an embarrassment, a clumsy rush, a silly quarrel, someone caught out. No real harm.",
        "Comic", "about 112 BPM, tiptoeing", "major", "plucked strings and a bassoon",
        ("light and cheeky", "short plucked notes with small stops", "a wink at the end of each phrase"),
        "scurries faster", ("dark drone", "battle music", "epic trailer music", "sad piano", "lush strings", "full orchestra")),
    "anger": Feeling(
        "A person boils: rage, an accusation, being wronged and answering. It stays in words, looks and a slammed door.",
        "Anger", "about 100 BPM, broken by stops", "minor", "low strings with hard short strokes",
        ("anger held back until it bursts", "hard short strokes with gaps between them", "rough and close, one person's anger, not a fight"),
        "the strokes come closer together, then stop dead",
        ("marching rhythm", "battle music", "epic trailer music", "heroic brass", "drums", "full orchestra", "sweet melody")),
    "resolve": Feeling(
        "Someone gets up again: a decision, courage, hope won back, a win after hardship. The viewer sits up straight.",
        "Resolve", "about 92 BPM, steady steps", "major", "strings and a warm horn",
        ("from low and quiet to firm", "a rising theme over steady steps", "brave, not loud at first"),
        "the theme stands in full, broad and high", ("dark drone", "comic", "horror", "dissonance", "sad piano")),
    "awe": Feeling(
        "Something great or beautiful opens before us: a vast place, a wonder, a power that is not hostile.",
        "Awe", "about 60 BPM, wide", "major", "wide high strings",
        ("wide and shining", "long chords that open like a view", "slow deep steps under them"),
        "opens to its full width", ("fast rhythm", "comic", "battle music", "drum kit", "dissonance")),
}
# Feelings one song can go through: near in tempo and colour. Between others the music changes to a new song.
_NEAR = ({"fear", "suspense", "mystery", "shock"}, {"battle", "chase"}, {"battle", "disaster"}, {"chase", "disaster"}, {"loss", "shock"}, {"loss", "hurt"}, {"hurt", "longing"},
         {"moved", "longing", "romance", "calm"}, {"relief", "calm"}, {"relief", "moved"}, {"joy", "comic"}, {"resolve", "awe"})
# Where the film's theme is heard: the warm songs. Made to listen to it, a song takes over its instrument, tempo and key too (four
# bought songs, 2027-01-01), so a threat or a loss does not.
WARM = ("moved", "longing", "romance", "calm")
MOMENT = "shock"  # a moment, not a song: it leads one only where nothing else is felt

# How strongly a feeling is played. The tension of the scene says how much, never what kind.
AMOUNT = {1: "very small and quiet", 2: "small and light", 3: "held back, with something growing under it", 4: "intense"}
_WHAT_A_NOTE_NAMES = (  # a style read from an approved note, and the forbidden words it takes back
    (re.compile(r"percussion|drum"), re.compile(r"drum|percussion|march", re.I)),
    (re.compile(r"brass"), re.compile(r"brass", re.I)), (re.compile(r"piano"), re.compile(r"piano", re.I)),
    (re.compile(r"music box"), re.compile(r"music box", re.I)), (re.compile(r"strings"), re.compile(r"strings", re.I)),
    (re.compile(r"grand"), re.compile(r"full orchestra|epic|brass|heroic|uplifting", re.I)),
    (re.compile(r"synth|drone"), re.compile(r"drone", re.I)))


def near(a: str, b: str) -> bool:
    return a == b or any({a, b} <= group for group in _NEAR)


def never(feeling: str, moods: list[str], full: bool = False) -> tuple[str, ...]:
    """What the feeling's music must not have, without what an approved note asks for."""
    back = [words for style, words in _WHAT_A_NOTE_NAMES if any(style.search(m) for m in moods) or (full and style.search("grand"))]
    own = FEELINGS[feeling]
    return tuple(x for x in (*own.never, *(PULSE if own.tempo == STILL else ())) if not any(words.search(x) for words in back))


def styles(feeling: str, tension: int, faint: bool = False) -> list[str]:
    own = FEELINGS[feeling]
    if faint:  # a note that wants it barely there says how much itself
        return list(own.said)
    return [*own.said, own.height if tension >= 5 else AMOUNT[tension]]


# --- What the reader is sent, and what of its answer counts ------------------------------------------------------------


def _clean(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def payload(direction_doc: dict[str, Any] | None, script: dict[str, Any] | None) -> dict[str, Any] | None:
    """The approved story in its order: each scene's turn and tension, each shot with what happens and is said in it. None without
    a Direction that says how tense its scenes are."""
    doc = direction_doc or {}
    reading = doc.get("reading") if isinstance(doc.get("reading"), dict) else {}
    shots = [s for s in (doc.get("direction") or {}).get("shots") or [] if isinstance(s, dict) and s.get("shot_id")]
    scenes = {s.get("scene_id"): s for s in reading.get("scenes") or [] if isinstance(s, dict)}
    if not shots or any((scenes.get(s.get("scene_id")) or {}).get("tension") not in (1, 2, 3, 4, 5) for s in shots):
        return None  # no music is made by feelings without it (``rc4_music_sections.score``), so nothing is asked
    beats = {b.get("beat_id"): b for s in (script or {}).get("scenes") or [] if isinstance(s, dict)
             for b in s.get("beats") or [] if isinstance(b, dict)}
    effects: dict[str, list[str]] = {}
    for moment in reading.get("must_land") or []:
        if isinstance(moment, dict) and _clean(moment.get("effect")):
            effects.setdefault(moment.get("beat_id"), []).append(_clean(moment["effect"]))
    out: list[dict[str, Any]] = []
    for shot in shots:
        if not out or out[-1]["scene_id"] != shot["scene_id"]:
            scene = scenes[shot["scene_id"]]
            out.append({"scene_id": shot["scene_id"], "turn": _clean(scene.get("turn")), "tension": scene.get("tension"), "shots": []})
        own = shot.get("primary_beat_ids") or []
        told = {
            "shot_id": shot["shot_id"],
            "happens": [_clean(beats[b].get("text")) for b in own if b in beats and _clean(beats[b].get("text"))],
            "purpose": _clean(shot.get("purpose")),
            "acting": [_clean(a.get("instruction")) for a in shot.get("acting") or [] if isinstance(a, dict) and _clean(a.get("instruction"))],
            "viewer_should_feel": [e for b in own for e in effects.get(b, [])],
            "sound": _clean(shot.get("audio_intent"))}
        out[-1]["shots"].append({k: v for k, v in told.items() if v})
    return {"scenes": out}


def _shots(sent: dict[str, Any]) -> list[tuple[str, dict[str, Any], dict[str, Any]]]:
    return [(shot["shot_id"], scene, shot) for scene in sent["scenes"] for shot in scene["shots"]]


def errors(reply: Any, sent: dict[str, Any]) -> list[str]:
    """Every shot once, in the story's order, each with a feeling of the list."""
    rows = reply.get("shots") if isinstance(reply, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return ["shots: a list with one entry for each shot is needed"]
    out = [] if [r.get("shot_id") for r in rows] == [x[0] for x in _shots(sent)] else ["shots: not each of the story's exactly once, in order"]
    return out + [f"{r.get('shot_id')}: {r.get('feeling')!r} is not in the list" for r in rows if r.get("feeling") not in FEELINGS]


def _said(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).lower()


def taken(reply: dict[str, Any], sent: dict[str, Any]) -> dict[str, dict[str, Any]] | None:
    """``{shot: {feeling, words}}`` of the answers whose words are the story's own (in that shot, or its scene's turn). A shot
    without goes with the one before it in its scene, else the one after. None where too few stand on the story."""
    found: dict[str, dict[str, Any]] = {}
    story = _shots(sent)
    for row, (shot_id, scene, shot) in zip(reply["shots"], story, strict=True):
        words = _said(_clean(row.get("words")))
        own = [scene["turn"], *(x for v in shot.values() for x in ([v] if isinstance(v, str) else v))]
        if len(words) >= 2 and any(words in _said(text) for text in own):
            found[shot_id] = {"feeling": row["feeling"], "words": _clean(row["words"])}
    if len(found) < LEAST_SHARE * len(story):
        return None
    out: dict[str, dict[str, Any]] = {}
    for scene in sent["scenes"]:
        ids = [s["shot_id"] for s in scene["shots"]]
        for i, shot_id in enumerate(ids):
            near_by = next((found[x] for x in [shot_id, *reversed(ids[:i]), *ids[i + 1:]] if x in found), None)
            if near_by:
                out[shot_id] = near_by if shot_id in found else {"feeling": near_by["feeling"], "words": ""}
    return out
