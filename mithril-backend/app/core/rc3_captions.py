"""Audit P2.4 (DUR-09): caption timing rules. Pure: no I/O.

Cues came straight from the aligned words: a short line flashed for a fraction of a second, and a
long one could not be read in its time. Each cue is now held for at least ``MIN_SEC`` and long
enough to read at ``MAX_CPS`` characters a second (spaces not counted). It grows into the gap after
it first, then the gap before it, and never over the next or the previous cue or past the clip.

A cue that still cannot fit is kept as it is and reported, never cut.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

MIN_SEC = 0.83
MAX_CPS = 12.0
MAX_CPS_LATIN = 17.0  # a Hangul character is a syllable, a Latin letter is not: English is read faster by the letter
GAP_SEC = 0.04  # between two cues


def chars(text: str) -> int:
    return sum(1 for ch in text or "" if not ch.isspace())


def needed(text: str) -> float:
    latin = any(ch.isalpha() for ch in text or "") and not any("가" <= ch <= "힣" for ch in text or "")
    return max(MIN_SEC, chars(text) / (MAX_CPS_LATIN if latin else MAX_CPS))


def fit(cues: list[Any], clip_start: float, clip_end: float) -> tuple[list[Any], list[dict[str, Any]]]:
    """The cues held long enough to read, and the cues that still are not (``{text, sec, need}``).

    ``cues`` are video_cut.CaptionCue-like (start_sec, end_sec, text), in source seconds, sorted or
    not; ``clip_start``/``clip_end`` bound the window the clip plays.
    """
    ordered = sorted(cues, key=lambda c: c.start_sec)
    out: list[Any] = []
    short: list[dict[str, Any]] = []
    for i, cue in enumerate(ordered):
        start, end = cue.start_sec, cue.end_sec
        need = needed(cue.text)
        if end - start < need:
            ceiling = min(clip_end, ordered[i + 1].start_sec - GAP_SEC) if i + 1 < len(ordered) else clip_end
            end = max(end, min(ceiling, start + need))
        if end - start < need:
            floor = max(clip_start, (out[-1].end_sec + GAP_SEC) if out else clip_start)
            start = min(start, max(floor, end - need))
        out.append(replace(cue, start_sec=round(start, 3), end_sec=round(end, 3)))
        if end - start < need - 1e-6:
            short.append({"text": cue.text, "sec": round(end - start, 3), "need": round(need, 3)})
    return out, short
