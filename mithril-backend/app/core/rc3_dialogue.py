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
