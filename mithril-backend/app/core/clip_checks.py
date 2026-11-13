"""Free checks on a finished RC3 clip (batch 2, intent rc3-clip-defects-reach-the-final-cut).

Nothing looks at an RC3 clip's picture before the final cut. Three defects of the 2026-11-13
runs can be measured with ffmpeg alone, at no provider cost:

- **cuts inside the clip** (scene score above ``SCENE_THRESHOLD``). The same filter found every
  5 s boundary and the inner cuts of 7 of 16 clips in the baseline final cut, and 2 of 25 clips in
  the batch 1 run;
- **fades to black** (``blackdetect``), which a clip should never contain;
- **an opening that is not the approved frame**: SSIM between the clip's first frame and the
  frame image, both scaled to 320×180 grey. Two batch 1 clips opened elsewhere.

The checks are warn-only: they label a clip for the PD, they never fail or redo it. This module
builds the ffmpeg arguments and parses their output; the handler runs them.

Pure: no I/O.
"""

from __future__ import annotations

import re
from typing import Any

SCENE_THRESHOLD = 0.3
# A change this close to either end is an encoder artefact, not a cut.
EDGE_SEC = 0.15
BLACK_MIN_SEC = 0.1
# Below this the opening is flagged (calibrated on the batch 1 clips; see the plan).
OPENING_MIN_SIMILARITY = 0.5

IN_CLIP_CUT = "IN_CLIP_CUT"
FADE_TO_BLACK = "FADE_TO_BLACK"
OPENING_NOT_FRAME = "OPENING_NOT_FRAME"

_PTS = re.compile(r"pts_time:([0-9.]+)")
_BLACK = re.compile(r"black_start:([0-9.]+)\s+black_end:([0-9.]+)")
_SSIM_ALL = re.compile(r"All:([0-9.]+)")


def scene_args(video: str) -> list[str]:
    return [
        "-hide_banner", "-nostats", "-i", video,
        "-vf", f"select='gt(scene,{SCENE_THRESHOLD})',showinfo",
        "-an", "-f", "null", "-",
    ]


def black_args(video: str) -> list[str]:
    return [
        "-hide_banner", "-nostats", "-i", video,
        "-vf", f"blackdetect=d={BLACK_MIN_SEC}:pix_th=0.10",
        "-an", "-f", "null", "-",
    ]


def similarity_args(video: str, image: str) -> list[str]:
    graph = (
        "[0:v]trim=end_frame=1,scale=320:180,format=gray,setsar=1[a];"
        "[1:v]scale=320:180,format=gray,setsar=1[b];[a][b]ssim"
    )
    return [
        "-hide_banner", "-nostats", "-i", video, "-i", image,
        "-filter_complex", graph, "-an", "-f", "null", "-",
    ]


def parse_cuts(log: str, duration: float) -> list[float]:
    """Scene changes inside the clip, in seconds, away from both ends."""
    times = [round(float(t), 2) for t in _PTS.findall(log)]
    return [t for t in times if EDGE_SEC <= t <= max(duration - EDGE_SEC, EDGE_SEC)]


def parse_black(log: str) -> list[list[float]]:
    return [[round(float(a), 2), round(float(b), 2)] for a, b in _BLACK.findall(log)]


def parse_similarity(log: str) -> float | None:
    found = _SSIM_ALL.findall(log)
    return round(float(found[-1]), 3) if found else None


def summarize(
    cuts: list[float], black: list[list[float]], similarity: float | None
) -> dict[str, Any]:
    """The clip doc's ``clipChecks``: measurements plus the flags they raise."""
    flags: list[str] = []
    if cuts:
        flags.append(IN_CLIP_CUT)
    if black:
        flags.append(FADE_TO_BLACK)
    if similarity is not None and similarity < OPENING_MIN_SIMILARITY:
        flags.append(OPENING_NOT_FRAME)
    return {
        "cuts": cuts,
        "blackSegments": black,
        "openingSimilarity": similarity,
        "flags": flags,
    }
