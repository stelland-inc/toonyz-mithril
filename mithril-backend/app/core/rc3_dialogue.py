"""RC3 dialogue line for one plan job: pure logic (#1009 R16, R17).

No provider, Firestore, S3 or credit calls. A plan job can span several shots; the spoken
line is every dialogue beat in those shots' ``primary_beat_ids``, in order.
"""

from __future__ import annotations

import re
from typing import Any

from app.core.lipsync_warp import STRETCH_MAX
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


def job_line(
    plan_job: dict[str, Any],
    direction: dict[str, Any],
    script: dict[str, Any],
) -> dict[str, Any]:
    """The dialogue a plan job speaks, or why lip-sync is skipped.

    Returns ``{"text", "speaker", "beats": [{"id", "text"}]}`` on success (``beats`` is the
    shape ``lipsync_warp.beat_timing`` takes), else ``{"skip": <reason>}``.
    """
    shots = {s.get("shot_id"): s for s in direction.get("shots") or []}
    beats_by_id = {
        b.get("beat_id"): b
        for scene in script.get("scenes") or []
        for b in scene.get("beats") or []
    }

    spoken: list[dict[str, Any]] = []
    for shot_id in plan_job.get("shot_ids") or []:
        for beat_id in (shots.get(shot_id) or {}).get("primary_beat_ids") or []:
            beat = beats_by_id.get(beat_id)
            if beat and beat.get("kind") == "dialogue" and calm_pauses(beat.get("text") or ""):
                spoken.append(beat)
    if not spoken:
        return {"skip": NO_LINE}

    speakers = [_beat_speaker(b) for b in spoken]
    real = {s for s in speakers if s and s != UNKNOWN_SPEAKER}
    if len(real) > 1:
        return {"skip": MULTI_SPEAKER}
    # No usable speaker, or a spoken line nobody can be voiced for.
    if not real or any(s is None or s == UNKNOWN_SPEAKER for s in speakers):
        return {"skip": UNKNOWN_SPEAKER_REASON}

    beats = [{"id": b["beat_id"], "text": calm_pauses(b["text"])} for b in spoken]
    return {
        "text": " ".join(b["text"] for b in beats),
        "speaker": next(iter(real)),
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
_CUT_OFF = re.compile(r"(?:[\u2014\u2013\u2015-]|\.{2,}|\u2026)\s*[\"'\u300d\u300f)]*\s*$")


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


def main_line(found: dict[str, Any]) -> dict[str, Any]:
    """``job_line``'s shape for a ``job_lines`` result: the lip-synced line, or a skip."""
    if found["mode"] != MODE_LIPSYNC:
        return {"skip": NO_LINE if found["mode"] == MODE_NONE else LAYERED}
    lines = [found["lines"][i] for i in found["main"]]
    beats = [{"id": line["lineId"], "text": line["text"]} for line in lines]
    return {"text": " ".join(b["text"] for b in beats), "speaker": lines[0]["speaker"], "beats": beats}
