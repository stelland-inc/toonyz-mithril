"""How high a line is said and how much its voice rises and falls, from its feeling (owner review of 1-4, 2027-01-01,
``rc4_voice_melody_enabled``): "a loud voice is not a shrill one; when Eunho vanishes her voice is flat".

1-4's shout was loud, but its pitch stayed at 300-370 Hz, three semitones above how she always talks, and the frightened
shout of 3-6 was lower than that. Nothing had asked for more: every take was made at the voice model's middle setting, a shout was asked
by its loudness only, "가지마." was sent with the full stop of a statement, and the first take was used whatever it sounded like.

Here a line's feeling says whether its voice goes up (``high``) and how many semitones it has to move at least (``move``);
the request asks for it; and of several takes the one that does it best is used. Fear, surprise, joy and open anger raise
and widen a voice, calm and quiet ones do not (Banse & Scherer 1996; Juslin & Laukka 2003). The numbers are our own, set on the 16 lines of
the demo, which moved 5 to 12 semitones.

Pure: no I/O, no settings."""

from __future__ import annotations

import math
import re
from array import array
from operator import mul
from typing import Any

from app.core import lipsync_warp as warp

VERSION = "rc4.voice_melody.v1"
TAKES = 3  # takes made of a raised voice, the best one used; any other line only as long as its takes are flat
SEED_STEP = 100  # a take that says words twice is made again with the next seed
WIDE, SOME, LITTLE = 9.0, 6.0, 4.0  # semitones between the low and the high end of a voice
RATE = 8000  # of the sound measured
CREATIVE = 0.0  # the voice model's freest stability
HIGH_PITCHED = "high-pitched"
# A cry of panic, measured on 1-4 (2027-01-01): "urgent, shouting, high-pitched" stayed at 320 Hz; these went up to 430-540, and each
# part is asked its own way, as the voice first calls and then breaks.
CRIED, CRIED_ON = ("screaming", "desperate"), ("panicked", "voice cracking")

_RAISED_NUANCES = {"fear.panic", "fear.startle", "cry.fear", "cry.hysterical", "surprise.shock", "surprise.pleasant",
                   "smile.joyful", "laugh.genuine", "laugh.hysterical", "cry.joy"}
_RAISED_FEELINGS = {"urgent", "fearful", "surprised", "excited", "tearful"}
_WIDE_NUANCES = {"anger.open", "cry.grief", "cry.frustration"}
_WIDE_FEELINGS = {"angry", "indignant", "annoyed", "playful", "cheerful"}
_HELD_FEELINGS = {"calm", "cold", "flatly", "firm", "solemn", "tired", "low voice"}
_HELD_FAMILIES = ("neutral", "cognition")
_HELD_NUANCES = {"anger.cold", "anger.suppressed", "cry.suppressed", "cry.silent", "social.determination", "social.contempt"}
_QUIET = ("whisper", "soft", "mutter")
_UPSET = ("fear", "surprise", "cry")
_PANICKED = {"urgent", "fearful", "surprised", "tearful"}
_STATEMENT = re.compile(r"(?<![.…])(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bDr)(?<!\bSt)(?<!\bJr)(?<!\bSr)(?<!\bLt)(?<!\bvs)(?<!\bProf)(?<!\bCapt)"
                        r"(?<!\b[A-Z])\.(?=\s|$)(?!\s*\d)")  # "No. 5" is no sentence end either
_ASKED = re.compile(r"(?<![!?])\?(?=\s|$)")


def asked(feelings: list[str], nuance: str | None, loudness: str | None, intensity: int | None = None, text: str = "") -> dict[str, Any]:
    """``{high, move}`` for one part of a line. ``feelings``: its note's words (``rc4_line_acting``); ``nuance``: what is staged."""
    family, named = str(nuance or "").split(".")[0], set(feelings)
    if loudness == "loud" and "!" in text and not named & {"calm", "cold", "flatly"}:
        return {"high": bool(named & _RAISED_FEELINGS), "move": WIDE}  # cried out, however firm she is ("이거 놔요!")
    if loudness in _QUIET or named & _HELD_FEELINGS and loudness != "shout":
        return {"high": False, "move": LITTLE}
    if loudness == "shout":
        # Everybody shouts higher than they talk; anger by its force more than by its height.
        angry = family == "anger" or named & {"angry", "annoyed"}
        return {"high": bool(not angry or family in _UPSET or named & _RAISED_FEELINGS), "move": WIDE}
    strong = (intensity or 3) >= 3
    if named & _RAISED_FEELINGS or (strong and not named and nuance in _RAISED_NUANCES):
        return {"high": True, "move": WIDE}
    if named & _WIDE_FEELINGS or (strong and (nuance in _WIDE_NUANCES or nuance in _RAISED_NUANCES)):
        return {"high": False, "move": WIDE}
    if nuance in _HELD_NUANCES or family in _HELD_FAMILIES:
        return {"high": False, "move": LITTLE}
    return {"high": False, "move": SOME}


def panic(feelings: list[str], nuance: str | None, loudness: str | None) -> bool:
    """Whether a line is cried out in panic, not only shouted. ``feelings``: its note's words; a note that names another feeling
    ("shouts angrily") is how the line is said, whatever the face shows."""
    return loudness == "shout" and set(feelings) <= _PANICKED and (
        "urgent" in feelings or nuance in ("fear.panic", "cry.fear", "cry.hysterical"))


def says(text: str, words: list[dict[str, Any]]) -> bool:
    """Whether a take says the line, for choosing between takes: as the lip-sync checks it, but a capital letter or one letter
    spelled differently ("잘 까" for "잘 가") is the hearing's, and buys no other take."""
    want, heard = (warp._norm(t).casefold() for t in (text, "".join(str(w.get("text") or "") for w in words or [])))
    return bool(want and heard) and warp._edit_distance(want, heard) <= max(1, int(len(want) * warp.WORD_CER_MAX))


def together(parts: list[dict[str, Any]]) -> dict[str, Any] | None:
    """What one take has to do: its strongest part's."""
    return {"high": any(p["high"] for p in parts), "move": max(p["move"] for p in parts)} if parts else None


def said(text: str, loudness: str | None, part: dict[str, Any]) -> str:
    """The words as the voice model reads them: a statement that is shouted ends as a cry, or its voice falls as at the end
    of any sentence. Only the marks change; captions and word checks keep the script's line."""
    if loudness != "shout" and not (loudness == "loud" and part["move"] >= WIDE):
        return text
    return _ASKED.sub("?!", _STATEMENT.sub("!", text))


# --- What a take does ---------------------------------------------------------------------------------------------------


def contour(pcm: bytes, rate: int = RATE) -> list[float]:
    """The pitch (Hz) of each voiced 20 ms of mono 16-bit sound, by autocorrelation."""
    sound = array("h")
    sound.frombytes(pcm[: len(pcm) // 2 * 2])
    size, hop = int(rate * 0.04), int(rate * 0.02)
    low, high = int(rate / 900), int(rate / 75)
    frames = [sound[i:i + size + high] for i in range(0, len(sound) - size - high, hop)]
    levels = [math.sqrt(sum(map(mul, f, f)) / len(f)) for f in frames]
    if not levels:
        return []
    floor = max(1.0, sorted(levels)[int(len(levels) * 0.95)] * 0.05)  # 26 dB under the loud parts
    out: list[float] = []
    for frame, level in zip(frames, levels, strict=True):
        if level < floor:
            continue
        mean = sum(frame) / len(frame)
        x = [v - mean for v in frame]
        head = x[:size]
        power = sum(map(mul, head, head))
        match = []
        for lag in range(low, high + 1):
            part = x[lag:lag + size]
            match.append(sum(map(mul, head, part)) / (math.sqrt(power * sum(map(mul, part, part))) + 1e-9))
        best = max(match)
        if best < 0.6:
            continue
        # The shortest wave nearly as good as the best: twice its length fits as well.
        at = next((i for i in range(1, len(match) - 1)
                   if match[i] > best - 0.07 and match[i] >= match[i - 1] and match[i] >= match[i + 1]), match.index(best))
        bend = (match[at - 1] - match[at + 1]) / (2 * (match[at - 1] - 2 * match[at] + match[at + 1]) or 1) if 0 < at < len(match) - 1 else 0.0
        out.append(rate / (low + at + max(-0.5, min(0.5, bend))))
    return out


def measured(pitches: list[float]) -> dict[str, float] | None:
    """``{hz, top, move}``: its middle and its high end (Hz), and the semitones between its low and high end."""
    if len(pitches) < 10:
        return None
    middle = sorted(pitches)[len(pitches) // 2]
    kept = sorted(p for p in pitches if abs(math.log2(p / middle)) < 14 / 12)  # further off is a misreading
    low, top = kept[int(len(kept) * 0.05)], kept[min(len(kept) - 1, int(len(kept) * 0.95))]
    return {"hz": round(kept[len(kept) // 2], 1), "top": round(top, 1), "move": round(12 * math.log2(top / low), 1)}


def flat(found: dict[str, float] | None, target: dict[str, Any]) -> bool:
    return bool(found) and found["move"] < target["move"]  # type: ignore[index]


def best(takes: list[dict[str, float] | None], target: dict[str, Any], fits: list[bool]) -> int:
    """Which take to use: of those that say the line (``fits``), the one that moves enough, and for a raised voice goes
    highest. Nothing measured: the first that says it."""
    sane = [i for i, ok in enumerate(fits) if ok] or list(range(len(takes)))
    known = [i for i in sane if takes[i]]
    if not known:
        return sane[0]
    lowest = min(takes[i]["top"] for i in known)  # type: ignore[index]

    def score(i: int) -> float:
        found = takes[i] or {}
        return min(found["move"], target["move"] * 1.5) + (12 * math.log2(found["top"] / lowest) if target["high"] else 0.0)

    return max(known, key=lambda i: (round(score(i), 3), -i))
