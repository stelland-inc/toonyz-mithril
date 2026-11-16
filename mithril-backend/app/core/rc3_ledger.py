"""Batch 14 (intent rc3-lasting-facts-have-no-ledger): continuity ledger proposals, by code.

Series model §3.4–§4. From an episode's scene graph events, code proposes the facts that may
outlast a scene:
- an outfit change (scope ``scene``: it reverts unless the PD extends it);
- an object handed to someone (``possession``, scope ``series`` once approved);
- an injury (``condition``, scope ``arc``).

Nothing here applies a fact. A PD approves or retires each proposal (rules 2 and 4); only
approved entries reach the next episode, with its ``previous_state``.

SA-P4 P4-F.c-3 (owner decisions QF3-1 to QF3-4): a stamped (v2) scene proposes only from the events
the engine's verified walk applied (the ``ledger_events`` reader); what a proposal says is built by
the same code as before.
"""

from __future__ import annotations

import copy
import hashlib
from typing import Any

from app.core import rc3_scene_graph as sg
from app.core import story_state

# The attributes batch 14 proposes; the rest come with W3's world state.
V1_ATTRIBUTES = frozenset({"outfit", "possession", "condition"})
_SCOPES = {
    "outfit": "scene", "possession": "series", "condition": "arc",
    # W3
    "appearance": "series", "item_condition": "series", "place_condition": "series",
    # W7
    "ability": "series",
    # W8
    "identity_state": "series", "relationship": "series",
}
_PLACE_VALUES = {"damage": "damaged", "destroy": "destroyed", "repair": "repaired", "burn": "burning",
                 "extinguish": "burned", "flood": "flooded"}
_OBJECT_VALUES = {"damage": "damaged", "destroy": "destroyed", "repair": "repaired"}


def _entry_id(*parts: Any) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:20]


def _shot_events(graph: dict[str, Any]) -> list[tuple[dict[str, Any], list[tuple[dict[str, Any], str | None]]]]:
    """``(shot, [(event, answerId)])`` in story order. An unstamped graph: every event, as staged. A
    stamped graph (SA-P4 P4-F.c-3, QF3-1): only the events its verified walk applied, through the
    registered ``ledger_events`` reader. A stamped graph with no reader registered, an unreadable
    stamp or a scene the engine did not walk fails closed (QF3-3). ``answerId`` is the owner's
    answer for an event the owner accepted (QF3-2), else None."""
    shots = (graph.get("scene") or {}).get("shots") or []
    if not sg._stamped(graph):
        return [(shot, [(event, None) for event in shot.get("events") or []]) for shot in shots]
    applied: dict[int, list[tuple[dict[str, Any], str | None]]] = {}
    for i, j, answer_id in sg._v2("ledger_events", graph):
        applied.setdefault(i, []).append((shots[i]["events"][j], answer_id))
    return [(shots[i], applied[i]) for i in sorted(applied)]


def proposals_from_graphs(
    direction: dict[str, Any] | None,
    scene_graphs: dict[str, Any] | None,
    episode: dict[str, Any],
    skip: frozenset[str] | set[str] = frozenset(),
    world: bool = False,
    locations: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Proposed entries, in story order. ``episode`` (project, run, direction) is recorded on each.

    ``skip`` (W1): scenes off the main timeline (a dream, a flashback) propose nothing. ``world``
    (W3): v2 fields on every entry and facts from the world verbs; an object's entity is
    ``prop:<description>``, the place's is the scene's ``location_ref`` (``locations``).

    A stamped scene (SA-P4 P4-F.c-3) proposes only from the events its verified walk applied; each
    of its proposals records the state model in ``cause.stateModel`` and, for an event the owner
    accepted, the answer in ``cause.answerId`` (QF3-4). ``entryId``, value and scope are built as
    before, and unstamped scenes are unchanged.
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
        marker = {"stateModel": graph["stamp"]["stateModel"]} if sg._stamped(graph) else {}
        for shot, events in _shot_events(graph):
            for event, answer_id in events:
                verb, actor = event.get("verb"), event.get("actor")
                found = None
                target = event.get("target")
                if verb == "change_outfit" and event.get("outfit"):
                    found = (actor, "outfit", str(event["outfit"]).strip().rstrip("."))
                elif verb == "hand_over" and target and event.get("to"):
                    found = (event["to"], "possession", props.get(target, target))
                elif verb == "injure":
                    found = (target if target in names else actor, "condition", "injured")
                elif not world:
                    pass
                elif verb == "heal":
                    found = (target if target in names else actor, "condition", "healed")
                elif verb == "change_hair" and event.get("detail"):
                    found = (actor, "appearance", str(event["detail"]).strip().rstrip("."))
                elif verb in _OBJECT_VALUES and target in props:
                    found = (f"prop:{_norm(props[target])}", "item_condition", _OBJECT_VALUES[verb])
                    names.setdefault(found[0], props[target])
                elif verb in _PLACE_VALUES and (locations or {}).get(scene_id):
                    found = ((locations or {})[scene_id], "place_condition", _PLACE_VALUES[verb])
                elif verb in ("lose_ability", "gain_ability") and str(event.get("detail") or "").strip():
                    # W7: the ability is the facet; the value says whether it can be used.
                    found = (actor, "ability", "unavailable" if verb == "lose_ability" else "available")
                elif verb in ("switch_identity", "transform") and str(event.get("detail") or "").strip():
                    # W8: the active identity state, or "none" (which ends it).
                    found = (actor, "identity_state", str(event["detail"]).strip())
                if not found or not found[0]:
                    continue
                entity_id, attribute, value = found
                ability = str(event.get("detail") or "").strip() if attribute == "ability" else ""
                entry = {
                    "entryId": _entry_id(episode.get("runId"), scene_id, shot.get("shot_id"), entity_id, attribute,
                                         f"{value} {ability}" if ability else value),
                    "entityId": entity_id,
                    "name": names.get(entity_id, entity_id),
                    "attribute": attribute,
                    "value": value,
                    "scope": _SCOPES[attribute],
                    "validFrom": {"sceneId": scene_id, "shotId": shot.get("shot_id")},
                    "cause": {"verb": verb, "sourceRefs": list(event.get("source_refs") or []), **marker,
                              **({"answerId": answer_id} if answer_id else {})},
                    "episode": dict(episode),
                    "status": "proposed",
                }
                if world:
                    # A hair change's detail is its value, and an ability's is its key: neither repeats.
                    detail = None if attribute in ("appearance", "ability", "identity_state") else event.get("detail")
                    if ability:
                        entry["key"] = ability
                    entry = story_state.normalize({**entry, "detail": detail})
                out.append(entry)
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


def storable_proposals(proposals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """RC4 SA-P4 N2-1a-1 (Q7-f D1, D4; N2-1a D-A, D-D; T-6): the proposals as they are to be stored, with condition
    facet keys. Pure: every proposal is a deep copy, in the same order, and the input is never changed.

    Only a world-shaped proposal (one with a ``key``, as ``proposals_from_graphs`` gives with ``world``) for a
    condition on the legacy default key ``injury`` changes: an ``injure`` proposal gets its own key
    (``story_state.condition_key`` of ``story_state.condition_text``; a detail-less injury gives ``cond:injured``), a
    ``heal`` proposal the reserved ``heal:unresolved``, which no real facet uses: it names no condition until the PD
    confirms one. A v1 proposal (no ``key``), any other attribute or key, and the ``entryId`` stay exactly as given.
    ``proposals_from_graphs`` is not changed: W4 and W5 read its in-memory proposals as before."""
    out = []
    for proposal in proposals:
        entry = copy.deepcopy(proposal)
        if entry.get("attribute") == "condition" and "key" in entry \
                and entry.get("key") == story_state.LEGACY_CONDITION_KEY:
            verb = (entry.get("cause") or {}).get("verb")
            if verb == "injure":
                entry["key"] = story_state.condition_key(story_state.condition_text(entry))
            elif verb == "heal":
                entry["key"] = story_state.UNRESOLVED_HEAL_KEY
        out.append(entry)
    return out


# --- Batch 16 (intent rc3-the-series-ledger-is-never-checked): contradictions ---------------

_ARTICLES = ("a ", "an ", "the ", "his ", "her ", "their ")
_INJURY_WORDS = ("injur", "hurt", "wound", "bandag", "bleed", "limp", "cast", "sling")
_STOP_WORDS = frozenset({"with", "from", "that", "this", "have", "into", "over", "their", "after", "before"})


def _words(text: Any) -> set[str]:
    """W3: the words of a fact worth finding in a staged condition (4+ letters, not filler)."""
    cleaned = "".join(ch.lower() if ch.isalnum() else " " for ch in str(text or ""))
    return {w for w in cleaned.split() if len(w) >= 4 and w not in _STOP_WORDS}


def _shows(condition: str, fact: dict[str, Any]) -> bool:
    """Whether a staged condition shows the fact: injury words for "injured", else its own words."""
    condition = condition.lower()
    if _norm(fact.get("value")) == "injured" and any(w in condition for w in _INJURY_WORDS):
        return True
    wanted = _words(fact.get("detail")) | _words(fact.get("value"))
    return any(w in condition for w in wanted)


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
    locations: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Approved series facts the new episode's staging disagrees with (warnings for the PD).

    Series model §4 rule 4: surfaced, never resolved by code or a model.
    - ``LEDGER_POSSESSION``: the object starts the first scene it is in held by someone else.
    - ``LEDGER_CONDITION``: an injured character (arc scope) first appears with no injury.
    Outfits are scene-scoped and never checked. ``skip`` (W1): scenes off the main timeline are
    not checked (a flashback may rightly show someone before their injury). W2: a fact annotated
    with ``currentIds`` is checked against this episode's IDs of the same identity (none: the
    character is not in it); without them, against its own ID, as before.

    W3 (the resolved facts): any lasting condition must show in the character's staged condition
    (``LEDGER_CONDITION``); a destroyed object must not start a scene (``LEDGER_ITEM_DESTROYED``);
    a place with a lasting condition must start with one (``LEDGER_PLACE``, needs ``locations``).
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
        elif attribute == "condition" and (
            fact.get("scope") in ("arc", "series") or fact.get("permanence") in story_state.CARRIED
        ):
            for scene_id, state in states:
                c = next((state["characters"][i] for i in ids if (state["characters"].get(i) or {}).get("present")), None)
                if not c:
                    continue
                if not _shows(c["condition"], fact):
                    detail = fact.get("detail")
                    what = f"{fact.get('value')} ({detail})" if detail else fact.get("value")
                    message = (
                        f"{who} was injured in an earlier episode, but {scene_id} shows no injury; "
                        "check whether the source says it healed"
                        if _norm(fact.get("value")) == "injured" and not fact.get("detail")
                        else f"{who} is {what} since an earlier episode, but {scene_id} does not show it; "
                        "check whether the source says it changed"
                    )
                    out.append(_conflict("LEDGER_CONDITION", fact, scene_id, message))
                break
        elif attribute == "item_condition" and _norm(fact.get("value")) == "destroyed":
            wanted = _norm(str(entity_id or "").removeprefix("prop:"))
            for scene_id, state in states:
                if any(_norm(p["description"]) == wanted for p in state["props"].values()):
                    out.append(_conflict("LEDGER_ITEM_DESTROYED", fact, scene_id,
                                         f"{who} was destroyed in an earlier episode, but it is in {scene_id}"))
                    break
        elif attribute == "place_condition" and _norm(fact.get("value")) not in story_state.CLEARING:
            for scene_id, state in states:
                if (locations or {}).get(scene_id) not in ids:
                    continue
                if not (state.get("place") or {}).get("condition"):
                    out.append(_conflict("LEDGER_PLACE", fact, scene_id,
                                         f"{who} is {fact.get('value')} since an earlier episode, but {scene_id} "
                                         "starts with no condition for the place"))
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
