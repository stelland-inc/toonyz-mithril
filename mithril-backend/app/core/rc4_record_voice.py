"""CC-7 (character consistency audit 2026-12-11, G-05; ``rc4_record_voices_enabled``): what a speaker's voice is chosen
from, read from the speaker's approved Step 3 record instead of the Step 1 glossary.

**Why.** The clip voice (native audio, #1041) came from the #1033 pick or a hash over the *glossary* gender
(``rc3_voices.resolve_voice``), while the plan's voice gate and the line measurement used the Voice Bible. The owner's
gender in Step 3 never reached a voice (the 9 Dec audit's S3-G5: Eunho "unknown" in the glossary got a female voice), and
the approved Bible voice never spoke in a clip (S3-G1: Josh/Rachel approved, Bin/Han spoken).

**What it gives, per script ID** (``speaker_facts``): the record key, the ID's state, the approved version and its digest,
the approved gender (``female`` / ``male``, composed shared → base age state → the ID's own state, as a look is), and the
age category of the age state the ID stands on (the Voice Bible's life stage). Only an approved person (or creature,
placeholder) version counts; anything else is no facts (the caller keeps today's source for that speaker).

**The current job's facts** (``use`` / ``current``): a context variable set by the job that voices (the clip, the video
plan's measurement) for the length of its work, so every voice decision inside it (``rc3_lipsync.speaker_gender``,
``listed_voice``, ``choose_voice``, the native references) reads the same facts without a new argument on each path. Unset
(the switch off): None, and every path is as before.

Pure: no I/O, no clock, no settings.
"""

from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Iterator
from typing import Any

from app.core import rc3_step3_records as records
from app.core import rc4_approved_look as looks

SCHEMA = "rc4.record_voice.v1"
GENDERS = frozenset({"female", "male"})

_CURRENT: contextvars.ContextVar[dict[str, dict[str, Any]] | None] = contextvars.ContextVar(
    "rc4_record_voice", default=None)


def speaker_facts(package: dict[str, Any] | None, script_id: str) -> dict[str, Any] | None:
    """The approved voice facts of ``script_id`` (see the module), or None when it has no approved person record."""
    item = ((package or {}).get("lookup") or {}).get(script_id)
    if not isinstance(item, dict) or item.get("approved") is not True or not item.get("recordKey"):
        return None
    entry = ((package or {}).get("entries") or {}).get(item["recordKey"])
    state_key = item.get("stateKey")
    if not isinstance(entry, dict) or entry.get("kind") not in records.WITH_STATES:
        return None
    states = entry.get("states") or {}
    own = states.get(state_key)
    if not isinstance(own, dict):
        return None
    base = own.get("modifies")
    if base is not None and (base == state_key or not isinstance(states.get(base), dict)):
        return None
    layers = ["shared", *([f"states.{base}"] if base is not None else []), f"states.{state_key}"]
    said = looks.compose(entry, layers).get(records.GENDER)
    gender = looks.model_text(said)
    gender = gender.lower() if isinstance(gender, str) and gender.lower() in GENDERS else None
    age_state = states[base] if base is not None else own
    age = age_state.get("ageCategory")
    return {"recordKey": item["recordKey"], "stateKey": state_key, "version": entry.get("version"),
            "digest": entry.get("digest"), "gender": gender, "ageCategory": age if isinstance(age, str) else None}


def facts_of(package: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """``{script_id: speaker_facts}`` for every script ID the package links to an approved person record."""
    out: dict[str, dict[str, Any]] = {}
    for script_id in sorted((package or {}).get("lookup") or {}):
        facts = speaker_facts(package, script_id)
        if facts is not None:
            out[script_id] = facts
    return out


@contextlib.contextmanager
def use(facts: dict[str, dict[str, Any]] | None) -> Iterator[None]:
    """For the block's length, the current job's speaker facts are ``facts`` (None: none, as with the switch off)."""
    token = _CURRENT.set(facts)
    try:
        yield
    finally:
        _CURRENT.reset(token)


def current() -> dict[str, dict[str, Any]] | None:
    """The current job's speaker facts, or None when no job set them (the switch off, or no package)."""
    return _CURRENT.get()


def of(speaker: str | None) -> dict[str, Any] | None:
    """The current job's facts for one speaker, or None."""
    facts = current()
    return facts.get(speaker) if facts is not None and isinstance(speaker, str) else None


def gender_of(speaker: str | None, fallback: str | None) -> str | None:
    """The speaker's approved gender when the current job has one, else ``fallback`` (today's glossary gender)."""
    facts = of(speaker)
    return facts["gender"] if facts is not None and facts.get("gender") else fallback


def trace(speaker: str | None) -> dict[str, Any] | None:
    """What a clip records of the speaker's record: ``{recordKey, stateKey, version, ageCategory}``, or None. The life
    stage (``ageCategory``, review L-3 of the CC-7 fix pass) lets the voice attribution compare life stages, not states
    (an outfit state of the same age is the same voice)."""
    facts = of(speaker)
    if facts is None:
        return None
    return {"recordKey": facts["recordKey"], "stateKey": facts["stateKey"], "version": facts["version"],
            "ageCategory": facts.get("ageCategory")}
