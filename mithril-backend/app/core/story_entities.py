"""W2 (intent rc3-entities-have-no-series-identity): one identity key per character, place and item.

Story world audit §5.1, narrowed. Pure: callers pass every project's glossary and the series'
registry docs. Nothing here rewrites an ID (#984, #986): code computes a key from the glossary's
Korean name with the #984/#985 rules, and the PD's decisions in the registry docs
(``nameAliases``: same; ``nameSplits``: different in that project; for items ``names``:
confirmed as one item across the series).

Keys: ``C:유라`` (series-wide), ``C:엄마#projectId`` (this episode only). An exact name joins
characters and places across episodes; role-only and generic names, unregistered extras and
places that hold several variants stay per episode; items join only once the PD confirms them,
since two episodes' phones are not one phone. Nothing is guessed: a short name inside a longer
one (수완 / 이수완) is reported for the PD, never joined.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.core import english_generic_names as english
from app.core.character_registry import (
    is_generic_place_name,
    is_generic_role_name,
    name_key,
    place_key,
)

KIND_LETTER = {"CHARACTER": "C", "LOCATION": "L", "ITEM": "I"}
REGISTRY_OF = {"C": "character", "L": "location", "I": "item"}
SERIES = "series"
_MIN_CONTAINMENT_LEN = 2


def key_of(letter: str, name: str) -> str:
    """The name key a kind joins on: ``place_key`` for places, ``name_key`` otherwise."""
    return place_key(name) if letter == "L" else name_key(name)


def is_generic(letter: str, name: str) -> bool:
    """A name that only says what somebody (``C``) or some place (``L``) is, in Korean or in English."""
    if letter == "L":
        return is_generic_place_name(name) or english.is_place(name)
    return is_generic_role_name(name) or english.is_role(name)


def _ids(entity: dict[str, Any]) -> list[str]:
    return [v["id"] for v in entity.get("variants") or [] if isinstance(v, dict) and v.get("id")]


def _splits(registry: dict[str, Any], project_id: str) -> set[str]:
    return set((registry.get("nameSplits") or {}).get(project_id) or [])


def _decide(
    letter: str, entity: dict[str, Any], project_id: str, registry: dict[str, Any], named: set[str]
) -> tuple[str, str] | None:
    """``(key, why)``: why is ``series`` or the reason it stays in this episode; None without a name."""
    name = entity.get("name") or ""
    key = key_of(letter, name)
    if not key:
        return None
    if letter in ("C", "L") and is_generic(letter, name):
        return key, "generic"
    if key in _splits(registry, project_id):
        return key, "split"
    key = (registry.get("nameAliases") or {}).get(key, key)
    if letter == "L" and len(_ids(entity)) > 1:
        return key, "multi_variant"
    if letter == "C" and entity.get("role") == "extra" and key not in named:
        return key, "extra"
    if letter == "I" and key not in (registry.get("names") or {}):
        return key, "unconfirmed_item"
    return key, SERIES


def _named_characters(glossaries: dict[str, list[dict[str, Any]]], registry: dict[str, Any]) -> set[str]:
    """The keys of named, non-extra characters anywhere in the series: an extra may join these."""
    aliases = registry.get("nameAliases") or {}
    out: set[str] = set()
    for project_id, glossary in glossaries.items():
        for entity in glossary or []:
            name = entity.get("name") or ""
            if entity.get("type") != "CHARACTER" or entity.get("role") == "extra" or is_generic("C", name):
                continue
            key = name_key(name)
            if key and key not in _splits(registry, project_id):
                out.add(aliases.get(key, key))
    return out


def series_index(
    glossaries: dict[str, list[dict[str, Any]]],
    registries: dict[str, dict[str, Any]] | None = None,
    order: list[str] | None = None,
) -> dict[str, Any]:
    """``{projects, keys: {projectId: {variantId: entityKey}}, ages, entities, issues, summary}``.

    ``ages`` is ``{projectId: {variantId: ageCategory}}`` for the character variants that name a known age.

    ``order`` (W1) lists the projects first-to-last; the rest follow by id. An entity's display
    name is the first one seen in that order.
    """
    registries = registries or {}
    ordered = [p for p in order or [] if p in glossaries]
    projects = ordered + sorted(p for p in glossaries if p not in ordered)
    named = _named_characters(glossaries, registries.get("character") or {})
    keys: dict[str, dict[str, str]] = {}
    ages: dict[str, dict[str, str]] = {}
    entities: dict[str, dict[str, Any]] = {}
    for project_id in projects:
        keys[project_id] = {}
        ages[project_id] = {}
        for entity in glossaries.get(project_id) or []:
            letter = KIND_LETTER.get(entity.get("type"))
            if not letter:
                continue
            decided = _decide(letter, entity, project_id, registries.get(REGISTRY_OF[letter]) or {}, named)
            if not decided:
                continue
            key, why = decided
            entity_key = f"{letter}:{key}" if why == SERIES else f"{letter}:{key}#{project_id}"
            name = entity.get("name") or ""
            ids = _ids(entity)
            for variant_id in ids:
                keys[project_id].setdefault(variant_id, entity_key)
            if letter == "C":
                for variant in entity.get("variants") or []:
                    if not isinstance(variant, dict):
                        continue
                    age = variant.get("ageCategory")
                    if variant.get("id") and isinstance(age, str) and age and age != "unknown":
                        ages[project_id].setdefault(variant["id"], age)
            row = entities.setdefault(
                entity_key,
                {"entityKey": entity_key, "kind": letter, "key": key, "name": name, "names": [],
                 "scope": SERIES if why == SERIES else "episode", "reason": why, "projects": {},
                 "projectNames": {}},
            )
            if name not in row["names"]:
                row["names"].append(name)
            # The name each episode used: a split is recorded under that episode's own name.
            row["projectNames"].setdefault(project_id, name)
            seen = row["projects"].setdefault(project_id, [])
            seen.extend(i for i in ids if i not in seen)
    issues = _issues(keys, entities)
    recurring = [e for e in entities.values() if e["scope"] == SERIES and len(e["projects"]) > 1]
    return {
        "projects": projects,
        "keys": keys,
        "ages": ages,
        "entities": entities,
        "issues": issues,
        "summary": {
            "entities": len(entities),
            "recurring": len(recurring),
            "episodeOnly": sum(1 for e in entities.values() if e["scope"] != SERIES),
            "projects": len(projects),
        },
    }


def _issues(keys: dict[str, dict[str, str]], entities: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in entities.values():
        if row["scope"] == SERIES and len(row["projects"]) > 1:
            id_sets = {tuple(sorted(ids)) for ids in row["projects"].values()}
            if len(id_sets) > 1:
                out.append({"code": "ID_DRIFT", "entityKey": row["entityKey"], "name": row["name"],
                            "ids": dict(row["projects"])})
    by_id: dict[str, set[str]] = {}
    for project_keys in keys.values():
        for variant_id, entity_key in project_keys.items():
            by_id.setdefault(variant_id, set()).add(entity_key)
    for variant_id, found in sorted(by_id.items()):
        if len(found) > 1:
            out.append({"code": "ID_COLLISION", "id": variant_id, "entityKeys": sorted(found),
                        "names": [entities[k]["name"] for k in sorted(found)]})
    characters = sorted(
        (row for row in entities.values() if row["kind"] == "C" and row["scope"] == SERIES), key=lambda r: r["key"]
    )
    for i, a in enumerate(characters):
        for b in characters[i + 1:]:
            short, long = sorted((a, b), key=lambda r: len(r["key"]))
            if len(short["key"]) >= _MIN_CONTAINMENT_LEN and short["key"] in long["key"]:
                out.append({"code": "MAYBE_SAME", "kind": "C", "names": [short["name"], long["name"]],
                            "entityKeys": [short["entityKey"], long["entityKey"]]})
    items: dict[str, list[dict[str, Any]]] = {}
    for row in entities.values():
        if row["kind"] == "I" and row["reason"] == "unconfirmed_item":
            items.setdefault(row["key"], []).append(row)
    for key, rows in sorted(items.items()):
        if len(rows) > 1:
            out.append({"code": "SAME_NAME_ITEM", "kind": "I", "name": rows[0]["name"], "key": key,
                        "projects": sorted(p for r in rows for p in r["projects"])})
    return out


# --- carried state and facts ---------------------------------------------------------------


def _current_ids(index: dict[str, Any], current_project: str) -> dict[str, list[str]]:
    by_key: dict[str, list[str]] = {}
    for variant_id, entity_key in ((index.get("keys") or {}).get(current_project) or {}).items():
        by_key.setdefault(entity_key, []).append(variant_id)
    return {k: sorted(v) for k, v in by_key.items()}


def annotate_facts(
    facts: list[dict[str, Any]], index: dict[str, Any] | None, current_project: str, default_project: str | None = None
) -> list[dict[str, Any]]:
    """Each fact with its ``entityKey`` and the ``currentIds`` of this episode that share it.

    A fact is read under its own ``projectId`` (else ``default_project``). A fact whose ID the
    glossary does not know is left as it is, so the ID-based check still runs for it.
    """
    if not index:
        return facts
    keys = index.get("keys") or {}
    current = _current_ids(index, current_project)
    out = []
    for fact in facts:
        entity_key = (keys.get(fact.get("projectId") or default_project) or {}).get(fact.get("entityId"))
        out.append({**fact, "entityKey": entity_key, "currentIds": current.get(entity_key, [])} if entity_key else fact)
    return out


def annotate_state(
    state: dict[str, Any] | None, index: dict[str, Any] | None, from_project: str, current_project: str
) -> dict[str, Any] | None:
    """The previous episode's end state with each character's and fact's identity in this episode."""
    if not state or not index:
        return state
    out = dict(state)
    out["characters"] = annotate_facts(
        [{**c, "projectId": from_project} for c in state.get("characters") or []], index, current_project
    )
    for c in out["characters"]:
        c.pop("projectId", None)
    if "approvedFacts" in state:
        out["approvedFacts"] = annotate_facts(state["approvedFacts"], index, current_project, from_project)
    return out


# --- an episode opening's identity map (RC4 SA-P4 P4-C-7c-1) -------------------------------------------------------

UNMAPPED = "unmapped"
AMBIGUOUS = "ambiguous"


def _owners(index: dict[str, Any], project_id: str) -> dict[str, list[str]]:
    """Each variant ID of one project with every entity that lists it in that project. More than one is a collision,
    which the index's ``keys`` alone would hide: they keep only the first entity."""
    out: dict[str, set[str]] = {}
    for entity_key, row in index["entities"].items():
        for variant_id in ((row or {}).get("projects") or {}).get(project_id) or []:
            out.setdefault(variant_id, set()).add(entity_key)
    for variant_id, entity_key in (index["keys"].get(project_id) or {}).items():
        out.setdefault(variant_id, set()).add(entity_key)
    return {variant_id: sorted(keys) for variant_id, keys in out.items()}


def episode_id_map(
    index: dict[str, Any], previous_project: str, current_project: str, ids: Iterable[str]
) -> dict[str, Any]:
    """RC4 SA-P4 P4-C-7c-1 (owner decisions QFC-7, QFC-12, U-10): the explicit previous-ID to current-ID map an episode
    opening takes (``rc3_state_v2.episode_opening_state``'s ``id_map``), built only from the series identity index.
    Nothing is guessed: an ID is never mapped because the same string appears in both episodes.

    ``index`` is ``series_index``'s result (as ``entity_index`` returns it); ``ids`` are the previous episode's IDs to
    map (its exit's characters and props). Each distinct ID:

    - one identity, exactly one current ID of that identity, and that ID belongs to no other entity of this episode:
      mapped;
    - no identity, or none of its IDs in this episode: ``unmapped``. That covers an ID the glossary does not know, an
      episode-only entity (a role-only name, a PD split, an unregistered extra, a multi-variant place) and an item the
      PD has not confirmed, whose keys never cross episodes. A rename crosses only through the PD's ``nameAliases``;
    - several current IDs, or an ID that belongs to more than one entity in either episode: ``ambiguous``.

    Two previous IDs of one identity that reach the same single current ID both stay in the map: the engine's
    ``_checked_id_map`` sees the collision and drops both as ambiguous. It is never resolved here.

    ``{"idMap": {previous: current}, "unresolved": [{"id", "reason", "entityKeys", "candidates"}]}``. The map's keys
    and the unresolved IDs are disjoint and together cover every distinct ID given; both are sorted by previous ID, and
    ``entityKeys`` and ``candidates`` are sorted. Pure: the index is not changed."""
    if not isinstance(index, dict) or not isinstance(index.get("keys"), dict) \
            or not isinstance(index.get("entities"), dict):
        raise ValueError("episode_id_map needs the series identity index (series_index)")
    for name, project in (("previous_project", previous_project), ("current_project", current_project)):
        if not isinstance(project, str) or not project:
            raise ValueError(f"{name} must be a project ID")
    wanted = list(ids)
    if not all(isinstance(i, str) and i for i in wanted):
        raise ValueError("every previous ID must be a non-empty string")
    previous_owners = _owners(index, previous_project)
    current_owners = _owners(index, current_project)
    current = _current_ids(index, current_project)
    id_map: dict[str, str] = {}
    unresolved: list[dict[str, Any]] = []
    for previous in sorted(set(wanted)):
        entity_keys = previous_owners.get(previous, [])
        candidates = sorted({c for key in entity_keys for c in current.get(key, [])})
        if len(entity_keys) > 1 or len(candidates) > 1:
            reason = AMBIGUOUS
        elif not candidates:
            reason = UNMAPPED
        elif len(current_owners.get(candidates[0], [])) > 1:
            reason = AMBIGUOUS
        else:
            id_map[previous] = candidates[0]
            continue
        unresolved.append({"id": previous, "reason": reason, "entityKeys": entity_keys, "candidates": candidates})
    return {"idMap": id_map, "unresolved": unresolved}
