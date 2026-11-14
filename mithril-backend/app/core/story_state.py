"""W3 (intent rc3-lasting-facts-cannot-change-or-end): ledger v2 and the state resolver.

Story world audit §5.4-§5.6. Pure. A ledger entry records one lasting change; this module reads
any entry (batch 14 v1 included) as v2 and computes what is true at the start of an episode from
the approved facts of the episodes before it. Nothing here writes or approves a fact.

v2 adds to an entry: ``key`` (which facet: ``injury``, ``hair``, ``whole``), ``detail``,
``permanence`` (``permanent`` | ``lasting`` | ``temporary`` | ``scene``), ``validUntil``
(``{projectId, sceneId}``, set by the PD), ``timeline`` and ``origin`` (``staging`` | ``pd``).
``value`` stays text, so v1 readers keep working.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

PERMANENCE = ("permanent", "lasting", "temporary", "scene")
CARRIED = frozenset({"permanent", "lasting"})

# attribute -> (default key, default permanence)
DEFAULTS: dict[str, tuple[str, str]] = {
    "outfit": ("outfit", "scene"),
    "possession": ("owner", "lasting"),
    "condition": ("injury", "lasting"),
    "appearance": ("hair", "lasting"),
    "item_condition": ("whole", "lasting"),
    "place_condition": ("whole", "lasting"),
    # W7: one facet per ability (the key is its id): "available" or "unavailable".
    "ability": ("ability", "lasting"),
    # W8: the active identity state ("none" ends it), and a relationship's status (entity = its id).
    "identity_state": ("identity", "lasting"),
    "relationship": ("status", "lasting"),
}
ATTRIBUTES = tuple(DEFAULTS)

# A value that decides its own permanence: a destroyed object and a burned place do not come back
# by themselves; a fire is over when its scene ends.
_VALUE_PERMANENCE = {
    ("item_condition", "destroyed"): "permanent",
    ("place_condition", "destroyed"): "permanent",
    ("place_condition", "burned"): "permanent",
    ("place_condition", "burning"): "scene",
}

# A fact with one of these values ends the facet instead of setting it.
CLEARING = frozenset({"", "healed", "repaired", "intact", "none"})


def _text(value: Any) -> str:
    return str(value or "").strip().rstrip(".")


def default_permanence(attribute: Any, value: Any) -> str:
    return _VALUE_PERMANENCE.get((attribute, _text(value).lower()), DEFAULTS.get(str(attribute), ("", "lasting"))[1])


def normalize(entry: dict[str, Any]) -> dict[str, Any]:
    """The entry as v2: a v1 entry gets its attribute's key and permanence, ``origin: staging``,
    the main timeline and no end."""
    attribute = entry.get("attribute")
    out = dict(entry)
    out["key"] = entry.get("key") or DEFAULTS.get(str(attribute), (str(attribute), ""))[0]
    out["detail"] = _text(entry.get("detail"))
    permanence = entry.get("permanence")
    out["permanence"] = permanence if permanence in PERMANENCE else default_permanence(attribute, entry.get("value"))
    out["validUntil"] = entry.get("validUntil") or None
    out["timeline"] = entry.get("timeline") or "main"
    out["origin"] = entry.get("origin") or "staging"
    return out


def ranks_from_nearest(project_ids: list[str]) -> dict[str, int]:
    """Episode ranks (higher is later) from projects listed nearest first, as
    ``list_earlier_ledger`` returns them."""
    unique = list(dict.fromkeys(p for p in project_ids if p))
    return {p: len(unique) - i for i, p in enumerate(unique)}


def _subject(fact: dict[str, Any]) -> Any:
    return fact.get("entityKey") or fact.get("entityId")


def _facet(fact: dict[str, Any]) -> tuple[Any, ...]:
    # An object has one owner at a time: possession is a facet of the object, not of the owner.
    if fact.get("attribute") == "possession":
        return ("possession", _text(fact.get("value")).lower())
    return (_subject(fact), fact.get("attribute"), fact.get("key"))


def _ended(fact: dict[str, Any], rank: dict[str, int], current_project: str | None) -> bool:
    """Ended before the episode being resolved: its end is in an earlier episode."""
    until = fact.get("validUntil")
    if not isinstance(until, dict):
        return bool(until)
    project = until.get("projectId") or fact.get("projectId")
    return project != current_project and project in rank


def resolve(
    facts: list[dict[str, Any]], rank: dict[str, int] | None = None, current_project: str | None = None
) -> list[dict[str, Any]]:
    """What is true at the start of ``current_project``, from earlier episodes' facts.

    Approved, main-timeline, lasting or permanent facts only, not ended; in episode order (``rank``)
    then scene and shot; the last fact per facet wins and a clearing value ("healed", "repaired")
    removes the facet. Returns one entry per entity with its active facts, keeping ``entityKey`` and
    ``currentIds`` (W2) when the facts carry them.
    """
    rank = rank or {}
    return _fold(facts, rank, lambda fact: not _ended(fact, rank, current_project))


def resolve_as_of(
    facts: list[dict[str, Any]],
    rank: dict[str, int] | None,
    anchor: dict[str, Any] | None,
    current_project: str | None = None,
) -> list[dict[str, Any]]:
    """W6 (intent rc3-flashbacks-carry-the-present): what was true at a flashback's anchor.

    ``anchor`` is ``{start: true}`` (before the series: nothing) or ``{projectId, sceneId?}``. A
    fact counts when it starts strictly before the anchor and has not ended by it; positions are
    (episode rank, scene id), the current and unknown episodes ranking last.
    """
    if not anchor or anchor.get("start"):
        return []
    rank = rank or {}
    last = max(rank.values(), default=0) + 1

    def at(project: Any, scene: Any) -> tuple[int, str]:
        return (last if project == current_project else rank.get(project, last), str(scene or ""))

    mark = at(anchor.get("projectId"), anchor.get("sceneId"))

    def keep(fact: dict[str, Any]) -> bool:
        start = fact.get("validFrom") or {}
        if not at(fact.get("projectId"), start.get("sceneId")) < mark:
            return False
        until = fact.get("validUntil")
        if isinstance(until, dict) and at(until.get("projectId") or fact.get("projectId"), until.get("sceneId")) <= mark:
            return False
        return True

    return _fold(facts, rank, keep)


def _fold(
    facts: list[dict[str, Any]], rank: dict[str, int], keep: Callable[[dict[str, Any]], bool]
) -> list[dict[str, Any]]:
    kept = []
    for i, raw in enumerate(facts):
        fact = normalize(raw)
        if fact.get("status") != "approved" or fact["timeline"] != "main":
            continue
        if fact["permanence"] not in CARRIED or not keep(fact):
            continue
        start = fact.get("validFrom") or {}
        kept.append(((rank.get(fact.get("projectId"), 0), str(start.get("sceneId") or ""),
                      str(start.get("shotId") or ""), i), fact))
    last: dict[tuple[Any, ...], dict[str, Any]] = {}
    for _, fact in sorted(kept, key=lambda item: item[0]):
        last[_facet(fact)] = fact
    by_subject: dict[Any, dict[str, Any]] = {}
    for fact in last.values():
        if _text(fact.get("value")).lower() in CLEARING:
            continue
        row = by_subject.setdefault(
            _subject(fact),
            {"entityId": fact.get("entityId"), "name": fact.get("name") or fact.get("entityId"), "facts": []},
        )
        for field in ("entityKey", "currentIds"):
            if field in fact:
                row[field] = fact[field]
        row["facts"].append({
            k: fact.get(k)
            for k in ("entryId", "projectId", "attribute", "key", "value", "detail", "permanence", "validFrom", "scope")
        })
    return sorted(by_subject.values(), key=lambda r: str(_subject(r)))


def active_facts(snapshots: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The resolved facts flattened again, each with its entity's id, name and identity."""
    out = []
    for row in snapshots or []:
        for fact in row["facts"]:
            item = {**fact, "entityId": row["entityId"], "name": row["name"], "status": "approved"}
            for field in ("entityKey", "currentIds"):
                if field in row:
                    item[field] = row[field]
            out.append(item)
    return out


def for_scene(snapshots: list[dict[str, Any]] | None, used: set[Any]) -> list[dict[str, Any]]:
    """The resolved state a scene's staging needs: its characters and place (by this episode's IDs
    with W2, else by ID), and every object."""
    out = []
    for row in snapshots or []:
        ids = row["currentIds"] if "currentIds" in row else [row["entityId"]]
        if str(row["entityId"]).startswith("prop:") or any(i in used for i in ids):
            out.append(row)
    return out
