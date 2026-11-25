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
import unicodedata
from collections.abc import Mapping, Sequence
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


# --- RC4 SA-P4 N2-1a-3a: the shared ledger-fact builder and the heal-target decision ---------------------------------
#
# Pure, deterministic and free of I/O (owner decisions D-N3, D-3a-1 to D-3a-7). ``build_ledger_fact`` is the one place
# an owner-written ledger fact is made: the PD's ``add`` (N2-1a-3c) and, later, the M94 answer (N2-3). The heal-target
# decision reads the facets through ``story_state.active_condition_facets`` only, the one condition resolver. Who may
# write, the reads and the transaction are the caller's (N2-1a-3b, N2-1a-3c). A refusal is a ``LedgerFactRefused``; a
# caller's own mistake (a missing actor, an unvalidated heal target, a wrong type) is a ``TypeError``.

# Who may author a fact through the builder: the owner ("pd"). M94 answers reuse "pd" with their own cause and ID
# namespace (D-3a-2).
LEDGER_FACT_ORIGINS = ("pd",)
# What a heal records of its target (``healTarget``): the target's identity and what it was when bound.
HEAL_TARGET_FIELDS = ("key", "entryId", "projectId", "entityId", "entityKey", "value", "detail", "permanence",
                      "kind", "legacy", "validFrom")
# D-3a-1: a heal is lasting, so the resolver (which reads permanent and lasting facts only) never skips it.
_HEAL_PERMANENCE = "lasting"
_TARGET_IDENTITY = ("key", "entryId", "projectId")


class LedgerFactRefused(ValueError):  # noqa: N818 - the owner-approved name, like Rc3ReviewRefused
    """A ledger fact or heal target refused: ``code`` (machine-readable), ``message``, ``status`` (the HTTP status a
    route answers with: 422 by default, 409 for a conflict with the stored facts) and ``detail`` (extra JSON-safe
    fields: ``candidates``, ``suggested``, ``target``). Never retried by a transaction: only contention is."""

    def __init__(self, code: str, message: str, *, status: int = 422, detail: Mapping[str, Any] | None = None) -> None:
        if not (isinstance(code, str) and code and isinstance(message, str) and message):
            raise TypeError("a refusal needs a code and a message")
        if isinstance(status, bool) or not isinstance(status, int):
            raise TypeError("a refusal's status is an int")
        extra = copy.deepcopy(dict(detail or {}))
        if "code" in extra or "message" in extra:
            raise TypeError("a refusal's detail cannot carry its code or message")
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.status, self.detail = code, message, status, extra

    def as_detail(self) -> dict[str, Any]:
        """``{code, message, **detail}``: a route's error body."""
        return {"code": self.code, "message": self.message, **copy.deepcopy(self.detail)}


def _optional_text(name: str, value: Any) -> None:
    if value is not None and not isinstance(value, str):
        raise TypeError(f"{name} must be a string or None, not {type(value).__name__}")


def _strings(name: str, values: Any) -> list[str]:
    if isinstance(values, str) or not isinstance(values, Sequence) or not all(isinstance(v, str) for v in values):
        raise TypeError(f"{name} must be a sequence of strings")
    return list(values)


def _has_letter_or_digit(text: str) -> bool:
    return any(unicodedata.category(ch)[0] in ("L", "N") for ch in text)


def build_ledger_fact(
    *,
    project_id: str,
    entity_id: str,
    attribute: str,
    value: str,
    scene_id: str,
    shot_id: str | None = None,
    name: str | None = None,
    key: str | None = None,
    detail: str | None = None,
    permanence: str | None = None,
    source_refs: Sequence[str] = (),
    origin: str,
    cause: Mapping[str, Any],
    actor: Mapping[str, Any],
    id_namespace: str = "pd",
    id_extra: Sequence[str] = (),
    heal_target: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """RC4 SA-P4 N2-1a-3a: one approved, owner-written ledger fact, validated and built; nothing is read or written.

    The checks run in this order and the first refusal wins (``LedgerFactRefused``, 422): ``unknown_attribute``,
    ``unknown_permanence``, ``missing_fields`` (no entity, value or scene; a condition whose text has no letter or digit,
    D-3a-5), then the key: a heal (a condition with a clearing value) needs an explicit target key
    (``heal_target_required``; ``heal:unresolved`` is no target), then ``reserved_key`` / ``noncanonical_key``; a new
    condition gets ``cond:`` + its text when no key is given, and an explicit key is refused as ``reserved_key``,
    ``noncanonical_key`` or ``legacy_key_refused`` (``injury``). Then a heal's permanence: None or ``lasting``, stored as
    ``lasting``, else ``heal_permanence_refused`` (D-3a-1). Other attributes keep their key (or the default) unchecked.

    The caller supplies what only the server knows: ``origin`` (``LEDGER_FACT_ORIGINS``), ``cause`` (its ``verb`` and any
    extra metadata such as an M94 ``answerId``; ``sourceRefs`` comes from ``source_refs``), ``actor`` (``{uid, name}``,
    resolved from the authenticated principal) and, for a heal, ``heal_target``: the target ``heal_target_decision``
    returned, validated by the caller (a heal without one is a ``TypeError``). ``status`` is ``approved``,
    ``confidence`` is ``source`` with source paragraphs (else ``pd``), ``validUntil`` is None and the timeline main;
    no timestamp is set. ``entryId`` is ``_entry_id(id_namespace, project, scene, entity, attribute, key, value,
    *id_extra)``: the PD's own formula with ``pd`` and no extra parts. Pure: the inputs are never changed and the result
    shares nothing with them."""
    if not isinstance(project_id, str) or not project_id:
        raise TypeError("project_id must be a project ID")
    if origin not in LEDGER_FACT_ORIGINS:
        raise TypeError(f"origin must be one of {LEDGER_FACT_ORIGINS}, not {origin!r}")
    if not isinstance(actor, Mapping) or not all(isinstance(actor.get(f), str) and actor.get(f) for f in ("uid", "name")):
        raise TypeError("actor must be {uid, name}, resolved from the authenticated principal")
    if not isinstance(cause, Mapping) or not isinstance(cause.get("verb"), str) or not cause.get("verb"):
        raise TypeError("cause must carry its verb")
    if "sourceRefs" in cause:
        raise TypeError("a cause's sourceRefs come from source_refs")
    if not isinstance(id_namespace, str) or not id_namespace or "|" in id_namespace:
        raise TypeError("id_namespace must be a non-empty string without '|'")
    extra_parts = _strings("id_extra", id_extra)
    if any(not part or "|" in part for part in extra_parts):
        raise TypeError("id_extra parts must be non-empty strings without '|'")
    if id_namespace == "pd" and extra_parts:
        raise TypeError("the PD's own IDs take no extra parts")
    refs = _strings("source_refs", source_refs)
    for field_name, field_value in (("entity_id", entity_id), ("attribute", attribute), ("value", value),
                                    ("scene_id", scene_id), ("shot_id", shot_id), ("name", name), ("key", key),
                                    ("detail", detail), ("permanence", permanence)):
        _optional_text(field_name, field_value)

    if attribute not in story_state.ATTRIBUTES:
        raise LedgerFactRefused("unknown_attribute", f"Unknown attribute {attribute!r}")
    if permanence is not None and permanence not in story_state.PERMANENCE:
        raise LedgerFactRefused("unknown_permanence", f"Unknown permanence {permanence!r}")
    cleaned = story_state._text(value)
    if not (entity_id and cleaned and scene_id):
        raise LedgerFactRefused("missing_fields", "A fact needs an entity, a value and a scene")
    condition = attribute == "condition"
    healing = condition and story_state.is_healing({"attribute": attribute, "value": cleaned})
    key = key or None
    if condition and not healing:
        text = story_state.condition_text({"attribute": attribute, "value": cleaned, "detail": detail})
        if not _has_letter_or_digit(story_state.normalize_condition_text(text)):
            raise LedgerFactRefused("missing_fields", "A condition needs a text with a letter or a digit")
        if key is None:
            key = story_state.condition_key(text)
        else:
            problem = story_state.new_condition_key_problem(key, clearing=False)
            if problem:
                raise LedgerFactRefused(problem, f"The key {key!r} cannot name a new condition")
    elif healing:
        if key is None or not key.strip() or key == story_state.UNRESOLVED_HEAL_KEY:
            raise LedgerFactRefused("heal_target_required", "A heal must name the condition it ends")
        problem = story_state.new_condition_key_problem(key, clearing=True)
        if problem:
            raise LedgerFactRefused(problem, f"The key {key!r} cannot be a heal's target")
        if permanence not in (None, _HEAL_PERMANENCE):
            raise LedgerFactRefused("heal_permanence_refused", "A heal is lasting: it ends its condition for good")
        permanence = _HEAL_PERMANENCE
    else:
        key = key or story_state.DEFAULTS[attribute][0]

    if healing:
        if not isinstance(heal_target, Mapping) or heal_target.get("key") != key or not all(
            isinstance(heal_target.get(f), str) and heal_target.get(f) for f in _TARGET_IDENTITY
        ):
            raise TypeError("a heal needs the validated target of its key (heal_target_decision)")
    elif heal_target is not None:
        raise TypeError("only a heal has a target")

    entry: dict[str, Any] = {
        "entryId": _entry_id(id_namespace, project_id, scene_id, entity_id, attribute, key, cleaned, *extra_parts),
        "entityId": entity_id,
        "name": name or entity_id,
        "attribute": attribute,
        "key": key,
        "value": cleaned,
        "detail": detail,
        "permanence": permanence,
        "scope": _SCOPES[attribute],
        "validFrom": {"sceneId": scene_id, "shotId": shot_id},
        "cause": {**copy.deepcopy(dict(cause)), "sourceRefs": refs},
        "episode": {"projectId": project_id},
        "origin": origin,
        "confidence": "source" if refs else "pd",
        "status": "approved",
        "decidedBy": actor["name"],
        "decidedByUid": actor["uid"],
    }
    if healing:
        entry["healTarget"] = heal_target_record(heal_target)
    return story_state.normalize(entry)


def _heal_position(heal: Mapping[str, Any], current_project: str) -> tuple[Any, Any]:
    """``(subject, at)`` of a healing fact; a heal that cannot be placed in ``current_project`` is refused (409)."""
    if not isinstance(heal, Mapping) or not story_state.is_healing(heal):
        raise TypeError("heal must be a condition fact with a clearing value")
    if heal.get("projectId") and heal.get("projectId") != current_project:
        raise LedgerFactRefused("heal_context_invalid", "The heal does not belong to this episode", status=409)
    subject = story_state._subject(heal)
    if not subject:
        raise LedgerFactRefused("heal_context_invalid", "The heal names no character", status=409)
    start = heal.get("validFrom")
    at = {"sceneId": start.get("sceneId"), "shotId": start.get("shotId")} if isinstance(start, Mapping) else None
    return subject, at


def _active_facets(entries: list[dict[str, Any]], rank: dict[str, int], current_project: str, at: Any,
                   subject: Any) -> list[dict[str, Any]]:
    try:
        return story_state.active_condition_facets(entries, rank, current_project, at, subject)
    except LedgerFactRefused:
        raise
    except ValueError as exc:
        raise LedgerFactRefused("heal_context_invalid", f"The facts cannot be ordered: {exc}", status=409) from exc


def heal_candidates(
    entries: list[dict[str, Any]], rank: dict[str, int], current_project: str, heal: Mapping[str, Any], *,
    staging: bool,
) -> dict[str, Any]:
    """RC4 SA-P4 N2-1a-3a (D-N3-11, D-3a-7): every condition facet of the heal's subject active just before it, as
    ``{candidates, suggested}``. Each candidate is an ``active_condition_facets`` facet (its identity, ``key``, value,
    detail, ``permanence``, ``kind``, ``legacy``) with ``conditionText``, ``eligible`` and ``reason``: a permanent
    condition stays visible but is not eligible for a staging heal (``staging=True``, reason ``permanent``); an owner's
    heal (``staging=False``, set only by a trusted server path, never from a request) may end it. ``suggested`` is the key
    of the one eligible candidate when there is exactly one, else None; it is never selected. ``entries`` and ``rank``
    are as for ``active_condition_facets`` (the earlier episodes' and this episode's facts, with the same identity
    annotation as ``heal``); ``heal`` is the healing fact (proposed or to be written) in ``current_project``. Facts that
    cannot be ordered are refused (409 ``heal_context_invalid``). Pure."""
    if not isinstance(staging, bool):
        raise TypeError("staging must be a bool set by the server path")
    subject, at = _heal_position(heal, current_project)
    candidates = []
    for facet in _active_facets(entries, rank, current_project, at, subject):
        eligible = not (staging and facet["kind"] == "permanent")
        candidates.append({**facet, "conditionText": story_state.condition_text(facet), "eligible": eligible,
                           "reason": None if eligible else "permanent"})
    eligible_keys = [c["key"] for c in candidates if c["eligible"]]
    return {"candidates": candidates, "suggested": eligible_keys[0] if len(eligible_keys) == 1 else None}


def heal_target_decision(
    entries: list[dict[str, Any]], rank: dict[str, int], current_project: str, heal: Mapping[str, Any],
    key: str | None, *, staging: bool,
) -> dict[str, Any]:
    """RC4 SA-P4 N2-1a-3a (D-N3, D-3a-6): the one active condition facet the heal ends, as ``{target, candidates,
    suggested}``, or a ``LedgerFactRefused`` carrying ``candidates`` and ``suggested`` (a suggestion is never selected):

    - no key, a blank one or ``heal:unresolved``: 422 ``heal_target_required``;
    - another ``heal:`` key or a non-canonical one: 422 ``reserved_key`` / ``noncanonical_key``;
    - an active facet that is permanent, for a staging heal: 422 ``heal_target_permanent`` (with ``target``);
    - a facet an approved, resolver-visible fact of the subject set before the heal, healed or ended since: 409
      ``heal_target_inactive``;
    - no such resolver-visible fact (a retired, proposed, later-episode or later-in-the-episode fact is never one): 422
      ``heal_target_unknown``;
    - facts that cannot be ordered: 409 ``heal_context_invalid``.

    The target is that facet's latest fact (``heal_target_identity``: key, entry and project). Inactive and unknown come
    from the same resolver, read once more with the healing facts and every end left out. Request-time results are
    advisory: the caller decides again inside its transaction (N2-1a-3b). Pure."""
    listing = heal_candidates(entries, rank, current_project, heal, staging=staging)
    detail = {"candidates": listing["candidates"], "suggested": listing["suggested"]}
    if key is not None and not isinstance(key, str):
        raise TypeError("key must be a string or None")
    if key is None or not key.strip() or key == story_state.UNRESOLVED_HEAL_KEY:
        raise LedgerFactRefused("heal_target_required", "Choose the condition this heal ends", detail=detail)
    problem = story_state.new_condition_key_problem(key, clearing=True)
    if problem:
        raise LedgerFactRefused(problem, f"The key {key!r} cannot be a heal's target", detail=detail)
    match = next((c for c in listing["candidates"] if c["key"] == key), None)
    if match is not None:
        if not match["eligible"]:
            raise LedgerFactRefused("heal_target_permanent", "A staging heal cannot end a permanent condition",
                                    detail={**detail, "target": match})
        # Copied apart: the target is never the same object as its candidate (``deepcopy`` keeps shared references).
        return {"target": copy.deepcopy(match), **copy.deepcopy(detail)}
    subject, at = _heal_position(heal, current_project)
    history = [{k: v for k, v in e.items() if k != "validUntil"} for e in entries if not story_state.is_healing(e)]
    if any(f["key"] == key for f in _active_facets(history, rank, current_project, at, subject)):
        raise LedgerFactRefused("heal_target_inactive", f"The condition {key!r} has already ended", status=409,
                                detail=detail)
    raise LedgerFactRefused("heal_target_unknown", f"No condition {key!r} to end", detail=detail)


def heal_target_identity(target: Mapping[str, Any]) -> tuple[str, str, str]:
    """RC4 SA-P4 N2-1a-3a (D-N3-6): a heal target's identity, exactly ``(key, entryId, projectId)``; the same key alone
    is never the same target."""
    if not isinstance(target, Mapping):
        raise TypeError("a heal target is a mapping")
    key, entry_id, project_id = (target.get(f) for f in _TARGET_IDENTITY)
    if not all(isinstance(p, str) and p for p in (key, entry_id, project_id)):
        raise TypeError("a heal target needs its key, entryId and projectId")
    return key, entry_id, project_id


def heal_target_record(target: Mapping[str, Any]) -> dict[str, Any]:
    """RC4 SA-P4 N2-1a-3b-2 (D-3b2-7): what a heal stores of its target (``healTarget``), the one projection the builder
    and the staging approval share: the target's ``HEAL_TARGET_FIELDS`` that it has (``entityKey`` only when annotated;
    a None it has is kept; ``eligible``, ``reason`` and ``conditionText`` are left out), deep-copied. Its identity
    (``heal_target_identity``) must be complete, else ``TypeError``. Pure: the target is never changed."""
    heal_target_identity(target)
    return {f: copy.deepcopy(target[f]) for f in HEAL_TARGET_FIELDS if f in target}


# --- RC4 SA-P4 N2-1a-3b-3a: the D6 and D-I rules for a change to a stored entry -------------------------------------

# D-3b3-1: the only fields a decision on a stored entry may change; never its key.
LEDGER_CHANGE_FIELDS = ("status", "value", "detail", "permanence", "validUntil", "origin")
_CHANGE_STATUSES = ("approved", "retired")  # T-1
# T-4: what ``decide_ledger_entry`` says with each refusal (all 422).
LEDGER_CHANGE_MESSAGES = {
    "heal_target_required": "A heal is approved only with the condition it ends",
    "reserved_key": "A fact on the reserved 'heal:' namespace cannot be approved",
    "heal_requires_add": "A condition is healed by adding a heal that names it, not by editing it",
    "heal_edit_refused": "A heal cannot be edited back into a condition",
    "heal_permanence_refused": "A heal is lasting: it ends its condition for good",
    "rekey_required": "A legacy 'injury' fact cannot become permanent: add the condition under its own key",
    "permanent_requires_heal": "A permanent condition ends only through an owner's heal that names it",
}


def ledger_change_problem(entry: Mapping[str, Any], fields: Mapping[str, Any]) -> str | None:
    """RC4 SA-P4 N2-1a-3b-3a (D-3b3-1 to D-3b3-4, U-1 to U-3, T-1 to T-4): why ``fields`` may not be applied to the
    stored ``entry`` (a code of ``LEDGER_CHANGE_MESSAGES``), or None. Pure: neither input is changed.

    Any entry: ``fields`` is a non-empty mapping of ``LEDGER_CHANGE_FIELDS`` only (a ``key`` is never changed), with
    ``status`` approved or retired, ``permanence`` in ``story_state.PERMANENCE``, ``value`` and ``origin`` strings,
    ``detail`` a string or None and ``validUntil`` a mapping or None; else ``TypeError``. Only a condition is checked
    further (D-3b3-3), read before and after the change as the resolver reads it (``story_state.normalize``), and only
    an actual change counts (U-2). In this order: approving a heal (``heal_target_required``: only
    ``approve_ledger_heal`` does); approving a non-heal on a ``heal:`` key (``reserved_key``); a condition edited into
    a heal (``heal_requires_add``); a heal edited back into a condition (``heal_edit_refused``); a heal's permanence
    changed away from lasting (``heal_permanence_refused``, U-1); a legacy ``injury`` made permanent
    (``rekey_required``); and an approved permanent condition (already ended or not, U-3) ended anew, retired or made
    other than permanent (``permanent_requires_heal``). Retiring a heal and re-approving an approved non-heal stay
    allowed."""
    if not isinstance(entry, Mapping):
        raise TypeError("entry is the stored entry, a mapping")
    if not isinstance(fields, Mapping) or not fields:
        raise TypeError("a decision changes at least one field")  # T-2
    unknown = sorted(set(fields) - set(LEDGER_CHANGE_FIELDS), key=str)
    if unknown:
        raise TypeError(f"a decision changes only {LEDGER_CHANGE_FIELDS}, never {unknown} (a key never changes)")
    if "status" in fields and fields["status"] not in _CHANGE_STATUSES:
        raise TypeError(f"status must be one of {_CHANGE_STATUSES}")  # T-1
    if "permanence" in fields and fields["permanence"] not in story_state.PERMANENCE:
        raise TypeError(f"permanence must be one of {story_state.PERMANENCE}")  # T-3
    for name in ("value", "origin"):
        if name in fields and not isinstance(fields[name], str):
            raise TypeError(f"{name} must be a string")
    if "detail" in fields and not (fields["detail"] is None or isinstance(fields["detail"], str)):
        raise TypeError("detail must be a string or None")
    if "validUntil" in fields and not (fields["validUntil"] is None or isinstance(fields["validUntil"], Mapping)):
        raise TypeError("validUntil must be a mapping or None")
    if entry.get("attribute") != "condition":
        return None  # D-3b3-3: other attributes as before

    before = story_state.normalize(dict(entry))
    after = story_state.normalize({**dict(entry), **dict(fields)})
    was_heal, is_heal = story_state.is_healing(before), story_state.is_healing(after)
    approving = fields.get("status") == "approved" and entry.get("status") != "approved"
    if approving and is_heal:
        return "heal_target_required"
    key = before.get("key")
    if approving and story_state.new_condition_key_problem(key, clearing=False) == "reserved_key":
        return "reserved_key"
    if not was_heal and is_heal:
        return "heal_requires_add"
    if was_heal and not is_heal:
        return "heal_edit_refused"
    permanence_changed = "permanence" in fields and fields["permanence"] != before["permanence"]
    if is_heal and permanence_changed and fields["permanence"] != _HEAL_PERMANENCE:
        return "heal_permanence_refused"
    if not is_heal and key == story_state.LEGACY_CONDITION_KEY and permanence_changed \
            and fields["permanence"] == "permanent":
        return "rekey_required"
    if not was_heal and entry.get("status") == "approved" and before["permanence"] == "permanent":
        ended = bool(fields.get("validUntil")) and fields["validUntil"] != entry.get("validUntil")
        if ended or fields.get("status") == "retired" or permanence_changed:
            return "permanent_requires_heal"
    return None


# --- RC4 SA-P4 N2-3 (M94): the owner answer's ledger fact and its withdrawal -----------------------------------------
#
# Pure, deterministic and free of I/O (owner decisions Q6-c, Q6-g, D-3a-2 and the G2 amendment to D6/U-3). An owner who
# accepts a staged permanent condition approves it through one ledger fact, made by ``build_ledger_fact``; superseding
# that answer withdraws the approval, and only that fact may then be retired, by the same guarded answer transaction
# (``answer_fact_retirement``). Every other rule stays as it is: ``ledger_change_problem`` still refuses retiring any
# approved permanent condition (D6, U-3), so neither ``decide_ledger_entry`` nor the PD's ``/ledger`` route can.

ANSWER_FACT_VERB = "state_review"  # D-3a-2
ANSWER_FACT_NAMESPACE = "answer"  # D-3a-2
ANSWER_FACT_MECHANISM = "ledger_fact"  # the engine's mechanism of an accept made through a ledger fact
ANSWER_FACT_RULES = frozenset({"PERMANENT_WITHOUT_EVIDENCE"})
ANSWER_FACT_MISMATCH = "answer_fact_mismatch"


def _id(value: Any) -> bool:
    return isinstance(value, str) and bool(value)


def answer_ledger_fact(item: Mapping[str, Any], answer_id: str, *, project_id: str, run_id: str, direction_id: str,
                       actor: Mapping[str, Any]) -> dict[str, Any]:
    """RC4 SA-P4 N2-3 (M94; Q6-c, D-3a-2): the approved ledger fact through which the owner accepts ``item``, the
    engine's review item of a staged new permanent condition, as answer ``answer_id``; built by ``build_ledger_fact``
    and nothing else. A condition of the item's character with the staged part's text (key ``cond:`` + its text, no
    detail), ``permanence: permanent``, valid from the item's scene (no shot), no source references (``confidence:
    pd``), named by the character's ID, ``origin: pd``, ``cause: {verb: state_review, answerId, runId, directionId,
    sceneId, itemId}``, ``actor`` as who decided, and its ID in the ``answer`` namespace with the answer's ID. Pure: the
    inputs are never changed. An item that is not a staged new permanent condition (``conditionKind`` permanent, rules
    exactly ``PERMANENT_WITHOUT_EVIDENCE``, nothing inherited, a staged permanent part with text, its character, scene
    and ID) is the caller's mistake: ``TypeError``. The timeline rule (Q6-f) is ``rc3_state_review.ledger_acceptable``'s."""
    if not isinstance(item, Mapping):
        raise TypeError("item is the engine's review item")
    if not (_id(answer_id) and _id(project_id) and _id(run_id) and _id(direction_id)):
        raise TypeError("answer_id, project_id, run_id and direction_id must be IDs")
    staged = item.get("staged")
    if item.get("conditionKind") != "permanent" or set(item.get("rules") or []) != ANSWER_FACT_RULES \
            or item.get("inherited") is not None or not isinstance(staged, Mapping) \
            or staged.get("kind") != "permanent" or not isinstance(staged.get("text"), str) \
            or not staged["text"].strip() or not (_id(item.get("entity")) and _id(item.get("scene")) and _id(item.get("id"))):
        raise TypeError("only a staged new permanent condition's review item is accepted through a ledger fact")
    return build_ledger_fact(
        project_id=project_id, entity_id=item["entity"], attribute="condition", value=staged["text"],
        scene_id=item["scene"], shot_id=None, name=item["entity"], key=None, detail=None, permanence="permanent",
        source_refs=(), origin="pd",
        cause={"verb": ANSWER_FACT_VERB, "answerId": answer_id, "runId": run_id, "directionId": direction_id,
               "sceneId": item["scene"], "itemId": item["id"]},
        actor=actor, id_namespace=ANSWER_FACT_NAMESPACE, id_extra=(answer_id,),
    )


def _mismatch(entry: Mapping[str, Any], reason: str) -> LedgerFactRefused:
    return LedgerFactRefused(ANSWER_FACT_MISMATCH, f"The ledger fact is not the withdrawn answer's own ({reason})",
                             status=409, detail={"entryId": entry.get("entryId"), "reason": reason})


def answer_fact_retirement(entry: Mapping[str, Any], *, answer: Mapping[str, Any], project_id: str) -> bool:
    """RC4 SA-P4 N2-3 (Q6-g, the G2 amendment to D6/U-3): whether the guarded answer transaction retires ``entry``, the
    stored ledger fact (with its ``entryId``), as the withdrawal of ``answer``, the stored owner answer the new answer
    supersedes: True to retire it, False when it is already retired (nothing to write). Anything else is refused, 409
    ``answer_fact_mismatch``, and nothing is retired.

    The one exception to D6 (a permanent condition ends only by the PD's heal of its key): an owner's M94 accept is
    withdrawn, not healed. All of these must hold: ``answer`` is an accept through a ledger fact (``mechanism:
    ledger_fact``) of ``project_id`` with its IDs; ``entry`` is the fact its ``ledgerEntryId`` names; a condition of
    ``project_id`` (``episode.projectId``), ``origin: pd``, ``cause.verb: state_review`` and the cause's ``answerId``,
    ``runId``, ``directionId``, ``sceneId`` and ``itemId`` those of ``answer``; the answer's character, valid from its
    scene, with its staged text and the key that text gives, ``permanence: permanent`` and not a heal; and ``status``
    approved (retired: False). The caller supplies ``project_id`` from its own transaction and reads ``entry`` there;
    it never comes from a request. Pure: the inputs are never changed."""
    if not isinstance(entry, Mapping) or not isinstance(answer, Mapping):
        raise TypeError("entry and answer are the stored ledger fact and the stored answer")
    if not _id(project_id):
        raise TypeError("project_id must be the transaction's project ID")
    if answer.get("answer") != "accept_staged" or answer.get("mechanism") != ANSWER_FACT_MECHANISM \
            or not _id(answer.get("ledgerEntryId")) or not _id(answer.get("answerId")):
        raise _mismatch(entry, "the withdrawn answer is no accept through a ledger fact")
    if answer.get("projectId") != project_id:
        raise _mismatch(entry, "the withdrawn answer is another project's")
    if entry.get("entryId") != answer["ledgerEntryId"]:
        raise _mismatch(entry, "it is not the fact the withdrawn answer names")
    cause = entry.get("cause")
    if entry.get("attribute") != "condition" or entry.get("origin") != "pd" or not isinstance(cause, Mapping) \
            or cause.get("verb") != ANSWER_FACT_VERB:
        raise _mismatch(entry, "it is no owner-answer fact")
    if cause.get("answerId") != answer["answerId"]:
        raise _mismatch(entry, "it belongs to another owner answer")
    if any(cause.get(f) != answer.get(f) for f in ("runId", "directionId", "sceneId", "itemId")):
        raise _mismatch(entry, "it was made for another direction or item")
    if (entry.get("episode") or {}).get("projectId") != project_id:
        raise _mismatch(entry, "it is another project's fact")
    staged = answer.get("stagedValue")
    text = story_state._text(staged.get("text")) if isinstance(staged, Mapping) else ""
    try:
        key = story_state.condition_key(text) if text else None
    except ValueError:
        key = None
    if key is None or entry.get("entityId") != answer.get("entity") or (entry.get("validFrom") or {}).get(
            "sceneId") != answer.get("sceneId") or story_state.is_healing(dict(entry)) or entry.get("value") != text \
            or entry.get("key") != key:
        raise _mismatch(entry, "it is another condition")
    if entry.get("permanence") != "permanent":
        raise _mismatch(entry, "it is not a permanent condition")
    if entry.get("status") == "retired":
        return False
    if entry.get("status") != "approved":
        raise _mismatch(entry, "it is not an approved fact")
    return True
