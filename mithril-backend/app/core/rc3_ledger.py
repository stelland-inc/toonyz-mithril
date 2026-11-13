"""Batch 14 (intent rc3-lasting-facts-have-no-ledger): continuity ledger proposals, by code.

Series model §3.4–§4. From an episode's scene graph events, code proposes the facts that may
outlast a scene:
- an outfit change (scope ``scene``: it reverts unless the PD extends it);
- an object handed to someone (``possession``, scope ``series`` once approved);
- an injury (``condition``, scope ``arc``).

Nothing here applies a fact. A PD approves or retires each proposal (rules 2 and 4); only
approved entries reach the next episode, with its ``previous_state``.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.core import rc3_scene_graph as sg

_SCOPES = {"outfit": "scene", "possession": "series", "condition": "arc"}


def _entry_id(*parts: Any) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:20]


def proposals_from_graphs(
    direction: dict[str, Any] | None,
    scene_graphs: dict[str, Any] | None,
    episode: dict[str, Any],
    skip: frozenset[str] | set[str] = frozenset(),
) -> list[dict[str, Any]]:
    """Proposed entries, in story order. ``episode`` (project, run, direction) is recorded on each.

    ``skip`` (W1): scenes off the main timeline (a dream, a flashback) propose nothing.
    """
    order: list[str] = []
    for shot in (direction or {}).get("shots") or []:
        if shot.get("scene_id") not in order:
            order.append(shot.get("scene_id"))
    out: list[dict[str, Any]] = []
    for scene_id in order:
        entry = (scene_graphs or {}).get(scene_id) or {}
        graph = entry.get("graph")
        if not graph or entry.get("error") or scene_id in skip:
            continue
        state = sg.initial_state(graph)
        names = {c: v["name"] or c for c, v in state["characters"].items()}
        props = {p: v["description"] or p for p, v in state["props"].items()}
        for shot in (graph.get("scene") or {}).get("shots") or []:
            for event in shot.get("events") or []:
                verb, actor = event.get("verb"), event.get("actor")
                found = None
                if verb == "change_outfit" and event.get("outfit"):
                    found = (actor, "outfit", str(event["outfit"]).strip().rstrip("."))
                elif verb == "hand_over" and event.get("target") and event.get("to"):
                    found = (event["to"], "possession", props.get(event["target"], event["target"]))
                elif verb == "injure":
                    found = (event.get("target") if event.get("target") in names else actor, "condition", "injured")
                if not found or not found[0]:
                    continue
                entity_id, attribute, value = found
                out.append(
                    {
                        "entryId": _entry_id(episode.get("runId"), scene_id, shot.get("shot_id"), entity_id, attribute, value),
                        "entityId": entity_id,
                        "name": names.get(entity_id, entity_id),
                        "attribute": attribute,
                        "value": value,
                        "scope": _SCOPES[attribute],
                        "validFrom": {"sceneId": scene_id, "shotId": shot.get("shot_id")},
                        "cause": {"verb": verb, "sourceRefs": list(event.get("source_refs") or [])},
                        "episode": dict(episode),
                        "status": "proposed",
                    }
                )
    return out


def approved_facts(entries: list[dict[str, Any]], lasting_only: bool = False) -> list[dict[str, Any]]:
    """The approved entries as compact facts for the next episode's ``previous_state``.

    ``lasting_only`` (W0): a scene-scoped fact (an occasion outfit) reverts with its scene, so it
    is not carried to another episode (series model §4 rule 3).
    """
    return [
        {k: e.get(k) for k in ("entryId", "projectId", "entityId", "name", "attribute", "value", "scope", "validFrom")
         if k in e}
        for e in entries
        if e.get("status") == "approved" and not (lasting_only and e.get("scope") == "scene")
    ]


# --- Batch 16 (intent rc3-the-series-ledger-is-never-checked): contradictions ---------------

_ARTICLES = ("a ", "an ", "the ", "his ", "her ", "their ")
_INJURY_WORDS = ("injur", "hurt", "wound", "bandag", "bleed", "limp", "cast", "sling")


def _norm(text: Any) -> str:
    out = str(text or "").strip().rstrip(".").lower()
    for article in _ARTICLES:
        if out.startswith(article):
            return out[len(article):]
    return out


def contradictions(
    facts: list[dict[str, Any]],
    direction: dict[str, Any] | None,
    scene_graphs: dict[str, Any] | None,
    skip: frozenset[str] | set[str] = frozenset(),
) -> list[dict[str, Any]]:
    """Approved series facts the new episode's staging disagrees with (warnings for the PD).

    Series model §4 rule 4: surfaced, never resolved by code or a model.
    - ``LEDGER_POSSESSION``: the object starts the first scene it is in held by someone else.
    - ``LEDGER_CONDITION``: an injured character (arc scope) first appears with no injury.
    Outfits are scene-scoped and never checked. ``skip`` (W1): scenes off the main timeline are
    not checked (a flashback may rightly show someone before their injury). W2: a fact annotated
    with ``currentIds`` is checked against this episode's IDs of the same identity (none: the
    character is not in it); without them, against its own ID, as before.
    """
    order: list[str] = []
    for shot in (direction or {}).get("shots") or []:
        if shot.get("scene_id") not in order:
            order.append(shot.get("scene_id"))
    states = []
    for scene_id in order:
        entry = (scene_graphs or {}).get(scene_id) or {}
        if entry.get("graph") and not entry.get("error") and scene_id not in skip:
            states.append((scene_id, sg.initial_state(entry["graph"])))
    out: list[dict[str, Any]] = []
    for fact in facts:
        attribute, entity_id = fact.get("attribute"), fact.get("entityId")
        ids = list(fact["currentIds"]) if "currentIds" in fact else [entity_id]
        who = fact.get("name") or entity_id
        if attribute == "possession":
            wanted = _norm(fact.get("value"))
            for scene_id, state in states:
                prop = next((p for p in state["props"].values() if _norm(p["description"]) == wanted), None)
                if prop is None:
                    continue
                holder = prop.get("holder")
                if holder and holder not in ids:
                    other = state["characters"].get(holder, {}).get("name") or holder
                    out.append(_conflict("LEDGER_POSSESSION", fact, scene_id,
                                         f"{fact.get('value')} starts {scene_id} held by {other}, "
                                         f"but the series ledger says {who} has it"))
                break
        elif attribute == "condition" and fact.get("scope") in ("arc", "series"):
            for scene_id, state in states:
                c = next((state["characters"][i] for i in ids if (state["characters"].get(i) or {}).get("present")), None)
                if not c:
                    continue
                if not any(word in c["condition"].lower() for word in _INJURY_WORDS):
                    out.append(_conflict("LEDGER_CONDITION", fact, scene_id,
                                         f"{who} was injured in an earlier episode, but {scene_id} shows no injury; "
                                         "check whether the source says it healed"))
                break
    return out


def _conflict(code: str, fact: dict[str, Any], scene_id: str, message: str) -> dict[str, Any]:
    return {
        "level": "warning",
        "code": code,
        "entryId": fact.get("entryId"),
        "projectId": fact.get("projectId"),
        "sceneId": scene_id,
        "message": message,
    }
