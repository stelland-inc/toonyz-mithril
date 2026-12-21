"""The render's own voice never heard under the approved one (owner review 2026-12-20: "suara double";
``rc4_own_voice_duck_enabled``).

A re-voiced clip keeps the render's own track as a bed and turns it down while a line is said (``bed_windows``). In
several clips of 사방신 ep.1 the render's own voice of the same person was still heard next to the approved voice, in
two ways the word times could not see:

1. **The turn-down came late.** A window starts at the first word the speech-to-text heard, and that time lies a little
   after the voice really starts; the fade ends only at that time, so the first syllable of the render's voice was
   heard almost at full level just before the approved one (3-1 at 0.4 s, 3-2 at 1.4 s). ``padded`` opens every window
   ``LEAD_S`` earlier and closes it ``TAIL_S`` later.
2. **Sounds nobody wrote down.** A gasp, a hum or a few mumbled sounds the speech-to-text did not write are in no window
   at all and stayed at full level (3-9 at 4.8-5.2 s and 7.6-7.8 s, 1-1 at 8.6 s, 1-4 at 5.8 s). ``voiced_spans`` finds
   every stretch of the bed with a voice in it (a pitch a person speaks at, held over several frames), so those are
   turned down too. A door, a thud or footsteps have no such pitch and stay as they are.

Measured on the episode's own renders (2026-12-20): the render's speech scored 0.73 on the pitch measure, the leaks
0.54-0.85, a door and footsteps 0.23-0.41.

Pure: works on samples given to it (``numpy`` when installed; without it no span is found and only the padding helps).
"""

from __future__ import annotations

from typing import Any

LEAD_S = 0.25  # a window opens this much before the first word heard
TAIL_S = 0.2  # and closes this much after the last
RATE = 8000  # samples per second the bed is read at
FRAME_S = 0.04  # one pitch measure per frame
PITCH_LOW_HZ = 80.0
PITCH_HIGH_HZ = 600.0  # a child's gasp (young Narin, 1-4 at 5.8 s) reaches this
VOICED_MIN = 0.5  # pitch measure (normalised autocorrelation peak) a voice reaches somewhere in its stretch
VOICED_LOW = 0.45  # and never falls below while it lasts (a voice wavers; 3-9 at 5.2 s read 0.50, 0.62, 0.47, 0.56)
LEVEL_MIN_DB = -40.0  # a frame quieter than this is never a voice
HOLD_FRAMES = 2  # a voice lasts at least this many frames in a row (a thud does not)
JOIN_S = 0.15  # voiced stretches closer than this are one
SHORTEST_LAG = 2  # samples; peaks from here up to a person's highest pitch are a beep's
BEEP_SHARE = 0.9  # a peak at a shorter lag this strong against the pitch's makes it a beep


def padded(windows: list[tuple[float, float]], duration: float | None) -> list[tuple[float, float]]:
    """Every window opened ``LEAD_S`` earlier and closed ``TAIL_S`` later, inside the clip, merged where they meet."""
    end_max = float(duration) if duration else None
    spans = sorted((max(0.0, s - LEAD_S), e + TAIL_S if end_max is None else min(end_max, e + TAIL_S))
                   for s, e in windows)
    return merge(spans)


def merge(spans: list[tuple[float, float]], join: float = 0.0) -> list[tuple[float, float]]:
    """Spans sorted and merged where they overlap or lie within ``join`` of each other."""
    out: list[tuple[float, float]] = []
    for s, e in sorted(spans):
        if e <= s:
            continue
        if out and s <= out[-1][1] + join:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return [(round(s, 3), round(e, 3)) for s, e in out]


def voiced_spans(samples: Any, rate: int = RATE) -> list[tuple[float, float]]:
    """``[(start, end)]`` seconds where the samples (mono, -1..1) hold a voice: a run of at least ``HOLD_FRAMES`` frames
    whose pitch measure in a person's range stays at ``VOICED_LOW`` or more and reaches ``VOICED_MIN``, each at least
    ``LEVEL_MIN_DB`` loud; runs joined across gaps of ``JOIN_S``. ``[]`` without numpy or samples."""
    try:
        import numpy as np
    except ImportError:  # pragma: no cover - numpy ships with the worker image
        return []
    x = np.asarray(samples, dtype=float)
    frame = int(rate * FRAME_S)
    if x.size < 2 * frame:
        return []
    low, high = int(rate / PITCH_HIGH_HZ), int(rate / PITCH_LOW_HZ)
    scores: list[float] = []
    for k in range(0, x.size - 2 * frame + 1, frame):
        seg = x[k:k + 2 * frame] - x[k:k + 2 * frame].mean()
        level = float(np.sqrt((seg ** 2).mean()))
        if level <= 0 or 20 * np.log10(level) < LEVEL_MIN_DB:
            scores.append(0.0)
            continue
        ac = np.correlate(seg, seg, "full")[seg.size - 1:] / ac_zero(seg)
        pitch = float(ac[low:high + 1].max())
        # A pitch above a person's (a keypad's beep) repeats at shorter lags as strongly: then it is no voice.
        shorter = ac[SHORTEST_LAG:low]
        peaks = shorter[1:-1][(shorter[1:-1] >= shorter[:-2]) & (shorter[1:-1] >= shorter[2:])]
        scores.append(0.0 if peaks.size and float(peaks.max()) >= BEEP_SHARE * pitch else pitch)
    return spans_of(scores)


def ac_zero(seg: Any) -> float:
    """The autocorrelation at lag 0 (the segment's energy), never 0."""
    return float((seg * seg).sum()) or 1.0


def spans_of(scores: list[float]) -> list[tuple[float, float]]:
    """The voiced spans of one pitch measure per ``FRAME_S`` frame (each measure reads that frame and the next)."""
    spans: list[tuple[float, float]] = []
    run: list[float] = []
    for i, score in enumerate([*scores, 0.0]):
        if score >= VOICED_LOW:
            run.append(score)
            continue
        if len(run) >= HOLD_FRAMES and max(run) >= VOICED_MIN:
            spans.append(((i - len(run)) * FRAME_S, (i + 1) * FRAME_S))
        run = []
    return merge(spans, JOIN_S)


def pcm_args(video: str, out_pcm: str) -> list[str]:
    """ffmpeg arguments that write the render's own track as mono 16-bit samples at ``RATE``."""
    return ["-y", "-v", "error", "-i", video, "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", out_pcm]


def samples_of(pcm: bytes) -> Any:
    """The samples (-1..1) of ``pcm_args``' output; ``[]`` without numpy."""
    try:
        import numpy as np
    except ImportError:  # pragma: no cover
        return []
    return np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(float) / 32768.0
