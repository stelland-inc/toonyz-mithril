"""RC4 SA-P4 P4-D: the review lifecycle of a v4 direction's verified scene states. Pure: no I/O and no settings.

A v4 direction (P4-C-7) stores each staged scene as a stamped record (``rc3_state_v2.scene_record``). This module
re-evaluates those records from what was stored, so an owner's answer can be applied without re-staging ($0):

- ``state_chain`` (owner decision K-1, D-3 option ii): the chain ``rc3_staging.stage_scenes`` actually staged, one link
  per scene record: the scene whose verified exit (and last camera) it inherited, or none. The main timeline chains
  across the episode; a dream, flashback or alternate block chains only while it continues and starts afresh after a
  main scene; a failed staging call passes what it inherited through (Q9). The engine's ``reevaluate_chain`` chains by
  timeline name and never resets, so it is not used.
- ``replay`` (D-3 option c): every stamped scene evaluated again along that chain, from its stored inputs: the stored
  graph without its stamp, the stored geography as the room (the state was verified against the stored room; today's
  Bible is never read, D-4), the script's beats, the stored release, the predecessor's last camera and the scene's own
  stored engine facts (``stateFacts``, N2-2b; none for a direction staged without them). A scene the engine did not walk (``ENGINE_ERROR``, ``ROOM_UNAVAILABLE``) is carried as stored, and only while
  what it inherits is unchanged. The owner's answers are the tip of each item's ``supersedes`` chain; one bound to
  another direction digest, one the engine marks stale and one whose item no longer exists are stale (D-4).
- The rejected repair (D-5, P4-C-7a option A, K-3): ``stateValidation.repairs`` is carried unchanged and the stored
  ``REPAIR_UNSUPPORTED_CHANGE`` findings and violations are appended again after each evaluation, once, after they are
  checked against ``repairs.model.rejectedFor``. They never get a review item or a code.
- ``state_codes``, ``check_errors`` and ``summary`` (D-6, D-14): ``STATE_REVIEW:<scene>:<rule>`` for every open review
  item, ``STAGING_FAILED:<scene>`` for a scene with no staging result and ``STATE_UNVERIFIED:<scene>`` for a scene the
  engine did not walk; the summary keeps the P4-C-7b B6 shape.
- ``answer_item`` (P4-D-3, OD-2): one owner answer, ``keep_inherited`` or ``restage`` (D-1), checked against the
  direction as it is now (D-10), applied by a replay of the whole chain, and allowed to change only its own item.
- P4-D-4c (owner decisions AS-1 to AS-19): ``accept_staged``, given the direction's derived inputs (``Derivation``).
  Accepting a staged value, and any answer that supersedes an accept (a change of mind, AS-17), changes the state of
  the answered scene and of the scenes after it in the chain (AS-2), so it takes the full path: the stored fingerprint
  and the fresh one must agree (AS-10, AS-14, AS-15), the stored derived fields must be reproduced (AS-13), an unwalked
  later scene refuses (AS-7), no impossible state may appear anywhere in the replay (R5), and the derived fields are
  recomputed. Every other answer keeps the D-3 path exactly. A permanent condition is never accepted (AS-3, AS-4,
  AS-8, AS-18).
- Staleness (AS-6 as corrected by AS-19): an answer whose recorded values no longer match its item is stale. A stale
  ``accept_staged`` stays *staged*: the engine still applies its owner's staged value (``rc3_state_v2`` is not
  changed), but it is no longer *valid*: its item reopens, the scene goes to review and the direction cannot be
  approved normally until the owner answers again. ``keep_inherited`` then restores the inherited value;
  ``accept_staged`` with fresh derived inputs closes the item. The ``STATE_REVIEW`` override (P4-D-2, K-2) stays the
  explicit escape hatch: an owner may override, with a reason, a direction that still holds stale accepts.
- P4-E E3b (owner decisions PE-6, PE-7, PE-10, B-1 to B-10): the direction's stored enforcement snapshot
  (``stateEnforcement``, written once by the direction job; ``enforcement_of``) is an input of every replay, never the
  current enforcement record (Q12). Each scene is evaluated through ``rc3_continuity_calibration.enforce``: an item that
  no longer gates and that the owner never answered takes a demotion answer, which lives only in the evaluation and the
  stamp, never in ``stateAnswers`` or ``staleAnswers``. The summary binds the exact snapshot by its digest. On a
  direction whose snapshot puts a rule at S1 every answer takes the full path. With no snapshot every result is what it
  was before.
- **P4-C-7c-3 (owner decisions U-1, U-7, U-8, P-1, P-4, Q-A to Q-E).** A direction that opened on the previous episode
  stores its verified episode opening record (``stateOpening``: ``{exit, release, idMap}``) and the ``opening`` part of
  its summary. Replay recomputes the opening with the engine, gives its first main-timeline scene the record and the
  opening state, and gives the opening state to every later main-timeline scene that has no staged scene before it
  (Q9); side timelines start empty, as ever. ``decisionContinuous`` follows staging (U-8). A record or summary part
  that cannot be read in full is refused (409 ``opening_invalid``). With no opening every result is what it was before.
- **P4-C-7c-4 (owner decisions D1 to D7).** The direction job composes the opening with this module's pure helpers
  (``episode_exit``, ``check_opening_inputs``, ``opening_scene``, ``episode_opening``, ``released_opening``), so it
  never imports the engine itself. A stored ``summary.opening`` says ``ok`` or ``released``; ``read_failed`` and
  ``invalid`` are only ever a failed job's (D1).
- **N2-2b (owner decisions Q7-j, Q7-k, N2B-1 to N2B-3).** A scene staged with ledger facts stores exactly the facts its
  evaluations were given (``stateFacts`` on its record). ``facts_of`` reads them in full or refuses (409
  ``facts_invalid``); ``replay`` reads them from the records it replays and gives each scene its own, so the self-check,
  every answer and E3d-3 use the same snapshot. Facts are never recomputed, repaired or read from the world state. A
  direction whose records carry none replays exactly as before (C-1).
- **N2-3 (M94; owner decisions Q6-a to Q6-g, the G2 amendment to D6/U-3).** A staged new permanent condition on the main
  timeline (``ledger_acceptable``) is accepted through an owner-origin ledger fact: ``answer_item`` takes a
  ``LedgerAnswer`` hook that builds it, and the answer carries its ``ledgerEntryId``, which replay trusts and never
  re-reads. Superseding such an accept withdraws it: the guarded answer transaction retires its fact. Without the hook
  AS-18 refuses every permanent accept, as before.

Anything that cannot be reproduced exactly raises ``StateMismatchError``: nothing may then be written (D-7). The engine is
imported only inside ``_engine`` (D-12), so importing this module never loads it.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

# Standard library only: importing it keeps this module minimal (the engine still loads only in _engine).
from app.core import rc3_continuity_calibration as cal

REPAIR_RULE = "REPAIR_UNSUPPORTED_CHANGE"
STATE_REVIEW = "STATE_REVIEW"
STAGING_FAILED = "STAGING_FAILED"
STATE_UNVERIFIED = "STATE_UNVERIFIED"
STATE_CODE_PREFIXES = (f"{STATE_REVIEW}:", f"{STAGING_FAILED}:", f"{STATE_UNVERIFIED}:")
# The scenes the engine did not walk: no verified state exists for them (P-04, P-05).
UNWALKED = frozenset({"ENGINE_ERROR", "ROOM_UNAVAILABLE"})


class StateMismatchError(Exception):
    """The stored state cannot be reproduced from its stored inputs, or is malformed. Nothing may be written."""

    def __init__(self, scene_id: Any, reason: str):
        self.scene_id = scene_id
        super().__init__(f"{scene_id}: {reason}" if scene_id is not None else reason)


class UnwalkedChangedError(StateMismatchError):
    """P4-D-4c (AS-7): a scene the engine did not walk would inherit a different state. Still a ``StateMismatchError``
    with the same message (every existing handler sees what it always saw); the answer path refuses it as
    ``rerun_required``."""


def _engine() -> Any:
    # RC4 SA-P4 P4-D (owner decision D-12): the engine loads only here.
    from app.core import rc3_state_v2

    return rc3_state_v2


def door_names(graph: dict[str, Any]) -> dict[str, str]:
    """``{opening ID: the name STAGING's door lines give it}`` (the engine's own answer)."""
    return _engine().door_names(graph)


def door_looks(graph: dict[str, Any]) -> dict[str, str]:
    """``{opening ID: how the room's approved object looks}`` for the doors staging links to one (the engine's own answer)."""
    return _engine().door_looks(graph)


def not_acceptable() -> list[str]:
    """RC4 E4a (U-E4-3 (d), guard fix option (a), 2026-11-18): the rules an owner can never accept
    (``rc3_state_v2.NOT_ACCEPTABLE``, OD-1/M97), sorted, for the approvals config. Loads the engine (D-12: through
    ``_engine`` only), so call it only where the v4 path is on."""
    return sorted(_engine().NOT_ACCEPTABLE)


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


# --- the direction's enforcement snapshot (P4-E E3b) -----------------------------------------------------------------

ENFORCEMENT_KEY = "stateEnforcement"
ENFORCEMENT_OK, ENFORCEMENT_UNAVAILABLE = "ok", "unavailable"
# B-4: the snapshot's whole shape. ``status`` is "ok" (the enforcement record was read) or "unavailable" (the read failed:
# every rule stays at S2, PE-10); ``rules`` is the enforcement record's rules as read; ``readAt`` and ``source`` say when
# and from where.
SNAPSHOT_KEYS = frozenset({"version", "status", "rules", "readAt", "source"})


def enforcement_of(doc: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """B-4 (PE-10): ``(snapshot, stages)`` of a direction: its stored enforcement snapshot and the rules it puts at S1.
    A direction with no snapshot gives ``(None, {})``: no demotion, and every result exactly as before E3b. The whole
    snapshot is validated before anything uses it: every key, the version, the status, the time, the source and every
    rule entry (``rc3_continuity_calibration.stages``); an "unavailable" snapshot carries no rule at S1. One that cannot
    be read in full is refused (409 ``enforcement_invalid``), never read as empty or unavailable."""
    if ENFORCEMENT_KEY not in doc:
        return None, {}
    snapshot = doc[ENFORCEMENT_KEY]
    try:
        if not isinstance(snapshot, dict) or set(snapshot) != SNAPSHOT_KEYS:
            raise cal.EnforcementError(f"its keys are not {sorted(SNAPSHOT_KEYS)}")
        if snapshot["status"] not in (ENFORCEMENT_OK, ENFORCEMENT_UNAVAILABLE):
            raise cal.EnforcementError(f"unknown status {snapshot['status']!r}")
        if not isinstance(snapshot["readAt"], str) or not snapshot["readAt"] or not isinstance(snapshot["source"], dict):
            raise cal.EnforcementError("no time or source")
        if not isinstance(snapshot["rules"], dict):
            raise cal.EnforcementError("no rules map")
        stages = cal.stages(snapshot)
        if snapshot["status"] == ENFORCEMENT_UNAVAILABLE and stages:
            raise cal.EnforcementError("an unavailable snapshot puts a rule at S1")
    except cal.EnforcementError as exc:
        raise StateReviewRefusedError("enforcement_invalid", f"The direction's enforcement snapshot cannot be read in "
                                                             f"full ({exc}); only a re-run clears it") from exc
    return copy.deepcopy(snapshot), stages


def snapshot_digest(snapshot: dict[str, Any]) -> str:
    """B-5: the digest of the whole stored snapshot, its time and source included."""
    return hashlib.sha256(_canon(snapshot).encode()).hexdigest()


# P4-E E3c (C-5): where the enforcement record lives; only E3d's calibration script writes it.
ENFORCEMENT_SOURCE = {"collection": "rc3Calibration", "document": "continuityEnforcement"}


def _snapshot(status: str, rules: dict[str, Any], read_at: str, source: dict[str, Any]) -> dict[str, Any]:
    return {"version": cal.ENFORCEMENT_VERSION, "status": status, "rules": rules, "readAt": read_at, "source": source}


def _checked_snapshot(snapshot: dict[str, Any], read_at: str) -> dict[str, Any]:
    """C-7: the snapshot as ``enforcement_of`` reads it. One it would refuse is never kept: it becomes "unavailable" with
    no rules, which it always accepts."""
    try:
        enforcement_of({ENFORCEMENT_KEY: snapshot})
    except StateReviewRefusedError:
        return _snapshot(ENFORCEMENT_UNAVAILABLE, {}, read_at, {**ENFORCEMENT_SOURCE, "error": "invalid_snapshot"})
    return snapshot


def enforcement_snapshot(record: Any, read_at: str, *, error: BaseException | None = None) -> dict[str, Any]:
    """P4-E E3c (owner decisions C-2 to C-7): the snapshot a v4 direction stores of the enforcement record it is staged
    under; always one ``enforcement_of`` accepts in full.

    - A record read in full: "ok", its rules as ``{ruleId: {"stage"}}`` (C-4) and the digest of the whole record.
    - No record (nothing calibrated yet): "ok" with no rules (C-2).
    - A record that cannot be read in full: "unavailable" with no rules (C-3). A failed read (``error``): "unavailable"
      with no rules and the error's type, never its message (C-5).

    The record is validated whole (``rc3_continuity_calibration.stages``) before any rule is taken, so a snapshot is
    never a partial copy (PE-10). ``read_at`` is the read's time as an ISO string (C-6)."""
    if not isinstance(read_at, str) or not read_at:
        raise ValueError("an enforcement snapshot needs the time of its read")
    if error is not None:
        source = {**ENFORCEMENT_SOURCE, "error": "read_failed", "errorType": type(error).__name__}
        return _checked_snapshot(_snapshot(ENFORCEMENT_UNAVAILABLE, {}, read_at, source), read_at)
    if record is None:
        return _checked_snapshot(_snapshot(ENFORCEMENT_OK, {}, read_at, {**ENFORCEMENT_SOURCE, "exists": False}),
                                 read_at)
    source = {**ENFORCEMENT_SOURCE, "exists": True, "recordDigest": hashlib.sha256(_canon(record).encode()).hexdigest()}
    try:
        if not isinstance(record, dict) or not isinstance(record.get("rules"), dict):
            raise cal.EnforcementError("the record has no rules map")
        cal.stages(record)  # the whole record, or nothing
        rules = {rule: {"stage": entry["stage"]} for rule, entry in sorted(record["rules"].items())}
    except Exception:  # noqa: BLE001 - a record not read in full leaves every rule at S2 (PE-10, C-3)
        return _checked_snapshot(_snapshot(ENFORCEMENT_UNAVAILABLE, {}, read_at, {**source, "error": "invalid"}),
                                 read_at)
    return _checked_snapshot(_snapshot(ENFORCEMENT_OK, rules, read_at, source), read_at)


def staging_enforcement(record: Any, read_at: str, *, error: BaseException | None = None
                        ) -> tuple[dict[str, Any], dict[str, str]]:
    """P4-E E3c (C-8): ``(snapshot, stages)`` for a v4 direction job: the snapshot it stores and the stages it stages
    under, both from one parse of that snapshot by ``enforcement_of``, the function every later replay uses."""
    snapshot, stages = enforcement_of({ENFORCEMENT_KEY: enforcement_snapshot(record, read_at, error=error)})
    return snapshot, stages


def _active(stages: dict[str, str]) -> bool:
    """B-1: a snapshot is active when it puts a rule at S1, whether or not any item is demoted now."""
    return any(stage == cal.S1 for stage in stages.values())


def demotion_active(doc: dict[str, Any] | None) -> bool:
    """PE-7, B-1, B-2: whether every answer on this direction takes the full path. A snapshot that cannot be read counts
    as active here, so the inputs are read; the answer path then refuses it."""
    try:
        _snapshot, stages = enforcement_of(doc or {})
    except StateReviewRefusedError:
        return True
    return _active(stages)


# --- the direction's episode opening (P4-C-7c-3) -------------------------------------------------------------------------

OPENING_KEY = "stateOpening"
OPENING_RECORD_KEYS = frozenset({"exit", "release", "idMap"})
OPENING_OK = "ok"
_DROP_REASONS = ("unmapped", "ambiguous")


def _opened(record: Any) -> dict[str, Any]:
    """The engine's episode opening for a stored record (``rc3_state_v2.episode_opening_state``, which re-checks the
    exit, ``decide``'s evidence and the ID map), or an error: exactly ``{exit, release, idMap}``, never ``all`` (P-4)."""
    if not isinstance(record, dict) or set(record) != OPENING_RECORD_KEYS:
        raise ValueError(f"its keys are not {sorted(OPENING_RECORD_KEYS)}")
    opened = _engine().episode_opening_state(record["exit"], record["release"], record["idMap"])
    if opened["release"] == "all":
        raise ValueError("an 'all' opening carries nothing and is never stored (P-4)")
    return opened


def _checked_dropped(dropped: Any, engine: list[dict[str, Any]]) -> None:
    """Q-A: the summary's dropped IDs are exactly the engine's, in its order. Where the engine says ``ambiguous`` the
    summary says it too; where it says ``unmapped`` the summary may say ``ambiguous`` (the identity map's own reason,
    which the stored record cannot reproduce: kept, never verified)."""
    if not isinstance(dropped, list) or len(dropped) != len(engine):
        raise ValueError("summary.opening.dropped is not the engine's dropped IDs")
    for given, made in zip(dropped, engine, strict=True):
        if not isinstance(given, dict) or (given.get("kind"), given.get("id")) != (made["kind"], made["id"]):
            raise ValueError("summary.opening.dropped is not the engine's dropped IDs, in its order")
        if given.get("reason") not in _DROP_REASONS or (made["reason"] == "ambiguous" and given["reason"] != "ambiguous"):
            raise ValueError(f"summary.opening.dropped gives {given.get('id')!r} a reason the engine does not")


def opening_of(doc: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """P4-C-7c-3 (owner decisions U-1, P-1, P-4, Q-A, Q-B): ``(record, summary part)``: the direction's stored episode
    opening record (``stateOpening``) and the ``opening`` part of its stored summary, or ``(None, None)`` for a
    direction that opened on nothing. Read in full before anything uses them, or refused (409 ``opening_invalid``):

    - a record is exactly ``{exit, release, idMap}`` that the engine's ``episode_opening_state`` reads, never ``all``,
      and its summary part says ``ok`` with the release, decision, exit digest and released count the record gives,
      and the engine's dropped IDs (``_checked_dropped``). Its other fields (such as the predecessor and the reason)
      are kept as stored and never claimed as verified (P-1);
    - with no record, a summary part (optional) never says ``ok`` and always says ``release: "all"``."""
    summary_doc = doc.get("stateValidationSummary")
    part = summary_doc.get("opening") if isinstance(summary_doc, dict) else None
    try:
        if OPENING_KEY in doc:
            record = doc[OPENING_KEY]
            opened = _opened(record)
            if not isinstance(part, dict) or part.get("status") != OPENING_OK:
                raise ValueError("a stored opening needs its summary.opening, with status 'ok'")
            expected = {"release": opened["release"], "decision": opened["decision"],
                        "exitDigest": record["release"].get("exitDigest"), "releasedCount": len(opened["released"])}
            for name, value in expected.items():
                if part.get(name) != value:
                    raise ValueError(f"summary.opening.{name} is not the stored opening's")
            _checked_dropped(part.get("dropped"), opened["dropped"])
        else:
            record = None
            if part is not None and (not isinstance(part, dict) or part.get("status") == OPENING_OK
                                     or part.get("release") != "all"):
                raise ValueError("summary.opening says an opening was carried, but no stateOpening is stored")
    except Exception as exc:  # noqa: BLE001 - an opening not read in full is refused, never read in part
        raise StateReviewRefusedError("opening_invalid", f"The direction's episode opening cannot be read in full "
                                                         f"({type(exc).__name__}: {exc}); only a re-run clears it") from exc
    return copy.deepcopy(record), copy.deepcopy(part)


# --- the scenes' stored engine facts (N2-2b) -------------------------------------------------------------------------

FACTS_KEY = "stateFacts"
FACTS_INVALID = "facts_invalid"
FACT_KEYS = frozenset({"id", "text", "kind"})
FACT_KINDS = frozenset({"permanent", "physical"})


def _checked_facts(facts: Any) -> None:
    """N2B-3: one scene's facts exactly as ``story_state.engine_facts`` gives them (less those its chain ended, D9):
    ``{characterId: [{"id", "text", "kind"}, ...]}``. A character ID is a non-empty string and its list is never empty;
    each fact has exactly ``id`` (a string or None), ``text`` (a non-empty string) and ``kind`` (``permanent`` or
    ``physical``). ``{}`` is a scene with no facts."""
    if not isinstance(facts, dict):
        raise ValueError("they are not a map of character IDs")
    for cid, items in facts.items():
        if not isinstance(cid, str) or not cid:
            raise ValueError(f"character ID {cid!r} is not a non-empty string")
        if not isinstance(items, list) or not items:
            raise ValueError(f"{cid}'s facts are not a non-empty list")
        for item in items:
            if not isinstance(item, dict) or set(item) != FACT_KEYS:
                raise ValueError(f"a fact of {cid} does not have exactly the keys {sorted(FACT_KEYS)}")
            if item["id"] is not None and not isinstance(item["id"], str):
                raise ValueError(f"a fact of {cid} has an id that is neither a string nor None")
            if not isinstance(item["text"], str) or not item["text"]:
                raise ValueError(f"a fact of {cid} has no text")
            if item["kind"] not in FACT_KINDS:
                raise ValueError(f"a fact of {cid} has kind {item['kind']!r}, not permanent or physical")


def facts_of(records: dict[str, Any]) -> dict[str, dict[str, list[dict[str, Any]]]] | None:
    """N2-2b (owner decisions Q7-k, N2B-1 to N2B-3): each staged scene's stored engine facts (``stateFacts``), read in
    full before anything uses them, or refused (409 ``facts_invalid``). Pure; the records are never changed.

    - C-1: when no record carries ``stateFacts`` (a direction staged before N2-2b, or with its gates off), None: every
      scene replays with no facts, exactly as before.
    - C-2: otherwise every record with a staged graph carries valid facts (``_checked_facts``; ``{}`` is valid) and a
      record with no staging result carries none. The result is ``{sceneId: facts}`` for every staged scene, deep
      copies. A missing or malformed snapshot is never repaired, re-derived or read as ``{}``.
    - C-3: a direction whose every snapshot was removed reads as C-1; its replay then reproduces its stored state only
      if the facts changed nothing, and otherwise mismatches (``StateMismatchError``).
    - C-4: settings are never read: a stored snapshot stays the replay's input whatever the gates are now."""
    if not any(isinstance(record, dict) and FACTS_KEY in record for record in records.values()):
        return None
    out: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for scene_id, record in records.items():
        record = record or {}
        try:
            if not record.get("graph"):
                if FACTS_KEY in record:
                    raise ValueError("a scene with no staging result carries facts")
                continue
            if FACTS_KEY not in record:
                raise ValueError("a staged scene carries no facts, where other scenes do")
            _checked_facts(record[FACTS_KEY])
        except ValueError as exc:
            raise StateReviewRefusedError(FACTS_INVALID, f"The stored engine facts of scene {scene_id} cannot be read "
                                                         f"in full ({exc}); only a re-run clears it") from exc
        out[scene_id] = copy.deepcopy(record[FACTS_KEY])
    return out


# --- the scenes' stored same-person map (PV12-F2) ---------------------------------------------------------------------

PEOPLE_KEY = "statePeople"
PEOPLE_INVALID = "people_invalid"


def _checked_people(people: Any) -> None:
    """PV12-F2: a map exactly as ``rc3_step3_people.same_person`` gives it: a non-empty ``{script_id: person key}`` of
    non-empty strings (a person key is ``<recordKey>#<age>``), each held by two or more IDs."""
    if not isinstance(people, dict) or not people:
        raise ValueError("it is not a non-empty map of script IDs")
    for script_id, key in people.items():
        if not isinstance(script_id, str) or not script_id or not isinstance(key, str) or not key:
            raise ValueError(f"{script_id!r} -> {key!r} is not a script ID and a record key")
    held = list(people.values())
    if any(held.count(key) < 2 for key in held):
        raise ValueError("a record key is held by one script ID only")


def people_of(records: dict[str, Any]) -> dict[str, str] | None:
    """PV12-F2: the same-person map the scenes were staged with (``statePeople``), read in full before anything uses it,
    or refused (409 ``people_invalid``). Pure; the records are never changed; settings are never read.

    None when no record carries it (a direction staged before PV12-F2, or with it off): every scene replays exactly as
    before. Otherwise every record with a staged graph carries the same valid map (``_checked_people``) and a record with
    no staging result carries none; anything else is never read in part."""
    if not any(isinstance(record, dict) and PEOPLE_KEY in record for record in records.values()):
        return None
    found: dict[str, str] | None = None
    for scene_id, record in records.items():
        record = record or {}
        try:
            if not record.get("graph"):
                if PEOPLE_KEY in record:
                    raise ValueError("a scene with no staging result carries it")
                continue
            if PEOPLE_KEY not in record:
                raise ValueError("a staged scene carries none, where other scenes do")
            _checked_people(record[PEOPLE_KEY])
            if found is not None and _canon(record[PEOPLE_KEY]) != _canon(found):
                raise ValueError("it differs from another scene's")
        except ValueError as exc:
            raise StateReviewRefusedError(PEOPLE_INVALID, f"The stored same-person map of scene {scene_id} cannot be "
                                                          f"read in full ({exc}); only a re-run clears it") from exc
        found = record[PEOPLE_KEY]
    return copy.deepcopy(found)


# --- the scenes' stored refinement mark (PV12-F2b) --------------------------------------------------------------------

REFINEMENTS_KEY = "stateRefinements"
REFINEMENTS_INVALID = "refinements_invalid"


def refinements_of(records: dict[str, Any]) -> dict[str, dict[str, list[str]] | None]:
    """PV12-F2b: ``{scene_id: the paragraph mentions the scene was evaluated with, or None}`` (``stateRefinements``),
    read in full before anything uses it, or refused (409 ``refinements_invalid``). Pure; the records are never changed.

    A record without the key is None (every direction staged before PV12-F2b, or with it off: replayed as before). The
    key is ``{"mentions": {script_id: [paragraph IDs]}}`` only, and only on a record with a staged graph; anything else
    is never read in part."""
    out: dict[str, dict[str, list[str]] | None] = {}
    for scene_id, record in records.items():
        record = record or {}
        if REFINEMENTS_KEY not in record:
            out[scene_id] = None
            continue
        mark = record[REFINEMENTS_KEY]
        if not record.get("graph"):
            why = "a scene with no staging result carries it"
        elif not (isinstance(mark, dict) and set(mark) == {"mentions"} and isinstance(mark["mentions"], dict) and all(
                isinstance(k, str) and isinstance(v, list) and all(isinstance(r, str) for r in v)
                for k, v in mark["mentions"].items())):
            why = "it is not a map of script IDs to paragraph IDs"
        else:
            out[scene_id] = copy.deepcopy(mark["mentions"])
            continue
        raise StateReviewRefusedError(REFINEMENTS_INVALID, f"The stored refinement mark of scene {scene_id} cannot be "
                                                           f"read ({why}); only a re-run clears it")
    return out


# --- the scenes' stored boundary mark (PV12b-F1 / F2 / F3) -----------------------------------------------------------

BOUNDARY_KEY = "stateBoundary"
BOUNDARY_INVALID = "boundary_invalid"
BOUNDARY_INPUTS = ("from", "to", "cast", "items")
_BOUNDARY_LISTS = ("cast", "items", "left", "released", "known")


def _boundary_mark(mark: Any) -> bool:
    """A mark exactly as ``rc3_staging`` writes it: ``from`` and ``to`` a text or None, ``cast``, ``items``, ``left``,
    ``released`` and ``known`` lists of texts, ``renamed`` a map of texts."""
    return (isinstance(mark, dict) and set(mark) == {*BOUNDARY_INPUTS, "left", "released", "renamed", "known"}
            and all(mark[k] is None or isinstance(mark[k], str) for k in ("from", "to"))
            and all(isinstance(mark[k], list) and all(isinstance(x, str) for x in mark[k]) for k in _BOUNDARY_LISTS)
            and isinstance(mark["renamed"], dict)
            and all(isinstance(k, str) and isinstance(v, str) for k, v in mark["renamed"].items()))


def boundaries_of(records: dict[str, Any]) -> dict[str, dict[str, Any] | None]:
    """PV12b: ``{scene_id: the boundary the scene was staged across ({from, to, cast, items}), or None}``
    (``stateBoundary``), read in full before anything uses it, or refused (409 ``boundary_invalid``). Pure.

    A record without the key is None (a scene whose inherited state no boundary changed, every direction staged before
    PV12b, or with it off: replayed as before). The key is only on a record with a staged graph; anything else is never
    read in part."""
    out: dict[str, dict[str, Any] | None] = {}
    for scene_id, record in records.items():
        record = record or {}
        if BOUNDARY_KEY not in record:
            out[scene_id] = None
            continue
        mark = record[BOUNDARY_KEY]
        if not record.get("graph"):
            why = "a scene with no staging result carries it"
        elif not _boundary_mark(mark):
            why = "it is not a boundary mark"
        else:
            out[scene_id] = {k: copy.deepcopy(mark[k]) for k in BOUNDARY_INPUTS}
            continue
        raise StateReviewRefusedError(BOUNDARY_INVALID, f"The stored boundary mark of scene {scene_id} cannot be "
                                                        f"read ({why}); only a re-run clears it")
    return out


# --- composing the episode opening, for the direction job (P4-C-7c-4) ------------------------------------------------
#
# Pure; the engine is reached only through ``_engine`` (P4-D-1), so the job never imports it.

# D1 (P-2'): an opening whose inputs cannot be read fails the job before any paid call, so these two statuses are the
# failure's (the job's ``state_unavailable`` and the direction's error), never a stored summary's.
OPENING_READ_FAILED = "read_failed"
OPENING_INVALID = "invalid"
# D2: a stored direction's ``summary.opening`` says ``ok`` (OPENING_OK, a stored record) or ``released``, with one of
# these reasons and release ``all`` (nothing carried, no record stored).
OPENING_RELEASED = "released"
OPENING_REASONS = ("identity_registry_off", "identity_registry_shadow", "no_predecessor", "no_end_state",
                   "predecessor_missing", "predecessor_not_current", "predecessor_unstamped", "no_series",
                   "predecessor_not_in_series", "no_opening_scene", "no_verified_continuity")


def released_opening(reason: str, *, predecessor: dict[str, Any] | None = None, decision: Any = None,
                     exit_digest: str | None = None, released_count: int = 0) -> dict[str, Any]:
    """D2: ``summary.opening`` of a direction that opened on nothing (U-4 to U-6, P-4): status ``released``, the
    reason, release ``all``, nothing dropped. ``predecessor`` is what is known of the previous episode's direction
    (``{projectId, runId, directionId}``, None for what is not), or None. ``decision``, ``exit_digest`` and
    ``released_count`` exist only once the engine derived a release (``no_verified_continuity``); else None, None, 0."""
    if reason not in OPENING_REASONS:
        raise ValueError(f"{reason!r} is not an episode opening reason")
    return {"status": OPENING_RELEASED, "reason": reason, "release": "all", "decision": decision,
            "predecessor": copy.deepcopy(predecessor), "exitDigest": exit_digest, "dropped": [],
            "releasedCount": released_count}


def episode_exit(direction_doc: dict[str, Any], script: dict[str, Any] | None, skip: frozenset[str] | set[str]
                 ) -> dict[str, Any] | None:
    """D7, QFC-6: the previous episode's verified exit, recomputed from its stored direction
    (``rc3_state_v2.episode_exit_v2``), or None (not current, or no verified state to export). An unreadable, malformed
    or tampered stamp, entry or exit raises (``StampedGraphError``)."""
    return _engine().episode_exit_v2(direction_doc, script, frozenset(skip))


def exit_ids(exit_v2: dict[str, Any]) -> list[str]:
    """QFC-7: the previous IDs an opening maps: every character and prop of the exit, sorted."""
    state = exit_v2["exit"]
    return sorted({*state["characters"], *state["props"]})


def check_opening_inputs(exit_v2: dict[str, Any], id_map: Any) -> None:
    """P-3, D1: the engine's own checks of the exit and of the ID map (``episode_opening_state``'s), made before any
    paid call so that composing the opening after it can no longer fail on them. With no first scene the release is
    ``all``, so nothing beyond the checks is computed. Raises as the engine does."""
    v2 = _engine()
    v2.episode_opening_state(exit_v2, v2.episode_release(exit_v2, None), id_map)


def opening_scene(script: dict[str, Any] | None, direction: dict[str, Any] | None,
                  timelines: dict[str, Any] | None) -> dict[str, Any] | None:
    """U-7: the script scene an opening is derived for, chosen exactly as ``rc3_staging.stage_scenes`` chooses the
    scene it opens (C-7c-2, Q2): the first script scene with shots in ``direction`` whose timeline (``timelines``, None:
    every scene on the main one) is the main one. None when there is none."""
    staged = {shot.get("scene_id") for shot in (direction or {}).get("shots") or []}
    for scene in (script or {}).get("scenes") or []:
        scene_id = scene.get("scene_id")
        if scene_id in staged and (((timelines or {}).get(scene_id) or {}).get("timeline") or "main") == "main":
            return copy.deepcopy(scene)
    return None


def episode_opening(exit_v2: dict[str, Any], id_map: dict[str, str], unresolved: list[dict[str, Any]] | None,
                    first_scene: dict[str, Any] | None, predecessor: dict[str, Any]
                    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """``(record, summary part)`` of the episode opening (U-1, U-7, U-9, P-4, D2): the record ``{exit, release, idMap}``
    staging opens ``first_scene`` on (``opening_scene``), and the ``opening`` part of its summary, as ``opening_of``
    reads them back. No first scene, or an ``all`` release (no verified continuity): no record, a ``released`` part.

    The part's ``dropped`` is the engine's dropped IDs, in its order, each with the engine's reason, except that an ID
    the engine calls ``unmapped`` and the identity map (``unresolved``) called ``ambiguous`` stays ``ambiguous`` (Q-A,
    U-10). The predecessor and that reason are kept, never verified (P-1)."""
    if first_scene is None:
        return None, released_opening("no_opening_scene", predecessor=predecessor)
    v2 = _engine()
    record = {"exit": copy.deepcopy(exit_v2), "release": v2.episode_release(exit_v2, first_scene),
              "idMap": dict(id_map)}
    opened = v2.episode_opening_state(record["exit"], record["release"], record["idMap"])
    if opened["release"] == "all":  # P-4: an opening that carries nothing is never stored
        return None, released_opening("no_verified_continuity", predecessor=predecessor, decision=opened["decision"],
                                      exit_digest=record["release"]["exitDigest"],
                                      released_count=len(opened["released"]))
    said = {u.get("id"): u.get("reason") for u in unresolved or []}
    dropped = [{"kind": d["kind"], "id": d["id"],
                "reason": "ambiguous" if d["reason"] == "unmapped" and said.get(d["id"]) == "ambiguous" else d["reason"]}
               for d in opened["dropped"]]
    return record, {"status": OPENING_OK, "reason": None, "release": opened["release"],
                    "decision": opened["decision"], "predecessor": copy.deepcopy(predecessor),
                    "exitDigest": record["release"]["exitDigest"], "dropped": dropped,
                    "releasedCount": len(opened["released"])}


# --- the chain staging used (K-1) --------------------------------------------------------------------------------


def state_chain(script: dict[str, Any] | None, records: dict[str, Any], timelines: dict[str, Any] | None = None
                ) -> list[dict[str, Any]]:
    """``[{sceneId, timeline, inheritsFrom}]`` in staging order, for every scene record: the chain
    ``stage_scenes`` used with the same ``timelines`` (None: one chain). ``inheritsFrom`` is the last staged scene
    (one with a graph) whose verified exit and last camera the scene inherited, or None for a scene that started
    released."""
    chain: list[dict[str, Any]] = []
    previous: str | None = None
    main_previous: str | None = None
    block: tuple[str, str | None] | None = None  # (timeline, its last staged scene)
    for scene in (script or {}).get("scenes") or []:
        scene_id = scene.get("scene_id")
        if scene_id not in records:
            continue  # a scene with no shots is never staged
        timeline = "main"
        if timelines is not None:
            timeline = (timelines.get(scene_id) or {}).get("timeline") or "main"
            if timeline == "main":
                previous, block = main_previous, None
            else:
                previous = block[1] if block and block[0] == timeline else None
        chain.append({"sceneId": scene_id, "timeline": timeline, "inheritsFrom": previous})
        if (records[scene_id] or {}).get("graph"):
            previous = scene_id
            if timelines is not None:
                if timeline == "main":
                    main_previous = scene_id
                else:
                    block = (timeline, scene_id)
        elif timelines is not None and timeline != "main":
            block = (timeline, previous)  # Q9: a failed call passes the block's inherited state through
    return chain


def _checked_chain(chain: list[dict[str, Any]] | None, records: dict[str, Any]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    links = []
    for link in chain or []:
        scene_id = (link or {}).get("sceneId")
        if scene_id in seen or scene_id not in records:
            raise StateMismatchError(scene_id, "the state chain names a scene twice or a scene with no record")
        parent = link.get("inheritsFrom")
        if parent is not None and (parent not in seen or not (records[parent] or {}).get("graph")):
            raise StateMismatchError(scene_id, f"the state chain inherits from {parent!r}, not an earlier staged scene")
        seen.add(scene_id)
        links.append(link)
    if seen != set(records):
        raise StateMismatchError(None, "the state chain does not cover every scene record")
    return links


def _last_camera(record: dict[str, Any]) -> dict[str, Any] | None:
    shots = (((record or {}).get("graph") or {}).get("scene") or {}).get("shots") or []
    return copy.deepcopy(shots[-1].get("camera")) if shots else None


def script_beats(script: dict[str, Any] | None) -> dict[str, Any]:
    """Each script scene's beats, exactly as staging passed them to the engine (None stays None: sources unknown)."""
    return {scene.get("scene_id"): scene.get("beats") for scene in (script or {}).get("scenes") or []}


# --- the owner's answers (D-2, D-4) ------------------------------------------------------------------------------


def _stale_entry(answer: dict[str, Any]) -> dict[str, Any]:
    return {"sceneId": answer.get("sceneId"), "itemId": answer.get("itemId"), "answerId": answer.get("answerId")}


#: on a Direction: the digests it had before a person had words of it written again (stage 4C). Its staging was kept each time.
EARLIER_DIGESTS = "earlierDirectionDigests"
#: on a Direction: ``{sceneId: {since, last}}`` of the scenes a person had divided into shots again (stage 4D). ``since``: the first digest an
#: answer about the scene's staging may name, None for any; ``last``: the highest number a shot of it ever had (``rc4_scene_split``).
SPLITS = "sceneSplits"


class Digests(frozenset):
    """The digests an answer may name, with those of the scenes that were divided again since (``of``)."""

    scenes: dict[str, frozenset[str]]

    def of(self, scene_id: Any) -> frozenset[str]:
        return self.scenes.get(str(scene_id), self)


def digests_of(doc: dict[str, Any]) -> str | None | frozenset[str]:
    """The digest an answer about this Direction's staging must name. Stage 4C: also one it had before some of its words were written
    again; the staging the answer is about is still the same one. Stage 4D: of a scene that was divided into shots again, only those since
    then: the answers before it are about shots that are gone."""
    earlier = doc.get(EARLIER_DIGESTS) if doc.get("sceneGraphDigest") == doc.get("directionDigest") else None
    if not earlier:
        return doc.get("directionDigest")
    named = [*earlier, doc["directionDigest"]]
    out = Digests(named)
    out.scenes = {sid: frozenset(named[named.index(s["since"]):] if s["since"] in named else named[-1:])
                  for sid, s in (doc.get(SPLITS) or {}).items() if s.get("since")}
    return out


def latest_answers(answers: list[dict[str, Any]] | None, digest: str | None | frozenset[str]
                   ) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """``(applied by item ID, stale)``: each item's current answer is the tip of its ``supersedes`` chain, which must be
    one unbroken line per item. A tip bound to another direction digest (``digests_of``) is stale and not applied (it never falls
    back to an older answer)."""
    digests = digest if isinstance(digest, frozenset) else frozenset([digest])
    applied, stale = {}, []
    for item_id, answer in answer_tips(answers).items():
        if answer.get("directionDigest") not in (digests.of(answer.get("sceneId")) if isinstance(digests, Digests) else digests):
            stale.append(_stale_entry(answer))
        else:
            applied[item_id] = answer
    return applied, stale


def answer_tips(answers: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    """Each item's latest answer (the tip of its ``supersedes`` chain), whatever its digest. Raises
    ``StateMismatchError`` unless every item's answers form one unbroken line."""
    by_id: dict[str, dict[str, Any]] = {}
    for answer in answers or []:
        answer_id = (answer or {}).get("answerId")
        if not answer_id or answer_id in by_id or not answer.get("itemId"):
            raise StateMismatchError((answer or {}).get("sceneId"), "an answer record without a unique answerId or item")
        by_id[answer_id] = answer
    superseded: set[str] = set()
    for answer in by_id.values():
        prior = answer.get("supersedes")
        if prior is None:
            continue
        if prior not in by_id or by_id[prior]["itemId"] != answer["itemId"] or prior in superseded:
            raise StateMismatchError(answer.get("sceneId"), f"the answers of item {answer['itemId']} do not form one chain")
        superseded.add(prior)
    tips: dict[str, dict[str, Any]] = {}
    for answer in by_id.values():
        if answer["answerId"] in superseded:
            continue
        if answer["itemId"] in tips:
            raise StateMismatchError(answer.get("sceneId"), f"item {answer['itemId']} has two latest answers")
        tips[answer["itemId"]] = answer
    if {a["itemId"] for a in by_id.values()} != set(tips):
        raise StateMismatchError(None, "an item's answers form a cycle")
    return tips


# --- the rejected repair (D-5) -----------------------------------------------------------------------------------


def _carry_rejected_repair(record: dict[str, Any], stored: dict[str, Any], scene_id: str) -> None:
    """D-5 (P4-C-7a option A, K-3): ``repairs`` is carried unchanged, and the stored ``REPAIR_UNSUPPORTED_CHANGE``
    findings and violations are appended again, once, after they are checked against ``repairs.model.rejectedFor``."""
    validation = stored.get("stateValidation") or {}
    repairs = validation.get("repairs")
    model = repairs.get("model") if isinstance(repairs, dict) else None
    if not isinstance(model, dict):
        raise StateMismatchError(scene_id, "the stored scene has no repair record (stateValidation.repairs.model)")
    reasons = list(model.get("rejectedFor") or [])
    graph_scene = ((stored.get("graph") or {}).get("scene") or {}).get("scene_id")
    expected_findings = [{"rule": REPAIR_RULE, "level": "integrity", "scene": graph_scene, "shot": None,
                          "eventIndex": None, "entity": None, "attribute": None, "message": reason, "evidence": {}}
                         for reason in reasons]
    expected_violations = [{"level": "error", "code": REPAIR_RULE, "shot_id": None, "message": reason}
                           for reason in reasons]
    findings = [f for f in validation.get("findings") or [] if f.get("rule") == REPAIR_RULE]
    violations = [v for v in stored.get("violations") or [] if v.get("code") == REPAIR_RULE]
    if _canon(findings) != _canon(expected_findings) or _canon(violations) != _canon(expected_violations):
        raise StateMismatchError(scene_id, "the stored rejected repair does not match repairs.model.rejectedFor")
    if reasons and (model.get("attempted") is not True or model.get("accepted") is not False):
        raise StateMismatchError(scene_id, "a rejected repair must be recorded as attempted and not accepted")
    validation_now = record["stateValidation"]
    if any(f.get("rule") == REPAIR_RULE for f in validation_now.get("findings") or []) or \
            any(v.get("code") == REPAIR_RULE for v in record.get("violations") or []):
        raise StateMismatchError(scene_id, "the evaluation reported a rejected repair itself")
    validation_now["findings"] = [*(validation_now.get("findings") or []), *copy.deepcopy(findings)]
    record["violations"] = [*(record.get("violations") or []), *copy.deepcopy(violations)]
    validation_now["repairs"] = copy.deepcopy(repairs)


# --- replay (D-3) ------------------------------------------------------------------------------------------------


def _reader(record: dict[str, Any], scene_id: str) -> dict[str, Any]:
    stamp = _engine().stamp_of(record.get("graph"))
    reader = (stamp or {}).get("reader")
    if not isinstance(reader, dict) or reader.get("sceneId") != scene_id:
        raise StateMismatchError(scene_id, "the stored graph has no readable stamp for this scene")
    return reader


def replay(records: dict[str, Any], chain: list[dict[str, Any]], beats: dict[str, Any], *,
           answers: list[dict[str, Any]] | None = None, digest: str | None | frozenset[str] = None,
           enforcement: dict[str, str] | None = None, opening: dict[str, Any] | None = None) -> dict[str, Any]:
    """``{records, staleAnswers}``: every scene record evaluated again along ``chain`` with the owner's answers (pure,
    $0, nothing re-staged). A scene with no staging result is kept as stored. Raises ``StateMismatchError``.

    P4-E E3b: ``enforcement`` is the stages of the direction's stored snapshot (``enforcement_of``). Each scene goes
    through ``rc3_continuity_calibration.enforce``, which never demotes an item the owner has answered, applied or not
    (B-7). A demotion answer is never a stale answer (B-6). Without stages the engine runs once per scene, as before.

    P4-C-7c-3 (U-7, U-8, Q-C): ``opening`` is the direction's stored episode opening record (``opening_of``), read in
    full by the engine. It must have been derived for the chain's first main-timeline scene, whose stamp must be in its
    episode mode and which is evaluated with it as ``episodeOpening``. Every main-timeline scene with no staged scene
    before it inherits the opening state (Q9); side timelines start empty. A stamp in an episode mode anywhere else is
    refused. ``decisionContinuous`` holds for ``none`` and ``episode_none``, as in staging. Without an opening every
    result is what it was before.

    N2-2b (N2B-1): each walked scene is evaluated with its own stored engine facts, read once from ``records``
    (``facts_of``: refused as 409 ``facts_invalid`` unless read in full), never recomputed; every record keeps its
    ``stateFacts``. Records that carry none replay with no facts, as before (C-1).

    PV12-F2: each walked scene is evaluated with the stored same-person map (``people_of``: refused as 409
    ``people_invalid`` unless read in full). Records that carry none replay exactly as before (no keyword is passed).

    PV12-F2b: a scene whose record carries ``stateRefinements`` is evaluated with its stored mentions as ``refinements``
    (``refinements_of``: refused as 409 ``refinements_invalid`` unless read in full); any other, with no keyword.

    PV12b: a scene whose record carries ``stateBoundary`` inherits ``boundary_state`` of the exit it inherits, with
    the stored mark and same-person map (``boundaries_of``: refused as 409 ``boundary_invalid`` unless read in full),
    and its record's mark is rewritten with what that did; any other inherits the exit as before."""
    v2 = _engine()
    facts = facts_of(records)
    people = people_of(records)
    refined = refinements_of(records)
    crossed = boundaries_of(records)
    links = _checked_chain(chain, records)
    opening_scene: Any = None
    opening_state: dict[str, Any] | None = None
    opening_mode: str | None = None
    if opening is not None:
        try:
            opened = _opened(opening)
        except Exception as exc:  # noqa: BLE001 - an opening not read in full is never replayed
            raise StateMismatchError(None, f"the episode opening cannot be read in full "
                                           f"({type(exc).__name__}: {exc})") from exc
        first = next((link for link in links if (link.get("timeline") or "main") == "main"), None)
        if first is None or first["sceneId"] != opening["release"].get("firstSceneId"):
            raise StateMismatchError((first or {}).get("sceneId"),
                                     "the episode opening was not derived for the first main-timeline scene")
        opening_scene, opening_state, opening_mode = first["sceneId"], opened["state"], f"episode_{opened['release']}"
    applied, stale = latest_answers(answers, digest)
    owned = frozenset(answer_tips(answers))
    out: dict[str, Any] = {}
    exits: dict[str, Any] = {}
    used: set[str] = set()  # the answers a scene received for one of its own items
    for link in links:
        scene_id, parent = link["sceneId"], link.get("inheritsFrom")
        stored = records[scene_id] or {}
        if not stored.get("graph"):
            out[scene_id] = copy.deepcopy(stored)  # STAGING_FAILED: nothing was verified (Q9)
            continue
        if parent is not None:
            inherited = copy.deepcopy(exits[parent])
        elif opening_state is not None and (link.get("timeline") or "main") == "main":
            inherited = copy.deepcopy(opening_state)  # P4-C-7c-3 (Q9): the main chain carries the opening state
        else:
            inherited = None
        report = None
        if crossed[scene_id] is not None:
            inherited, report = v2.boundary_state(inherited, crossed[scene_id], people)
        camera = _last_camera(records[parent]) if parent is not None else None
        reader = _reader(stored, scene_id)
        release = reader.get("release")
        if scene_id == opening_scene and release != opening_mode:
            raise StateMismatchError(scene_id, "the stamp is not in the episode opening's mode")
        if scene_id != opening_scene and release in v2.EPISODE_MODES:
            raise StateMismatchError(scene_id, "only the first main-timeline scene opens on the episode opening")
        if reader.get("passthrough"):
            # Not walked: nothing to evaluate again. Its exit is what it inherited, so it stays valid only while that is.
            if _canon(reader.get("entry")) != _canon(inherited) or _canon(reader.get("previousCamera")) != _canon(camera):
                raise UnwalkedChangedError(scene_id, "a scene the engine did not walk would inherit a different state")
            out[scene_id] = copy.deepcopy(stored)
            exits[scene_id] = inherited
            continue
        if not isinstance(reader.get("geo"), dict):
            raise StateMismatchError(scene_id, "the stored reader context has no room")
        body = {k: v for k, v in stored["graph"].items() if k != v2.STAMP_KEY}
        scene = {"sceneId": scene_id, "room": copy.deepcopy(reader["geo"]), "beats": copy.deepcopy(beats.get(scene_id)),
                 "release": release, "decisionContinuous": release in ("none", "episode_none"),  # U-8, as staging
                 "graph": body}
        if scene_id == opening_scene:
            scene["episodeOpening"] = copy.deepcopy(opening)
        mine = {item_id: a for item_id, a in applied.items() if a.get("sceneId") == scene_id}
        result = cal.enforce(v2.evaluate_scene, scene, inherited, answers=mine, enforcement=enforcement, owned=owned,
                             previous_camera=camera, facts=None if facts is None else facts[scene_id],
                             **({} if people is None else {"people": copy.deepcopy(people)}),
                             **({} if refined[scene_id] is None else {"refinements": refined[scene_id]}))
        record = v2.scene_record(body, result, base=stored)
        if report is not None:
            record[BOUNDARY_KEY] = {**crossed[scene_id], **report}
        _carry_rejected_repair(record, stored, scene_id)
        out[scene_id] = record
        exits[scene_id] = copy.deepcopy(result["effectiveExit"])
        for item in result.get("reviewItems") or []:
            if item["id"] in mine:
                used.add(item["id"])
            answer = item.get("answer") or {}
            if answer.get("stale") and answer.get("mechanism") != cal.DEMOTION:
                stale.append(_stale_entry(answer))
    # An answer no scene of its own took (its item is gone, or it names another scene's item) is stale, never dropped.
    stale += [_stale_entry(a) for item_id, a in applied.items() if item_id not in used]
    return {"records": out, "staleAnswers": sorted(stale, key=lambda s: (str(s["sceneId"]), str(s["itemId"])))}


def changed_scenes(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """The scenes whose record differs (or exists on one side only)."""
    return sorted(str(sid) for sid in set(before) | set(after)
                  if sid not in before or sid not in after or _canon(before[sid]) != _canon(after[sid]))


def self_check(records: dict[str, Any], chain: list[dict[str, Any]], beats: dict[str, Any],
               enforcement: dict[str, str] | None = None, opening: dict[str, Any] | None = None) -> list[str]:
    """K-1: ``[]`` when the chain, replayed with no answer, reproduces every stored record exactly; otherwise the
    scenes that differ, or why the chain cannot be replayed at all. P4-E E3b (B-9): ``enforcement`` is the stages of the
    snapshot the records were staged under; a demotion is not an answer. P4-C-7c-3: ``opening`` is the episode opening
    record they were staged on (``replay``). N2-2b (N2B-1): each scene replays with its own stored ``stateFacts``; facts
    that cannot be read in full are reported as a problem (``facts_invalid: ...``), never raised and never ``[]``."""
    try:
        replayed = replay(records, chain, beats, enforcement=enforcement, opening=opening)
    except StateMismatchError as exc:
        return [str(exc)]
    except StateReviewRefusedError as exc:
        return [f"{exc.code}: {exc}"]
    return changed_scenes(records, replayed["records"])


# --- codes and the summary (D-6, D-14) ---------------------------------------------------------------------------


def _passthrough_of(record: dict[str, Any]) -> Any:
    stamp = _engine().stamp_of((record or {}).get("graph"))
    return ((stamp or {}).get("reader") or {}).get("passthrough")


def state_codes(records: dict[str, Any]) -> list[str]:
    """``STATE_REVIEW:<scene>:<rule>`` for every open review item, then ``STAGING_FAILED:<scene>`` for every scene with
    no staging result, then ``STATE_UNVERIFIED:<scene>`` for every scene the engine did not walk."""
    validated = {sid: r["stateValidation"] for sid, r in records.items() if (r or {}).get("stateValidation")}
    unstaged = sorted(sid for sid, r in records.items() if not (r or {}).get("graph"))
    unwalked = sorted(sid for sid, r in records.items() if (r or {}).get("graph") and _passthrough_of(r) in UNWALKED)
    return [*_engine().check_error_codes([{"sceneId": sid, **sv} for sid, sv in validated.items()]),
            *(f"{STAGING_FAILED}:{sid}" for sid in unstaged),
            *(f"{STATE_UNVERIFIED}:{sid}" for sid in unwalked)]


def check_errors(previous: list[str] | None, records: dict[str, Any]) -> list[str]:
    """The direction's ``checkErrors`` with its state codes recomputed from ``records``; every other code is kept, in
    its order, before them."""
    return [*(c for c in previous or [] if not c.startswith(STATE_CODE_PREFIXES)), *state_codes(records)]


def _same_errors(a: list[str] | None, b: list[str] | None) -> bool:
    """The same check errors: a later check puts its own codes after the state codes, and no order of them says anything."""
    return sorted(map(str, a or [])) == sorted(map(str, b or []))


def summary(records: dict[str, Any], stale_answers: list[dict[str, Any]] | None = None,
            enforcement: dict[str, Any] | None = None, opening: dict[str, Any] | None = None) -> dict[str, Any]:
    """``stateValidationSummary`` in the P4-C-7b B6 shape. P4-E E3b (B-5): with the direction's stored snapshot
    (``enforcement_of``), also ``enforcement``: its status, the digest of the whole snapshot (so an answer's check of the
    stored summary validates the exact snapshot), the rules it puts at S1 and every item demoted now. P4-C-7c-3 (P-1):
    with the ``opening`` part ``opening_of`` read in full, also ``opening``, as stored. With neither, the B6 shape is
    unchanged."""
    validated = {sid: r["stateValidation"] for sid, r in records.items() if (r or {}).get("stateValidation")}
    unstaged = sorted(sid for sid, r in records.items() if not (r or {}).get("graph"))
    review = sorted(sid for sid, sv in validated.items() if sv.get("status") == "review")
    rejected = sorted(sid for sid, sv in validated.items()
                      if any(f.get("rule") == REPAIR_RULE for f in sv.get("findings") or []))
    out = {"status": "review" if review or unstaged else ("accepted" if validated else "empty"),
           "reviewScenes": review, "unstagedScenes": unstaged, "rejectedRepairs": rejected,
           "staleAnswers": copy.deepcopy(list(stale_answers or []))}
    if enforcement is not None:
        out["enforcement"] = {
            "status": enforcement["status"], "digest": snapshot_digest(enforcement),
            "rules": sorted(rule for rule, entry in enforcement["rules"].items() if entry["stage"] == cal.S1),
            "demotedItems": [{"sceneId": sid, "itemId": i["id"], "rules": list(i["demoted"]["rules"])}
                             for sid in sorted(validated) for i in validated[sid].get("reviewItems") or []
                             if i.get("demoted")]}
    if opening is not None:
        out["opening"] = copy.deepcopy(opening)
    return out


# --- the owner's answer (P4-D-3) ---------------------------------------------------------------------------------

# D-1: the answers this increment takes. Accepting a staged value (and so a permanent condition) waits for its own,
# separately investigated increment (K-4).
ANSWERS_NOW = ("keep_inherited", "restage")
# D-10: a direction carrying one of these can be cleared only by a re-run; no answer is recorded on it.
RERUN_ONLY_PREFIXES = (f"{STAGING_FAILED}:", "state_unavailable:")
# P4-D-4c (AS-17): accepting a staged value. It, and any answer that supersedes an accept, takes the full path.
ACCEPT = "accept_staged"
# AS-18: the review rules whose condition is never accepted from staging (a permanent one, or one of unknown kind).
NEVER_ACCEPTED_RULES = frozenset({"PERMANENT_WITHOUT_EVIDENCE", "CONDITION_KIND_MISSING"})


class StateReviewRefusedError(Exception):
    """Why an answer is refused (nothing is written): ``code``, a message and the HTTP status."""

    def __init__(self, code: str, message: str, status: int = 409):
        self.code, self.status = code, status
        super().__init__(message)

    def detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), "errors": []}


def _answer_view(record: dict[str, Any]) -> dict[str, Any]:
    """A scene record without what an answer that changes no state may change: each item's ``answer`` and ``open``,
    the scene's status and applied answers, and the reader context's answers."""
    out = copy.deepcopy(record)
    validation = out.get("stateValidation") or {}
    for item in validation.get("reviewItems") or []:
        item.pop("answer", None)
        item.pop("open", None)
    validation.pop("status", None)
    validation.pop("answers", None)
    reader = ((out.get("graph") or {}).get("stamp") or {}).get("reader")
    if isinstance(reader, dict):
        reader.pop("answers", None)
    return out


# --- accepting a staged value (P4-D-4c) -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Derivation:
    """P4-D-4c (AS-13, AS-15): what the full path needs from the caller, who reads the inputs.

    ``fingerprint``: the direction's ``derivedInputs`` as freshly read, in the stored shape (``rc3_derived``).
    ``recompute``: the derivation over those same fresh inputs (``rc3_derived.derive`` bound to them): scene records to
    ``(derived fields, fields left out)``."""

    fingerprint: dict[str, Any]
    recompute: Callable[[dict[str, Any]], tuple[dict[str, Any], list[str]]]


def _derived() -> Any:
    # Loaded only by the full path: importing this module stays minimal.
    from app.core import rc3_derived

    return rc3_derived


def permanent(item: dict[str, Any]) -> bool:
    """AS-18 (AS-3, AS-4, AS-8): whether accepting ``item`` would accept a permanent condition, or one whose kind is
    unknown: the engine's own permanent conditions (``conditionKind``, ``PERMANENT_WITHOUT_EVIDENCE``), a condition with
    no kind (``CONDITION_KIND_MISSING``: accepting it would apply nothing), and a condition item whose inherited or
    staged part is permanent (G-1: a permanent condition dropped by staging, which the engine itself would accept)."""
    rules = set(item.get("rules") or [])
    if item.get("conditionKind") == "permanent" or rules & NEVER_ACCEPTED_RULES:
        return True
    if not str(item.get("attribute") or "").startswith("condition"):
        return False
    parts: list[Any] = []
    for value in (item.get("inherited"), item.get("staged")):
        parts.extend(value if isinstance(value, list) else [value])
    return any(isinstance(part, dict) and part.get("kind") == "permanent" for part in parts)


# --- N2-3 (M94): a permanent condition accepted through an owner-origin ledger fact ------------------------------------

# Q6-f: the one review rule an accept through a ledger fact may answer, and the engine's mechanism for such an accept.
LEDGER_RULES = frozenset({"PERMANENT_WITHOUT_EVIDENCE"})
LEDGER_MECHANISM = "ledger_fact"
# The ledger ID a provisional answer record is built with, only to learn the answer's ID (which never depends on it).
_PROVISIONAL_LEDGER_ID = "provisional"


@dataclass
class LedgerAnswer:
    """N2-3 (Q6-a, Q6-g): how ``answer_item`` may touch the ledger. ``fact(item, answer_id)`` builds the fact through
    which the owner accepts a staged permanent condition (``rc3_ledger.answer_ledger_fact``), given only on the guarded
    ledger path; None on the plain path, where an answer that needs the ledger is refused (409 ``answer_changed``).
    ``answer_item`` records what the guarded transaction writes: ``created``, the new fact, and ``retired``, the stored
    M94 answer the new answer withdraws (its ``ledgerEntryId`` names the fact to retire)."""

    fact: Callable[[dict[str, Any], str], dict[str, Any]] | None = None
    created: dict[str, Any] | None = None
    retired: dict[str, Any] | None = None


def _timeline_of(chain: Any, scene_id: str) -> Any:
    """The timeline of ``scene_id``'s link in the stored chain, or None."""
    for link in chain if isinstance(chain, list) else []:
        if isinstance(link, dict) and link.get("sceneId") == scene_id:
            return link.get("timeline")
    return None


def ledger_acceptable(item: dict[str, Any], timeline: Any) -> bool:
    """N2-3 (Q6-f): whether accepting ``item`` may go through an owner-origin ledger fact (M94): a staged new permanent
    condition only. All must hold: ``conditionKind`` permanent; its rules exactly ``PERMANENT_WITHOUT_EVIDENCE``;
    nothing inherited; a staged permanent part with text; and a scene on the main timeline (``timeline``, its chain
    link's). Anything else AS-18 refuses as before (``CONDITION_KIND_MISSING``, a dropped permanent condition, mixed
    rules, a dream, flashback or alternate scene)."""
    staged = item.get("staged")
    return (item.get("conditionKind") == "permanent" and set(item.get("rules") or []) == LEDGER_RULES
            and item.get("inherited") is None and isinstance(staged, dict) and staged.get("kind") == "permanent"
            and isinstance(staged.get("text"), str) and bool(staged["text"].strip()) and timeline == "main")


def ledger_accepted(answer: Any) -> bool:
    """N2-3 (Q6-g): whether ``answer`` is an owner's accept made through a ledger fact (M94), which a later answer to
    its item withdraws."""
    return isinstance(answer, dict) and answer.get("answer") == ACCEPT and answer.get("mechanism") == LEDGER_MECHANISM \
        and isinstance(answer.get("ledgerEntryId"), str) and bool(answer["ledgerEntryId"])


def ledger_operation(doc: dict[str, Any], *, scene_id: str, item_id: str, answer: str,
                     superseded: dict[str, Any] | None) -> bool:
    """N2-3: whether an answer takes the guarded ledger path: an accept of an item ``ledger_acceptable`` takes, or any
    answer that supersedes an M94 accept (``superseded``, the stored answer it names). The answer route reads the
    direction (and that answer) before its transaction to choose; the transaction decides again, and refuses a
    disagreement (409 ``answer_changed``)."""
    if ledger_accepted(superseded):
        return True
    if answer != ACCEPT:
        return False
    stored = ((doc or {}).get("sceneGraphs") or {}).get(scene_id) or {}
    item = next((i for i in (stored.get("stateValidation") or {}).get("reviewItems") or [] if i.get("id") == item_id),
                None)
    return item is not None and ledger_acceptable(item, _timeline_of(doc.get("stateChain"), scene_id))


def downstream(chain: list[dict[str, Any]] | None, scene_id: str) -> set[str]:
    """AS-2: the scenes after ``scene_id`` in its chain (every scene that inherits from it, at any depth): the main
    timeline across the episode; a dream, flashback or alternate block only until it resets."""
    children: dict[Any, list[str]] = {}
    for link in chain or []:
        children.setdefault(link.get("inheritsFrom"), []).append(link["sceneId"])
    out: set[str] = set()
    todo = list(children.get(scene_id, []))
    while todo:
        sid = todo.pop()
        if sid not in out:
            out.add(sid)
            todo.extend(children.get(sid, []))
    return out


def _never_acceptable(record: dict[str, Any] | None) -> Counter:
    """Every never-acceptable rule (the engine's ``NOT_ACCEPTABLE`` and the two of ``rc3_first_picture``, ``ENGINE_ERROR`` included) of a scene record: in a
    finding, a violation or a review item, each with where it is."""
    rules = _engine()._NEVER_ACCEPTED
    validation = (record or {}).get("stateValidation") or {}
    out: Counter = Counter()
    for f in validation.get("findings") or []:
        if f.get("rule") in rules:
            out[("finding", f.get("rule"), _canon(f.get("entity")), _canon(f.get("attribute")), _canon(f.get("shot")))] += 1
    for v in validation.get("violations") or []:
        if v.get("code") in rules:
            out[("violation", v.get("code"), _canon(v.get("shot_id")))] += 1
    for i in validation.get("reviewItems") or []:
        for rule in sorted(set(i.get("rules") or []) & rules):
            out[("item", rule, _canon(i.get("entity")), _canon(i.get("attribute")))] += 1
    return out


def _shotless(found: Counter) -> Counter:
    """``_never_acceptable`` without the shots' names, which a review item has in its attribute; the finding beside it has the attribute alone."""
    return Counter({key[:{"finding": 4, "item": 3, "violation": 2}[key[0]]]: 1 for key in found})


def impossible(before: dict[str, Any], after: dict[str, Any], scenes: set[str], divided: Any = ()) -> list[str]:
    """R5: ``<scene>:<rule>`` for each never-acceptable rule that appears in one of ``scenes`` after an answer more often
    than before it (in a finding, a violation or a review item), and ``<scene>:<passthrough>`` for a scene the engine
    walked before but not after. The replay of every scene the answer reaches is checked, not only new review items. Of a scene whose
    shots are others now (``divided``) a rule is new where it was not there before of that very person or thing, in whichever shot."""
    out: list[str] = []
    for sid in sorted(scenes):
        was, now = before.get(sid) or {}, after.get(sid) or {}
        if _passthrough_of(now) in UNWALKED and _passthrough_of(was) not in UNWALKED:
            out.append(f"{sid}:{_passthrough_of(now)}")
        grown = _shotless(_never_acceptable(now)) - _shotless(_never_acceptable(was)) if sid in divided else _never_acceptable(now) - _never_acceptable(was)
        out += [f"{sid}:{rule}" for rule in sorted({key[1] for key in grown})]
    return out


def fingerprint_drift(stored: dict[str, Any], fresh: dict[str, Any] | None) -> tuple[list[str], list[str]]:
    """AS-15: ``(unreadable, changed)``: the inputs the fresh reads could not read, and the inputs whose status or digest
    differ from the stored ones (with ``settings`` when the 12 settings differ and ``version`` when the versions do).
    Names only, never values."""
    failed = _derived().FAILED
    then, now = stored.get("inputs") or {}, (fresh or {}).get("inputs") or {}
    unreadable = sorted(name for name, entry in now.items() if (entry or {}).get("status") == failed)
    changed = sorted(name for name in set(then) | set(now)
                     if name not in unreadable and _canon(then.get(name)) != _canon(now.get(name)))
    if _canon(stored.get("settings")) != _canon((fresh or {}).get("settings")):
        changed.append("settings")
    if stored.get("version") != (fresh or {}).get("version"):
        changed.append("version")
    return unreadable, changed


def _stored_fingerprint(doc: dict[str, Any]) -> dict[str, Any]:
    """AS-10, AS-14: the direction's stored ``derivedInputs``; refused when missing, of an unknown version, or with an
    input the job could not read."""
    derived = _derived()
    stored = doc.get("derivedInputs")
    if not isinstance(stored, dict) or stored.get("version") != derived.FINGERPRINT_VERSION \
            or not isinstance(stored.get("inputs"), dict):
        raise StateReviewRefusedError("derived_inputs_missing",
                                      "This direction has no fingerprint of its derived inputs; only a re-run clears it")
    failed = sorted(name for name, entry in stored["inputs"].items() if (entry or {}).get("status") == derived.FAILED)
    if failed:
        raise StateReviewRefusedError("derived_inputs_failed",
                                      f"The staging could not read {', '.join(failed)}; only a re-run clears it")
    return stored


def answer_report(doc: dict[str, Any], fields: dict[str, Any]) -> dict[str, Any]:
    """AS-9: for the response, what an answer changed: the scenes whose record changed, the review items open after it
    that were not open before (new ones, and ones a stale answer reopened), and the stale answers."""
    before = doc.get("sceneGraphs") or {}
    after = fields.get("sceneGraphs") or before

    def opened(records: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        return [(sid, i) for sid in sorted(records)
                for i in ((records[sid] or {}).get("stateValidation") or {}).get("reviewItems") or [] if i.get("open")]

    was_open = {(sid, i.get("id")) for sid, i in opened(before)}
    return {"changedScenes": changed_scenes(before, after),
            "newItems": [{"sceneId": sid, "itemId": i.get("id"), "rules": list(i.get("rules") or [])}
                         for sid, i in opened(after) if (sid, i.get("id")) not in was_open],
            "staleAnswers": copy.deepcopy((fields.get("stateValidationSummary") or {}).get("staleAnswers") or [])}


def _derived_as_stored(doc: dict[str, Any], records: dict[str, Any], derived: Derivation | None) -> dict[str, Any]:
    """The stored derived fields, once their inputs are the ones the Direction was staged with and give them again exactly for
    the stored state (AS-13); otherwise ``StateReviewRefusedError``."""
    if derived is None:
        raise StateReviewRefusedError("inputs_unavailable", "This answer changes the state; its derived inputs were not "
                                                            "read")
    stored = _stored_fingerprint(doc)
    unreadable, changed = fingerprint_drift(stored, derived.fingerprint)
    if unreadable:
        raise StateReviewRefusedError("inputs_unavailable", f"Could not read {', '.join(unreadable)}")
    if changed:
        raise StateReviewRefusedError("inputs_changed", f"Changed since this direction was staged: {', '.join(changed)}")
    # AS-13: the stored derived fields are what the fresh inputs give for the stored state, exactly.
    stored_fields = {name: doc[name] for name in _derived().DERIVED_FIELDS if name in doc}
    then, left_out = derived.recompute(records)
    if list(stored_fields) != list(stored.get("fields") or []) or left_out or _canon(then) != _canon(stored_fields):
        raise StateReviewRefusedError("derived_mismatch", "The stored derived fields are not reproduced from their "
                                                          "inputs; only a re-run clears this direction")
    return stored_fields


def _changes_state(doc: dict[str, Any], records: dict[str, Any], chain: list[dict[str, Any]], beats: dict[str, Any],
                   stored_answers: list[dict[str, Any]], record: dict[str, Any], scene_id: str, item_id: str,
                   derived: Derivation | None, *, snapshot: dict[str, Any] | None = None,
                   stages: dict[str, str] | None = None, opening: dict[str, Any] | None = None,
                   opening_part: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """The full path (AS-17): an answer that accepts a staged value or supersedes an accept, and every answer on a
    direction whose enforcement snapshot is active (P4-E E3b, PE-7). ``records`` is the stored state, already reproduced
    from its stored inputs, answers and snapshot (``snapshot``, ``stages``). Raises before anything is written."""
    stored_fields = _derived_as_stored(doc, records, derived)
    try:
        after = replay(records, chain, beats, answers=[*(stored_answers or []), record], digest=digests_of(doc),
                       enforcement=stages, opening=opening)
    except UnwalkedChangedError as exc:
        raise StateReviewRefusedError("rerun_required", f"{exc.scene_id} was not walked by the engine and would inherit "
                                                        f"a different state; only a re-run clears it") from exc
    now = after["records"]
    reach = {scene_id} | downstream(chain, scene_id)
    if set(changed_scenes(records, now)) - reach:
        raise StateMismatchError(scene_id, "the answer would change a scene outside its chain")
    taken = {i.get("id"): i for i in now[scene_id]["stateValidation"]["reviewItems"]}.get(item_id, {}).get("answer") or {}
    if taken.get("answerId") != record["answerId"] or taken.get("stale"):
        raise StateMismatchError(scene_id, "the item did not take the answer")
    bad = impossible(records, now, reach)
    if bad:
        raise StateReviewRefusedError("impossible_state", f"The answer leads to an impossible state: {', '.join(bad)}")
    fields, left_out = derived.recompute(now)
    if left_out:
        raise StateReviewRefusedError("derived_unavailable", f"Could not recompute {', '.join(left_out)}")
    if list(fields) != list(stored_fields):
        raise StateReviewRefusedError("derived_mismatch", "The recomputed derived fields are not the stored ones")
    return record, {"sceneGraphs": now, "checkErrors": check_errors(doc.get("checkErrors"), now),
                    "stateValidationSummary": summary(now, after["staleAnswers"], snapshot, opening_part), **fields}


def initial_state(records: dict[str, Any], chain: list[dict[str, Any]] | None, scene_id: str) -> dict[str, Any] | None:
    """Stage 4B: the ``initial_state`` staging is sent for ``scene_id`` with the state its chain gives it now. None where it
    inherits from no staged scene: what it was sent the first time still holds."""
    parent = next((link.get("inheritsFrom") for link in chain or [] if link.get("sceneId") == scene_id), None)
    if parent is None:
        return None
    v2, reader = _engine(), _reader(records[scene_id], scene_id)
    before = records[parent] or {}
    if _passthrough_of(before) in UNWALKED or not isinstance(reader.get("geo"), dict):
        raise StateReviewRefusedError("rerun_required", "The scene before was not walked by the engine; only a re-run clears it")
    inherited, crossed = copy.deepcopy(before["stateValidation"]["effectiveExit"]), boundaries_of(records)[scene_id]
    if crossed is not None:
        inherited, _ = v2.boundary_state(inherited, crossed, people_of(records))
    return v2.initial_state_v2(inherited, reader["release"], None, geo=reader["geo"])


def with_scenes(doc: dict[str, Any], scenes: dict[str, dict[str, Any]], *, beats: dict[str, Any],
                stored_answers: list[dict[str, Any]] | None, derived: Derivation | None, exact: bool = False,
                then: dict[str, Any] | None = None, derived_then: Derivation | None = None) -> dict[str, Any]:
    """Stage 4B: the Direction's fields with ``scenes`` (records to put in the place of the stored ones: a scene staged again, or
    versions used again) and everything that follows from them, or a refusal before anything is written.

    The stored state must first be reproduced from its stored inputs and answers, as for an answer (D-3). The whole chain is then
    evaluated again. Refused: a scene outside the chain of ``scenes`` changes, one the engine cannot walk any more, or a state no
    owner may accept (``impossible``). ``exact``: ``scenes`` are records that were stored once, and must come out as they are;
    what they hold was allowed then and is not judged again. ``then`` (stage 4D), with its ``derived_then``: the Direction ``scenes`` were
    staged from, when its words are not those of ``doc``."""
    snapshot, stages = enforcement_of(doc)
    opening, opening_part = opening_of(doc)
    records, chain, digest = doc.get("sceneGraphs") or {}, doc.get("stateChain"), digests_of(doc)
    if not chain or not set(scenes) <= set(records):
        raise StateMismatchError(None, "the direction has no verified state chain for these scenes")

    def walk(given: dict[str, Any], digest: Any = digest if then is None else digests_of(then)) -> dict[str, Any]:
        return replay(given, chain, beats, answers=stored_answers, digest=digest, enforcement=stages, opening=opening)
    before = walk(records, digest)
    if changed_scenes(records, before["records"]) or \
            not _same_errors(check_errors(doc.get("checkErrors"), before["records"]), doc.get("checkErrors")) or \
            _canon(summary(before["records"], before["staleAnswers"], snapshot, opening_part)) != \
            _canon(doc.get("stateValidationSummary")):
        raise StateMismatchError(None, "the stored state is not reproduced from its stored inputs and answers")
    stored_fields = _derived_as_stored(doc, records, derived)
    try:
        after = walk({**records, **copy.deepcopy(scenes)})
    except UnwalkedChangedError as exc:
        raise StateReviewRefusedError("rerun_required", f"{exc.scene_id} was not walked by the engine and would inherit a different "
                                                        "state; only a re-run clears it") from exc
    now = after["records"]
    reach = set(scenes).union(*(downstream(chain, sid) for sid in scenes))
    if set(changed_scenes(records, now)) - reach:
        raise StateMismatchError(None, "it would change a scene outside its chain")
    if exact and changed_scenes(scenes, {sid: now[sid] for sid in scenes}):
        raise StateMismatchError(None, "the earlier version is not reproduced as it was stored")
    if changed_scenes(now, walk(now)["records"]):
        raise StateMismatchError(None, "what would be stored is not reproduced from itself")
    bad = [] if exact else impossible(records, now, reach, scenes if then is not None else ())
    if bad:
        raise StateReviewRefusedError("impossible_state", f"It leads to an impossible state: {', '.join(bad)}")
    fields, left_out = (derived_then or derived).recompute(now)
    if left_out:
        raise StateReviewRefusedError("derived_unavailable", f"Could not recompute {', '.join(left_out)}")
    if list(fields) != list(stored_fields):
        raise StateReviewRefusedError("derived_mismatch", "The recomputed derived fields are not the stored ones")
    return {"sceneGraphs": now, "checkErrors": check_errors((then or doc).get("checkErrors"), now),
            "stateValidationSummary": summary(now, after["staleAnswers"], snapshot, opening_part), **fields}


def answer_item(doc: dict[str, Any], *, scene_id: str, item_id: str, answer: str, reason: str | None,
                supersedes: str | None, direction_digest: str, beats: dict[str, Any], script_current: bool,
                replaced: bool, stored_answers: list[dict[str, Any]], by: dict[str, Any], at: str,
                ids: dict[str, str], derived: Derivation | None = None,
                ledger: LedgerAnswer | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """One owner answer to one review item of a v4 direction (OD-2, P4-D-3): ``(the answer record, the direction's
    fields to write)``, or ``StateReviewRefusedError`` / ``StateMismatchError``, before anything is written.

    The stored state must first be reproduced exactly from its stored inputs and answers (D-3); with the new answer
    only the answered scene may change, and only in its answers, items' open flags and status (D-1: neither answer
    changes a state). ``checkErrors`` and the summary are recomputed (D-6, D-14).

    P4-D-4c: ``accept_staged`` is taken only with ``derived`` (without it, 422 ``answer_not_supported`` as before); it
    and any answer that supersedes an accept take the full path (``_changes_state``), and its fields add the recomputed
    derived fields. A permanent condition is refused, 422 ``permanent_not_supported`` (AS-18).

    P4-E E3b: the direction's enforcement snapshot is read in full or refused (409 ``enforcement_invalid``); every replay
    and the summary use it. On a direction whose snapshot puts a rule at S1, every answer takes the full path (PE-7).

    P4-C-7c-3 (Q-B): so is its episode opening (``opening_of``; 409 ``opening_invalid``): every replay takes the record
    and the summary keeps its ``opening`` part.

    N2-2b (N2B-1): and so are its scenes' stored engine facts (``facts_of``; 409 ``facts_invalid``), checked before the
    answer and its reason; every replay gives each scene its own, and the written records keep them unchanged.

    PV12-F2: and so is its scenes' stored same-person map (``people_of``; 409 ``people_invalid``), likewise.

    PV12-F2b: and so is its scenes' stored refinement mark (``refinements_of``; 409 ``refinements_invalid``), likewise.

    PV12b: and so is its scenes' stored boundary mark (``boundaries_of``; 409 ``boundary_invalid``), likewise.

    N2-3 (M94; Q6-a to Q6-g, G2): ``ledger`` (``LedgerAnswer``) is how the answer may touch the ledger. Without it
    everything is as before: a permanent accept is 422 ``permanent_not_supported``. With its ``fact`` (the guarded
    ledger path), an accept of an item ``ledger_acceptable`` takes is made through an owner-origin ledger fact: the
    answer's ID comes from a provisional record, the hook builds the fact, and the answer carries its
    ``ledgerEntryId``; an answer that supersedes an M94 accept withdraws it (``ledger.retired``, the stored answer).
    Both take the full path. On the plain path (``fact`` None) either is 409 ``answer_changed``, and so is a guarded
    answer that touches no ledger fact. ``answer_not_offered`` is checked first, as ever."""
    # Imported here so this module never imports the workflow rules at load time: it stays pure and minimal.
    from app.core.rc3_workflow import MIN_REASON, is_v4

    if not is_v4(doc):
        raise StateReviewRefusedError("not_v4", "Only a direction staged on the verified v4 path has state review")
    if doc.get("approval"):
        raise StateReviewRefusedError("direction_approved", "The direction is already approved")
    if replaced:
        raise StateReviewRefusedError("direction_replaced", "A newer direction of this run exists; answer that one")
    if doc.get("directionDigest") != direction_digest:
        raise StateReviewRefusedError("direction_changed", "The direction changed since it was loaded")
    if not script_current:
        raise StateReviewRefusedError("script_changed", "The script changed after this direction was made")
    blocking = [c for c in doc.get("checkErrors") or [] if c.startswith(RERUN_ONLY_PREFIXES)]
    if blocking:
        raise StateReviewRefusedError("rerun_required", f"Only a re-run clears this direction ({', '.join(blocking)})")
    snapshot, stages = enforcement_of(doc)  # P4-E E3b (B-4): refused unless it can be read in full
    opening, opening_part = opening_of(doc)  # P4-C-7c-3 (Q-B): likewise
    facts_of(doc.get("sceneGraphs") or {})  # N2-2b (N2B-1): likewise; every replay below reads the same snapshot
    people_of(doc.get("sceneGraphs") or {})  # PV12-F2: likewise (409 people_invalid)
    refinements_of(doc.get("sceneGraphs") or {})  # PV12-F2b: likewise (409 refinements_invalid)
    boundaries_of(doc.get("sceneGraphs") or {})  # PV12b: likewise (409 boundary_invalid)
    if answer not in ANSWERS_NOW and not (answer == ACCEPT and derived is not None):
        raise StateReviewRefusedError("answer_not_supported", "Only keep_inherited and restage are answered yet", 422)
    if not reason or len(reason.strip()) < MIN_REASON:
        raise StateReviewRefusedError("reason_required", f"An answer needs a reason of at least {MIN_REASON} characters",
                                      422)
    records = doc.get("sceneGraphs") or {}
    stored = records.get(scene_id) or {}
    items = {i.get("id"): i for i in (stored.get("stateValidation") or {}).get("reviewItems") or []}
    if not stored.get("graph") or item_id not in items:
        raise StateReviewRefusedError("item_not_found", f"No review item {item_id} in scene {scene_id}", 404)
    item = items[item_id]
    if _passthrough_of(stored) in UNWALKED or set(item.get("rules") or []) & UNWALKED:
        raise StateReviewRefusedError("not_answerable", "A scene the engine did not walk is cleared only by a re-run")
    if answer not in (item.get("answers") or []):
        raise StateReviewRefusedError("answer_not_offered", f"{answer} is not offered for this item", 422)
    through_ledger = False
    if answer == ACCEPT and permanent(item):
        if ledger is None or not ledger_acceptable(item, _timeline_of(doc.get("stateChain"), scene_id)):
            raise StateReviewRefusedError("permanent_not_supported", "A permanent condition, or one of unknown kind, is "
                                                                     "never accepted from staging", 422)
        if ledger.fact is None:  # N2-3: chosen before the transaction as a plain answer
            raise StateReviewRefusedError("answer_changed", "This answer accepts a permanent condition through the "
                                                            "ledger; it was not loaded for that")
        through_ledger = True
    chain = doc.get("stateChain")
    if not chain:
        raise StateMismatchError(None, "the direction has no verified state chain")
    digest = doc["directionDigest"]
    current = answer_tips(stored_answers).get(item_id)
    if supersedes != (current or {}).get("answerId"):
        raise StateReviewRefusedError("answer_changed", "The item's answer changed since it was loaded")
    withdrawn = current if ledger_accepted(current) else None  # N2-3 (Q6-g): the M94 accept this answer withdraws
    if withdrawn is not None and (ledger is None or ledger.fact is None):
        raise StateReviewRefusedError("answer_changed", "This answer withdraws a permanent condition accepted through "
                                                        "the ledger; it was not loaded for that")
    if ledger is not None and ledger.fact is not None and not through_ledger and withdrawn is None:
        raise StateReviewRefusedError("answer_changed", "This answer touches no ledger fact; it was loaded for one")

    before = replay(records, chain, beats, answers=stored_answers, digest=digests_of(doc), enforcement=stages, opening=opening)
    if changed_scenes(records, before["records"]) or \
            not _same_errors(check_errors(doc.get("checkErrors"), before["records"]), doc.get("checkErrors")) or \
            _canon(summary(before["records"], before["staleAnswers"], snapshot, opening_part)) != \
            _canon(doc.get("stateValidationSummary")):
        raise StateMismatchError(scene_id, "the stored state is not reproduced from its stored inputs and answers")
    fact = None
    if through_ledger:
        # N2-3 (Q6-c): the answer's ID never depends on its ledger ID, so a provisional record gives it to the fact.
        try:
            provisional = _engine().build_answer_record(
                item, answer, reason=reason.strip(), by=by, at=at, direction_digest=digest,
                project_id=ids.get("projectId"), run_id=ids.get("runId"), direction_id=ids.get("directionId"),
                ledger_entry_id=_PROVISIONAL_LEDGER_ID, supersedes=(current or {}).get("answerId"))
        except ValueError as exc:
            raise StateReviewRefusedError("answer_invalid", str(exc), 422) from exc
        fact = ledger.fact(copy.deepcopy(item), provisional["answerId"])  # a refusal of its own passes unchanged
        if not isinstance(fact, dict) or not isinstance(fact.get("entryId"), str) or not fact["entryId"] \
                or (fact.get("cause") or {}).get("answerId") != provisional["answerId"]:
            raise TypeError("the ledger hook returns this answer's fact")
    try:
        if through_ledger:
            record = _engine().build_answer_record(
                item, answer, reason=reason.strip(), by=by, at=at, direction_digest=digest,
                project_id=ids.get("projectId"), run_id=ids.get("runId"), direction_id=ids.get("directionId"),
                ledger_entry_id=fact["entryId"], supersedes=(current or {}).get("answerId"))
        else:
            record = _engine().build_answer_record(
                item, answer, reason=reason.strip(), by=by, at=at, direction_digest=digest,
                project_id=ids.get("projectId"), run_id=ids.get("runId"), direction_id=ids.get("directionId"),
                supersedes=(current or {}).get("answerId"))
    except ValueError as exc:
        raise StateReviewRefusedError("answer_invalid", str(exc), 422) from exc
    if through_ledger and record["answerId"] != provisional["answerId"]:
        raise StateMismatchError(scene_id, "the answer's ID changed with its ledger fact")
    if any(a.get("answerId") == record["answerId"] for a in stored_answers or []):
        raise StateReviewRefusedError("answer_changed", "This answer was already recorded")
    if answer == ACCEPT or (current or {}).get("answer") == ACCEPT or _active(stages):
        # AS-17: accepting a staged value, or a change of mind about an accept, changes the state. P4-E E3b (PE-7, B-1):
        # so may any answer on a direction whose snapshot puts a rule at S1, demoted item or not.
        out = _changes_state(doc, records, chain, beats, stored_answers, record, scene_id, item_id, derived,
                             snapshot=snapshot, stages=stages, opening=opening, opening_part=opening_part)
        if ledger is not None:  # N2-3: what the guarded transaction writes besides the answer and the direction
            ledger.created = copy.deepcopy(fact)
            ledger.retired = copy.deepcopy(withdrawn)
        return out
    after = replay(records, chain, beats, answers=[*(stored_answers or []), record], digest=digests_of(doc), enforcement=stages,
                   opening=opening)
    now = after["records"]
    if set(changed_scenes(records, now)) - {scene_id} or _canon(_answer_view(now[scene_id])) != _canon(_answer_view(stored)):
        raise StateMismatchError(scene_id, "the answer would change more than its own item")
    taken = {i.get("id"): i for i in now[scene_id]["stateValidation"]["reviewItems"]}[item_id].get("answer") or {}
    if taken.get("answerId") != record["answerId"] or taken.get("stale"):
        raise StateMismatchError(scene_id, "the item did not take the answer")
    return record, {"sceneGraphs": now, "checkErrors": check_errors(doc.get("checkErrors"), now),
                    "stateValidationSummary": summary(now, after["staleAnswers"], snapshot, opening_part)}
