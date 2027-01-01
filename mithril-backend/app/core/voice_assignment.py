"""Deterministic ElevenLabs voice per speaker (#1009).

Python port of `assignVoiceToCharacter` in `src/utils/voiceAssignment.ts`: same pool, same
31-multiplier hash over UTF-16 code units, so the frontend and the backend pick the same
voice for the same ID. Held in step by `tests/fixtures/voice_assignment_parity.json`, which
both this module's test and a vitest assert.

The pool is the character voices of the vetted Korean list (``rc3_voices.json``), with their gender and age group (owner,
2026-12-31). Until then it was ten old English premades, which ElevenLabs retired one by one and ends on 2026-12-31; they
stay in ``voice_pool`` only by name, so a stored one can be marked. ``ELEVENLABS_VOICE_POOL`` still replaces the whole pool.

RC3 speakers are glossary IDs (`actor_refs`, e.g. `C_ELISA_PRESENT`). Sandbox 2026-11-09:
no character record carries a `voiceId` and the legacy `characterSheet` path is empty, so
today every RC3 speaker takes the pool hash. `voice_overrides` is the hook for a future
per-character voice (decision 1 of the step-5 check; a PropDesigner field is deferred).
With a known gender (glossary) the hash picks from that gender's half of the pool. Note the hash key is the exact ID, so `C_LEON_PRESENT` and `C_LEON_YOUNG` get different
voices; normalising era suffixes is also deferred.
"""

from __future__ import annotations

from app.core.rc3_script import UNKNOWN_SPEAKER
from app.core.voice_pool import (  # noqa: F401 - read from here by callers
    DEFAULT_VOICE_POOL,
    RETIRED_VOICES,
    is_retired_voice,
    load_voice_pool,
)

# The RC3 narrator (a speaker with no voice) lives in `rc3_voices.py` (#1033).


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


# The glossary's life stages -> the list's age groups. The list has no child's voice: a child gets the youngest there is,
# and the Voice Bible marks it (VS-9) until a voice is designed for the age.
AGE_GROUPS = {
    "young_child": "young",
    "pre_teen": "young",
    "teenager": "young",
    "young_adult": "young",
    "middle_aged": "middle",
    "elderly": "older",
}
_NEAREST = {
    "young": (("young",), ("middle",), ("older",)),
    "middle": (("middle",), ("young",), ("older",)),
    "older": (("older",), ("middle",), ("young",)),
    # Age unknown: an adult who is not old, the likeliest guess.
    None: (("young", "middle"), ("older",)),
}


def voices_by_age(pool: list[dict], gender: str | None, age: str | None) -> list[list[dict]]:
    """The pool's voices of ``gender`` in tiers, the best-fitting age group first; never empty.

    Gender is kept before age. A custom pool with no age groups is one tier, exactly as before."""
    voices = pool_for_gender(pool, gender)
    if not all(v.get("group") for v in voices):
        return [voices]
    tiers = [[v for v in voices if v["group"] in groups] for groups in _NEAREST[AGE_GROUPS.get(age or "")]]
    return [tier for tier in tiers if tier] or [voices]


def voice_for_speaker(
    actor_ref: str,
    voice_overrides: dict[str, str] | None = None,
    pool: list[dict] | None = None,
    gender: str | None = None,
    age: str | None = None,
) -> str | None:
    """Voice for an RC3 speaker, or None when the speaker is unknown (skip lip-sync).

    Precedence: an explicit per-speaker override, then the pool hash. With a known ``gender``
    the hash picks from that gender's voices only, so a woman is never given a man's voice,
    and of those from the age group of ``age`` (a glossary ``ageCategory``).
    The same ID, gender, age and pool always give the same voice.
    """
    ref = (actor_ref or "").strip()
    if not ref or ref == UNKNOWN_SPEAKER:
        return None
    if voice_overrides and voice_overrides.get(ref):
        return voice_overrides[ref]
    return assign_voice_to_character(ref, voices_by_age(pool or load_voice_pool(), gender, age)[0])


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


def pick_voice(identity: str, gender: str | None, used: set[str], pool: list[dict] | None = None,
               age: str | None = None) -> str:
    """The first voice of the gender and age group, from the identity's hash position, not in ``used``; then of the
    nearest age groups, so two people do not share a voice while the gender has one left.

    When every voice is used, the hash position's voice of the best-fitting group (a collision nobody can avoid).
    """
    tiers = voices_by_age(pool or load_voice_pool(), gender, age)
    for voices in tiers:
        start = _hash(identity) % len(voices)
        for step in range(len(voices)):
            voice = voices[(start + step) % len(voices)]["id"]
            if voice not in used:
                return voice
    return assign_voice_to_character(identity, tiers[0])
