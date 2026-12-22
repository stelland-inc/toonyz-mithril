"""W3 (intent rc3-lasting-facts-cannot-change-or-end): ledger v2 and the state resolver.

Story world audit §5.4-§5.6. Pure. A ledger entry records one lasting change; this module reads
any entry (batch 14 v1 included) as v2 and computes what is true at the start of an episode from
the approved facts of the episodes before it. Nothing here writes or approves a fact.

v2 adds to an entry: ``key`` (which facet: ``injury``, ``hair``, ``whole``), ``detail``,
``permanence`` (``permanent`` | ``lasting`` | ``temporary`` | ``scene``), ``validUntil``
(``{projectId, sceneId}``, set by the PD), ``revealAt`` (same shape, passed through as stored, never added: where the story shows the
fact to the audience; absent means no reveal timing, so old entries read and write as before), ``knowsFrom``
(``{entityKey: {projectId, sceneId}}``, when each character learns the fact; passed through like ``revealAt`` and read
by ``knows``), ``timeline`` and ``origin`` (``staging`` | ``pd``).
``value`` stays text, so v1 readers keep working.
"""

from __future__ import annotations

import copy
import hashlib
import unicodedata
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


def revealed_by(entries: list[dict[str, Any]], visible: Any) -> list[dict[str, Any]]:
    """P2-8: the entries a script for the current episode may see. ``visible`` is the project IDs up to and including
    the current episode. An entry with no ``revealAt`` always passes; one revealed in a project outside ``visible`` (a
    later episode, or one the order cannot place) is withheld. A malformed ``revealAt`` is withheld too, never guessed."""
    visible = set(visible)
    out = []
    for e in entries:
        at = e.get("revealAt")
        if at is None or (isinstance(at, dict) and (at.get("projectId") or e.get("projectId")) in visible):
            out.append(e)
    return out


def knows(entry: dict[str, Any], character: str, visible: Any) -> bool:
    """P2-7: does ``character`` (its ``entityKey``, the same in every episode) know this entry's fact at the current
    episode? ``visible`` is as for ``revealed_by``: what was learned in an earlier episode stays known, and learning it
    anywhere in the current one counts (scenes are ignored). False also when nothing records it or the record is
    malformed: knowledge is never guessed."""
    known = entry.get("knowsFrom")
    at = known.get(character) if isinstance(known, dict) else None
    return isinstance(at, dict) and (at.get("projectId") or entry.get("projectId")) in set(visible)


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


# --- RC4 SA-P4 N2-1a-1: condition facet keys (Q7-f D1-D7, N2-1a D-A to D-M, T-1 to T-10) -----------------------------
#
# Additive and pure: nothing above changes. A new condition fact gets its own facet key, ``cond:`` and its normalized
# text, so concurrent conditions no longer share the legacy ``injury`` facet; a healing fact must name the facet it
# ends. Stored legacy records are read exactly as before (``normalize`` still gives a keyless condition ``injury``).

CONDITION_PREFIX = "cond:"
LEGACY_CONDITION_KEY = "injury"
UNRESOLVED_HEAL_KEY = "heal:unresolved"
CONDITION_KEY_LIMIT = 64
# A body longer than the limit keeps its first 55 code points, "~" and 8 hex digits of its SHA-256: 64 in all.
_CONDITION_KEY_HEAD = 55
_CONDITION_KEY_DIGITS = 8
# D-D: the whole "heal:" namespace is reserved; no real condition facet may use a key in it.
_RESERVED_PREFIX = "heal:"


def normalize_condition_text(text: Any) -> str:
    """D2 / D-C: a condition's text in its canonical form, in exactly this order: Unicode NFKC, ``strip()``, every
    trailing ``.`` removed, ``lower()``, consecutive whitespace collapsed. ``None`` gives ``""``; any other non-string
    raises ``TypeError`` (T-3). The literal order is kept on purpose (T-1, T-2): ``"cut. ."`` gives ``"cut."`` and an
    ideographic full stop (``。``) is not a period. May return ``""``."""
    if text is None:
        return ""
    if not isinstance(text, str):
        raise TypeError(f"condition text must be a string or None, not {type(text).__name__}")
    body = unicodedata.normalize("NFKC", text).strip().rstrip(".").lower()
    return " ".join(body.split())


def condition_key(text: Any) -> str:
    """D1 / D2 / D-C: the facet key of a condition: ``cond:`` and its normalized text. A body longer than
    ``CONDITION_KEY_LIMIT`` code points becomes ``body[:55] + "~" + sha256(body as UTF-8)[:8]`` (deterministic in
    every process and under any hash seed; never Python's ``hash()``). Text that normalizes to nothing raises
    ``ValueError``. The ``cond:`` prefix means it can never be a reserved ``heal:`` key."""
    body = normalize_condition_text(text)
    if not body:
        raise ValueError("a condition key needs condition text")
    if len(body) > CONDITION_KEY_LIMIT:
        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()[:_CONDITION_KEY_DIGITS]
        body = f"{body[:_CONDITION_KEY_HEAD]}~{digest}"
    return CONDITION_PREFIX + body


def is_healing(fact: dict[str, Any]) -> bool:
    """A clearing condition fact, exactly as the resolver reads one (``_fold``): attribute ``condition`` and a value in
    ``CLEARING`` (the empty value included)."""
    return fact.get("attribute") == "condition" and _text(fact.get("value")).lower() in CLEARING


def condition_text(fact: dict[str, Any]) -> str:
    """D-B: the text a condition fact's identity comes from: its ``detail`` when the value is the generic
    ``injured`` and the detail is not empty once normalized, else its ``value`` (``""`` when it has none). A healing
    fact ends a condition and has no identity of its own: ``ValueError``. A condition fact with no value is a healing
    fact for the resolver (``""`` is clearing), so it raises too."""
    if is_healing(fact):
        raise ValueError("a healing fact ends a condition; it has no condition identity of its own")
    value, detail = fact.get("value"), fact.get("detail")
    if normalize_condition_text(value) == "injured" and normalize_condition_text(detail):
        return detail
    return "" if value is None else value


# RC4 SA-P4 N2-1 (Q7-b): the v2 engine's condition kind for each carried permanence.
_ENGINE_KIND = {"permanent": "permanent", "lasting": "physical"}


def engine_facts(rows: list[dict[str, Any]] | None) -> dict[str, list[dict[str, Any]]]:
    """RC4 SA-P4 N2-1: the v2 engine's ``facts`` from resolved world-state rows (``resolve`` / ``resolve_as_of``):
    ``{characterId: [{"id": entryId, "text": text, "kind": "permanent" | "physical"}]}``.

    Q7-a: condition facts only. Q7-b: ``permanent`` stays permanent and ``lasting`` is physical; ``temporary`` and
    ``scene`` facts and healing facts never feed the engine (``resolve`` already drops them; checked again here).
    Q7-e: the text is ``condition_text`` trimmed by ``_text``; a fact with no text is left out. Q7-d: a fact goes to
    every ID of the row's ``currentIds`` when it has them, else to its ``entityId`` (``for_scene``'s rule); ``prop:``
    entities never appear. Each character's list is sorted by (lower-cased text, entryId), so the result never depends
    on the input order: the engine applies facts in list order. Pure; the rows are never changed. A malformed value
    raises (``condition_text``), never read as no fact."""
    out: dict[str, list[dict[str, Any]]] = {}
    for row in rows or []:
        if str(row.get("entityId")).startswith("prop:"):
            continue
        ids = row["currentIds"] if "currentIds" in row else [row["entityId"]]
        for fact in row.get("facts") or []:
            kind = _ENGINE_KIND.get(fact.get("permanence"))
            if fact.get("attribute") != "condition" or kind is None or is_healing(fact):
                continue
            text = _text(condition_text(fact))
            if not text:
                continue
            for cid in ids:
                out.setdefault(cid, []).append({"id": fact.get("entryId"), "text": text, "kind": kind})
    return {cid: sorted(facts, key=lambda f: (f["text"].lower(), str(f["id"] or ""))) for cid, facts in sorted(out.items())}


def is_canonical_condition_key(key: Any) -> bool:
    """The format of a condition facet key (T-4), read-only and separate from the write policy: ``cond:`` with a
    non-empty canonical body of at most ``CONDITION_KEY_LIMIT`` code points, or a plain key that is its own normalized
    form, at most the limit, with no ``:`` (``injury`` and ``vision`` included). Not canonical: an empty or non-string
    key, any other ``x:`` namespace (the reserved ``heal:`` one among them), text that is not its own normalized form,
    and an overlength key. Never applied to stored legacy records."""
    if not isinstance(key, str) or not key:
        return False
    if key.startswith(CONDITION_PREFIX):
        body = key[len(CONDITION_PREFIX):]
        return bool(body) and len(body) <= CONDITION_KEY_LIMIT and normalize_condition_text(body) == body
    return ":" not in key and len(key) <= CONDITION_KEY_LIMIT and normalize_condition_text(key) == key


def new_condition_key_problem(key: Any, *, clearing: bool) -> str | None:
    """The write policy for a new condition fact's key (T-5, D3, D-F): ``reserved_key`` for the ``heal:`` namespace,
    ``noncanonical_key`` for a key that is not canonical, ``legacy_key_refused`` for ``injury`` on a fact that is not
    clearing; else None. A clearing (healing) fact may name any canonical facet: ``injury``, a plain key such as
    ``vision`` or a ``cond:`` key."""
    if isinstance(key, str) and key.startswith(_RESERVED_PREFIX):
        return "reserved_key"
    if not is_canonical_condition_key(key):
        return "noncanonical_key"
    if key == LEGACY_CONDITION_KEY and not clearing:
        return "legacy_key_refused"
    return None


def _checked_rank(rank: Any) -> dict[str, int]:
    if not isinstance(rank, dict) or not all(
        isinstance(p, str) and p and isinstance(r, int) and not isinstance(r, bool) for p, r in rank.items()
    ):
        raise ValueError("rank must map project IDs to integer episode ranks")
    return dict(rank)


def _episode_order(rank: dict[str, int], current_project: str) -> tuple[dict[str, int], frozenset[str]]:
    """``(order, later)``: the ranks of the episodes up to and including ``current_project``, and the projects ranked
    after it. With ``current_project`` in ``rank`` (a whole series' order), every later episode is clipped off. Without
    it, ``rank`` must be the earlier episodes only (the ``ranks_from_nearest`` contract, as ``resolve``'s callers use
    it), and the current episode follows them. Anything else cannot be ordered safely: ``ValueError``."""
    if current_project in rank:
        here = rank[current_project]
        if any(r == here for p, r in rank.items() if p != current_project):
            raise ValueError(f"another project shares the rank of {current_project!r}: the order is ambiguous")
        return ({p: r for p, r in rank.items() if r <= here},
                frozenset(p for p, r in rank.items() if r > here))
    return {**rank, current_project: max(rank.values(), default=0) + 1}, frozenset()


def active_condition_facets(
    entries: list[dict[str, Any]], rank: dict[str, int], current_project: str, at: dict[str, Any], subject: Any
) -> list[dict[str, Any]]:
    """D4 / D-G / D-H / T-7 / T-8 / T-10: the condition facets of ``subject`` active just before ``at``
    (``{sceneId, shotId?}`` in ``current_project``): the candidates a healing fact there may target. Pure.

    It is the resolver itself (``_fold``: the same subject identity, facets, approval, main-timeline and carried
    filters, clearing rule, tie-breaking and input order) with one positional filter: a fact counts only when it
    starts strictly before ``at`` in ``(episode rank, sceneId, shotId or "")`` order, so a fact in the same shot is
    never a candidate, and when it has not ended by then. An end in this episode counts at its scene's start; an end
    in an earlier episode has happened; an end in a later one has not.

    Callers pass the earlier episodes' entries and this episode's, in storage order (as for ``resolve``), with the
    same identity annotation as ``resolve`` gets; ``subject`` is ``entityKey`` when annotated, else ``entityId``. An
    entry with no ``projectId`` is this episode's. ``rank`` is a whole series' order (it contains ``current_project``;
    later episodes are clipped off and their facts ignored) or the earlier episodes only. A fact or end whose
    episode the rank cannot place, a malformed rank, ``at`` or ``validFrom``: ``ValueError`` (never a guess).

    One dict per facet, sorted by key: ``key``, ``entryId``, ``projectId``, ``entityId``, ``entityKey`` (when known),
    ``value``, ``detail``, ``permanence``, ``kind`` (``permanent`` or ``physical``), ``validFrom``, ``legacy`` (key
    ``injury``). A key in the reserved ``heal:`` namespace is never a candidate."""
    if not isinstance(current_project, str) or not current_project:
        raise ValueError("current_project must be a project ID")
    scene = at.get("sceneId") if isinstance(at, dict) else None
    shot = at.get("shotId") if isinstance(at, dict) else None
    if not isinstance(scene, str) or not scene or (shot is not None and not isinstance(shot, str)):
        raise ValueError("at must be {sceneId, shotId?} with a scene ID")
    order, later = _episode_order(_checked_rank(rank), current_project)
    here = (order[current_project], scene, shot or "")

    mine: list[dict[str, Any]] = []
    for raw in entries:
        if raw.get("attribute") != "condition":
            continue
        fact = raw if raw.get("projectId") else {**raw, "projectId": current_project}
        if _subject(fact) != subject or fact["projectId"] in later:
            continue
        if fact["projectId"] not in order:
            raise ValueError(f"the rank cannot place episode {fact['projectId']!r} of entry {fact.get('entryId')!r}")
        mine.append(fact)

    def ended(fact: dict[str, Any]) -> bool:
        until = fact.get("validUntil")
        if not isinstance(until, dict):
            return bool(until)  # as ``_ended``
        project = until.get("projectId") or fact.get("projectId")
        if project == current_project:
            return str(until.get("sceneId") or "") <= scene
        if project in order:
            return True
        if project in later:
            return False
        raise ValueError(f"the rank cannot place the end episode {project!r} of entry {fact.get('entryId')!r}")

    def keep(fact: dict[str, Any]) -> bool:
        start = fact.get("validFrom") or {}
        if not isinstance(start, dict):
            raise ValueError(f"entry {fact.get('entryId')!r} has a malformed validFrom")
        position = (order[fact["projectId"]], str(start.get("sceneId") or ""), str(start.get("shotId") or ""))
        return position < here and not ended(fact)

    sources = {(f["projectId"], f.get("entryId")): f for f in mine}
    out = []
    for row in _fold(mine, order, keep):
        for fact in row["facts"]:
            key = fact.get("key")
            if not isinstance(key, str) or key.startswith(_RESERVED_PREFIX):
                continue
            source = sources.get((fact.get("projectId"), fact.get("entryId")), {})
            item = {"key": key, "entryId": fact.get("entryId"), "projectId": fact.get("projectId"),
                    "entityId": source.get("entityId", row.get("entityId")), "value": fact.get("value"),
                    "detail": fact.get("detail"), "permanence": fact.get("permanence"),
                    "kind": "permanent" if fact.get("permanence") == "permanent" else "physical",
                    "validFrom": copy.deepcopy(fact.get("validFrom")), "legacy": key == LEGACY_CONDITION_KEY}
            if source.get("entityKey"):
                item["entityKey"] = source["entityKey"]
            out.append(item)
    return sorted(out, key=lambda item: item["key"])


# D7 / D-J / T-9: what the read-only legacy condition report flags, in its row order.
LEGACY_REPORT_CODES = (
    "RESERVED_KEY_IN_USE", "LEGACY_UNRESOLVED_HEAL_PROPOSAL", "LEGACY_PERMANENT_ON_INJURY",
    "LEGACY_NON_INJURY_ON_INJURY", "LEGACY_COLLAPSED", "LEGACY_HEAL_CLEARS_MANY", "LEGACY_KEYED_DUPLICATE",
)
_NOT_AUTOMATIC = ("Not changed automatically: add the condition under its own key, verify it, then retire this "
                  "entry.")


def _derivable(fact: dict[str, Any]) -> str:
    """How far a legacy condition can be re-keyed by hand: the key its text would give, or why it cannot."""
    try:
        key = condition_key(condition_text(fact))
    except ValueError:
        return " It has no condition text to derive a key from."
    if key == CONDITION_PREFIX + "injured":
        return " With no detail, only the generic 'cond:injured' can be derived."
    return f" Its text would give the key '{key}'."


def legacy_condition_report(entries: list[dict[str, Any]], rank: dict[str, int]) -> list[dict[str, Any]]:
    """D7 / D-J / T-9: the stored condition facts that need the PD's attention under N2's facet keys. Pure and
    read-only: nothing is changed, migrated, re-keyed, approved or retired, and the input is never modified.

    ``entries``: ledger entries, each with its ``projectId`` (``ValueError`` without one), annotated with identity as
    for ``resolve``; ``rank``: episode ranks (higher is later; an unranked episode orders first, as in ``resolve``).
    Keys are read through ``normalize``, so a keyless condition is on ``injury``. Codes (``LEGACY_REPORT_CODES``):

    - ``RESERVED_KEY_IN_USE``: a condition fact keyed in the reserved ``heal:`` namespace, other than an unresolved
      heal proposal (an approved one included);
    - ``LEGACY_UNRESOLVED_HEAL_PROPOSAL``: a proposed heal on ``injury``: it names no condition;
    - ``LEGACY_PERMANENT_ON_INJURY`` / ``LEGACY_NON_INJURY_ON_INJURY``: an approved condition on ``injury`` that is
      permanent / whose value is not ``injured``;
    - ``LEGACY_COLLAPSED`` / ``LEGACY_HEAL_CLEARS_MANY``: on one subject's ``injury`` facet, read in the resolver's
      order with its filters, a condition another replaced while it was still active / a heal that ended two or more
      such conditions, or a permanent one;
    - ``LEGACY_KEYED_DUPLICATE``: an approved condition on ``injury`` that is also stored under the ``cond:`` key its
      own text gives.

    Rows ``{code, projectId, entryId, entityId, entityKey, key, value, detail, permanence, status, reason}``, sorted
    by code (``LEGACY_REPORT_CODES``), then episode rank, scene, shot and entry ID."""
    order = _checked_rank(rank)
    facts: list[tuple[int, dict[str, Any]]] = []
    for i, raw in enumerate(entries):
        if raw.get("attribute") != "condition":
            continue
        if not raw.get("projectId"):
            raise ValueError(f"entry {raw.get('entryId')!r} has no projectId")
        facts.append((i, normalize(copy.deepcopy(raw))))

    rows: list[dict[str, Any]] = []

    def report(code: str, fact: dict[str, Any], reason: str) -> None:
        rows.append({"code": code, "projectId": fact.get("projectId"), "entryId": fact.get("entryId"),
                     "entityId": fact.get("entityId"), "entityKey": fact.get("entityKey"), "key": fact.get("key"),
                     "value": fact.get("value"), "detail": fact.get("detail"), "permanence": fact.get("permanence"),
                     "status": fact.get("status"), "reason": reason, "_at": _place(fact, order)})

    for _i, fact in facts:
        key, status, healing = fact.get("key"), fact.get("status"), is_healing(fact)
        if isinstance(key, str) and key.startswith(_RESERVED_PREFIX) \
                and not (status == "proposed" and healing and key == UNRESOLVED_HEAL_KEY):
            report("RESERVED_KEY_IN_USE", fact,
                   f"The key '{key}' is in the reserved 'heal:' namespace, which no real condition may use: an "
                   f"approved unresolved heal would clear it. Not changed automatically.")
        if key != LEGACY_CONDITION_KEY:
            continue
        if status == "proposed" and healing:
            report("LEGACY_UNRESOLVED_HEAL_PROPOSAL", fact,
                   "A staging heal proposal on the shared legacy 'injury' facet names no condition: approving it needs "
                   "an explicitly confirmed target. Not changed automatically.")
        if status == "approved" and not healing:
            if fact.get("permanence") == "permanent":
                report("LEGACY_PERMANENT_ON_INJURY", fact,
                       "A permanent condition on the shared legacy 'injury' facet: a later legacy injury of this "
                       "character replaces it and a legacy heal clears it. " + _NOT_AUTOMATIC + _derivable(fact))
            if normalize_condition_text(fact.get("value")) != "injured":
                report("LEGACY_NON_INJURY_ON_INJURY", fact,
                       f"'{fact.get('value')}' is not an injury but shares the legacy 'injury' facet with this "
                       f"character's injuries. " + _NOT_AUTOMATIC + _derivable(fact))

    # The legacy facet, per subject, as the resolver reads it (approved, main timeline, carried, its order).
    streams: dict[Any, list[tuple[tuple[Any, ...], dict[str, Any]]]] = {}
    for i, fact in facts:
        if fact.get("key") != LEGACY_CONDITION_KEY or fact.get("status") != "approved" or fact["timeline"] != "main":
            continue
        if fact["permanence"] not in CARRIED:
            continue
        until = fact.get("validUntil")
        if until and not isinstance(until, dict):
            continue  # the resolver never reads it (``_ended``)
        streams.setdefault(_subject(fact), []).append(((*_place(fact, order), i), fact))
    for subject in sorted(streams, key=str):
        active: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
        for at, fact in sorted(streams[subject], key=lambda item: item[0]):
            active = [(a_at, a) for a_at, a in active if not _ends_by(a, at, order)]
            if is_healing(fact):
                ended = [a for _a_at, a in active]
                if len(ended) >= 2 or any(a.get("permanence") == "permanent" for a in ended):
                    names = ", ".join(f"{a.get('entryId')} ({a.get('projectId')})" for a in ended)
                    permanent = " including a permanent one" if any(
                        a.get("permanence") == "permanent" for a in ended) else ""
                    report("LEGACY_HEAL_CLEARS_MANY", fact,
                           f"This legacy heal names no condition and clears the whole 'injury' facet, ending "
                           f"{len(ended)} condition(s){permanent}: {names}. Which one it meant cannot be reconstructed "
                           f"automatically. Not changed automatically.")
                active = []
                continue
            if active:
                hidden = active[-1][1]
                report("LEGACY_COLLAPSED", hidden,
                       f"Replaced on the shared legacy 'injury' facet by {fact.get('entryId')} "
                       f"({fact.get('projectId')}) while still active: only the later fact resolves, so this condition "
                       f"is lost. Whether both were meant to be active cannot be reconstructed automatically. "
                       + _NOT_AUTOMATIC + _derivable(hidden))
            active.append((at, fact))

    # The same condition stored twice: on the legacy facet and under the key its own text gives.
    keyed: dict[tuple[Any, str], list[str]] = {}
    for _i, fact in facts:
        key = fact.get("key")
        if fact.get("status") == "approved" and isinstance(key, str) and key.startswith(CONDITION_PREFIX) \
                and not is_healing(fact):
            keyed.setdefault((_subject(fact), key), []).append(str(fact.get("entryId")))
    for _i, fact in facts:
        if fact.get("key") != LEGACY_CONDITION_KEY or fact.get("status") != "approved" or is_healing(fact):
            continue
        try:
            own = condition_key(condition_text(fact))
        except ValueError:
            continue
        twins = sorted(keyed.get((_subject(fact), own), []))
        if twins:
            report("LEGACY_KEYED_DUPLICATE", fact,
                   f"The same condition is also stored under its own key '{own}' ({', '.join(twins)}): both resolve, "
                   f"so it is shown twice. Not merged automatically: verify the keyed entry, then retire this one.")

    rows.sort(key=lambda r: (LEGACY_REPORT_CODES.index(r["code"]), r["_at"], str(r["entryId"])))
    for row in rows:
        del row["_at"]
    return rows


def _place(fact: dict[str, Any], order: dict[str, int]) -> tuple[int, str, str]:
    start = fact.get("validFrom") if isinstance(fact.get("validFrom"), dict) else {}
    return (order.get(fact.get("projectId"), 0), str(start.get("sceneId") or ""), str(start.get("shotId") or ""))


def _ends_by(fact: dict[str, Any], at: tuple[Any, ...], order: dict[str, int]) -> bool:
    """Whether ``fact`` has ended by the position ``at`` (an end counts at its scene's start)."""
    until = fact.get("validUntil")
    if not isinstance(until, dict):
        return False
    project = until.get("projectId") or fact.get("projectId")
    return (order.get(project, 0), str(until.get("sceneId") or ""), "") <= tuple(at[:3])
