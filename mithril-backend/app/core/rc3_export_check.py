"""The export contract: is this cut a deliverable? (audit P0.4, VOX-03/04/05, DUR-04)

On 2026-11-13 the final cut was 80 s for a 60 s target and carried a silent audio track under
burned-in dialogue captions. Nothing checked either: the package's ``contracts.check_final`` had no
caller, the recorded length was computed rather than measured, and any clip without audio was
filled with ``anullsrc``. This module builds the export manifest from the measured export:

- ``timeline``: the cut as ``check_final`` reads it, in frames: each clip's range and source trim,
  and each dialogue line where it lands, cut to what is visible;
- ``manifest``: the measured length against the target, every dialogue beat of the script
  (placed, audible, truncated, or left out), the package's ``check_final`` codes, and a verdict.

Verdicts: ``pass``; ``blocked`` (a reason below, which the PD may accept with a written reason);
``draft`` (the PD chose a silent draft: never the project's final video).

Pure logic: the handler measures (ffprobe, volumedetect) and passes the numbers in.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.video_cut import CutClip, clamp_rate, clamp_trim
from app.prompts.rc3 import contracts
from app.runtime.errors import STATE_UNAVAILABLE

FPS = 24
# A line whose span in the export averages below this is silence, not a quiet line (the
# 2026-11-13 cut measured -91 dB).
INAUDIBLE_DB = -50.0

DIALOGUE_NOT_AUDIBLE = "DIALOGUE_NOT_AUDIBLE"
DIALOGUE_LEFT_OUT = "DIALOGUE_LEFT_OUT"
LENGTH_OUT_OF_TOLERANCE = "LENGTH_OUT_OF_TOLERANCE"
# check_final codes that mean the viewer loses dialogue. FINAL_DIALOGUE_ORDER is recorded only: a line
# voiced without lip-sync has no timing to place, so the order check cannot see it; whether every line
# is in the cut and audible is DIALOGUE_LEFT_OUT and DIALOGUE_NOT_AUDIBLE.
BLOCKING_FINAL = ("SPEECH_TRUNCATION", "FINAL_AUDIO_MEASUREMENT_MISSING")
# RC4 SA-P4 P4-C-4 (owner decision QPC4-1 c): the verified scene state of the episode could not be read, so the
# sound was not mixed. The runtime's own code (``app.runtime.errors``), never a copy.
BLOCKING = (DIALOGUE_NOT_AUDIBLE, DIALOGUE_LEFT_OUT, LENGTH_OUT_OF_TOLERANCE, *BLOCKING_FINAL, STATE_UNAVAILABLE)


def tolerance_sec(target_sec: float) -> float:
    return max(3.0, 0.1 * target_sec)


@dataclass(frozen=True)
class Placement:
    beat_id: str
    shot_id: str
    start_sec: float  # in the export
    end_sec: float
    full_frames: int  # the whole line's length, as it would play at this clip's rate
    truncated: bool


def _f(seconds: float) -> int:
    return int(round(seconds * FPS))


def timeline(
    shot_ids: list[str],
    cut_clips: list[CutClip],
    timings: list[list[dict[str, Any]]],
    script_hash: str | None,
) -> tuple[dict[str, Any], dict[str, int], dict[str, int], list[Placement]]:
    """``(t, measured_audio_frames, measured_media_frames, placements)`` for ``check_final``.

    ``timings`` is parallel to ``shot_ids``: each clip's ``dialogueTiming`` ({beatId, startSec,
    endSec} in source seconds). A line is placed by its visible part after trim and rate.

    A shot can be in the cut more than once (a split clip, a copy). A line that a split cuts in two
    and that plays on without a gap (the second entry starts in the export and in the source where
    the first ended) is one placement, not two truncated ones. A copy places its lines again.
    """
    cursor = 0.0
    clips: list[dict[str, Any]] = []
    dialogue: list[dict[str, Any]] = []
    audio_frames: dict[str, int] = {}
    media_frames: dict[str, int] = {}
    placements: list[Placement] = []
    # The last placed line: (beat, shot, its visible end in source seconds, its start frame).
    last: tuple[str, str, float, int] | None = None
    for shot_id, clip, lines in zip(shot_ids, cut_clips, timings, strict=True):
        start, end = clamp_trim(clip.trim_in, clip.trim_out, clip.source_duration)
        rate = clamp_rate(clip.playback_rate)
        out_sec = (end - start) / rate
        clips.append({
            "media_id": shot_id,
            "start_frame": _f(cursor),
            "end_frame": _f(cursor + out_sec),
            "source_in_frame": _f(start),
            "source_out_frame": _f(end),
        })
        media_frames[shot_id] = _f(clip.source_duration)

        def at(source_sec: float, base: float = cursor, s: float = start, r: float = rate) -> float:
            return base + (source_sec - s) / r

        for line in sorted(lines, key=lambda x: float(x.get("startSec") or 0.0)):
            beat_id, line_start, line_end = line.get("beatId"), line.get("startSec"), line.get("endSec")
            if not beat_id or line_start is None or line_end is None or line_end <= line_start:
                continue
            visible_start, visible_end = max(float(line_start), start), min(float(line_end), end)
            if visible_end <= visible_start:
                continue  # trimmed away entirely: the beat is missing from the export
            full = _f(at(float(line_end))) - _f(at(float(line_start)))
            a, b = _f(at(visible_start)), _f(at(visible_end))
            audio_frames[beat_id] = full
            if (
                last is not None and dialogue and last[0] == beat_id and last[1] == shot_id
                and abs(last[2] - visible_start) < 1e-6 and abs(dialogue[-1]["end_frame"] - a) <= 1
            ):
                # The rest of the line, right after its first part: one placement.
                a = last[3]
                dialogue[-1]["end_frame"] = b
                placements[-1] = Placement(beat_id, shot_id, a / FPS, b / FPS, full, b - a < full)
            else:
                dialogue.append({"beat_id": beat_id, "start_frame": a, "end_frame": b})
                placements.append(Placement(beat_id, shot_id, a / FPS, b / FPS, full, b - a < full))
            last = (beat_id, shot_id, visible_end, a)
        cursor += out_sec
    t = {"script_hash": script_hash, "clips": clips, "dialogue": dialogue, "overlays": []}
    return t, audio_frames, media_frames, placements


def dialogue_beats(script: dict[str, Any]) -> list[str]:
    """Every dialogue beat of the script, in order (what ``check_final`` expects placed)."""
    return [b["beat_id"] for b in contracts.beats(script) if b.get("kind") == "dialogue"]


def manifest(
    *,
    script: dict[str, Any],
    script_hash: str | None,
    shot_ids: list[str],
    cut_clips: list[CutClip],
    timings: list[list[dict[str, Any]]],
    beat_shots: dict[str, str],
    clip_audio: dict[str, str | None],
    span_volumes: dict[str, float | None],
    measured: dict[str, Any],
    target_sec: float | None,
    audio_mode: str | None,
    state_unavailable: bool = False,
) -> dict[str, Any]:
    """The export manifest written on the cut doc as ``manifest``.

    ``beat_shots``: dialogue beat to the shot of this cut that speaks it (absent: not in the cut).
    ``clip_audio``: shot to its clip's ``dialogueAudio``. ``span_volumes``: beat to the mean volume
    (dB) of its placed span in the export. ``measured``: ffprobe of the export. ``state_unavailable``:
    the cut's sound was not mixed because the verified scene state could not be read (SA-P4 P4-C-4).
    """
    t, audio_frames, media_frames, placements = timeline(shot_ids, cut_clips, timings, script_hash)
    total_frames = t["clips"][-1]["end_frame"] if t["clips"] else 0
    has_script = bool(script and script.get("scenes"))
    # The cut's own length is the target here: check_final then checks the timeline is whole.
    # The episode target is checked below with its tolerance.
    final_codes = (
        contracts.check_final(t, script, total_frames, audio_frames, [], media_frames) if has_script else []
    )
    placed = {p.beat_id: p for p in placements}

    lines = []
    for beat_id in dialogue_beats(script) if has_script else []:
        shot = beat_shots.get(beat_id)
        p = placed.get(beat_id)
        volume = span_volumes.get(beat_id)
        lines.append({
            "beatId": beat_id,
            "shotId": shot,
            "inCut": shot is not None,
            "placed": p is not None,
            "startSec": round(p.start_sec, 2) if p else None,
            "endSec": round(p.end_sec, 2) if p else None,
            "truncated": bool(p and p.truncated),
            "meanVolumeDb": volume,
            # Placed lines are measured on their own span; a voiced clip with no line timing (voice laid
            # without lip-sync) is measured over the clip's span.
            "audible": bool(
                volume is not None and volume > INAUDIBLE_DB
                and (p is not None or clip_audio.get(shot) == "voice")
            ),
            "clipAudio": clip_audio.get(shot) if shot else None,
        })

    codes = list(final_codes)
    if any(line["inCut"] and not line["audible"] for line in lines):
        codes.append(DIALOGUE_NOT_AUDIBLE)
    if any(not line["inCut"] for line in lines):
        codes.append(DIALOGUE_LEFT_OUT)
    duration = measured.get("durationSec")
    length: dict[str, Any] = {"measuredSec": duration, "targetSec": target_sec}
    if target_sec and duration is not None:
        delta = round(duration - target_sec, 2)
        length.update({"deltaSec": delta, "toleranceSec": round(tolerance_sec(target_sec), 2)})
        if abs(delta) > tolerance_sec(target_sec):
            codes.append(LENGTH_OUT_OF_TOLERANCE)
    if state_unavailable:
        codes.append(STATE_UNAVAILABLE)
    codes = sorted(set(codes))
    blocking = [c for c in codes if c in BLOCKING]
    verdict = "draft" if audio_mode == "silent_draft" else ("blocked" if blocking else "pass")
    return {
        "version": 1,
        "measured": measured,
        "length": length,
        "audioMode": audio_mode or "voiced",
        "lines": lines,
        "silentLines": [x["beatId"] for x in lines if x["inCut"] and not x["audible"]],
        "leftOutLines": [x["beatId"] for x in lines if not x["inCut"]],
        "checkFinal": final_codes,
        "codes": codes,
        "blocking": blocking,
        "verdict": verdict,
        "override": None,
    }


def is_deliverable(manifest_doc: dict[str, Any] | None) -> bool:
    """A cut may become the project's final video: it passed, or the PD accepted it with a reason."""
    if not manifest_doc:
        return False
    if manifest_doc.get("verdict") == "pass":
        return True
    return manifest_doc.get("verdict") == "blocked" and bool((manifest_doc.get("override") or {}).get("reason"))
