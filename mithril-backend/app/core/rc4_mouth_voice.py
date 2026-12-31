"""Every mouth speaks with its approved voice, on its own mouth's timing (owner review, 2026-12-20).

A first-frame render says its lines with the video model's own voices; the re-voice lays the approved voices over it. Three
things went wrong on 사방신 ep.1, and none of them was about that story:

1. **A clip with two speakers in the picture kept the video model's voices** (the re-voice laid one speaker only), so the
   same person sounded different from one clip to the next (1-1 against 1-3, 3-3 against 3-2). ``chain`` joins every
   speaker's approved take into one line, in order, so the warp lays each piece on the mouth that says it.
2. **A good warp was thrown away for one fast word**: the strict check refuses a whole line when one word has to be
   played faster than 1.35x, or comes 100 ms early, and the line was then laid unwarped, seconds off the mouths.
   ``relaxed`` accepts a warp within what still looks and sounds right (0.5x-2.0x, 120 ms early, 200 ms late), which is
   always closer to the mouths than no warp.
3. **An unwarped line was laid at the render's first sound**, not where its mouth says it (a sigh at 0.5 s put the line
   2 s ahead of the mouth), and could run past the clip's end, cutting its last word. ``line_onset`` finds where the
   line itself starts in what the render said; ``fit`` keeps the line inside the clip.

Pure: no I/O. Text is compared by letters and digits only, so Korean, English or any other script reads the same way.
"""

from __future__ import annotations

from typing import Any

from app.core import lipsync_warp as warp

# A warp past the strict check is still used within these limits: atempo's single-stage range, and a little past what
# ITU-R BT.1359 calls acceptable (90 ms early, 185 ms late; a viewer starts to notice at 45 and 125), since the line
# laid without the warp would be further off.
RELAXED_TEMPO_MIN = 0.5
RELAXED_TEMPO_MAX = 2.0
RELAXED_EARLY_MS = 120
RELAXED_LATE_MS = 200
RELAXABLE = frozenset({warp.STRETCH_OUT_OF_RANGE, warp.SYNC_OVER_LIMIT})

CHAIN_GAP_S = 0.3  # silence between two speakers' takes in the chained line
CLIP_TAIL_S = 0.15  # a laid line ends this long before the clip does
FIT_SPEEDUP_MAX = 1.35  # the most an unwarped line is sped up to fit the clip
ONSET_MATCH_MAX = 0.35  # a span heard this far from the line (letter error rate) is not the line


def enabled(settings: Any) -> bool:
    return bool(getattr(settings, "rc4_mouth_voice_enabled", False))


def relaxed(reasons: list[str], segments: list[dict], shipped_words: list[dict] | None,
            seed_words: list[dict]) -> bool:
    """Whether a warp the strict check refused is still laid: only tempo or timing failed, every piece is within
    0.5x-2.0x, and every word starts within 120 ms early / 200 ms late of the mouth's word."""
    if not reasons or not set(reasons) <= RELAXABLE or not segments:
        return False
    if any(not (RELAXED_TEMPO_MIN <= s["tempo"] <= RELAXED_TEMPO_MAX) for s in segments):
        return False
    errors = warp.word_errors_ms(shipped_words or [], seed_words)
    if not errors:
        return False
    return max(errors) <= RELAXED_LATE_MS and -min(errors) <= RELAXED_EARLY_MS


def line_onset(text: str, seed_words: list[dict]) -> float | None:
    """When the render starts saying ``text``: the first word of the run of heard words closest to it.

    The render may add a sound before the line (``어?``, a sigh) or drop its cut-off end, so the run is searched over
    every start and length; ``None`` when nothing heard is close enough to be the line."""
    want = warp._norm(text)
    if not want or not seed_words:
        return None
    best: tuple[float, int] | None = None
    for i in range(len(seed_words)):
        heard = ""
        for j in range(i, len(seed_words)):
            heard += warp._norm(str(seed_words[j].get("text") or ""))
            if len(heard) > 2 * len(want):
                break
            score = warp._edit_distance(want, heard) / len(want)
            if best is None or score < best[0] - 1e-9:
                best = (score, i)
    if best is None or best[0] > ONSET_MATCH_MAX:
        return None
    return max(0.0, float(seed_words[best[1]].get("start") or 0.0))


def fit(onset: float, line_sec: float, clip_sec: float) -> tuple[float, float]:
    """``(onset, tempo)`` that keep a laid line inside the clip and as near the mouth as it can be: sped up first (at
    most 1.35x, the warp's own limit), then moved earlier only as far as it still must. Moving it first had the voice
    start a second before the mouth (shot 3-1, 2026-12-20). A line still too long after both starts at 0 and ends at the
    clip's end (the mux trims it); nothing is moved when it fits."""
    room = max(0.0, clip_sec - CLIP_TAIL_S)
    if line_sec <= 0 or onset + line_sec <= room:
        return round(onset, 3), 1.0
    tempo = min(FIT_SPEEDUP_MAX, line_sec / (room - onset)) if room > onset else FIT_SPEEDUP_MAX
    return round(max(0.0, room - line_sec / tempo), 3), round(tempo, 4)


def chained(lines: list[dict[str, Any]]) -> bool:
    """Whether a shot's lines are all said by mouths in the picture, by known speakers, so they can be chained into one
    warped line (``rc3_dialogue.job_lines`` lines). One speaker alone is the ordinary path."""
    from app.core import rc3_dialogue

    if len(lines) < 2 or len({line.get("speaker") for line in lines}) < 2:
        return False
    return all(line.get("voiceable") and rc3_dialogue.line_source(line) == rc3_dialogue.MOUTH for line in lines)


def chain(takes: list[tuple[float, list[dict]]], gap: float = CHAIN_GAP_S) -> tuple[list[float], list[dict]]:
    """Where each take starts in the chained line and the chained word times. ``takes``: ``(seconds, words)`` in order."""
    offsets: list[float] = []
    words: list[dict] = []
    cursor = 0.0
    for seconds, take_words in takes:
        offsets.append(round(cursor, 3))
        words.extend({**w, "start": round(w["start"] + cursor, 3), "end": round(w["end"] + cursor, 3)}
                     for w in take_words)
        cursor += max(0.0, seconds) + gap
    return offsets, words


def chain_args(paths: list[str], offsets: list[float], out_wav: str) -> list[str]:
    """ffmpeg arguments that lay every take at its offset into one mono WAV (the chained line)."""
    inputs: list[str] = []
    chains: list[str] = []
    for i, (path, offset) in enumerate(zip(paths, offsets, strict=True)):
        inputs += ["-i", path]
        delay = round(offset * 1000)
        chains.append(f"[{i}:a]aformat=sample_rates=44100:channel_layouts=mono,adelay={delay}:all=1[t{i}]")
    labels = "".join(f"[t{i}]" for i in range(len(paths)))
    mix = f"{labels}amix=inputs={len(paths)}:normalize=0:duration=longest[a]"
    return ["-y", "-v", "error", *inputs, "-filter_complex", ";".join([*chains, mix]), "-map", "[a]",
            "-c:a", "pcm_s16le", out_wav]


def tempo_args(line_path: str, tempo: float, out_path: str) -> list[str]:
    """ffmpeg arguments that play a line ``tempo`` times faster, pitch kept."""
    return ["-y", "-v", "error", "-i", line_path, "-filter:a", f"atempo={tempo:.4f}", out_path]
