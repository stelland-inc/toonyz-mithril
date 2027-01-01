"""The voices a character may be given without anybody choosing one, and the old ones no longer given.

A leaf on purpose: ``voice_bible`` reads it, and what the derived records import may not reach the app's settings
(``test_rc3_derived``). The rules that pick a voice from it are in ``voice_assignment``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

# Every character voice of the Korean list, in file order; the frontend builds the same from src/lib/rc3/voices.ts.
DEFAULT_VOICE_POOL: list[dict] = [
    {"id": v["id"], "name": v["name"], "gender": v["gender"], "group": v["group"]}
    for v in json.loads(Path(__file__).with_name("rc3_voices.json").read_text(encoding="utf-8"))
    if not v.get("narrator")
]

# The old pool, by voice ID. Never given to anybody any more; a stored choice of one is marked, not swapped.
RETIRED_VOICES: dict[str, str] = {
    "21m00Tcm4TlvDq8ikWAM": "Rachel",
    "29vD33N1CtxCmqQRPOHJ": "Drew",
    "2EiwWnXFnvU5JabPnv8n": "Clyde",
    "AZnzlk1XvdvUeBnXmlld": "Domi",
    "CYw3kZ02Hs0563khs1Fj": "Dave",
    "D38z5RcWu1voky8WS1ja": "Fin",
    "EXAVITQu4vr4xnSDxMaL": "Bella",
    "ErXwobaYiN019PkySvjV": "Antoni",
    "MF3mGyEYCl7XYWbV9V6O": "Elli",
    "TxGEqnHWrfWFTfGW9XjX": "Josh",
}


def load_voice_pool(raw: str | None = None) -> list[dict]:
    """`ELEVENLABS_VOICE_POOL` JSON if valid, else the default pool (as the frontend does)."""
    if raw is None:
        raw = os.environ.get("ELEVENLABS_VOICE_POOL") or os.environ.get(
            "NEXT_PUBLIC_ELEVENLABS_VOICE_POOL"
        )
    if not raw:
        return DEFAULT_VOICE_POOL
    try:
        parsed = json.loads(raw)
    except ValueError:
        return DEFAULT_VOICE_POOL
    if (
        isinstance(parsed, list)
        and parsed
        and all(
            isinstance(v, dict) and isinstance(v.get("id"), str) and isinstance(v.get("name"), str)
            for v in parsed
        )
    ):
        return parsed
    return DEFAULT_VOICE_POOL


def is_retired_voice(voice_id: str | None) -> bool:
    """One of the old premades, unless this server's own ``ELEVENLABS_VOICE_POOL`` still offers it."""
    return voice_id in RETIRED_VOICES and all(v["id"] != voice_id for v in load_voice_pool())
