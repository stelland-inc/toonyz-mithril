"""Pure helpers for the RC3 music track (#1044 D3-D5): no I/O, no genai, no credits.

Scene purposes in, a clamped length and the ElevenLabs request body out; the model's brief is
parsed and capped here so the handler stays orchestration only.
"""

from __future__ import annotations

import json
import math

from app.prompts.rc3_music import MAX_MOODS, MAX_PROMPT_CHARS

MIN_LENGTH_SEC = 10
MAX_LENGTH_SEC = 180
MUSIC_MODEL_ID = "music_v2_5"
OUTPUT_FORMAT = "mp3_44100_128"
MAX_PURPOSES = 60
MAX_PURPOSE_CHARS = 300


class BriefError(ValueError):
    """The model's brief is unusable (becomes a failed track, nothing booked for the track)."""


def scene_purposes(script: object) -> list[str]:
    """``script.scenes[].purpose`` in order; blanks dropped, count and length capped."""
    scenes = script.get("scenes") if isinstance(script, dict) else None
    out: list[str] = []
    for scene in scenes or []:
        purpose = scene.get("purpose") if isinstance(scene, dict) else None
        if isinstance(purpose, str) and purpose.strip():
            out.append(purpose.strip()[:MAX_PURPOSE_CHARS])
    return out[:MAX_PURPOSES]


def timed_purposes(script: object, length_sec: int) -> list[str]:
    """``scene_purposes`` with the seconds each scene takes up in a video of ``length_sec``: ``(0-14 s) ...``, from the
    script's own scene estimates (audit gap 10). A scene without a purpose keeps its time; without estimates the scenes
    are as in ``scene_purposes``."""
    scenes = [s for s in (script.get("scenes") if isinstance(script, dict) else None) or [] if isinstance(s, dict)]
    lengths = [s.get("estimated_duration_sec") for s in scenes]
    if not all(isinstance(sec, int | float) and not isinstance(sec, bool) and sec > 0 for sec in lengths):
        return scene_purposes(script)
    out, at, total = [], 0.0, sum(lengths)
    for scene, sec in zip(scenes, lengths, strict=True):
        start, at = at, at + sec
        for purpose in scene_purposes({"scenes": [scene]}):
            out.append(f"({round(start / total * length_sec)}-{round(at / total * length_sec)} s) {purpose}")
    return out[:MAX_PURPOSES]


def round_length_sec(length_sec: float | None) -> int:
    """Whole seconds, rounded up, inside the provider's and the cut's limits (D4)."""
    try:
        value = float(length_sec)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return MIN_LENGTH_SEC
    if not math.isfinite(value):
        return MIN_LENGTH_SEC
    return max(MIN_LENGTH_SEC, min(MAX_LENGTH_SEC, math.ceil(value)))


def music_cost_usd(length_sec: float, cost_per_min: float) -> float:
    """D5: the asked length at the API's per-minute price."""
    return length_sec / 60 * cost_per_min


def compose_body(prompt: str, length_sec: float, composition_plan: dict | None = None) -> dict:
    """The ElevenLabs ``POST /v1/music`` body: instrumental, ``music_v2_5``, exact length. ``composition_plan``: the
    track's parts with their own lengths (``rc4_story_music``), sent in place of the prompt."""
    if composition_plan is not None:
        return {"composition_plan": composition_plan, "model_id": MUSIC_MODEL_ID}
    return {
        "prompt": prompt,
        "music_length_ms": round_length_sec(length_sec) * 1000,
        "model_id": MUSIC_MODEL_ID,
        "force_instrumental": True,
    }


def parse_brief(raw: str | None) -> tuple[str, list[str]]:
    """The model's JSON into ``(prompt, moods)``, capped; raises ``BriefError`` if unusable."""
    try:
        data = json.loads(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise BriefError("The music brief is not JSON.") from exc
    prompt = data.get("prompt") if isinstance(data, dict) else None
    if not isinstance(prompt, str) or not prompt.strip():
        raise BriefError("The music brief has no prompt.")
    moods = data.get("mood")
    kept = (
        [m.strip() for m in moods if isinstance(m, str) and m.strip()]
        if isinstance(moods, list)
        else []
    )
    return prompt.strip()[:MAX_PROMPT_CHARS], kept[:MAX_MOODS]
