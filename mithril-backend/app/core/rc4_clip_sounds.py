"""When something sounds in a finished clip: a door, a blow, a gasp (owner, 2026-12-31; read by ``rc4_music_sections``).

A sound note says "the door hits his shoe and the music stops". When that is lies in the clip, not in the order of the note's
words, and the clip check names it to about a second. The clip's own sound has it to a frame: the level jumps. ffmpeg only,
no model. Pure: no I/O, no settings."""

from __future__ import annotations

import re
from statistics import median

STEP_SEC = 0.02
RISE_DB = 12.0  # a jump over what was heard just before it
HEARD_DB = -42.0  # softer than this is no moment
BEFORE_SEC = 0.3
APART_SEC = 0.25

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
