"""RC3 dialogue for one plan job: pure logic (#1009 R16, R17; #1030 D1-D6).

No provider, Firestore, S3 or credit calls. A plan job can span several shots; its spoken
lines are every dialogue beat in those shots' ``primary_beat_ids``, in order (``shot_lines``).
The fit math sizes a shot to the dialogue it ships with (#1030 D3, D4, D6).
"""

from __future__ import annotations

import re
from typing import Any

from app.core.lipsync_warp import STRETCH_MAX
from app.core.rc3_direction import is_item_ref
from app.core.rc3_script import UNKNOWN_SPEAKER

# Skip reasons (stable strings; the frontend maps them to labels).
NO_LINE = "no_line"
MULTI_SPEAKER = "multi_speaker"
UNKNOWN_SPEAKER_REASON = "unknown_speaker"
LINE_TOO_LONG = "line_too_long"

# Seedance starts speaking a little after frame 0; leave room for that onset (R17).
ONSET_ALLOWANCE_S = 0.5


_ELLIPSIS = r"(?:\.{2,}|…+)"


def calm_pauses(text: str) -> str:
    """The line with each ellipsis turned into a plain full stop (or dropped).

    eleven_v3 reads "..." as a ~0.9s hesitation. Measured on one line (3 samples each): the
    ellipsis ran 3.64-3.80s and missed the R17 fit on a 5s clip every time, a full stop ran
    3.16-3.26s and fit every time. A skipped clip falls back to the unsynced plain mux, so the
    spoken text (prompt, TTS, check) uses the full stop. The script itself is not touched.
    """
    out = re.sub(rf"^\s*{_ELLIPSIS}\s*", "", text)  # a leading ellipsis has nothing to pause after
    out = re.sub(rf"{_ELLIPSIS}(?=\s*[.!?,])", "", out)  # "...!" keeps the stronger mark
    out = re.sub(_ELLIPSIS, ".", out)
    return re.sub(r"\s+", " ", out).strip()


def _beat_speaker(beat: dict[str, Any]) -> str | None:
    """The single speaker of a dialogue beat, or ``None`` for none / several."""
    refs = [r for r in (beat.get("actor_refs") or []) if isinstance(r, str) and r.strip()]
    return refs[0].strip() if len(refs) == 1 else None


# Audio modes of a shot (#1030 D1).
MODE_LIPSYNC = "lipsync"  # exactly one known speaker: the #1009 lip-sync path
MODE_MUX = "mux"  # several speakers, or any unknown: every line muxed, not lip-synced


def shot_lines(
    plan_job: dict[str, Any],
    direction: dict[str, Any],
    script: dict[str, Any],
) -> dict[str, Any]:
    """Every spoken line of a plan job, with its speaker and the job's audio mode (#1030 D1).

    The one source for "what this shot says". Lines are the dialogue beats in the job's shots'
    ``primary_beat_ids``, in order, with calmed text. A line's ``speaker`` is ``None`` when the
    beat names no single known speaker (unknown, none or several ``actor_refs``).

    Returns ``{"mode", "reason", "speaker", "lines": [{"beat_id", "text", "speaker"}]}``:
    ``mode`` is ``MODE_LIPSYNC``, ``MODE_MUX`` or ``None`` (no spoken line); ``reason`` is the
    lip-sync skip reason for a mux job (``multi_speaker`` / ``unknown_speaker``); ``speaker`` is
    the single speaker of a lipsync job.
    """
    shots = {s.get("shot_id"): s for s in direction.get("shots") or []}
    beats_by_id = {
        b.get("beat_id"): b
        for scene in script.get("scenes") or []
        for b in scene.get("beats") or []
    }

    lines: list[dict[str, Any]] = []
    for shot_id in plan_job.get("shot_ids") or []:
        for beat_id in (shots.get(shot_id) or {}).get("primary_beat_ids") or []:
            beat = beats_by_id.get(beat_id)
            if not beat or beat.get("kind") != "dialogue":
                continue
            text = calm_pauses(beat.get("text") or "")
            if not text:
                continue
            speaker = _beat_speaker(beat)
            if speaker and is_item_ref(speaker):
                continue  # an item is not heard (#1039 D6)
            lines.append(
                {
                    "beat_id": beat["beat_id"],
                    "text": text,
                    "speaker": None if speaker == UNKNOWN_SPEAKER else speaker,
                }
            )
    if not lines:
        return {"mode": None, "reason": None, "speaker": None, "lines": []}

    real = {line["speaker"] for line in lines if line["speaker"]}
    if len(real) > 1:
        return {"mode": MODE_MUX, "reason": MULTI_SPEAKER, "speaker": None, "lines": lines}
    # No usable speaker, or a spoken line nobody can be voiced for.
    if not real or any(line["speaker"] is None for line in lines):
        return {"mode": MODE_MUX, "reason": UNKNOWN_SPEAKER_REASON, "speaker": None, "lines": lines}
    return {"mode": MODE_LIPSYNC, "reason": None, "speaker": next(iter(real)), "lines": lines}


def spoken_line(
    plan_job: dict[str, Any],
    direction: dict[str, Any],
    script: dict[str, Any],
) -> str | None:
    """What a plan job says, as the text a clip records to tell a later edit (#1027 S12).

    One line per dialogue beat in the job's shots, in order: the beat's single known speaker (empty
    for unknown, none or several), a tab, then the beat's own text. ``None`` when the job speaks
    nothing. Same beat selection as ``shot_lines``, so a shot with several speakers is compared on
    every line; the text is the script's, not ``calm_pauses``-ed, so the frontend can mirror it
    without the ellipsis rules (the calm is a pure function of the text).
    """
    shots = {s.get("shot_id"): s for s in direction.get("shots") or []}
    beats_by_id = {
        b.get("beat_id"): b
        for scene in script.get("scenes") or []
        for b in scene.get("beats") or []
    }
    lines: list[str] = []
    for shot_id in plan_job.get("shot_ids") or []:
        for beat_id in (shots.get(shot_id) or {}).get("primary_beat_ids") or []:
            beat = beats_by_id.get(beat_id)
            if not beat or beat.get("kind") != "dialogue":
                continue
            text = (beat.get("text") or "").strip()
            if not text:
                continue
            speaker = _beat_speaker(beat)
            lines.append(f"{'' if speaker in (None, UNKNOWN_SPEAKER) else speaker}\t{text}")
    return "\n".join(lines) if lines else None


def job_line(
    plan_job: dict[str, Any],
    direction: dict[str, Any],
    script: dict[str, Any],
) -> dict[str, Any]:
    """The dialogue a plan job lip-syncs, or why lip-sync is skipped (built on ``shot_lines``).

    Returns ``{"text", "speaker", "beats": [{"id", "text"}]}`` on success (``beats`` is the
    shape ``lipsync_warp.beat_timing`` takes), else ``{"skip": <reason>}``.
    """
    found = shot_lines(plan_job, direction, script)
    if found["mode"] is None:
        return {"skip": NO_LINE}
    if found["mode"] == MODE_MUX:
        return {"skip": found["reason"]}
    beats = [{"id": line["beat_id"], "text": line["text"]} for line in found["lines"]]
    return {
        "text": " ".join(b["text"] for b in beats),
        "speaker": found["speaker"],
        "beats": beats,
    }


# Measured on one shot, one voice, 5s clips, 2 renders per length (2026-11-09): Seedance said a
# 2.6s, 3.7s and 4.0s v3 line in full 6 of 6 times, always finishing 0.24-0.66s before the end of
# the clip. Beyond 4.04s and for other clip lengths there is no data.
TESTED_CLIP_SEC = 5.0
CLIP_TAIL_S = 1.0


def max_line_sec(
    duration_sec: float,
    stretch_max: float = STRETCH_MAX,
    onset_sec: float = ONSET_ALLOWANCE_S,
) -> float:
    """The longest v3 line (end of its last word) a clip of ``duration_sec`` may carry (R17).

    The measured rule for a 5s clip is ``duration - 1.0``; the stretch bound
    ``(duration - onset) / stretch_max`` (the original, stricter guess) still applies to any
    other length, and the more permissive of the two wins at 5s only.
    """
    stretch_bound = (duration_sec - onset_sec) / stretch_max
    if abs(duration_sec - TESTED_CLIP_SEC) < 1e-6:
        return max(stretch_bound, duration_sec - CLIP_TAIL_S)
    return stretch_bound


def fits_duration(
    line_sec: float,
    duration_sec: float,
    stretch_max: float = STRETCH_MAX,
    onset_sec: float = ONSET_ALLOWANCE_S,
) -> bool:
    """True when the v3 line fits the clip (R17), judged by ``max_line_sec``."""
    return line_sec <= max_line_sec(duration_sec, stretch_max, onset_sec)


# --- Audio V6 (intent rc3-shots-with-two-speakers-ship-silent): a job's lines, in order ---------

MODE_LIPSYNC = "lipsync"   # the first line is lip-synced; later lines are laid after it
MODE_LAYERS = "layers"     # no mouth moves; every line is laid in order
MODE_NONE = "none"
LAYERED = "layered"        # the skip reason of a job whose lines are all laid
VOICEOVER = "voiceover"
_CUT_OFF = re.compile(r"(?:[\u2014\u2013\u2015-]|\.{2,}|\u2026)\s*[\"'\u201d\u2019\u300d\u300f)]*\s*$")


def spoken_text(text: str, keep_pauses: bool) -> str:
    """The line as voiced: ``calm_pauses`` without V6; with it, each ellipsis stays as a pause
    (the ellipsis character, which eleven_v3 reads as a hesitation)."""
    if not keep_pauses:
        return calm_pauses(text)
    out = re.sub(rf"^\s*{_ELLIPSIS}\s*", "", text or "")
    out = re.sub(_ELLIPSIS, "\u2026", out)
    return re.sub(r"\s+", " ", out).strip()


def pauses(text: str) -> int:
    """How many pauses (ellipses) the line holds after its first word."""
    return len(re.findall(_ELLIPSIS, re.sub(rf"^\s*{_ELLIPSIS}", "", text or "")))


def cut_off(text: str) -> bool:
    """The line ends on a dash or an ellipsis: whoever speaks next interrupts it."""
    return bool(_CUT_OFF.search(text or ""))


def job_lines(
    plan_job: dict[str, Any],
    direction: dict[str, Any],
    script: dict[str, Any],
    in_frame: dict[str, list[str] | None] | None = None,
    *,
    keep_pauses: bool = True,
) -> dict[str, Any]:
    """Every line a plan job speaks, in order, and how the clip plays them.

    ``{"mode", "lines": [{lineId, beatIds, shotId, speaker, delivery, text, onScreen, interrupts,
    pauses, voiceable}], "main": [line indices lip-synced together], "layers": [the other
    voiceable indices]}``. ``in_frame`` maps a shot to who is visible (None: unknown, taken as
    on screen, which is the behaviour before V6).

    The rule: a job lip-syncs at most one speaker, the first line's, and only when that line is
    spoken by someone on screen; the lines that follow it by the same speaker join it; every
    other voiceable line is laid in order after it. A job whose first line cannot be lip-synced
    lays all its lines over a render with every mouth closed.
    """
    shots = {s.get("shot_id"): s for s in direction.get("shots") or []}
    beats_by_id = {b.get("beat_id"): b for scene in script.get("scenes") or [] for b in scene.get("beats") or []}
    lines: list[dict[str, Any]] = []
    for shot_id in plan_job.get("shot_ids") or []:
        visible = (in_frame or {}).get(shot_id)
        for beat_id in (shots.get(shot_id) or {}).get("primary_beat_ids") or []:
            beat = beats_by_id.get(beat_id)
            if not beat or beat.get("kind") != "dialogue":
                continue
            text = spoken_text(beat.get("text") or "", keep_pauses)
            if not text:
                continue
            speaker = _beat_speaker(beat)
            voiceable = bool(speaker) and speaker != UNKNOWN_SPEAKER
            lines.append(
                {
                    "lineId": beat_id,
                    "beatIds": [beat_id],
                    "shotId": shot_id,
                    "speaker": speaker if voiceable else None,
                    "delivery": beat.get("delivery") or "spoken",
                    "text": text,
                    "onScreen": None if visible is None or not voiceable else speaker in visible,
                    "interrupts": None,
                    "pauses": pauses(beat.get("text") or ""),
                    "voiceable": voiceable,
                }
            )
    for previous, line in zip(lines, lines[1:], strict=False):
        if previous["speaker"] != line["speaker"] and cut_off(previous["text"]):
            line["interrupts"] = previous["lineId"]
    voiceable = [i for i, line in enumerate(lines) if line["voiceable"]]
    if not voiceable:
        return {"mode": MODE_NONE, "lines": lines, "main": [], "layers": []}
    first = lines[voiceable[0]]
    if voiceable[0] == 0 and first["delivery"] != VOICEOVER and first["onScreen"] is not False:
        main = [0]
        for i in range(1, len(lines)):
            line = lines[i]
            if line["speaker"] == first["speaker"] and line["delivery"] == first["delivery"] and line["voiceable"]:
                main.append(i)
            else:
                break
        layers = [i for i in voiceable if i not in main]
        return {"mode": MODE_LIPSYNC, "lines": lines, "main": main, "layers": layers}
    return {"mode": MODE_LAYERS, "lines": lines, "main": [], "layers": voiceable}


# Who the viewer sees saying a line (``line_sources``).
MOUTH = "mouth"          # someone in the picture
OFF_SCREEN = "offscreen"  # someone out of the picture
NARRATION = "narration"  # a voice-over, or a line of nobody known


def line_source(line: dict[str, Any]) -> str:
    """One ``job_lines`` line: whether a visible mouth says it. Someone not known to be out of the picture is in it."""
    if not line.get("voiceable") or line.get("delivery") == VOICEOVER:
        return NARRATION
    return OFF_SCREEN if line.get("onScreen") is False else MOUTH


def line_sources(
    plan_job: dict[str, Any], direction: dict[str, Any], script: dict[str, Any],
    in_frame: dict[str, list[str] | None] | None = None,
) -> dict[str, str]:
    """``{beat_id: MOUTH | OFF_SCREEN | NARRATION}`` for every line the job speaks."""
    return {line["lineId"]: line_source(line) for line in job_lines(plan_job, direction, script, in_frame)["lines"]}


def main_line(found: dict[str, Any]) -> dict[str, Any]:
    """``job_line``'s shape for a ``job_lines`` result: the lip-synced line, or a skip."""
    if found["mode"] != MODE_LIPSYNC:
        return {"skip": NO_LINE if found["mode"] == MODE_NONE else LAYERED}
    lines = [found["lines"][i] for i in found["main"]]
    beats = [{"id": line["lineId"], "text": line["text"]} for line in lines]
    return {"text": " ".join(b["text"] for b in beats), "speaker": lines[0]["speaker"], "beats": beats}
# ---------------------------------------------------------------------------
# #1030 D3, D4, D6: fit a shot to its dialogue
# ---------------------------------------------------------------------------

LINE_GAP_S = 0.3  # silence between two muxed lines
MUX_SPEEDUP_MAX = 1.15  # fastest the muxed dialogue track may be played
MUX_TAIL_S = 0.3  # the muxed dialogue ends this long before the clip does
LENGTH_GRID = (5, 8, 10)  # rc3_video.REQUEST_DURATIONS_SEC (kept here so this module stays leaf)


def dialogue_need(mode: str, v3_sec: float | None, v2_secs: list[float]) -> float:
    """Seconds of dialogue a shot ships with (D3).

    ``lipsync``: the longer of the v3 line and its v2 fallback. ``mux``: the v2 lines end to end
    with ``LINE_GAP_S`` between them.
    """
    if mode == MODE_LIPSYNC:
        return max([v3_sec or 0.0, *v2_secs])
    return sum(v2_secs) + LINE_GAP_S * max(len(v2_secs) - 1, 0)


def mux_fits(need_sec: float, length_sec: float) -> bool:
    """D4: a muxed track of ``need_sec`` fits a clip at up to ``MUX_SPEEDUP_MAX``."""
    return need_sec / MUX_SPEEDUP_MAX <= length_sec - MUX_TAIL_S + 1e-9


def fits_length(
    mode: str,
    v3_sec: float | None,
    v2_secs: list[float],
    length_sec: float,
    stretch_max: float = STRETCH_MAX,
) -> bool:
    """D4: ``lipsync`` needs the v3 rule and the v2 mux rule; ``mux`` the mux rule only."""
    if mode == MODE_LIPSYNC:
        return fits_duration(v3_sec or 0.0, length_sec, stretch_max) and mux_fits(
            max(v2_secs, default=0.0), length_sec
        )
    return mux_fits(dialogue_need(mode, v3_sec, v2_secs), length_sec)


def min_length(
    mode: str,
    v3_sec: float | None,
    v2_secs: list[float],
    grid: tuple[int, ...] = LENGTH_GRID,
    stretch_max: float = STRETCH_MAX,
) -> int | None:
    """The smallest grid length the shot's dialogue fits (D4), or ``None`` when none does."""
    for length in sorted(grid):
        if fits_length(mode, v3_sec, v2_secs, length, stretch_max):
            return length
    return None


def too_long_detail(
    mode: str,
    v3_sec: float | None,
    v2_secs: list[float],
    longest: int = max(LENGTH_GRID),
    stretch_max: float = STRETCH_MAX,
) -> tuple[float, float]:
    """``(lineSec, limitSec)`` for a shot that fits no length (D5): the measure that missed."""
    if mode == MODE_LIPSYNC and not fits_duration(v3_sec or 0.0, longest, stretch_max):
        return v3_sec or 0.0, max_line_sec(longest, stretch_max)
    need = max(v2_secs, default=0.0) if mode == MODE_LIPSYNC else dialogue_need(mode, v3_sec, v2_secs)
    return need, (longest - MUX_TAIL_S) * MUX_SPEEDUP_MAX


def mux_factor(need_sec: float, duration_sec: float) -> float | None:
    """D6: the speed-up that ends the muxed track ``MUX_TAIL_S`` before the clip's end.

    ``1.0`` when it already fits, the smallest factor up to ``MUX_SPEEDUP_MAX`` otherwise, and
    ``None`` when even that is not enough (the clip stops before its render).
    """
    room = duration_sec - MUX_TAIL_S
    if room <= 0:
        return None
    if need_sec <= room:
        return 1.0
    factor = need_sec / room
    return factor if factor <= MUX_SPEEDUP_MAX + 1e-9 else None
