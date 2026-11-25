"""RC4 SA-P4 P4-E E1: the pure rules of continuity calibration and demotion (OD-3 rules 1-7, C-1, C-2, C-3; owner
decisions PE-4 and PE-5). Pure: standard library only, no settings, no I/O, and neither the engine nor the review module
is imported (the sets they own are copied here and pinned to them by tests).

- **Which items are excluded** (OD-3 rule 4, C-2, C-3, PE-5): an item carrying a rule of ``DEMOTION_EXCLUDED``
  (the side-change findings whatever their rule ID, unmapped geography, ``ENGINE_ERROR``, ``ROOM_UNAVAILABLE`` and the
  conditions without evidence), a departure of a physical or permanent condition whatever rule IDs it carries (read
  from the item's condition parts, not its rules: a dropped condition carries only ``ENTRY_DEPARTURE``), and an event
  that changes such a condition (``injure``, ``heal``). An excluded item always gates and counts toward no rule's rate,
  in neither the numerator nor the denominator.
- **Which rules an item counts toward** (OD-3 rule 6): each rule ID of an item that is not excluded;
  ``ENTRY_DEPARTURE`` only when it is the item's sole rule.
- **Which rules can ever be demoted** (PE-4): ``DEMOTABLE``, every integrity rule except the excluded ones and the ones
  an owner can never accept from staging (the engine's ``NOT_ACCEPTABLE`` and AS-18's ``NEVER_ACCEPTED_RULES``). A
  demotion applies the staged value as an accept would, so an item that cannot be accepted never stops gating.
- **When an item stops gating** (C-1): only when every rule it counts toward is demoted. An item that counts toward no
  rule, or toward one that is not demotable, always gates.
- **Labels and rates** (OD-3 rule 2, Q13): the latest non-stale explicit owner answer of an item that is not excluded;
  the rate is ``accept_staged`` over all labelled answers of the items that count toward the rule. A demotion's own
  answer (E3), a bulk override (never an item answer) and a synthetic label are never counted.
- **The trigger** (OD-3 rules 1 and 3): at least ``MIN_LABELS`` labelled items and a rate strictly greater than
  ``THRESHOLD``, compared exactly (``Fraction``). A demoted rule stays demoted until the owner returns it (rule 7).
- **The stored stages** (PE-10): ``stages`` reads an enforcement record or raises ``EnforcementError``; a record it
  cannot read in full is never read in part.

``gates`` decides only what the enforcement stage allows. Whether an item has an owner's answer, which always takes
precedence over a demotion (PE-6), is the caller's to check (E3).

P4-E E3a (owner decisions PE-1, PE-6, PE-8, PE-9, E3a-1 to E3a-3): ``enforce``, one scene's evaluation under the
enforcement stages (replayed demotion). The engine's ``evaluate_scene`` is passed in, so this module never imports it.
A demotion is an in-memory answer (``demotion_answer``) that lives only in the evaluation and the stamp's reader context;
it is never an owner's answer and never stored as one. ``rc3_state_review.replay`` calls ``enforce`` (E3b); staging
will (E3c).

P4-E E3d-1 (owner decisions D-1 to D-13): the calibration store's pure rules. ``label_doc`` is a stored label (one per
answered item, D-1; no ``roomApproval``, which no scene record keeps, D-3); ``aggregates`` the per-rule calibration
record; ``validate_record``, ``calibrate`` and ``return_to_s2`` the enforcement record E3c reads, with the history entry
each change writes beside it (D-6). A rule returned to S2 counts only the answers given after its return (D-4). Nothing
here writes: E3d-2 stores, E3d-3's script calls."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from fractions import Fraction
from typing import Any

S1, S2 = "S1", "S2"
STAGES = (S1, S2)
ENFORCEMENT_VERSION = 1
THRESHOLD = Fraction(1, 5)  # OD-3 rule 1: strictly greater than 20 %
MIN_LABELS = 20  # OD-3 rule 3

ACCEPT = "accept_staged"
ANSWERS = (ACCEPT, "keep_inherited", "restage")
ENTRY_DEPARTURE = "ENTRY_DEPARTURE"
# Q11: what an answer made by a demotion carries (E3a writes it); such an answer is never a label.
DEMOTION = "demotion"
DEMOTED = "demoted"
# PE-9, E3a: the visible warning on a demoted item: a record finding and a warning violation, never a review item, so
# never a ``checkErrors`` code. Listed in design.md AM-5.
STATE_DEMOTED = "STATE_DEMOTED"
# Q13: the sources a label may come from; a synthetic label is reported, never counted.
SOURCES = ("production", "sandbox", "synthetic")
COUNTED_SOURCES = frozenset({"production", "sandbox"})

# OD-3 rule 4 with C-3 (the side-change findings, whatever their rule ID) and C-2.
DEMOTION_EXCLUDED = frozenset({
    "SIDE_CHANGE", "REBLOCK_CROSSES_SIDE", "SIDE_CHANGE_WITHOUT_CROSSING",
    "ZONE_UNMAPPED", "OPENING_UNMAPPED", "UNKNOWN_ZONE", "UNKNOWN_OPENING",
    "ENGINE_ERROR", "ROOM_UNAVAILABLE",
    "PHYSICAL_WITHOUT_EVIDENCE", "PERMANENT_WITHOUT_EVIDENCE",
})
# PE-4: what an owner can never accept from staging. A copy of ``rc3_state_v2.NOT_ACCEPTABLE`` together with
# ``rc3_state_review.NEVER_ACCEPTED_RULES`` (AS-18); tests pin it to both.
NEVER_ACCEPTABLE = frozenset({
    "ZONE_UNMAPPED", "OPENING_UNMAPPED", "UNKNOWN_ZONE", "UNKNOWN_OPENING", "UNKNOWN_ENTITY", "UNKNOWN_VERB",
    "DOOR_PASSAGE_CLOSED", "NOT_REACHABLE", "NOT_HOLDING", "HELD_BY_OTHER", "ALREADY_OPEN", "ALREADY_CLOSED",
    "DOOR_BLOCKED", "BLOCK_CLOSED_DOOR", "NOT_BLOCKING", "CONTAINER_CYCLE", "CONTACT_NOT_ADJACENT",
    "SIDE_CHANGE_WITHOUT_CROSSING", "ACTOR_ABSENT", "ENTER_WHILE_PRESENT", "HOLDER_CONFLICT", "CARRY_INVALID",
    "ENGINE_ERROR", "ROOM_UNAVAILABLE", "OPENING_NOT_ADJACENT", "HEAL_WITHOUT_INJURY",
    "HEAL_TARGET_AMBIGUOUS",  # RC4 D8
    "PERMANENT_WITHOUT_EVIDENCE", "CONDITION_KIND_MISSING",
})
NEVER_DEMOTED = DEMOTION_EXCLUDED | NEVER_ACCEPTABLE
# Every integrity rule (``rc3_state_v2.INTEGRITY``) that is not in ``NEVER_DEMOTED``; tests pin it. Nothing else can be S1.
DEMOTABLE = frozenset({
    "ENTRY_DEPARTURE", "CT07", "CT23", "CT25", "NEW_PROP_IN_CONTINUOUS_ENTRY", "PROP_ID_REPLACED",
    "CHANGE_WITHOUT_SOURCE", "OUTFIT_WITHOUT_SOURCE", "WORLD_CHANGE_WITHOUT_SOURCE", "ABILITY_WITHOUT_ID",
    "IDENTITY_WITHOUT_ID", "REBLOCK_WITHOUT_REASON", "REBLOCK_NOT_AT_CUT", "REBLOCK_NO_SETUP_CHANGE",
    "REBLOCK_UNSOURCED", "REBLOCK_REASON_NOT_ALLOWED", "REBLOCK_OUT_OF_SCOPE", "REPAIR_UNSUPPORTED_CHANGE",
})
# SA-S5 C4, C5: the condition kinds whose departures are never demoted; PE-5: the events that change them.
LASTING_KINDS = frozenset({"physical", "permanent"})
CONDITION_EVENTS = frozenset({"injure", "heal"})


class EnforcementError(ValueError):
    """An enforcement record that cannot be read in full. The caller treats every rule as S2 (PE-10)."""


# --- items -----------------------------------------------------------------------------------------------------------


def _rules(item: Mapping[str, Any]) -> list[str]:
    """The item's rule IDs once each, in order."""
    out: list[str] = []
    for rule in item.get("rules") or []:
        if rule not in out:
            out.append(rule)
    return out


def condition_kinds(item: Mapping[str, Any]) -> frozenset[str]:
    """The condition kinds an item is about: its ``conditionKind``, and for a condition item the ``kind`` of each
    inherited or staged part."""
    kinds = set()
    if item.get("conditionKind"):
        kinds.add(item["conditionKind"])
    if str(item.get("attribute") or "").startswith("condition"):
        for value in (item.get("inherited"), item.get("staged")):
            for part in value if isinstance(value, list) else [value]:
                if isinstance(part, Mapping) and part.get("kind"):
                    kinds.add(part["kind"])
    return frozenset(kinds)


def excluded(item: Mapping[str, Any]) -> bool:
    """OD-3 rule 4, C-2, C-3 and PE-5: the item is never demoted, always gates and counts toward no rule's rate."""
    if set(_rules(item)) & DEMOTION_EXCLUDED:
        return True
    if condition_kinds(item) & LASTING_KINDS:
        return True
    return item.get("kind") == "event" and item.get("verb") in CONDITION_EVENTS


def counted_rules(item: Mapping[str, Any]) -> list[str]:
    """OD-3 rule 6: the rules an item counts toward. None for an excluded item (C-2); ``ENTRY_DEPARTURE`` only when it
    is the item's sole rule."""
    if excluded(item):
        return []
    rules = _rules(item)
    if rules == [ENTRY_DEPARTURE]:
        return rules
    return [rule for rule in rules if rule != ENTRY_DEPARTURE]


def gates(item: Mapping[str, Any], demoted: Mapping[str, str]) -> bool:
    """C-1: whether the item still gates under the enforcement stages ``demoted`` (``{ruleId: "S1"}``, from ``stages``).
    It stops gating only when every rule it counts toward is demotable and demoted. An excluded item, an item that
    counts toward no rule, and an item that does not offer ``accept_staged`` always gate."""
    if excluded(item):
        return True
    offered = item.get("answers")
    if isinstance(offered, list) and ACCEPT not in offered:
        return True
    rules = counted_rules(item)
    if not rules:
        return True
    return any(rule not in DEMOTABLE or demoted.get(rule) != S1 for rule in rules)


# --- labels and rates ------------------------------------------------------------------------------------------------


def label(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """OD-3 rule 2: the label an item's answer gives, or None. Only the latest answer the engine applied to the item
    (``item["answer"]``) is read: it must be the owner's own (``by.role`` owner with an identity), not stale, one the
    item offers, and not made by a demotion (Q11). An excluded item gives none (C-2)."""
    answer = item.get("answer")
    if not isinstance(answer, Mapping) or answer.get("stale"):
        return None
    if answer.get("mechanism") == DEMOTION or answer.get("provenance") == DEMOTED:
        return None
    by = answer.get("by") or {}
    if not isinstance(by, Mapping) or by.get("role") != "owner" or not by.get("uid"):
        return None
    choice = answer.get("answer")
    offered = item.get("answers")
    if choice not in ANSWERS or (isinstance(offered, list) and choice not in offered):
        return None
    if answer.get("itemId") not in (None, item.get("id")):
        return None
    rules = counted_rules(item)
    if not rules:
        return None
    return {"itemId": item.get("id"), "sceneId": item.get("scene"), "answerId": answer.get("answerId"),
            "answer": choice, "accepted": choice == ACCEPT, "rules": rules}


def label_key(project_id: str, run_id: str, direction_id: str, item_id: str) -> str:
    """The identity of a label: one per item of one direction."""
    raw = "|".join(str(part) for part in (project_id, run_id, direction_id, item_id))
    return hashlib.sha256(raw.encode()).hexdigest()


def _time(value: Any) -> datetime | None:
    """An ISO time with its offset (``Z`` or ``+00:00``), or None for anything else: a missing, malformed or naive
    time is never compared."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _counts(label_: Mapping[str, Any], rule: str, window: Mapping[str, datetime | None]) -> bool:
    """D-4: whether a label counts toward ``rule``: always, unless the rule has a counting window (it was returned to
    S2); then only an answer given at or after the window's start. A label or a window whose time cannot be read never
    counts."""
    if rule not in window:
        return True
    start, at = window[rule], _time(label_.get("at"))
    return start is not None and at is not None and at >= start


def rates(labels: Iterable[Mapping[str, Any]], *,
          count_from: Mapping[str, str] | None = None) -> dict[str, dict[str, Any]]:
    """OD-3 rule 2 and Q13: per rule ``{labelled, accepted, rate, sources}``. Each label needs a unique ``key`` and a
    ``source``; ``labelled`` and ``accepted`` count only production and sandbox labels (``rate`` is None with none),
    ``sources`` counts every label by source. P4-E E3d-1 (D-4): ``count_from`` (``{ruleId: ISO time}``, a returned
    rule's window) counts toward that rule only the answers given at or after it; without it, every label counts."""
    window = {rule: _time(at) for rule, at in (count_from or {}).items()}
    seen: set[str] = set()
    out: dict[str, dict[str, Any]] = {}
    for item in labels:
        key, source = item.get("key"), item.get("source")
        if not key or key in seen:
            raise ValueError(f"every label needs a unique key ({key!r})")
        if source not in SOURCES:
            raise ValueError(f"unknown label source {source!r}")
        seen.add(key)
        for rule in item.get("rules") or []:
            if not _counts(item, rule, window):
                continue
            entry = out.setdefault(rule, {"labelled": 0, "accepted": 0, "rate": None,
                                          "sources": dict.fromkeys(SOURCES, 0)})
            entry["sources"][source] += 1
            if source in COUNTED_SOURCES:
                entry["labelled"] += 1
                entry["accepted"] += 1 if item.get("accepted") else 0
    for entry in out.values():
        if entry["labelled"]:
            entry["rate"] = entry["accepted"] / entry["labelled"]
    return dict(sorted(out.items()))


def eligible(entry: Mapping[str, Any]) -> bool:
    """OD-3 rules 1 and 3: at least ``MIN_LABELS`` labelled items and a rate strictly greater than ``THRESHOLD``."""
    labelled, accepted = entry.get("labelled"), entry.get("accepted")
    if not isinstance(labelled, int) or not isinstance(accepted, int) or labelled < 0 or not 0 <= accepted <= labelled:
        raise ValueError(f"malformed rate {dict(entry)!r}")
    return labelled >= MIN_LABELS and Fraction(accepted, labelled) > THRESHOLD


def demotions(rule_rates: Mapping[str, Mapping[str, Any]], current: Mapping[str, str]) -> dict[str, str]:
    """``{ruleId: "S1"}`` after calibration: the rules ``current`` already demotes (only the owner returns one to S2,
    OD-3 rule 7) and every demotable rule whose rate is eligible. A rule outside ``DEMOTABLE`` never changes stage, and
    a ``current`` that demotes one is refused."""
    for rule, stage in current.items():
        if stage == S1 and rule not in DEMOTABLE:
            raise EnforcementError(f"{rule} can never be demoted")
    out = {rule: S1 for rule, stage in current.items() if stage == S1}
    for rule, entry in rule_rates.items():
        if rule in DEMOTABLE and eligible(entry):
            out[rule] = S1
    return dict(sorted(out.items()))


# --- the stored stages -----------------------------------------------------------------------------------------------


def stages(record: Mapping[str, Any] | None) -> dict[str, str]:
    """PE-10: ``{ruleId: "S1"}`` from an enforcement record ``{version, rules: {ruleId: {stage, ...}}}``; ``{}`` when
    there is none. A record that cannot be read in full (an unknown version, a malformed entry, a stage other than S1
    or S2, a rule that can never be demoted marked S1) raises ``EnforcementError``: it is never read in part."""
    if record is None:
        return {}
    if not isinstance(record, Mapping) or record.get("version") != ENFORCEMENT_VERSION:
        raise EnforcementError("an enforcement record of an unknown version")
    rules = record.get("rules")
    if rules is None:
        return {}
    if not isinstance(rules, Mapping):
        raise EnforcementError("an enforcement record without a rules map")
    out: dict[str, str] = {}
    for rule, entry in rules.items():
        stage = entry.get("stage") if isinstance(entry, Mapping) else None
        if not isinstance(rule, str) or not rule or stage not in STAGES:
            raise EnforcementError(f"a malformed enforcement entry for {rule!r}")
        if stage == S1:
            if rule not in DEMOTABLE:
                raise EnforcementError(f"{rule} can never be demoted")
            out[rule] = S1
    return dict(sorted(out.items()))


# --- one scene under the enforcement stages (P4-E E3a) ---------------------------------------------------------------


def _plain(value: Any) -> Any:
    """A JSON copy of a state value: the demotion answer shares nothing with the evaluation it came from."""
    return None if value is None else json.loads(json.dumps(value, ensure_ascii=False, default=str))


def demotion_answer(item: Mapping[str, Any]) -> dict[str, Any]:
    """Q11, PE-1: the answer a demotion makes for one item: an accept of the staged value with mechanism ``demotion``
    and provenance ``demoted``. Made by no one (``by`` None; OD-1 condition 2's identity is the owner's), never an
    owner's answer and never stored as one. Bound to the item's inherited and staged values: the engine marks it stale
    when they change (E3a-3). Its ID is a digest of the item and those values, so the same evaluation makes the same
    answer."""
    inherited, staged = _plain(item.get("inherited")), _plain(item.get("staged"))
    rules = counted_rules(item)
    raw = json.dumps([item.get("scene"), item.get("id"), inherited, staged, rules], sort_keys=True, ensure_ascii=False,
                     default=str)
    return {"answerId": f"{DEMOTION}-{hashlib.sha256(raw.encode()).hexdigest()[:16]}", "sceneId": item.get("scene"),
            "itemId": item.get("id"), "rules": list(item.get("rules") or []), "demotedRules": rules,
            "answer": ACCEPT, "inheritedValue": inherited, "stagedValue": staged, "effectiveValue": staged,
            "provenance": DEMOTED, "mechanism": DEMOTION, "stage": S1, "by": None, "stale": False}


def _took(item: Mapping[str, Any], made: Mapping[str, Any]) -> bool:
    """Whether ``item`` took the demotion answer made for it: closed by it, and not stale."""
    answer = item.get("answer")
    return (item.get("id") in made and isinstance(answer, Mapping) and answer.get("answerId") == made[item["id"]]["answerId"]
            and not answer.get("stale") and not item.get("open"))


def enforce(evaluate: Callable[..., dict[str, Any]], scene: Mapping[str, Any], inherited: Any, *,
            answers: Mapping[str, Mapping[str, Any]] | None = None, enforcement: Mapping[str, str] | None = None,
            owned: Iterable[str] = (), **kwargs: Any) -> dict[str, Any]:
    """PE-1 (replayed demotion), PE-6, PE-8, PE-9: one scene's evaluation under the enforcement stages ``enforcement``
    (``{ruleId: "S1"}``, from ``stages``). ``evaluate`` is the engine's ``evaluate_scene``; ``answers`` are the owner's
    answers of this scene's items by item ID, as applied; ``owned`` the IDs of every item the owner has answered, whether
    or not that answer is applied (P4-E E3b, B-7: one bound to another direction digest included); ``kwargs`` go to
    ``evaluate`` unchanged.

    With nothing demoted the engine runs once, exactly as it would without this wrapper. Otherwise:
    1. pass 1 evaluates with the owner's answers;
    2. every item of pass 1 the owner has not answered (any owner answer wins, valid, stale or bound to another digest:
       PE-6, B-7) that no longer gates (``gates``) gets a demotion answer;
    3. pass 2 evaluates with the owner's answers and those, so staging's value is the effective value downstream
       (OD-3 rule 5), and the stamp's reader context carries the demotion answers (the readers re-walk with them);
    4. a demotion answer whose item gates in pass 2 (its rules changed: C-1, C-3) is withdrawn and the scene evaluated
       again, until every item that took one still does not gate (each round withdraws one or more, so it ends);
    5. each item that took its demotion answer is marked ``demoted`` with a ``STATE_DEMOTED`` record finding and warning
       violation. An item first seen in pass 2 is never demoted: it gates (PE-8). A demotion answer the engine marks
       stale (the item's values changed between the passes) leaves its item open, still applied as any stale accept is
       (AS-19, E3a-3)."""
    owner = {item_id: answer for item_id, answer in (answers or {}).items()}
    answered = set(owner) | set(owned)
    demoted = dict(enforcement or {})
    first = evaluate(scene, inherited, answers=owner, **kwargs)
    if not any(stage == S1 for stage in demoted.values()):
        return first
    made = {item["id"]: demotion_answer(item) for item in first.get("reviewItems") or []
            if item.get("id") not in answered and item.get("answer") is None and not gates(item, demoted)}
    result = first
    while made:
        result = evaluate(scene, inherited, answers={**owner, **made}, **kwargs)
        withdrawn = {item["id"] for item in result.get("reviewItems") or [] if item.get("id") in made and gates(item, demoted)}
        if not withdrawn:
            break
        made = {item_id: answer for item_id, answer in made.items() if item_id not in withdrawn}
        result = first
    for item in result.get("reviewItems") or []:
        if not _took(item, made):
            continue
        rules = list(item["answer"].get("demotedRules") or [])
        item["demoted"] = {"stage": S1, "rules": rules, "answerId": item["answer"]["answerId"]}
        message = (f"{item.get('entity')} {item.get('attribute')}: staging's value applied, {', '.join(rules)} demoted "
                   f"to S1 (inherited {item.get('inherited')!r}, staged {item.get('staged')!r})")
        result.setdefault("findings", []).append({
            "rule": STATE_DEMOTED, "level": "record", "scene": item.get("scene"), "shot": item.get("shot"),
            "eventIndex": item.get("eventIndex"), "entity": item.get("entity"), "attribute": item.get("attribute"),
            "message": message, "evidence": {"item": item["id"], "answerId": item["answer"]["answerId"], "rules": rules,
                                             "inherited": _plain(item.get("inherited")),
                                             "staged": _plain(item.get("staged"))}})
        result.setdefault("violations", []).append({"level": "warning", "code": STATE_DEMOTED,
                                                    "shot_id": item.get("shot"), "message": message})
    return result


# --- the calibration store's rules (P4-E E3d-1) ----------------------------------------------------------------------

# A copy of ``rc3_workflow.MIN_REASON`` (pinned by a test): an owner's change to a stage needs a reason this long.
MIN_REASON = 10
RECORD_KEYS = frozenset({"version", "revision", "updatedAt", "rules"})
ENTRY_KEYS = frozenset({"stage", "since", "by", "reason", "evidence"})  # and ``countFrom`` on a rule returned to S2
DEMOTION_REASON = "OD-3: more than 20 % of at least 20 labelled answers accepted the staged value"
VIA = "script"


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canon(value).encode()).hexdigest()


def record_digest(record: Mapping[str, Any]) -> str:
    """The digest of a whole enforcement record, as E3c stores it in each snapshot (``recordDigest``)."""
    return _digest(record)


def label_doc(item: Mapping[str, Any], *, project_id: str, run_id: str, direction_id: str,
              source: str) -> dict[str, Any] | None:
    """D-1, D-3, D-10: the stored label of one answered item of one direction, or None where ``label`` gives none. The
    answer's own time (``at``) is kept for D-4's window; nothing else time-dependent is."""
    if source not in SOURCES:
        raise ValueError(f"unknown label source {source!r}")
    found = label(item)
    if found is None:
        return None
    at = (item.get("answer") or {}).get("at")
    return {"key": label_key(project_id, run_id, direction_id, found["itemId"]), "projectId": project_id,
            "runId": run_id, "directionId": direction_id, "sceneId": found["sceneId"], "itemId": found["itemId"],
            "answerId": found["answerId"], "answer": found["answer"], "accepted": found["accepted"],
            "rules": list(found["rules"]), "at": at if isinstance(at, str) and at else None, "source": source}


def labels_digest(docs: Iterable[Mapping[str, Any]]) -> str:
    """The digest of a set of stored labels, whatever their order."""
    return _digest(sorted((dict(doc) for doc in docs), key=lambda doc: str(doc.get("key"))))


def _count_from(record: Mapping[str, Any] | None) -> dict[str, str]:
    return {rule: entry["countFrom"] for rule, entry in ((record or {}).get("rules") or {}).items()
            if isinstance(entry, Mapping) and entry.get("countFrom")}


def aggregates(docs: Iterable[Mapping[str, Any]], record: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    """D-10: ``continuityCalibration/{ruleId}`` for every rule a label counts toward or a window covers, recomputed from
    the labels and the record's windows: ``{ruleId, labelled, falseAlarms, rate, readyFor, sources, countFrom,
    labelsDigest}``. ``falseAlarms`` is the ``accept_staged`` count (Q13); ``labelsDigest`` covers the labels that count
    toward that rule. Deterministic, with no time of its own."""
    docs = list(docs)
    count_from = _count_from(record)
    window = {rule: _time(at) for rule, at in count_from.items()}
    rule_rates = rates(docs, count_from=count_from)
    out: dict[str, dict[str, Any]] = {}
    for rule in sorted(set(rule_rates) | set(count_from)):
        entry = rule_rates.get(rule) or {"labelled": 0, "accepted": 0, "rate": None, "sources": dict.fromkeys(SOURCES, 0)}
        counted = [doc for doc in docs if rule in (doc.get("rules") or []) and _counts(doc, rule, window)]
        out[rule] = {"ruleId": rule, "labelled": entry["labelled"], "falseAlarms": entry["accepted"], "rate": entry["rate"],
                     "readyFor": S1 if rule in DEMOTABLE and eligible(entry) else None,
                     "sources": dict(entry["sources"]), "countFrom": count_from.get(rule), "labelsDigest": labels_digest(counted)}
    return out


def validate_record(record: Any) -> dict[str, str]:
    """D-8: the stages of an enforcement record in the shape this store writes, or ``EnforcementError``: exactly
    ``{version, revision, updatedAt, rules}``, a revision of at least 1, times with an offset, and every rule entry
    ``{stage, since, by: {uid, via}, reason, evidence}`` (with ``countFrom`` only on a rule at S2); then ``stages``,
    which keeps S1 to the demotable rules. A record it refuses is never replaced automatically."""
    if not isinstance(record, Mapping) or set(record) != RECORD_KEYS:
        raise EnforcementError(f"an enforcement record has exactly the keys {sorted(RECORD_KEYS)}")
    revision = record["revision"]
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise EnforcementError("an enforcement record's revision is an integer from 1")
    if _time(record["updatedAt"]) is None or not isinstance(record["rules"], Mapping):
        raise EnforcementError("an enforcement record needs its time and a rules map")
    for rule, entry in record["rules"].items():
        if not isinstance(entry, Mapping):
            raise EnforcementError(f"a malformed entry for {rule!r}")
        keys = set(entry)
        if not ENTRY_KEYS <= keys or keys - ENTRY_KEYS - {"countFrom"}:
            raise EnforcementError(f"the entry for {rule!r} has the keys {sorted(ENTRY_KEYS)} (and countFrom)")
        by = entry["by"]
        if (_time(entry["since"]) is None or not isinstance(by, Mapping) or not isinstance(by.get("uid"), str)
                or not by.get("uid") or by.get("via") != VIA or not isinstance(entry["reason"], str)
                or not (entry["evidence"] is None or isinstance(entry["evidence"], Mapping))):
            raise EnforcementError(f"a malformed entry for {rule!r}")
        if "countFrom" in entry and (entry.get("stage") != S2 or _time(entry["countFrom"]) is None):
            raise EnforcementError(f"only a rule returned to S2 has a counting window ({rule!r})")
    return stages(record)


def _change_inputs(at: str, owner_uid: str, operator: str) -> dict[str, str]:
    if _time(at) is None:
        raise EnforcementError("a change needs its time, with an offset")
    if not isinstance(owner_uid, str) or not owner_uid.strip() or not isinstance(operator, str) or not operator.strip():
        raise EnforcementError("a change needs the owner's (asserted) uid and the operator")
    return {"uid": owner_uid.strip(), "via": VIA}


def _history(revision: int, at: str, by: Mapping[str, str], operator: str, command: str, changes: list[dict[str, Any]],
             docs_digest: str | None, previous: Mapping[str, Any] | None) -> dict[str, Any]:
    return {"revision": revision, "at": at, "by": dict(by), "operator": operator.strip(), "command": command,
            "changes": changes, "labelsDigest": docs_digest, "previousRecordDigest": record_digest(previous)
            if previous is not None else None}


def calibrate(record: Mapping[str, Any] | None, docs: Iterable[Mapping[str, Any]], *, at: str, owner_uid: str,
              operator: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """D-5, D-7, OD-3 rules 1, 3, 4, 7: ``(record, history entry)`` after demoting every rule the labels now make
    eligible, or None when no stage changes (the record is created only by its first change). The labels are counted
    under the record's own windows (D-4). A demoted rule never returns to S2 here, and only a demotable rule reaches S1.
    The record given must be valid (D-8)."""
    current = validate_record(record) if record is not None else {}
    docs = list(docs)
    rule_rates = rates(docs, count_from=_count_from(record))
    new = sorted(set(demotions(rule_rates, current)) - set(current))
    if not new:
        return None
    by = _change_inputs(at, owner_uid, operator)
    rules = json.loads(_canon((record or {}).get("rules") or {}))
    changes = []
    for rule in new:
        evidence = {k: rule_rates[rule][k] for k in ("labelled", "accepted", "rate")}
        changes.append({"rule": rule, "from": S2, "to": S1, "evidence": evidence})
        rules[rule] = {"stage": S1, "since": at, "by": dict(by), "reason": DEMOTION_REASON, "evidence": evidence}
    revision = (record["revision"] + 1) if record is not None else 1
    new_record = {"version": ENFORCEMENT_VERSION, "revision": revision, "updatedAt": at, "rules": rules}
    validate_record(new_record)
    return new_record, _history(revision, at, by, operator, "rebuild", changes, labels_digest(docs), record)


def return_to_s2(record: Mapping[str, Any] | None, rule: str, *, at: str, owner_uid: str, operator: str,
                 reason: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """OD-3 rule 7, D-4, PE-13: ``(record, history entry)`` returning a demoted rule to S2 on the owner's asserted
    identity. Only a rule at S1 in a valid record; a reason of at least ``MIN_REASON`` characters. The rule's window
    starts now (``countFrom``): only answers given after the return count toward demoting it again."""
    if record is None:
        raise EnforcementError("there is no enforcement record: no rule is at S1")
    current = validate_record(record)
    if current.get(rule) != S1:
        raise EnforcementError(f"{rule} is not at S1")
    if not isinstance(reason, str) or len(reason.strip()) < MIN_REASON:
        raise EnforcementError(f"a return to S2 needs a reason of at least {MIN_REASON} characters")
    by = _change_inputs(at, owner_uid, operator)
    rules = json.loads(_canon(record["rules"]))
    rules[rule] = {"stage": S2, "since": at, "countFrom": at, "by": dict(by), "reason": reason.strip(),
                   "evidence": rules[rule].get("evidence")}
    revision = record["revision"] + 1
    new_record = {"version": ENFORCEMENT_VERSION, "revision": revision, "updatedAt": at, "rules": rules}
    validate_record(new_record)
    changes = [{"rule": rule, "from": S1, "to": S2, "reason": reason.strip()}]
    return new_record, _history(revision, at, by, operator, "return-to-s2", changes, None, record)
