"""Deterministic ElevenLabs voice per speaker (#1009).

Python port of `assignVoiceToCharacter` in `src/utils/voiceAssignment.ts`: same pool, same
31-multiplier hash over UTF-16 code units, so the frontend and the backend pick the same
voice for the same ID. Held in step by `tests/fixtures/voice_assignment_parity.json`, which
both this module's test and a vitest assert.

RC3 speakers are glossary IDs (`actor_refs`, e.g. `C_ELISA_PRESENT`). Sandbox 2026-11-09:
no character record carries a `voiceId` and the legacy `characterSheet` path is empty, so
today every RC3 speaker takes the pool hash. `voice_overrides` is the hook for a future
per-character voice (decision 1 of the step-5 check; a PropDesigner field is deferred).
With a known gender (glossary) the hash picks from that gender's half of the pool. Note the hash key is the exact ID, so `C_LEON_PRESENT` and `C_LEON_YOUNG` get different
voices; normalising era suffixes is also deferred.
"""

from __future__ import annotations

import json
import os

from app.core.rc3_script import UNKNOWN_SPEAKER

# (id, name, gender) — keep in the same order as DEFAULT_VOICE_POOL in voiceAssignment.ts.
DEFAULT_VOICE_POOL: list[dict] = [
    {"id": "21m00Tcm4TlvDq8ikWAM", "name": "Rachel", "gender": "female"},
    {"id": "29vD33N1CtxCmqQRPOHJ", "name": "Drew", "gender": "male"},
    {"id": "2EiwWnXFnvU5JabPnv8n", "name": "Clyde", "gender": "male"},
    {"id": "AZnzlk1XvdvUeBnXmlld", "name": "Domi", "gender": "female"},
    {"id": "CYw3kZ02Hs0563khs1Fj", "name": "Dave", "gender": "male"},
    {"id": "D38z5RcWu1voky8WS1ja", "name": "Fin", "gender": "male"},
    {"id": "EXAVITQu4vr4xnSDxMaL", "name": "Bella", "gender": "female"},
    {"id": "ErXwobaYiN019PkySvjV", "name": "Antoni", "gender": "male"},
    {"id": "MF3mGyEYCl7XYWbV9V6O", "name": "Elli", "gender": "female"},
    {"id": "TxGEqnHWrfWFTfGW9XjX", "name": "Josh", "gender": "male"},
]

# #1030 D8: the voice for a line whose speaker is unknown (unregistered or `UNKNOWN_SPEAKER`).
# Rachel, a pool voice: it may match a female character's hashed voice until voices follow
# age (task 3). `voice_for_speaker` still returns None for unknown; callers fall back to this.
NARRATOR_VOICE_ID = "21m00Tcm4TlvDq8ikWAM"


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


def _hash(character_id: str) -> int:
    """JS `hash = (hash * 31 + charCodeAt(i)) >>> 0` — charCodeAt is a UTF-16 code unit."""
    units = character_id.encode("utf-16-le")
    h = 0
    for i in range(0, len(units), 2):
        h = (h * 31 + int.from_bytes(units[i: i + 2], "little")) & 0xFFFFFFFF
    return h


def assign_voice_to_character(character_id: str, pool: list[dict] | None = None) -> str:
    pool = pool or load_voice_pool()
    return pool[_hash(character_id) % len(pool)]["id"]


GENDERS = ("female", "male")


def glossary_genders(glossary: object) -> dict[str, str]:
    """Variant ID -> ``female`` / ``male`` from the IdConverter glossary (#968 `gender`).

    Entities hold ``variants`` and each variant carries its own ``id`` and ``gender``. A variant
    with no gender, or any other value, is left out, so its speaker falls back to the full pool.
    """
    genders: dict[str, str] = {}
    for entity in glossary if isinstance(glossary, list) else []:
        if not isinstance(entity, dict):
            continue
        for variant in entity.get("variants") or []:
            if not isinstance(variant, dict):
                continue
            vid, gender = variant.get("id"), str(variant.get("gender") or "").strip().lower()
            if isinstance(vid, str) and vid and gender in GENDERS:
                genders[vid] = gender
    return genders


def pool_for_gender(pool: list[dict], gender: str | None) -> list[dict]:
    """The voices of ``gender``, or the whole pool when the gender is unknown or none match.

    A custom ``ELEVENLABS_VOICE_POOL`` entry without a ``gender`` never matches, so a pool with
    no gender data behaves exactly as before.
    """
    if gender not in GENDERS:
        return pool
    return [v for v in pool if v.get("gender") == gender] or pool


def voice_for_speaker(
    actor_ref: str,
    voice_overrides: dict[str, str] | None = None,
    pool: list[dict] | None = None,
    gender: str | None = None,
) -> str | None:
    """Voice for an RC3 speaker, or None when the speaker is unknown (skip lip-sync).

    Precedence: an explicit per-speaker override, then the pool hash. With a known ``gender``
    the hash picks from that gender's voices only, so a woman is never given a man's voice.
    The same ID, gender and pool always give the same voice.
    """
    ref = (actor_ref or "").strip()
    if not ref or ref == UNKNOWN_SPEAKER:
        return None
    if voice_overrides and voice_overrides.get(ref):
        return voice_overrides[ref]
    return assign_voice_to_character(ref, pool_for_gender(pool or load_voice_pool(), gender))


# --- Batch 8 (intent rc3-episodes-forget-the-episode-before): series voices ------------------


def glossary_identities(glossary: object) -> dict[str, str]:
    """Variant ID -> the entity's name, so every age variant of a character shares one identity."""
    out: dict[str, str] = {}
    for entity in glossary if isinstance(glossary, list) else []:
        if not isinstance(entity, dict):
            continue
        name = str(entity.get("name") or "").strip()
        for variant in entity.get("variants") or []:
            if isinstance(variant, dict) and isinstance(variant.get("id"), str) and variant["id"]:
                out[variant["id"]] = name or variant["id"]
    return out


def pick_voice(identity: str, gender: str | None, used: set[str], pool: list[dict] | None = None) -> str:
    """The first voice of the gender's pool, from the identity's hash position, not in ``used``.

    When every voice is used, the hash position's voice (a collision nobody can avoid).
    """
    voices = pool_for_gender(pool or load_voice_pool(), gender)
    start = _hash(identity) % len(voices)
    for step in range(len(voices)):
        voice = voices[(start + step) % len(voices)]["id"]
        if voice not in used:
            return voice
    return voices[start]["id"]
