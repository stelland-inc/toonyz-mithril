"""Step 3 cards carried from an earlier episode of the series into the next one (owner decision 2026-12-19). Pure: no I/O.

Each episode keeps its own cards. When an episode gets its cards, what the nearest earlier episode decided of the same
person is copied in, so a card that was filled in is never lost; the earlier episode's card never changes by it, and a
later change here never reaches back.

- **The same person**: one record here and one there with the same name (as the resolver compares names). Two people of one
  name on either side: nothing is carried (a wrong face is worse than an empty card).
- **The same life stage**: an age there is copied to the age here of the same category. With another life stage, only what
  is kept for the person at every age is copied.
- **What is copied**: what was approved there, or, where nothing is approved, what was decided; never a suggestion. It is
  written here as the owner's own design, only where this card holds nothing or only a suggestion. Nothing is approved.
- **Outfits and conditions** of that age come along as versions of their own. The version the earlier episode used (a leg
  still bandaged) is the one this episode starts with; the owner can go back to the original with one press.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.core import english_generic_names
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_link_plan as linkplan
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_versions as versions

FIELDS = (*records.APPEARANCE, *records.IDENTITY)
MOST_OPS = 80  # under the Store's 100 of one request
STATE_PREFIX = "ver_"


def names_of(record: dict[str, Any]) -> set[str]:
    return {resolver.name_key(text) for text in record["names"]["display"].values()} - {""}


def content_of(history: Any) -> dict[str, Any] | None:
    """What an earlier episode says of a person: its approved card, else the card as it stands. None: it does not read."""
    try:
        number = history["head"]["approvedVersion"]
        return versions.approved(history, number)["content"] if number else versions.current(history)
    except (versions.VersionError, KeyError, TypeError):
        return None


def same_person(record: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one person of ``others`` with this person's name, or None (no one, or more than one). "Mother" or "The
    Doctor" is nobody's name: two episodes' doctors are not one person."""
    if record["kind"] not in records.WITH_STATES:
        return None
    names = names_of(record) - {resolver.name_key(text) for text in record["names"]["display"].values()
                                if english_generic_names.is_role(text)}
    named = [other for other in others if other["kind"] in records.WITH_STATES and names_of(other) & names]
    return named[0] if len(named) == 1 else None


def _ages(record: dict[str, Any]) -> dict[str | None, dict[str, Any]]:
    """The ages of a person by category; a category two ages share is left out (which is meant cannot be told)."""
    found: dict[str | None, list[dict[str, Any]]] = {}
    for state in record.get("states") or []:
        if state["kind"] == records.AGE:
            found.setdefault(state["ageCategory"], []).append(state)
    return {category: states[0] for category, states in found.items() if len(states) == 1}


def _copy(there: dict[str, Any], here: dict[str, Any], base: str) -> list[dict[str, Any]]:
    """The operations that copy the decided fields of one holder of facts into another, where that one decided nothing."""
    ops: list[dict[str, Any]] = []
    for field in FIELDS:
        text, held = facts.value(there.get(field)), here.get(field)
        if text is None or (isinstance(held, dict) and held.get("origin") not in (facts.UNKNOWN, facts.SUGGESTED)):
            continue
        waiting = isinstance(held, dict) and held.get("origin") == facts.SUGGESTED
        ops.append({"op": "accept" if waiting else "design", "where": f"{base}.{field}", "text": text})
    for field in records.APPEARANCE_LISTS:
        if here.get(field):
            continue
        ops += [{"op": "design", "where": f"{base}.{field}[+]", "text": text}
                for text in map(facts.value, there.get(field) or []) if text is not None]
    return ops


def version_key(project_id: str, record_key: str, from_project: str, state_key: str) -> str:
    """The key a carried version gets here: always the same one, so carrying twice never makes a second copy."""
    digest = hashlib.sha256("\n".join((project_id, record_key, from_project, state_key)).encode()).hexdigest()
    return f"{STATE_PREFIX}{digest[:12]}"


def plan(project_id: str, record: dict[str, Any], from_project: str, earlier: dict[str, Any],
         used: set[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """``(ops, use)``: what carries ``earlier`` (the same person, in ``from_project``) into ``record``, and the keys of the
    versions here that the earlier episode used (``used``: the versions its IDs stood for)."""
    ops = _copy(earlier.get("shared") or {}, record.get("shared") or {}, "shared")
    here, there, use = _ages(record), _ages(earlier), []
    have = {state["stateKey"] for state in record.get("states") or []}
    for category, age in there.items():
        mine = here.get(category)
        if mine is None:
            continue
        ops += _copy(age.get("appearance") or {}, mine.get("appearance") or {}, f"states.{mine['stateKey']}")
        for version in earlier.get("states") or []:
            if version.get("modifies") != age["stateKey"] or version["appliesTo"] != records.BY_IDS:
                continue
            key = version_key(project_id, record["recordKey"], from_project, version["stateKey"])
            if version["stateKey"] in used:
                use.append(key)
            if key in have:
                continue
            ops.append({"op": "addState", "stateKey": key, "kind": version["kind"], "label": dict(version["label"]),
                        "ageCategory": None, "modifies": mine["stateKey"], "appearance": {},
                        "appliesTo": records.BY_IDS, "sheet": None})
            if mine.get("sheet"):  # drawn on this episode's own card of that age, never the earlier episode's
                ops.append({"op": "sheet", "cardId": mine["sheet"]["cardId"], "stateKey": key})
            ops += _copy(version.get("appearance") or {}, {}, f"states.{key}")
    return ops[:MOST_OPS], use


def states_used(link: dict[str, Any]) -> set[str]:
    return {entry["stateKey"] for entry in link["ids"] if entry["stateKey"]}


def still_original(record: dict[str, Any], link: dict[str, Any], state_key: str) -> bool:
    """Whether this episode still uses the plain age of a version: only then does the earlier episode's version take its
    place. What the owner chose here stays."""
    age = linkplan.age_of(record, state_key)
    return any(entry["stateKey"] == age for entry in link["ids"])
