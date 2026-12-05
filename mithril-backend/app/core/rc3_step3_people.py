"""PV12-F2 (PV-12, 2026-12-06): which script IDs are one person, read from a built Step 3 package.

The episode link can attach two script IDs to one Step 3 person record (QA-S1: 미라 is ``C_MIRA_SIGHTED`` and, after
S02, ``C_MIRA_BLIND``). ``same_person`` says so for v4 staging's evidence check (``rc3_state_v2.evaluate_scene(people=)``):
a physical or permanent part inherited under one of a person's IDs is evidence for the same part staged under another.

Pure: no store, no settings, no I/O. It reads only a package the direction job already built through the package's
gated entry point (E-03); it never builds or reads one itself, and it reads no name, role or relationship (Q7).
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_step3_records as records


def _age_of(entry: dict[str, Any], state_key: Any) -> str | None:
    """PV12-F2 (review F2R-2, CD-93): the age an ID's state stands at, from the record's **approved** states only: its
    ``ageCategory`` when it is an age state, else that of the age state it ``modifies``; when the category is unset,
    the age state itself (two IDs of one age state are one age). None when it cannot be shown: the state is not in the
    approved entry (not approved), or it modifies no approved age state. Fail closed: such an ID is never grouped."""
    states = entry.get("states")
    state = states.get(state_key) if isinstance(states, dict) and isinstance(state_key, str) else None
    if not isinstance(state, dict):
        return None
    age_key = state_key if state.get("kind") == records.AGE else state.get("modifies")
    age = states.get(age_key) if isinstance(age_key, str) else None
    if not isinstance(age, dict) or age.get("kind") != records.AGE:
        return None
    category = age.get("ageCategory")
    return f"age:{category}" if isinstance(category, str) and category else f"state:{age_key}"


def same_person(package: dict[str, Any]) -> dict[str, str]:
    """``{script_id: person key}`` for every script ID the episode link attaches to an **approved** record of a kind
    with states (a person, a creature, a placeholder: each of its IDs stands for one of its states, so one individual)
    that at least one other script ID of the **same age** is attached to as well. The person key is
    ``"<recordKey>#<age>"`` (``_age_of``), so an adult's and a child's IDs of one record are never one person here
    (review F2R-2, CD-93: an adult's scar never reaches the child in a flashback). The ID's state must be in the
    approved entry, or its age cannot be shown and it is left out (fail closed). A record that is not approved, a
    group, a narrator or a prop gives nothing; so does a malformed package. Read from ``lookup`` and the approved
    ``entries`` only: never a name, a role or a kind from ``kinds``. Pure; the package is not changed."""
    if not isinstance(package, dict) or not isinstance(package.get("lookup"), dict) \
            or not isinstance(package.get("entries"), dict):
        return {}
    by_person: dict[str, list[str]] = {}
    for script_id, row in package["lookup"].items():
        if not (isinstance(script_id, str) and script_id and isinstance(row, dict)
                and isinstance(row.get("recordKey"), str)):
            continue
        key = row["recordKey"]
        entry = package["entries"].get(key)
        if not isinstance(entry, dict) or entry.get("kind") not in records.WITH_STATES:
            continue
        age = _age_of(entry, row.get("stateKey"))
        if age is not None:
            by_person.setdefault(f"{key}#{age}", []).append(script_id)
    return {script_id: person for person, ids in sorted(by_person.items()) if len(ids) > 1 for script_id in sorted(ids)}
