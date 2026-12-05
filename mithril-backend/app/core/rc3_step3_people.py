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


def same_person(package: dict[str, Any]) -> dict[str, str]:
    """``{script_id: recordKey}`` for every script ID the episode link attaches to an **approved** record of a
    kind with states (a person, a creature, a placeholder: each of its IDs stands for one of its states, so one
    individual) that at least one other script ID is attached to as well. The ID's own state need not be approved
    (identity is the record's; a state's approval is about its look). A record that is not approved, a group, a
    narrator or a prop gives nothing; so does a malformed package. Read from ``lookup`` and the approved ``entries``
    only: never a name, a role or a kind from ``kinds``. Pure; the package is not changed."""
    if not isinstance(package, dict) or not isinstance(package.get("lookup"), dict) \
            or not isinstance(package.get("entries"), dict):
        return {}
    by_record: dict[str, list[str]] = {}
    for script_id, row in package["lookup"].items():
        if not (isinstance(script_id, str) and script_id and isinstance(row, dict)
                and isinstance(row.get("recordKey"), str)):
            continue
        key = row["recordKey"]
        entry = package["entries"].get(key)
        if isinstance(entry, dict) and entry.get("kind") in records.WITH_STATES:
            by_record.setdefault(key, []).append(script_id)
    return {script_id: key for key, ids in sorted(by_record.items()) if len(ids) > 1 for script_id in sorted(ids)}
