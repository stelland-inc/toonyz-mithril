"""CC-11 (character consistency audit 2026-12-11, G-13; ``rc4_record_names_enabled``): the pictures of one person at two
ages are told apart in their reference labels, from the approved Step 3 record.

**Why.** A keyframe's and a clip's reference labels ("Narin's face", "Narin, head to toe", "Narin's character sheet",
the clip roster's "Image 2: Narin (character)") name a character by its StoryPack or glossary name. Two script IDs of one
person at two ages (``C_NARIN_CHILD``, ``C_NARIN``) share that name, so both of their pictures carried the same label and
the model could not tell which picture is which age.

**What it does.** The approved Step 3 record says which script IDs are one person, and at which age each stands (its
age state, or the age state its outfit, transformation or condition state modifies, followed to the end). When one
record's IDs stand at two or more different ages (by their age words: "child" covers both young-child and pre-teen),
each such ID's labels add its age: "Narin (child)'s face", "Image 2: Narin (child) (character)". The name itself is
never changed: it is the one the prompt text, STAGING, LOOK and the cast already use (review of the first CC-11 draft:
replacing names garbled the storyboard's "Name (ID)" text and split names between labels and text). Prompt text is
untouched. An ID with no approved record, or a person at one age, keeps today's label.

**The job's words** (``use`` / ``aged``): set by the handler that builds a keyframe or clip request; unset (the switch
off) every label is as before.

Pure: no I/O, no clock, no settings.
"""

from __future__ import annotations

import contextlib
import contextvars
from collections.abc import Iterator
from typing import Any

from app.core import rc3_step3_records as records

SCHEMA = "rc4.record_names.v1"
# The age a label adds (English: the labels are English sentences).
AGE_WORDS = {"young_child": "child", "pre_teen": "child", "teenager": "teenager", "young_adult": "young adult",
             "middle_aged": "middle-aged", "elderly": "elderly"}

_CURRENT: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar("rc4_record_names", default=None)


def _age_of(entry: dict[str, Any], state_key: Any) -> str | None:
    """The age word of the age state ``state_key`` stands on (``modifies`` followed to the end, never in a loop)."""
    states = entry.get("states") or {}
    seen: set[str] = set()
    while isinstance(state_key, str) and state_key not in seen:
        seen.add(state_key)
        state = states.get(state_key)
        if not isinstance(state, dict):
            return None
        if state.get("modifies") is None:
            return AGE_WORDS.get(state.get("ageCategory"))
        state_key = state["modifies"]
    return None


def age_words(package: dict[str, Any] | None) -> dict[str, str]:
    """``{script_id: age word}`` for each script ID of an approved person (or creature, placeholder) record whose IDs
    the episode links at two or more different ages; no other ID is in it."""
    lookup = (package or {}).get("lookup") or {}
    entries = (package or {}).get("entries") or {}
    by_record: dict[str, list[str]] = {}
    for script_id, item in lookup.items():
        if isinstance(item, dict) and item.get("approved") is True and item.get("recordKey") in entries:
            by_record.setdefault(item["recordKey"], []).append(script_id)
    out: dict[str, str] = {}
    for key, ids in sorted(by_record.items()):
        entry = entries[key]
        if not isinstance(entry, dict) or entry.get("kind") not in records.WITH_STATES:
            continue
        words = {script_id: _age_of(entry, lookup[script_id].get("stateKey")) for script_id in ids}
        if len({w for w in words.values() if w}) > 1:
            out.update({script_id: word for script_id, word in words.items() if word})
    return out


@contextlib.contextmanager
def use(words: dict[str, str] | None) -> Iterator[None]:
    """For the block's length, the job's age words are ``words`` (None: none, as with the switch off)."""
    token = _CURRENT.set(words)
    try:
        yield
    finally:
        _CURRENT.reset(token)


def current() -> dict[str, str] | None:
    """The job's age words, or None."""
    return _CURRENT.get()


def aged(script_id: Any, name: str | None) -> str | None:
    """``name`` with the script ID's age added ("Narin (child)") when the job has one for it; else ``name`` itself."""
    word = (current() or {}).get(script_id) if isinstance(script_id, str) else None
    return f"{name} ({word})" if word and name else name
