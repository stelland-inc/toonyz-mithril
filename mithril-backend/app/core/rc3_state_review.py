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
  Bible is never read, D-4), the script's beats, the stored release, the predecessor's last camera and no ledger facts
  (B9). A scene the engine did not walk (``ENGINE_ERROR``, ``ROOM_UNAVAILABLE``) is carried as stored, and only while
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

Anything that cannot be reproduced exactly raises ``StateMismatchError``: nothing may then be written (D-7). The engine is
imported only inside ``_engine`` (D-12), so importing this module never loads it.
"""

from __future__ import annotations

import copy
import json
from typing import Any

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


def _engine() -> Any:
    # RC4 SA-P4 P4-D (owner decision D-12): the engine loads only here.
    from app.core import rc3_state_v2

    return rc3_state_v2


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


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


def latest_answers(answers: list[dict[str, Any]] | None, digest: str | None
                   ) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """``(applied by item ID, stale)``: each item's current answer is the tip of its ``supersedes`` chain, which must be
    one unbroken line per item. A tip bound to another direction digest is stale and not applied (it never falls
    back to an older answer)."""
    applied, stale = {}, []
    for item_id, answer in answer_tips(answers).items():
        if answer.get("directionDigest") != digest:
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
           answers: list[dict[str, Any]] | None = None, digest: str | None = None) -> dict[str, Any]:
    """``{records, staleAnswers}``: every scene record evaluated again along ``chain`` with the owner's answers (pure,
    $0, nothing re-staged). A scene with no staging result is kept as stored. Raises ``StateMismatchError``."""
    v2 = _engine()
    links = _checked_chain(chain, records)
    applied, stale = latest_answers(answers, digest)
    out: dict[str, Any] = {}
    exits: dict[str, Any] = {}
    used: set[str] = set()  # the answers a scene received for one of its own items
    for link in links:
        scene_id, parent = link["sceneId"], link.get("inheritsFrom")
        stored = records[scene_id] or {}
        if not stored.get("graph"):
            out[scene_id] = copy.deepcopy(stored)  # STAGING_FAILED: nothing was verified (Q9)
            continue
        inherited = copy.deepcopy(exits[parent]) if parent is not None else None
        camera = _last_camera(records[parent]) if parent is not None else None
        reader = _reader(stored, scene_id)
        if reader.get("passthrough"):
            # Not walked: nothing to evaluate again. Its exit is what it inherited, so it stays valid only while that is.
            if _canon(reader.get("entry")) != _canon(inherited) or _canon(reader.get("previousCamera")) != _canon(camera):
                raise StateMismatchError(scene_id, "a scene the engine did not walk would inherit a different state")
            out[scene_id] = copy.deepcopy(stored)
            exits[scene_id] = inherited
            continue
        if not isinstance(reader.get("geo"), dict):
            raise StateMismatchError(scene_id, "the stored reader context has no room")
        release = reader.get("release")
        body = {k: v for k, v in stored["graph"].items() if k != v2.STAMP_KEY}
        scene = {"sceneId": scene_id, "room": copy.deepcopy(reader["geo"]), "beats": copy.deepcopy(beats.get(scene_id)),
                 "release": release, "decisionContinuous": release == "none", "graph": body}
        mine = {item_id: a for item_id, a in applied.items() if a.get("sceneId") == scene_id}
        result = v2.evaluate_scene(scene, inherited, answers=mine, previous_camera=camera)
        record = v2.scene_record(body, result, base=stored)
        _carry_rejected_repair(record, stored, scene_id)
        out[scene_id] = record
        exits[scene_id] = copy.deepcopy(result["effectiveExit"])
        for item in result.get("reviewItems") or []:
            if item["id"] in mine:
                used.add(item["id"])
            if (item.get("answer") or {}).get("stale"):
                stale.append(_stale_entry(item["answer"]))
    # An answer no scene of its own took (its item is gone, or it names another scene's item) is stale, never dropped.
    stale += [_stale_entry(a) for item_id, a in applied.items() if item_id not in used]
    return {"records": out, "staleAnswers": sorted(stale, key=lambda s: (str(s["sceneId"]), str(s["itemId"])))}


def changed_scenes(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """The scenes whose record differs (or exists on one side only)."""
    return sorted(str(sid) for sid in set(before) | set(after)
                  if sid not in before or sid not in after or _canon(before[sid]) != _canon(after[sid]))


def self_check(records: dict[str, Any], chain: list[dict[str, Any]], beats: dict[str, Any]) -> list[str]:
    """K-1: ``[]`` when the chain, replayed with no answer, reproduces every stored record exactly; otherwise the
    scenes that differ, or why the chain cannot be replayed at all."""
    try:
        replayed = replay(records, chain, beats)
    except StateMismatchError as exc:
        return [str(exc)]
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


def summary(records: dict[str, Any], stale_answers: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """``stateValidationSummary`` in the P4-C-7b B6 shape: no ``opening`` (P4-C-7c) or ``enforcement`` (P4-E)."""
    validated = {sid: r["stateValidation"] for sid, r in records.items() if (r or {}).get("stateValidation")}
    unstaged = sorted(sid for sid, r in records.items() if not (r or {}).get("graph"))
    review = sorted(sid for sid, sv in validated.items() if sv.get("status") == "review")
    rejected = sorted(sid for sid, sv in validated.items()
                      if any(f.get("rule") == REPAIR_RULE for f in sv.get("findings") or []))
    return {"status": "review" if review or unstaged else ("accepted" if validated else "empty"),
            "reviewScenes": review, "unstagedScenes": unstaged, "rejectedRepairs": rejected,
            "staleAnswers": copy.deepcopy(list(stale_answers or []))}


# --- the owner's answer (P4-D-3) ---------------------------------------------------------------------------------

# D-1: the answers this increment takes. Accepting a staged value (and so a permanent condition) waits for its own,
# separately investigated increment (K-4).
ANSWERS_NOW = ("keep_inherited", "restage")
# D-10: a direction carrying one of these can be cleared only by a re-run; no answer is recorded on it.
RERUN_ONLY_PREFIXES = (f"{STAGING_FAILED}:", "state_unavailable:")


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


def answer_item(doc: dict[str, Any], *, scene_id: str, item_id: str, answer: str, reason: str | None,
                supersedes: str | None, direction_digest: str, beats: dict[str, Any], script_current: bool,
                replaced: bool, stored_answers: list[dict[str, Any]], by: dict[str, Any], at: str,
                ids: dict[str, str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """One owner answer to one review item of a v4 direction (OD-2, P4-D-3): ``(the answer record, the direction's
    fields to write)``, or ``StateReviewRefusedError`` / ``StateMismatchError``, before anything is written.

    The stored state must first be reproduced exactly from its stored inputs and answers (D-3); with the new answer
    only the answered scene may change, and only in its answers, items' open flags and status (D-1: neither answer
    changes a state). ``checkErrors`` and the summary are recomputed (D-6, D-14)."""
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
    if answer not in ANSWERS_NOW:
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
    chain = doc.get("stateChain")
    if not chain:
        raise StateMismatchError(None, "the direction has no verified state chain")
    digest = doc["directionDigest"]
    current = answer_tips(stored_answers).get(item_id)
    if supersedes != (current or {}).get("answerId"):
        raise StateReviewRefusedError("answer_changed", "The item's answer changed since it was loaded")

    before = replay(records, chain, beats, answers=stored_answers, digest=digest)
    if changed_scenes(records, before["records"]) or \
            _canon(check_errors(doc.get("checkErrors"), before["records"])) != _canon(doc.get("checkErrors") or []) or \
            _canon(summary(before["records"], before["staleAnswers"])) != _canon(doc.get("stateValidationSummary")):
        raise StateMismatchError(scene_id, "the stored state is not reproduced from its stored inputs and answers")
    try:
        record = _engine().build_answer_record(
            item, answer, reason=reason.strip(), by=by, at=at, direction_digest=digest,
            project_id=ids.get("projectId"), run_id=ids.get("runId"), direction_id=ids.get("directionId"),
            supersedes=(current or {}).get("answerId"))
    except ValueError as exc:
        raise StateReviewRefusedError("answer_invalid", str(exc), 422) from exc
    if any(a.get("answerId") == record["answerId"] for a in stored_answers or []):
        raise StateReviewRefusedError("answer_changed", "This answer was already recorded")
    after = replay(records, chain, beats, answers=[*(stored_answers or []), record], digest=digest)
    now = after["records"]
    if set(changed_scenes(records, now)) - {scene_id} or _canon(_answer_view(now[scene_id])) != _canon(_answer_view(stored)):
        raise StateMismatchError(scene_id, "the answer would change more than its own item")
    taken = {i.get("id"): i for i in now[scene_id]["stateValidation"]["reviewItems"]}[item_id].get("answer") or {}
    if taken.get("answerId") != record["answerId"] or taken.get("stale"):
        raise StateMismatchError(scene_id, "the item did not take the answer")
    return record, {"sceneGraphs": now, "checkErrors": check_errors(doc.get("checkErrors"), now),
                    "stateValidationSummary": summary(now, after["staleAnswers"])}
