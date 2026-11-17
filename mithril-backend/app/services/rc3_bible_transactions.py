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
import re
from datetime import datetime
from typing import Any

from google.api_core import exceptions as gexc
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from app.core import rc3_bible_read as bible_read
from app.core import rc3_bible_review as review
from app.core import rc3_bible_views as bible_views
from app.core import rc3_places
from app.core.rc3_bible_bindings import BindingError, require_owner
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


async def _views_with_checks(reads: _Reads, env_path: str, room_id: str) -> list[dict[str, Any]]:
    """RC4 E2-6: the room's views, each with its newest check as ``latestCheck`` (read, never stored on the view)."""
    out = []
    for view in await reads.where(f"{env_path}/views", "roomId", room_id):
        checks = await reads.all(f"{env_path}/views/{view.get('viewId')}/checks") if view.get("viewId") else []
        out.append({**view, "latestCheck": bible_views.latest_check(checks)})
    return out


_SEGMENT = re.compile(r"^[A-Za-z0-9_.-]{1,200}$")
MAX_HINTED_READS = 20  # RC4 E2-4b: distinct reads one object edit may cite; a hint past this is refused (READ_HINT)


async def _hinted_reads(reads: _Reads, env_path: str, objects: Any) -> dict[str, dict[str, Any]]:
    """RC4 E2-4b (S-1): the read records an object edit's ``fromRead`` hints name, by ``readId``, read in the
    decision's transaction. A hint whose read is missing is left out here and refused by the pure rules."""
    out: dict[str, dict[str, Any]] = {}
    for obj in objects if isinstance(objects, list) else []:
        hint = obj.get("fromRead") if isinstance(obj, dict) else None
        if not isinstance(hint, dict):
            continue
        view_id, read_id = hint.get("viewId"), hint.get("readId")
        if not isinstance(view_id, str) or not isinstance(read_id, str) or not _SEGMENT.match(view_id) \
                or not _SEGMENT.match(read_id) or read_id in out or len(out) >= MAX_HINTED_READS:
            continue
        doc = await reads.get(f"{env_path}/views/{view_id}/reads/{read_id}")
        if doc is not None:
            out[read_id] = doc
    return out


async def _context(reads: _Reads, root: str, env_id: str, room_id: str, room: dict[str, Any]) -> dict[str, Any]:
    env_path = f"{root}/environments/{env_id}"
    room_path = f"{env_path}/rooms/{room_id}"
    return assemble_context(
        root, env_id, room_id, room=room, env=await reads.get(env_path),
        versions=await reads.all(f"{room_path}/versions"),
        views=await _views_with_checks(reads, env_path, room_id),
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
        plan_args = args
        if action in ("propose_objects", "edit_draft_objects"):  # RC4 E2-4b: the reads fromRead hints cite
            plan_args = {**args, "reads": await _hinted_reads(reads, f"{root}/environments/{env_id}",
                                                              args.get("objects"))}
        plan = BibleStore.plan_decision(ctx, root, action, by, at, **plan_args)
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


# --- RC4 E2-6: views (V-C) ------------------------------------------------------------------------------------------
#
# A paid view action (``draw_view``, ``check_view``) is three steps, so that no provider is ever called twice for one
# request and nothing paid is lost when a later step fails:
#
# 1. ``begin_view_request`` (a transaction): the freeze, then the request record at
#    ``…/rooms/{roomId}/viewRequests/{requestId}`` (a repeat replays, a different body is ``request_mismatch``, a
#    request still in flight is ``request_in_progress``), the owner, the rules (``rc3_bible_views``), and for a drawing
#    the wall's lock at ``…/rooms/{roomId}/viewLocks/{wall}``. It records the request as ``started`` and returns what
#    the provider step needs. Nothing is sent before this commits.
# 2. The caller runs the provider. A drawing then records its stored image (``mark_view_uploaded``), so a failure
#    after that point resumes without drawing again.
# 3. ``finish_view_request`` (a transaction) registers the draft view or stores the check, and records the result;
#    ``fail_view_request`` records a failure. Either releases the wall's lock.
#
# ``view_decision`` (approve or reject a view) is one transaction. Every write is checked against the root's Bible
# collections, and the derived ``latestCheck`` is never written onto a view.
#
# RC4 E2-4b adds a third paid action, ``read_view`` (an approved view read into a read record at
# ``…/views/{viewId}/reads/{requestId}``), through the same three steps without a wall lock: a read changes no view and
# no layout. An earlier read of the same image, prompt version and model is returned at step 1 with no provider call
# (S-2).

VIEW_LOCK_TTL_SECONDS = 15 * 60  # a lock or an in-flight request older than this was abandoned by a crashed worker
STARTED, UPLOADED, DONE, FAILED = "started", "uploaded", "done", "failed"


def _when(iso: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")) if iso else None
    except ValueError:
        return None


def _stale(started_at: str | None, now: str) -> bool:
    start, current = _when(started_at), _when(now)
    return start is None or current is None or (current - start).total_seconds() > VIEW_LOCK_TTL_SECONDS


def _stage(transaction: Any, db: Any, root: str, writes: list[dict[str, Any]]) -> list[str]:
    outside = [w["path"] for w in writes if not is_bible_path(w["path"], [root])]
    if outside:
        raise DecisionRefusedError(500, "bible_path_refused", f"a view action may write only the Bible: {outside[:3]}")
    if len(writes) > WRITE_LIMIT:
        raise DecisionRefusedError(422, "too_many_writes", f"{len(writes)} writes exceed {WRITE_LIMIT}")
    for w in writes:
        data = {k: v for k, v in w["data"].items() if k != "latestCheck"} if w.get("what") == "view" else w["data"]
        target = db.document(w["path"])
        if w["op"] == "create":
            transaction.create(target, data)
        else:
            transaction.set(target, data)
    return [w["path"] for w in writes]


async def _run(db: Any, body: Any) -> dict[str, Any]:
    """Run one transactional function with the API's error mapping."""
    transaction = db.transaction(max_attempts=MAX_ATTEMPTS)
    try:
        return await firestore.async_transactional(body)(transaction)
    except (DecisionRefusedError, BindingError):
        raise
    except gexc.AlreadyExists as err:
        raise DecisionRefusedError(409, "view_conflict", "another request wrote first: reload") from err
    except gexc.Aborted as err:
        raise DecisionRefusedError(503, "bible_busy", "the room is busy: try again") from err
    except ValueError as err:
        if isinstance(err.__cause__, gexc.Aborted):
            raise DecisionRefusedError(503, "bible_busy", "the room is busy: try again") from err
        raise


def _paths(root: str, env_id: str, room_id: str, request_id: str) -> dict[str, str]:
    env_path = f"{root}/environments/{env_id}"
    room_path = f"{env_path}/rooms/{room_id}"
    return {"env": env_path, "room": room_path, "request": f"{room_path}/viewRequests/{request_id}"}


def _replay(prior: dict[str, Any], body_hash: str, now: str) -> dict[str, Any]:
    """What a repeat of a view request returns. Raises for a mismatch, a request still in flight, or one abandoned
    in flight (older than the TTL): it never restarts, because a new paid call needs a new requestId."""
    if prior.get("requestHash") != body_hash:
        raise DecisionRefusedError(409, "request_mismatch", "this requestId was already used for a different request")
    state = prior.get("state")
    if state in (DONE, FAILED):
        return {**(prior.get("result") or {}), "state": state, "replayed": True, "written": []}
    if state == UPLOADED:
        return {"state": UPLOADED, "resume": True, "request": prior, "replayed": True, "written": []}
    if state == STARTED and not _stale(prior.get("at"), now):
        raise DecisionRefusedError(409, "request_in_progress", "this request is still running")
    raise DecisionRefusedError(409, "request_abandoned",
                               "this request was interrupted: send a new requestId to try again (a new paid call)")


async def begin_view_request(db: Any, *, root: str, env_id: str, room_id: str, action: str, by: str, at: str,
                             request_id: str, body_hash: str, frozen: frozenset[str] | set[str],
                             args: dict[str, Any]) -> dict[str, Any]:
    """Step 1 of a paid view action (``draw_view``, ``check_view`` or ``read_view``): validate and record the request
    before any provider is called. Returns ``{state: "started", plan}``, or a replay (``state`` done, failed, or
    uploaded with ``resume``). ``args``: a drawing's ``wall``, ``note``, ``model`` and ``estimateUsd``; a check's
    ``viewId``, ``model`` and ``estimateUsd``; a read's ``viewId``, ``model``, ``promptVersion`` and ``estimateUsd``.
    A read whose image was already read with the same prompt version and model is recorded as done with that read
    (``cached``) and no plan: the caller calls no provider (S-2)."""
    if action not in ("draw_view", "check_view", bible_read.READ_ACTION):
        raise DecisionRefusedError(422, "action_not_allowed", f"{action!r} is not a paid view action")
    ref = review.room_ref(root, env_id, room_id)
    refusal = bible_views.frozen_refusal(action, ref, frozen)
    if refusal:  # before any read (V-10: drawing and checking are pending data, so this is never hit today)
        raise DecisionRefusedError(409, refusal["code"], refusal["message"])
    p = _paths(root, env_id, room_id, request_id)

    async def body(transaction: Any) -> dict[str, Any]:
        reads = _Reads(db, transaction)
        prior = await reads.get(p["request"])
        if prior is not None:
            if prior.get("action") != action:  # E2-4b: a read and a check have the same body fields
                raise DecisionRefusedError(409, "request_mismatch",
                                           "this requestId was already used for a different request")
            return _replay(prior, body_hash, at)
        room = await reads.get(p["room"])
        if room is None:
            raise DecisionRefusedError(404, "not_found", "no such room")
        require_owner(by, ((await reads.get(root)) or {}).get("ownerId"))
        number = int(room.get("currentVersion") or 1)
        version = await reads.get(f"{p['room']}/versions/{number}") or {}
        views = await _views_with_checks(reads, p["env"], room_id)
        writes: list[dict[str, Any]] = []
        record = {"requestId": request_id, "requestHash": body_hash, "action": action, "by": by, "at": at,
                  "state": STARTED, "model": args["model"], "estimateUsd": args.get("estimateUsd"),
                  "layoutVersion": number}
        if action == "draw_view":
            wall, note = args["wall"], bible_views.clean_note(args.get("note"))
            drawable = bible_views.require_drawable(room, version, views, wall, note)
            lock_path = f"{p['room']}/viewLocks/{wall}"
            lock = await reads.get(lock_path)
            if lock and lock.get("state") == "active" and lock.get("requestId") != request_id \
                    and not _stale(lock.get("startedAt"), at):
                raise DecisionRefusedError(409, "wall_busy", f"the {wall} wall is being drawn by another request")
            new_view = bible_views.view_id(room_id, request_id)
            proposal, master = drawable["proposal"], drawable["master"]
            plan = {"wall": wall, "viewId": new_view, "imageKey": bible_views.image_key(root, env_id, new_view),
                    "prompt": bible_views.draw_prompt(room, wall, proposal["expectedObjects"], proposal["finish"], note,
                                                      sides=bible_views.side_walls(version, wall)),
                    "note": note, "referenceViewId": master["viewId"], "referenceImageRef": master["imageRef"],
                    "aspectRatio": bible_views.ASPECT_RATIO, "model": args["model"]}
            writes.append({"op": "set", "path": lock_path, "what": "lock",
                           "data": {"wall": wall, "requestId": request_id, "state": "active", "startedAt": at}})
        elif action == bible_read.READ_ACTION:
            target = next((v for v in views if v.get("viewId") == args["viewId"]), None)
            bible_read.require_readable(target)
            earlier = await reads.all(f"{p['env']}/views/{target['viewId']}/reads")
            cached = bible_read.cached_read(earlier, target, args["model"], args["promptVersion"])
            if cached is not None:  # S-2: the same image, prompt version and model were read already
                result = {"action": action, "viewId": target["viewId"], "wall": bible_views.faces(target),
                          "readId": cached["readId"], "cached": True, "costUsd": 0.0}
                writes.append({"op": "set", "path": p["request"], "what": "request",
                               "data": {**record, "state": DONE, "doneAt": at, "result": result}})
                written = _stage(transaction, db, root, writes)
                return {**result, "state": DONE, "replayed": False, "written": written}
            plan = {"viewId": target["viewId"], "wall": bible_views.faces(target), "imageRef": target["imageRef"],
                    "payload": bible_read.read_payload(room), "model": args["model"],
                    "promptVersion": args["promptVersion"]}
        else:
            target = next((v for v in views if v.get("viewId") == args["viewId"]), None)
            bible_views.require_checkable(target)
            plan = {"viewId": target["viewId"], "wall": bible_views.faces(target), "imageRef": target["imageRef"],
                    "payload": bible_views.check_payload(version, bible_views.faces(target)), "model": args["model"]}
        writes.append({"op": "set", "path": p["request"], "what": "request", "data": {**record, "plan": plan}})
        written = _stage(transaction, db, root, writes)
        return {"state": STARTED, "plan": plan, "replayed": False, "written": written}

    return await _run(db, body)


async def mark_view_uploaded(db: Any, *, root: str, env_id: str, room_id: str, request_id: str, image_ref: str,
                             cost_usd: float, model: str) -> dict[str, Any]:
    """Step 2 of a drawing: the image is stored and paid for, so a later failure resumes without drawing again."""
    p = _paths(root, env_id, room_id, request_id)

    async def body(transaction: Any) -> dict[str, Any]:
        prior = await _Reads(db, transaction).get(p["request"])
        if prior is None or prior.get("action") != "draw_view" or prior.get("state") != STARTED:
            raise DecisionRefusedError(409, "request_state", "the drawing is not in progress")
        record = {**prior, "state": UPLOADED, "imageRef": image_ref, "costUsd": cost_usd, "drawnModel": model}
        written = _stage(transaction, db, root, [{"op": "set", "path": p["request"], "what": "request", "data": record}])
        return {"state": UPLOADED, "request": record, "written": written}

    return await _run(db, body)


async def finish_view_request(db: Any, *, root: str, env_id: str, room_id: str, request_id: str, at: str,
                              reply: dict[str, Any] | None = None, cost_usd: float | None = None) -> dict[str, Any]:
    """Step 3: register the drawn draft view (from the uploaded request) or store the check (``reply``), record the
    request as done, release the wall's lock, and write one ``bibleRuns`` audit record."""
    p = _paths(root, env_id, room_id, request_id)

    async def body(transaction: Any) -> dict[str, Any]:
        reads = _Reads(db, transaction)
        prior = await reads.get(p["request"])
        if prior is None:
            raise DecisionRefusedError(404, "not_found", "no such view request")
        if prior.get("state") == DONE:
            return {**(prior.get("result") or {}), "state": DONE, "replayed": True, "written": []}
        plan, action = prior.get("plan") or {}, prior.get("action")
        writes: list[dict[str, Any]] = []
        if action == "draw_view":
            if prior.get("state") != UPLOADED:
                raise DecisionRefusedError(409, "request_state", "the drawing has no stored image yet")
            doc = bible_views.new_view(
                env_id=env_id, room_id=room_id, wall=plan["wall"], view=plan["viewId"], image_ref=prior["imageRef"],
                key=plan["imageKey"], by=prior["by"], at=at, model=prior.get("drawnModel") or plan["model"],
                prompt=plan["prompt"], reference_view_id=plan["referenceViewId"], note=plan.get("note") or "",
                cost_usd=float(prior.get("costUsd") or 0.0), request_id=request_id)
            writes.append({"op": "create", "path": f"{p['env']}/views/{plan['viewId']}", "what": "view", "data": doc})
            writes.append({"op": "set", "path": f"{p['room']}/viewLocks/{plan['wall']}", "what": "lock",
                           "data": {"wall": plan["wall"], "requestId": request_id, "state": "released",
                                    "startedAt": prior.get("at"), "releasedAt": at}})
            result = {"action": action, "viewId": plan["viewId"], "wall": plan["wall"],
                      "costUsd": float(prior.get("costUsd") or 0.0)}
        elif action == "check_view":
            if prior.get("state") != STARTED:
                raise DecisionRefusedError(409, "request_state", "the check is not in progress")
            if reply is None or bible_views.check_errors(reply):
                raise DecisionRefusedError(422, "check_reply", "the check reply is not usable")
            target = await reads.get(f"{p['env']}/views/{plan['viewId']}")
            bible_views.require_checkable(target)  # still a live draft: an approved view is never changed
            record = bible_views.check_record(view=target, request_id=request_id,
                                              version_number=prior.get("layoutVersion"), model=plan["model"],
                                              payload=plan["payload"], reply=reply, by=prior["by"], at=at,
                                              cost_usd=float(cost_usd or 0.0))
            writes.append({"op": "create", "path": f"{p['env']}/views/{plan['viewId']}/checks/{request_id}",
                           "what": "check", "data": record})
            result = {"action": action, "viewId": plan["viewId"], "wall": plan["wall"], "checkId": request_id,
                      "findings": record["findings"], "people": record["people"], "costUsd": record["costUsd"]}
        elif action == bible_read.READ_ACTION:
            if prior.get("state") != STARTED:
                raise DecisionRefusedError(409, "request_state", "the read is not in progress")
            if reply is None or rc3_places.record_errors(reply):
                raise DecisionRefusedError(422, "read_reply", "the read reply is not usable")
            target = await reads.get(f"{p['env']}/views/{plan['viewId']}")
            bible_read.require_readable(target)
            cleaned, _dropped = rc3_places.clean_record(reply)
            record = bible_read.read_record(view=target, request_id=request_id,
                                            version_number=prior.get("layoutVersion"), model=plan["model"],
                                            prompt_version=plan["promptVersion"], payload=plan["payload"],
                                            record=cleaned, by=prior["by"], at=at, cost_usd=float(cost_usd or 0.0))
            writes.append({"op": "create", "path": f"{p['env']}/views/{plan['viewId']}/reads/{request_id}",
                           "what": "read", "data": record})
            result = {"action": action, "viewId": plan["viewId"], "wall": plan["wall"], "readId": request_id,
                      "cached": False, "elements": len(record["mapped"]), "costUsd": record["costUsd"]}
        else:
            raise DecisionRefusedError(409, "request_state", f"{action!r} is not a paid view action")
        writes.append({"op": "set", "path": p["request"], "what": "request",
                       "data": {**prior, "state": DONE, "doneAt": at, "result": result}})
        writes.append({"op": "create", "path": f"{root}/bibleRuns/api_{action}_{request_id}", "what": "run", "data": {
            "runId": f"api_{action}_{request_id}", "phase": "owner-view-api", "by": prior["by"], "at": at,
            "dryRun": False, "root": root, "action": action, "result": result, "recordedAt": at,
            "created": [w["path"] for w in writes if w["op"] == "create"]}})
        written = _stage(transaction, db, root, writes)
        return {**result, "state": DONE, "replayed": False, "written": written}

    return await _run(db, body)


async def fail_view_request(db: Any, *, root: str, env_id: str, room_id: str, request_id: str, at: str, error: str,
                            cost_usd: float | None = None) -> dict[str, Any]:
    """Record a failed provider step (and release a drawing's wall). A repeat of the request replays the failure."""
    p = _paths(root, env_id, room_id, request_id)

    async def body(transaction: Any) -> dict[str, Any]:
        prior = await _Reads(db, transaction).get(p["request"])
        if prior is None or prior.get("state") not in (STARTED, UPLOADED):
            raise DecisionRefusedError(409, "request_state", "the request is not in progress")
        plan = prior.get("plan") or {}
        result = {"action": prior.get("action"), "error": str(error)[:500], "costUsd": cost_usd}
        writes = [{"op": "set", "path": p["request"], "what": "request",
                   "data": {**prior, "state": FAILED, "failedAt": at, "result": result}}]
        if prior.get("action") == "draw_view" and plan.get("wall"):
            writes.append({"op": "set", "path": f"{p['room']}/viewLocks/{plan['wall']}", "what": "lock",
                           "data": {"wall": plan["wall"], "requestId": request_id, "state": "released",
                                    "startedAt": prior.get("at"), "releasedAt": at}})
        written = _stage(transaction, db, root, writes)
        return {**result, "state": FAILED, "written": written}

    return await _run(db, body)


async def view_decision(db: Any, *, root: str, env_id: str, room_id: str, action: str, by: str, at: str,
                        request_id: str, body_hash: str, frozen: frozenset[str] | set[str],
                        args: dict[str, Any]) -> dict[str, Any]:
    """Approve or reject one draft view in one transaction (V-10): the freeze first (``approve_view``), then the
    request record (a repeat replays), the owner and the view rules; the view, the request and one ``bibleRuns``
    record are written together. ``args``: ``viewId``, ``reason`` and, for an approval, ``overrideReason``."""
    if action not in ("approve_view", "reject_view"):
        raise DecisionRefusedError(422, "action_not_allowed", f"{action!r} is not a view decision")
    ref = review.room_ref(root, env_id, room_id)
    refusal = bible_views.frozen_refusal(action, ref, frozen)
    if refusal:  # before any read (E2-D1)
        raise DecisionRefusedError(409, refusal["code"], refusal["message"])
    p = _paths(root, env_id, room_id, request_id)

    async def body(transaction: Any) -> dict[str, Any]:
        reads = _Reads(db, transaction)
        prior = await reads.get(p["request"])
        if prior is not None:
            if prior.get("requestHash") != body_hash:
                raise DecisionRefusedError(409, "request_mismatch",
                                           "this requestId was already used for a different request")
            return {**(prior.get("result") or {}), "replayed": True, "written": []}
        room = await reads.get(p["room"])
        if room is None:
            raise DecisionRefusedError(404, "not_found", "no such room")
        owner_id = ((await reads.get(root)) or {}).get("ownerId")
        views = await _views_with_checks(reads, p["env"], room_id)
        target = next((v for v in views if v.get("viewId") == args["viewId"]), None)
        if action == "approve_view":
            doc = bible_views.approve_view(target, (target or {}).get("latestCheck"), by=by, owner_id=owner_id, at=at,
                                           reason=args["reason"], current_version=int(room.get("currentVersion") or 1),
                                           override_reason=args.get("overrideReason"))
        else:
            doc = bible_views.reject_view(target, by=by, owner_id=owner_id, at=at, reason=args["reason"])
        result = {"action": action, "viewId": doc["viewId"], "wall": bible_views.faces(doc),
                  "approval": doc["approval"]}
        writes = [{"op": "set", "path": f"{p['env']}/views/{doc['viewId']}", "what": "view", "data": doc},
                  {"op": "create", "path": p["request"], "what": "request",
                   "data": {"requestId": request_id, "requestHash": body_hash, "action": action, "by": by, "at": at,
                            "state": DONE, "result": result}},
                  {"op": "create", "path": f"{root}/bibleRuns/api_{action}_{request_id}", "what": "run", "data": {
                      "runId": f"api_{action}_{request_id}", "phase": "owner-view-api", "by": by, "at": at,
                      "dryRun": False, "root": root, "action": action, "result": result, "recordedAt": at,
                      "updated": [f"{p['env']}/views/{doc['viewId']}"]}}]
        written = _stage(transaction, db, root, writes)
        return {**result, "replayed": False, "written": written}

    return await _run(db, body)


# --- read-only views for the API -------------------------------------------------------------------------------------


async def read_doc(db: Any, path: str) -> dict[str, Any] | None:
    snapshot = await db.document(path).get()
    return snapshot.to_dict() if snapshot.exists else None


async def view_reads(db: Any, root: str, env_id: str, view_id: str) -> list[dict[str, Any]]:
    """RC4 E2-4b: a view's stored reads (``…/views/{viewId}/reads``)."""
    return [d.to_dict() async for d in db.collection(f"{root}/environments/{env_id}/views/{view_id}/reads").stream()]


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
