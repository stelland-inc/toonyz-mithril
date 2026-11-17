"""RC4 E2-2 (owner decisions Q5, Q6, Q11; E2-D1, E2-D2): one owner decision on a Background Bible room as one
Firestore transaction, for the ``/rc3-bible`` API.

Inside one transaction (``@firestore.async_transactional``, the pattern the codebase already uses):

1. **Freeze first** (E2-D1). A frozen room refuses ``select_master``, ``approve``, ``approve_change`` and
   ``revert`` before anything is read; no caller can skip it.
2. **Idempotency** (Q5). ``…/rooms/{roomId}/decisionRequests/{requestId}`` is read: a repeat of the same request
   returns its stored result (``replayed``) and writes nothing; the same ``requestId`` with another body is
   ``request_mismatch``.
3. **Optimistic concurrency** (Q6). The room's ``decisionVersion`` must equal the caller's
   ``expectedDecisionVersion``, else ``decision_conflict`` with the current number. A retry after contention re-reads
   everything, so a decision is never re-applied on top of a newer one.
4. **Snapshot reads.** The room, environment, layout versions, views, bindings, decision log and the scope's owner are
   read inside the transaction and planned with the same pure code as the CLI (``assemble_context``,
   ``BibleStore.plan_decision``), which carries every E2-1 rule.
5. **Bible-only, bounded writes.** Every write path must be in the root's Bible collections, and a decision writes at
   most ``WRITE_LIMIT`` documents. The plan, one ``bibleRuns`` audit record and the request record are staged; the
   commit writes all or nothing.

A web server cannot use E0b's process-wide write guard, so the Bible-path check is made per decision here.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from google.api_core import exceptions as gexc
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from app.core import rc3_bible_review as review
from app.core.rc3_bible_bindings import BindingError
from app.services.rc3_background_bible import BibleStore, assemble_context, is_bible_path

WRITE_LIMIT = 400  # Firestore allows 500 writes per transaction; a decision writes well under 20
MAX_ATTEMPTS = 5


class DecisionRefusedError(Exception):
    """A decision that was not made, with its HTTP status, code and any extra fields for the response."""

    def __init__(self, status: int, code: str, message: str, **extra: Any):
        super().__init__(f"{code}: {message}")
        self.status, self.code, self.message, self.extra = status, code, message, extra


def request_hash(body: dict[str, Any]) -> str:
    """The SHA-256 of the request body without its ``requestId``: what a repeat must match."""
    clean = {k: v for k, v in body.items() if k not in ("requestId", "request_id")}
    return hashlib.sha256(json.dumps(clean, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")).hexdigest()


class _Reads:
    """Reads inside one transaction."""

    def __init__(self, db: Any, transaction: Any):
        self.db, self.transaction = db, transaction

    async def get(self, path: str) -> dict[str, Any] | None:
        snapshot = await self.db.document(path).get(transaction=self.transaction)
        return snapshot.to_dict() if snapshot.exists else None

    async def all(self, collection_path: str) -> list[dict[str, Any]]:
        return [d.to_dict() async for d in self.db.collection(collection_path).stream(transaction=self.transaction)]

    async def where(self, collection_path: str, field: str, value: Any) -> list[dict[str, Any]]:
        query = self.db.collection(collection_path).where(filter=FieldFilter(field, "==", value))
        return [d.to_dict() async for d in query.stream(transaction=self.transaction)]


async def _context(reads: _Reads, root: str, env_id: str, room_id: str, room: dict[str, Any]) -> dict[str, Any]:
    env_path = f"{root}/environments/{env_id}"
    room_path = f"{env_path}/rooms/{room_id}"
    return assemble_context(
        root, env_id, room_id, room=room, env=await reads.get(env_path),
        versions=await reads.all(f"{room_path}/versions"),
        views=await reads.where(f"{env_path}/views", "roomId", room_id),
        room_bindings=await reads.where(f"{root}/backgroundBindings", "roomId", room_id),
        decisions=await reads.all(f"{room_path}/decisions"),
        owner_id=((await reads.get(root)) or {}).get("ownerId"))


def _writes(plan: dict[str, Any], root: str, run_id: str, request_path: str, record: dict[str, Any],
            action: str, by: str, at: str) -> list[dict[str, Any]]:
    """The plan's writes, one ``bibleRuns`` audit record and the request record."""
    ops = list(plan["ops"])
    if ops:
        ops.append({"op": "create", "path": f"{root}/bibleRuns/{run_id}", "what": "run", "data": {
            "runId": run_id, "phase": "owner-decision-api", "by": by, "at": at, "dryRun": False, "root": root,
            "action": action, "decision": plan["decision"], "recordedAt": at,
            "created": [o["path"] for o in plan["ops"] if o["op"] == "create"],
            "updated": [o["path"] for o in plan["ops"] if o["op"] == "update"],
        }})
    ops.append({"op": "create", "path": request_path, "what": "request", "data": record})
    return ops


async def decide(db: Any, *, root: str, env_id: str, room_id: str, action: str, by: str, at: str,
                 expected_decision_version: int, request_id: str, body_hash: str, frozen: frozenset[str] | set[str],
                 args: dict[str, Any]) -> dict[str, Any]:
    """Make one owner decision atomically. Returns ``{decision, decisionVersion, unchanged, replayed, written}``;
    raises ``DecisionRefusedError`` (conflict, mismatch, freeze, limits, busy) or ``BindingError`` (the pure rules).
    ``frozen`` is required: the freeze cannot be left out by a caller."""
    if action not in review.API_ACTIONS:
        raise DecisionRefusedError(422, "action_not_allowed", f"{action!r} is not an owner action of this API")
    ref = review.room_ref(root, env_id, room_id)
    refusal = review.frozen_refusal(action, ref, frozen)
    if refusal:  # before any read (E2-D1)
        raise DecisionRefusedError(409, refusal["code"], refusal["message"])
    room_path = ref
    request_path = f"{room_path}/decisionRequests/{request_id}"
    transaction = db.transaction(max_attempts=MAX_ATTEMPTS)

    @firestore.async_transactional
    async def _txn(transaction: Any) -> dict[str, Any]:
        reads = _Reads(db, transaction)
        prior = await reads.get(request_path)
        if prior is not None:
            if prior.get("requestHash") != body_hash:
                raise DecisionRefusedError(409, "request_mismatch",
                                           "this requestId was already used for a different request")
            return {**prior["result"], "replayed": True, "written": []}
        room = await reads.get(room_path)
        if room is None:
            raise DecisionRefusedError(404, "not_found", "no such room")
        current = int(room.get("decisionVersion") or 0)
        if current != int(expected_decision_version):
            raise DecisionRefusedError(409, "decision_conflict",
                                       f"the room is at decision {current}, not {expected_decision_version}: reload "
                                       "and decide again", currentDecisionVersion=current)
        ctx = await _context(reads, root, env_id, room_id, room)
        plan = BibleStore.plan_decision(ctx, root, action, by, at, **args)
        if plan["skipped"]:
            raise DecisionRefusedError(404, "not_found", plan["skipped"][0]["reason"])
        decision = plan["decision"]
        result = {"decision": decision, "decisionVersion": decision["n"] if decision else current,
                  "unchanged": not plan["ops"], "roomPath": room_path}
        record = {"requestId": request_id, "requestHash": body_hash, "action": action, "by": by, "at": at,
                  "decisionN": decision["n"] if decision else None, "result": result}
        writes = _writes(plan, root, f"api_{action}_{request_id}", request_path, record, action, by, at)
        if len(writes) > WRITE_LIMIT:
            raise DecisionRefusedError(422, "too_many_writes",
                                       f"{len(writes)} writes exceed the limit of {WRITE_LIMIT} for one decision")
        outside = [w["path"] for w in writes if not is_bible_path(w["path"], [root])]
        if outside:  # never expected: the pure planner writes only Bible paths. Refuse the whole decision.
            raise DecisionRefusedError(500, "bible_path_refused", f"a decision may write only the Bible: {outside[:3]}")
        for w in writes:
            target = db.document(w["path"])
            if w["op"] == "create":
                transaction.create(target, w["data"])
            else:
                transaction.set(target, w["data"])
        return {**result, "replayed": False, "written": [w["path"] for w in writes]}

    try:
        return await _txn(transaction)
    except (DecisionRefusedError, BindingError):
        raise
    except gexc.AlreadyExists as err:  # a decision or request document someone else created first
        raise DecisionRefusedError(409, "decision_conflict", "another decision was recorded first: reload") from err
    except gexc.Aborted as err:
        raise DecisionRefusedError(503, "bible_busy", "the room is busy: try again") from err
    except ValueError as err:
        if isinstance(err.__cause__, gexc.Aborted):  # retries exhausted (async_transactional)
            raise DecisionRefusedError(503, "bible_busy", "the room is busy: try again") from err
        raise


# --- read-only views for the API -------------------------------------------------------------------------------------


async def read_doc(db: Any, path: str) -> dict[str, Any] | None:
    snapshot = await db.document(path).get()
    return snapshot.to_dict() if snapshot.exists else None


async def project_rooms(db: Any, project_id: str, roots: list[str]) -> list[dict[str, Any]]:
    """RC4 E2-2 Q10: the rooms a project's sheets are bound to, from the Bible roots that can hold its bindings."""
    out = []
    for root in roots:
        query = db.collection(f"{root}/backgroundBindings").where(filter=FieldFilter("projectId", "==", project_id))
        for snap in [d async for d in query.stream()]:
            b = snap.to_dict() or {}
            room = await read_doc(db, f"{root}/environments/{b.get('envId')}/rooms/{b.get('roomId')}") or {}
            out.append({"backgroundId": b.get("backgroundId"), "root": root, "envId": b.get("envId"),
                        "roomId": b.get("roomId"), "bindingId": b.get("bindingId"), "role": b.get("role"),
                        "state": b.get("state"), "verified": b.get("verified"),
                        "roomApproval": (room.get("approval") or {}).get("state") or "draft",
                        "roomName": room.get("name")})
    return sorted(out, key=lambda r: (str(r["backgroundId"]), r["root"], str(r["roomId"])))
