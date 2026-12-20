"""Free checks on a finished RC3 clip (batch 2, intent rc3-clip-defects-reach-the-final-cut).

Nothing looks at an RC3 clip's picture before the final cut. Three defects of the 2026-11-13
runs can be measured with ffmpeg alone, at no provider cost:

- **cuts inside the clip** (scene score above ``SCENE_THRESHOLD``). The same filter found every
  5 s boundary and the inner cuts of 7 of 16 clips in the baseline final cut, and 2 of 25 clips in
  the batch 1 run;
- **fades to black** (``blackdetect``), which a clip should never contain;
- **an opening that is not the approved frame**: SSIM between the clip's first frame and the
  frame image (centre-cropped to 16:9, 160×90, lightly blurred, grey). Six batch 1 clips scored
  0.12–0.44 and opened elsewhere or framed differently; the others scored 0.62–0.95, and a clip
  bound in first-frame mode 0.85.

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
# Below this the opening is flagged (calibrated on the 25 batch 1 clips; see the plan).
OPENING_MIN_SIMILARITY = 0.5

IN_CLIP_CUT = "IN_CLIP_CUT"
LIGHT_JUMP = "LIGHT_JUMP"
# Owner review of clip 1-2 (2026-12-20): the backlit meadow went a third darker for half a second and came back. A
# flicker leaves the clip's own level by this share and returns within this long; a change that stays (a lamp switched
# on) is the story's, and is not flagged.
LIGHT_SHARE = 0.15
FLICKER_MAX_SEC = 1.5
# ...and it gets there suddenly: by LIGHT_SHARE within this long. A glow the story asks for rises over seconds (1-4: the
# boy fades into light over three seconds, 5 % a quarter second at most) and is not flagged.
STEP_SEC = 0.3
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


# Both pictures cropped to 16:9 from the centre (as ModelArk crops a first frame of another ratio),
# shrunk to 160x90 and lightly blurred: Seedance redraws the first frame with small line and
# colour changes, which drop a 320x180 SSIM of the same picture to about 0.55 (probe, 2026-11-14).
_SIMILARITY_FILTER = (
    "scale=160:90:force_original_aspect_ratio=increase,crop=160:90,gblur=sigma=1,"
    "format=gray,setsar=1"
)


def similarity_args(video: str, image: str) -> list[str]:
    graph = (
        f"[0:v]trim=end_frame=1,{_SIMILARITY_FILTER}[a];"
        f"[1:v]{_SIMILARITY_FILTER}[b];[a][b]ssim"
    )
    return [
        "-hide_banner", "-nostats", "-i", video, "-i", image,
        "-filter_complex", graph, "-an", "-f", "null", "-",
    ]


def seam_args(before: str, at_before: float, after: str, at_after: float) -> list[str]:
    """The picture ``before`` stops on (``at_before`` seconds) against the one ``after`` starts on."""
    graph = (
        f"[0:v]trim=end_frame=1,{_SIMILARITY_FILTER}[a];"
        f"[1:v]trim=end_frame=1,{_SIMILARITY_FILTER}[b];[a][b]ssim"
    )
    return [
        "-hide_banner", "-nostats", "-ss", f"{max(0.0, at_before):.3f}", "-i", before,
        "-ss", f"{max(0.0, at_after):.3f}", "-i", after,
        "-filter_complex", graph, "-an", "-f", "null", "-",
    ]


def light_args(video: str) -> list[str]:
    """Each frame's mean brightness (luma, 0-255), printed to the log."""
    return [
        "-hide_banner", "-nostats", "-i", video,
        "-vf", "signalstats,metadata=print:key=lavfi.signalstats.YAVG",
        "-an", "-f", "null", "-",
    ]


_FRAME_TIME = re.compile(r"pts_time:([0-9.]+)")
_YAVG = re.compile(r"lavfi\.signalstats\.YAVG=([0-9.]+)")


def parse_light(log: str) -> list[tuple[float, float]]:
    """``[(seconds, brightness)]`` of every frame, from ``light_args``' log."""
    out: list[tuple[float, float]] = []
    at: float | None = None
    for line in log.splitlines():
        if (t := _FRAME_TIME.search(line)) is not None:
            at = float(t.group(1))
        elif (y := _YAVG.search(line)) is not None and at is not None:
            out.append((round(at, 3), float(y.group(1))))
            at = None
    return out


def light_jumps(frames: list[tuple[float, float]]) -> list[list[float]]:
    """``[[start, end, share]]``: every stretch where the picture leaves the clip's own brightness (its median) by
    ``LIGHT_SHARE`` or more, suddenly (as much within ``STEP_SEC`` before it), and comes back within ``FLICKER_MAX_SEC``;
    ``share`` is how far it went (0.26 = 26 %)."""
    if not frames:
        return []
    ordered = sorted(y for _, y in frames)
    level = ordered[len(ordered) // 2]
    if level <= 0:
        return []
    out: list[list[float]] = []
    run: list[tuple[float, float]] = []
    for t, y in frames:
        if abs(y - level) / level >= LIGHT_SHARE:
            run.append((t, y))
            continue
        if run and t - run[0][0] <= FLICKER_MAX_SEC and _sudden(frames, run[0], level):
            share = max(abs(v - level) / level for _, v in run)
            out.append([run[0][0], round(t, 2), round(share, 2)])
        run = []
    return [[round(a, 2), b, c] for a, b, c in out]


def _sudden(frames: list[tuple[float, float]], first: tuple[float, float], level: float) -> bool:
    """Whether the light got to ``first`` suddenly: by ``LIGHT_SHARE`` of the level within ``STEP_SEC`` before it. A clip
    that opens on it is never flagged: with nothing before, a flicker cannot be told from a lamp switched on a moment
    later (the clip's level is then the lamp's)."""
    before = [y for t, y in frames if first[0] - STEP_SEC - 1e-9 <= t < first[0]]
    return bool(before) and max(abs(first[1] - y) for y in before) / level >= LIGHT_SHARE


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
    cuts: list[float], black: list[list[float]], similarity: float | None,
    jumps: list[list[float]] | None = None,
) -> dict[str, Any]:
    """The clip doc's ``clipChecks``: measurements plus the flags they raise. ``jumps`` (``light_jumps``), only when the
    light was measured: then the record says so, empty or not."""
    flags: list[str] = []
    if jumps:
        flags.append(LIGHT_JUMP)
    if cuts:
        flags.append(IN_CLIP_CUT)
    if black:
        flags.append(FADE_TO_BLACK)
    if similarity is not None and similarity < OPENING_MIN_SIMILARITY:
        flags.append(OPENING_NOT_FRAME)
    out: dict[str, Any] = {
        "cuts": cuts,
        "blackSegments": black,
        "openingSimilarity": similarity,
        "flags": flags,
    }
    if jumps is not None:
        out["lightJumps"] = jumps
    return out


# Owner review 2026-12-20: the video model cuts inside a long clip to a view nobody planned (3-4 ended on a wide shot with
# a door the floor plan does not have; 3-8 opened on a second framing). The final cut keeps one uncut part of such a
# clip when that part holds everything the clip must show.
CUT_MARGIN_SEC = 0.05  # one frame or so kept off each side of a cut
KEEP_MIN_SEC = 1.0  # a part shorter than this is no shot
KEEP_SILENT_SHARE = 2 / 3  # a clip without lines keeps its opening part only when it is most of the clip


def keep_span(cuts: list[float], duration: float, lines: list[tuple[float, float]]) -> tuple[float, float] | None:
    """``(trim_in, trim_out)`` of the one uncut part of a clip to keep, or ``None`` (no cut, or no part that holds the
    clip: the clip is left whole and stays flagged for a redo).

    With lines, the part is the one every line is said in: a line across a cut keeps nothing. Without lines, the part
    is the opening (it is the approved first frame and the join from the clip before) when it is most of the clip.
    """
    inner = sorted(c for c in cuts if 0.0 < c < duration)
    if not inner or duration <= 0:
        return None
    edges = [0.0, *inner, duration]
    parts = [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)]
    if lines:
        holding = [p for p in parts if all(p[0] <= a and b <= p[1] for a, b in lines)]
        if not holding:
            return None
        start, end = holding[0]
    else:
        start, end = parts[0]
        if end - start < KEEP_SILENT_SHARE * duration:
            return None
    trim_in = 0.0 if start <= 0.0 else start + CUT_MARGIN_SEC
    trim_out = duration if end >= duration else end - CUT_MARGIN_SEC
    if trim_out - trim_in < KEEP_MIN_SEC:
        return None
    return round(trim_in, 3), round(trim_out, 3)
