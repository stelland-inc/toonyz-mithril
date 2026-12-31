"""When something sounds in a finished clip: a door, a blow, a gasp (owner, 2026-12-31; read by ``rc4_music_sections``).

A sound note says "the door hits his shoe and the music stops". When that is lies in the clip, not in the order of the note's
words, and the clip check names it to about a second. The clip's own sound has it to a frame: the level jumps. ffmpeg only,
no model. The sound plan (``rc4_sound_plan``) reads the level itself too, and how much the picture moves. Pure: no I/O, no settings."""

from __future__ import annotations

import re
from math import log10
from statistics import median

STEP_SEC = 0.02
RISE_DB = 12.0  # a jump over what was heard just before it
HEARD_DB = -42.0  # softer than this is no moment
BEFORE_SEC = 0.3
APART_SEC = 0.25

MOTION_STEP_SEC = 0.125
ONSET_DB = 20.0
EVENT_DB = 9.0  # this far over the rest of a place's sound something happens in it
EVENT_EDGE_SEC, PIECE_SEC, JOIN_SEC = 0.3, 1.5, 0.3

Sound = tuple[float, float]  # (second, how far the level jumps in dB)


def measure_args(path: str) -> list[str]:
    rate = 16000
    return ["-hide_banner", "-nostats", "-i", path, "-vn", "-af",
            f"aresample={rate},aformat=channel_layouts=mono,asetnsamples=n={round(rate * STEP_SEC)}:p=0,"
            "astats=metadata=1:reset=1:measure_perchannel=none:measure_overall=RMS_level,"
            "ametadata=print:key=lavfi.astats.Overall.RMS_level", "-f", "null", "-"]


def parse_levels(stderr: str) -> list[float]:
    """The level of every ``STEP_SEC`` of the file, in dB."""
    return [-120.0 if x == "-inf" else max(float(x), -120.0)
            for x in re.findall(r"astats\.Overall\.RMS_level=(-inf|-?\d+(?:\.\d+)?)", stderr)]


def motion_args(path: str) -> list[str]:
    """How much the picture changes from frame to frame, 24 times a second."""
    return ["-hide_banner", "-nostats", "-i", path, "-an", "-vf",
            "fps=24,scale=160:90,format=gray,signalstats,metadata=print:key=lavfi.signalstats.YDIF", "-f", "null", "-"]


def parse_motion(stderr: str) -> list[float]:
    """The change of every ``MOTION_STEP_SEC``: the mean of three frames, 0 to 255."""
    found = [float(x) for x in re.findall(r"signalstats\.YDIF=(\d+(?:\.\d+)?)", stderr)]
    return [round(sum(found[i:i + 3]) / len(found[i:i + 3]), 2) for i in range(0, len(found), 3)]


def onset(levels: list[float]) -> float:
    """Where a made sound begins in its file: the first moment within ``ONSET_DB`` of its loudest."""
    if not levels or max(levels) <= -100:
        return 0.0
    first = next(i for i, x in enumerate(levels) if x >= max(levels) - ONSET_DB)
    return round(max(first - 1, 0) * STEP_SEC, 2)


def steady(levels: list[float]) -> list[tuple[float, float]] | None:
    """The parts of a place's sound in which nothing happens: asked for "steady and even", it still comes with a bang now and then,
    which then falls into a silence of the story, again at every turn of the loop, and holds the rest too low. None: leave the
    file as it is, for it has no such moment, or is made of them (waves, birds)."""
    step = 5
    means = [10 * log10(sum(10 ** (x / 10) for x in levels[i:i + step]) / step) for i in range(0, len(levels) - step + 1, step)]
    if not means:
        return None
    usual, sec = median(means), step * STEP_SEC
    events = [i * sec for i, x in enumerate(means) if x > usual + EVENT_DB]
    parts, at, end = [], 0.0, len(levels) * STEP_SEC
    for t in events:
        parts.append((at, t - EVENT_EDGE_SEC))
        at = t + sec + EVENT_EDGE_SEC
    parts = [(round(a, 3), round(b, 3)) for a, b in [*parts, (at, end)] if b - a >= PIECE_SEC]
    return parts if events and sum(b - a for a, b in parts) >= end / 2 else None


def steady_args(path: str, parts: list[tuple[float, float]], out: str) -> list[str]:
    """Those parts as one file, each let into the next."""
    chains = [f"[0:a]atrim={a:.3f}:{b:.3f},asetpts=PTS-STARTPTS[p{i}]" for i, (a, b) in enumerate(parts)]
    last = "p0"
    for i in range(1, len(parts)):
        chains.append(f"[{last}][p{i}]acrossfade=d={JOIN_SEC}:c1=qsin:c2=qsin[j{i}]")
        last = f"j{i}"
    return ["-y", "-i", path, "-filter_complex", ";".join(chains), "-map", f"[{last}]", out]


def sudden(levels: list[float]) -> list[Sound]:
    """Where the level jumps, in the order of time. Of jumps closer than ``APART_SEC`` the highest counts, at its beginning."""
    back = round(BEFORE_SEC / STEP_SEC)
    found: list[tuple[float, int]] = []
    for i in range(2, len(levels) - 2):
        rise = max(levels[i:i + 3]) - median(levels[max(0, i - back):i])
        if rise >= RISE_DB and max(levels[i:i + 3]) >= HEARD_DB:
            found.append((rise, i))
    kept: list[tuple[float, int]] = []
    for rise, i in sorted(found, key=lambda x: (-round(x[0], 1), x[1])):
        if all(abs(i - j) * STEP_SEC >= APART_SEC for _, j in kept):
            kept.append((rise, i))
    out = []
    for rise, i in kept:
        # The window sees the jump up to two steps early: its first loud step is the moment.
        first = next((k for k in range(i, i + 3) if levels[k] >= max(levels[i:i + 3]) - 6), i)
        out.append((round(first * STEP_SEC, 2), round(rise, 1)))
    return sorted(out)
