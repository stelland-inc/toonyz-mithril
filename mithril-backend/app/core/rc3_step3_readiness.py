"""CC-5 (character consistency audit 2026-12-11, G-17; owner decision D-CC-1, 2026-12-14): whether one version of a
person holds what a drawing needs, and the outfit the character page adds to an age.

**One list (``REQUIRED``).** The look fields a version needs before it may be drawn (Step 3 proposal 5.5) are read from
``rc3_step3_required_fields.json``, which the character page's ``REQUIRED_FIELDS`` imports too: change them there only.
With ``rc4_step3_outfit_states_enabled`` the approve route refuses a version that lacks one (``missing_for_approval``).

**Read as the page reads it.** A field counts where the version's own fact settles it (a story fact or a design, never a
suggestion: ``rc3_step3_facts.value``); where the version leaves it unsaid (absent or "not known"), the layer under it is
read: for a version that modifies an age (an outfit), that age's fact, else the person's shared trait. A fact read from
under counts only when it is a story fact or a design with no open disagreement, as the page reads a shared row.

Kept beside ``rc3_step3_records`` and not in it: that module's text is pinned by the Store's rules number
(the Store's RULES number; its plan tests' case 25), and nothing here is a rule of a record's shape.

**Read as the approval would make it** (review H-1): the approve route checks ``approval_content``, the record an approval
of the named parts would write (those parts from the pending version, every part approved before as it is there), never
the pending version itself, whose other parts are not being approved. It is the versions module's own composition
(``_approved_content``, the one the approval writes with), so the two never differ; that module's text is pinned too, so it
is called here rather than given a public twin.

Pure: no I/O but the one list read at import, no clock, no settings.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_records as records
from app.core import rc3_step3_versions as versions

REQUIRED: tuple[str, ...] = tuple(json.loads(
    Path(__file__).with_name("rc3_step3_required_fields.json").read_text(encoding="utf-8"))["required"])
OUTFIT_PREFIX = "out_"  # the key of an outfit the page adds: the server makes it, never the page


def _decides(fact: Any) -> bool:
    """Whether a version's own fact settles its field, as the page reads it (``factRow``): a fact that is there and is not
    "not known". Absent or not known: the layer under it is read."""
    return isinstance(fact, dict) and fact.get("origin") in facts.ORIGINS and fact.get("origin") != facts.UNKNOWN


def _counts_own(fact: dict[str, Any]) -> bool:
    """A version's own fact counts for a drawing: a story fact (its override, else the story's words when no statements
    disagree) or a design; never a suggestion (``facts.value``)."""
    try:
        return facts.value(fact) is not None
    except (KeyError, TypeError):  # a broken fact counts for nothing (the shape's errors say why)
        return False


def _counts_inherited(fact: Any) -> bool:
    """A fact a version takes from under it (the person's shared trait, or the age a version modifies) counts only as a
    story fact or a design with no open disagreement, as the page reads a shared row."""
    if not _decides(fact) or not facts.is_canon(fact) or not _counts_own(fact):
        return False
    try:
        return not facts.open_conflicts(fact)
    except (KeyError, TypeError):
        return False


def field_counts(record: dict[str, Any], state_key: str, field: str) -> bool:
    """Whether ``field`` of one version holds what a drawing may use, read as the character page reads it: the version's
    own fact where it has one; else, for a version that modifies an age (an outfit), that age's; else the person's shared
    trait."""
    states = {s.get("stateKey"): s for s in record.get("states") or [] if isinstance(s, dict)}
    state = states.get(state_key) or {}
    own = (state.get("appearance") or {}).get(field)
    if _decides(own):
        return _counts_own(own)
    base = states.get(state.get("modifies")) if state.get("kind") != records.AGE else None
    if isinstance(base, dict):
        under = (base.get("appearance") or {}).get(field)
        if _decides(under):
            return _counts_inherited(under)
    return _counts_inherited((record.get("shared") or {}).get(field))


def missing_for_approval(record: Any, state_key: str) -> list[str] | None:
    """The required fields (``REQUIRED``, in its order) that nothing counts for in one version of a person, or None when
    the record has no such version (or is no person). [] when it may be approved."""
    if not isinstance(record, dict) or record.get("kind") not in records.WITH_STATES:
        return None
    if not any(isinstance(s, dict) and s.get("stateKey") == state_key for s in record.get("states") or []):
        return None
    return [field for field in REQUIRED if not field_counts(record, state_key, field)]


def outfit_state(key: str, modifies: str, label: dict[str, str], kind: str = records.OUTFIT) -> dict[str, Any]:
    """D-CC-1: one more outfit of one age, as the page adds it (or, owner decision 2026-12-19, another condition of the
    same person: cut hair, a bandaged leg). It brings no fact and no card (each is added after, by
    its own operation, and approved like any version); it modifies the age state it names and applies where an ID stands
    for it (an owner's answer links one). Several outfits may modify one age."""
    return {"stateKey": key, "kind": kind, "label": dict(label) if isinstance(label, dict) else label,
            "ageCategory": None, "modifies": modifies, "appearance": {}, "appliesTo": records.BY_IDS, "sheet": None}


def approval_content(history: Any, version: Any, named: Any) -> dict[str, Any] | None:
    """Review H-1: the record an approval of the ``named`` parts of ``version`` would write, or None when the approval
    would be refused anyway (not the pending version, a part it does not have, a history that does not read): the Store
    answers those, so nothing is refused here for them."""
    try:
        state = versions._valid(history)
    except versions.VersionError:
        return None
    pending = state["versions"].get(version) if isinstance(version, int) and not isinstance(version, bool) else None
    if pending is None or version != state["head"]["pendingVersion"]:
        return None
    if not isinstance(named, list) or not all(isinstance(p, str) for p in named):
        return None
    if set(named) - set(versions.parts(pending["content"])):
        return None
    content = versions._approved_content(pending["content"], named, state["versions"].get(pending["basedOn"]))
    held = {s.get("stateKey") for s in content.get("states") or [] if isinstance(s, dict)}
    if any(isinstance(s, dict) and s.get("modifies") and s["modifies"] not in held for s in content.get("states") or []):
        return None  # a version of a state the approval would not hold: the Store refuses that one itself
    return content
