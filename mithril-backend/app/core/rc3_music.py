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


def compose_body(prompt: str, length_sec: float) -> dict:
    """The ElevenLabs ``POST /v1/music`` body: instrumental, ``music_v2_5``, exact length."""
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
