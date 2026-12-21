"""Step 3 M1-6 (S3-101), phase 2: the store of records. It reads a record's history, asks the accepted planner
(``rc3_step3_store_plan``) what to write, and writes exactly that in one short transaction. Wired into nothing.

**Phase 2's scope (owner authorization, 2026-11-26).** ``create`` and ``change`` only, and no quoted fact. Whatever it is
asked, the store gives the planner no owner (``owner_id=None``: who approves is open, so nothing is settled beyond a line
under decision A), no link (``links=[]``: links are phase 3), no text (``texts=None``: D-1 is open, so M1-3 refuses every
quote) and no episode (decision D). ``approve``, ``discard`` and ``confirm`` are refused: ``NOT_IN_PHASE``. It reads no
project or series document. Where records live (Q13) is ``root`` and who asks is ``by``, both given by the server caller,
never by the request.

**It decides nothing.** Every rule is M1-3's and every limit the planner's (decisions 7, A and C). The store adds no field
to what the planner sized, converts no value, and writes nowhere but in the plan.

**It builds no Firestore client.** It is given one; in phase 2 only tests do that, against a local emulator.

Step 2.1: a request's intake, the planner's input, the server's time, the checks a plan meets before it is staged (its
paths, its operations, Firestore's own rules for values), the staging of its writes, and what each error means.
Step 2.2: reading. A record is read as one moment (``snapshot``), in a read-only transaction: Firestore refuses any write in
it and takes no lock for it. Each document is handed on exactly as it was read; one at an address it does not belong to is
named, never skipped. A record read for a page (``read_record``) says what is wrong with it, and nothing is ever repaired.
Step 2.3: writing, one attempt (``submit``). The plan is made from a snapshot, outside any transaction. Then one short
transaction reads every document the plan writes: one to be created must still be absent, one to be set must still be
exactly what the plan was made from (equal in kind too). Only then are the plan's writes staged, and they commit together or
not at all. A request done before gets its stored answer; another one under its ID is refused.
Step 2.4: retries. An attempt that collided before its commit, or a read Firestore did not answer, is tried again: after a
random wait, the record is read and the request planned again, from the start. The store never rewrites a request, so a
change that met another's commit is ``STALE`` when it is planned again (its writer reads and asks again). At most 8
attempts, none begun after 20 s; then ``busy``.
After the reviews of step 2.4: **any failure once a commit was handed to Firestore may hide a stored commit**, whatever
the answer was (the SDK's transport can send the same commit twice, and the answer that comes back may be the second
sending's). Such a commit stays in doubt until one reading of the record at one moment settles it: this call's own request
record (``written``), the same request stored by another call (``repeat``), another request under its ID
(``REQUEST_MISMATCH``), or a document it would create taken by another commit while this request has no record (it can never
be applied: not written). While a commit is in doubt no result says "not written" (``IN_DOUBT``).
Step 2.6: planning off the event loop. Every plan, and the replay of a record read for a page, runs in the store's own
planning threads (``PLAN_THREADS``), timed there; the event loop goes on answering every other request meanwhile (case 19).
**What is bounded in time:** each Firestore read or write transaction the store runs, its public ``snapshot`` included
(``CALL_S`` each; within ``submit`` none past ``TOTAL_S`` from the request's start). **What is not:** planning (decision B):
a thread cannot be stopped, so a plan runs to its end and one over ``SLOW_PLAN_S`` is logged, never given up; and the end
of an operation the store abandoned (the SDK may still roll it back, on its own, after the store has answered).
"""

from __future__ import annotations

import asyncio
import copy
import functools
import hashlib
import json
import logging
import math
import random
import re
import threading
import time
from collections.abc import Callable, Iterable
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, TypeVar

from google.api_core import exceptions as gexc
from google.cloud.firestore_v1.async_transaction import async_transactional

from app.core import rc3_step3_approvers as approvers
from app.core import rc3_step3_link_plan as linkplan
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_scope as scope
from app.core import rc3_step3_store_plan as planner
from app.core import rc3_step3_versions as versions

PHASE_KINDS = (planner.CREATE, planner.CHANGE, *planner.CLOSING)  # phase 5 (A-08): every kind of request
NOT_IN_PHASE = "NOT_IN_PHASE"  # a request of a kind the store does not carry out (none since phase 5)
NOT_APPROVER = "NOT_APPROVER"  # a person not on the approver allowlist, or a decision asked by anyone but an approver
SESSION_REF = "SESSION_REF"  # a decision without the non-secret reference of its session (AR-b)
STORE_WRITES = "STORE_WRITES"  # a plan whose writes are not those of one decision of one record
STORE_SHAPE = "STORE_SHAPE"  # a value Firestore would refuse at the commit
COLLIDED = "COLLIDED"  # a document the plan writes changed after the plan was made
FIRESTORE_REFUSED = "FIRESTORE_REFUSED"  # Firestore refused the commit or the access (a defect or a configuration)
STORE_SCOPE = "STORE_SCOPE"  # a record read without its project and pin (phase 4)

logger = logging.getLogger(__name__)

WRITTEN, REPEAT, REFUSED, BUSY = "written", "repeat", "refused", "busy"
# What an error means for the request (``classify``).
REFUSE, RETRY, DEFECT, CONFIGURATION, RAISE = "refuse", "retry", "defect", "configuration", "raise"


class StoreDefect(Exception):
    """What the store will not stage because it points at a defect, never at the request: a write the plan should not have
    made, or a value Firestore would refuse at the commit. Nothing is written."""

    def __init__(self, code: str, message: str, **detail: Any):
        super().__init__(f"{code}: {message}")
        self.code, self.detail = code, detail


@dataclass(frozen=True)
class StoreResult:
    """What became of a request. ``written``: its decision is stored, by this call. ``repeat``: the same request was
    stored by another call (before this one, or while this one's own commit failed), and this is the answer it had.
    ``refused``: nothing was written, and ``code`` says why (``defect``: the reason is in code, not in the request).
    ``busy``: it collided with other writes, Firestore did not answer, or the time ran out; ``code`` says which, and
    ``detail["written"]`` says whether anything of it may be stored: ``False`` only when no commit of this call can be
    stored; ``"unknown"`` (code ``IN_DOUBT``) when one may be and no reading has settled it. The same request again tells: a
    request done before gets its stored answer and is never done twice. ``written`` with ``detail["found"]``: this call's
    own commit, whose answer was lost, settled by its request record (the one this call planned: same time, same answer;
    the record keeps the answer, not the notes). ``attempts``: the write transactions begun."""

    outcome: str
    answer: dict[str, Any] | None = None
    code: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    notes: list[dict[str, Any]] = field(default_factory=list)
    defect: bool = False
    attempts: int = 0


def result_of_plan(planned: dict[str, Any], attempts: int) -> StoreResult:
    """A plan that was carried out: its writes committed (``write``), or the stored answer of a repeat."""
    outcome = {"write": WRITTEN, "repeat": REPEAT}[planned["outcome"]]
    return StoreResult(outcome, answer=dict(planned["answer"]), notes=list(planned.get("notes", [])), attempts=attempts)


def result_of_refusal(err: planner.PlanError | StoreDefect, attempts: int) -> StoreResult:
    return StoreResult(REFUSED, code=err.code, detail=dict(err.detail), notes=list(getattr(err, "notes", [])),
                       defect=isinstance(err, StoreDefect), attempts=attempts)


# --- a request, and what the planner is given ------------------------------------------------------------------


def intake(raw: bytes) -> dict[str, Any]:
    """A request as it was received: the planner's own reading of the bytes (their size as they arrived, one value per
    field, no JSON constants, its own fields and no others), and only a kind that phase 2 carries out."""
    request = planner.read_request(raw)
    _require_phase(request)
    return request


def _require_phase(request: dict[str, Any]) -> None:
    if request.get("kind") not in PHASE_KINDS:
        raise planner.PlanError(NOT_IN_PHASE, "this kind of request is not carried out by the store",
                                kind=request.get("kind"))


def server_time(now: Callable[[], datetime] | None = None) -> str:
    """The server's time, in the one form M1-1 takes: UTC, to the microsecond, with its offset."""
    moment = now() if now is not None else datetime.now(timezone.utc)
    if not isinstance(moment, datetime) or moment.utcoffset() is None:
        raise ValueError("the server's time is a moment with its time zone")
    return moment.astimezone(timezone.utc).isoformat(timespec="microseconds")


@dataclass(frozen=True)
class Decider:
    """What the server says of who asks, beyond ``by`` (phase 5, A-08): the owner the planner is given (the writer's user ID
    when it is on the approver allowlist, else None), and the marks a decision of theirs carries (its identity mark and
    session reference), else None."""

    owner_id: str | None = None
    marks: dict[str, str] | None = None


NOBODY = Decider()


def decider_of(request: dict[str, Any], by: str, allowed: frozenset[str], session_ref: Any) -> Decider:
    """Who may decide in this request, from the server's word only. A person not on the allowlist is refused for every
    request (machine-write review (a), condition 3); an approve, discard or confirmation is refused unless its writer is
    on the allowlist and its session reference has the form AR-b gives it. Nothing is read for any of it."""
    if approvers.is_refused_person(by, allowed):
        raise planner.PlanError(NOT_APPROVER, "only an approver writes canon", by=by)
    owner_id = approvers.approver_id(by, allowed)
    if request.get("kind") not in planner.CLOSING:
        return Decider(owner_id=owner_id)
    if owner_id is None:
        raise planner.PlanError(NOT_APPROVER, "only an approver decides", by=by, kind=request.get("kind"))
    if not approvers.is_reference(session_ref):
        raise planner.PlanError(SESSION_REF, "a decision records the reference of its session")
    return Decider(owner_id=owner_id, marks=approvers.marks(session_ref))


def approvers_of(given: Iterable[str] | None) -> frozenset[str]:
    """The allowlist a store holds: the IDs it is given (each one of the form a user ID takes), or the configured one."""
    if given is None:
        return approvers.configured()
    ids = frozenset(given)
    if ids != approvers.allowlist(",".join(i for i in ids if isinstance(i, str))) or not all(isinstance(i, str) for i in ids):
        raise ValueError("an approver is named by a user ID")
    return ids


def planner_inputs(*, root: str, by: str, at: str, stored: dict[str, Any], repeat: dict[str, Any] | None,
                   decider: Decider = NOBODY, kind: str | None = None, links: Iterable[Any] = (),
                   texts: versions.Texts | None = None) -> dict[str, Any]:
    """Everything the planner is given besides the request. ``texts``: the story texts a quote is checked against, read by
    the server's own caller (none: D-1, M1-3 refuses every quote); the
    owner and the marks only as ``decider_of`` made them; an episode only for a confirmation, the project of the root
    itself (U-2: an episode is a project); the limits are the decided ones."""
    episode_root = root if kind == planner.CONFIRM and not planner.from_series(root) else None
    return {"root": root, "stored": stored, "by": by, "at": at, "owner_id": decider.owner_id, "links": list(links), "texts": texts,
            "episode_root": episode_root, "episode": None if episode_root is None else planner.episode_of(episode_root),
            "repeat": repeat, "limits": planner.LIMITS, "marks": decider.marks}


def plan_request(request: dict[str, Any], *, root: str, by: str, at: str, stored: dict[str, Any],
                 repeat: dict[str, Any] | None, decider: Decider = NOBODY, links: Iterable[Any] = (),
                 texts: versions.Texts | None = None) -> dict[str, Any]:
    """What a request writes, planned from what was read (outside any transaction) and checked before it is staged.
    Refused with the planner's ``PlanError``, or a ``StoreDefect`` when the plan itself is wrong."""
    _require_phase(request)
    planned = planner.plan(request, **planner_inputs(root=root, by=by, at=at, stored=stored, repeat=repeat,
                                                     decider=decider, kind=request.get("kind"), links=links, texts=texts))
    if not isinstance(planned, dict) or planned.get("outcome") not in ("write", "repeat"):
        raise StoreDefect(STORE_WRITES, "the planner answered with something that is neither writes nor a repeat")
    if planned["outcome"] == "write":
        require_writes(planned["writes"], root=root, key=request["recordKey"], request_id=request["requestId"])
    return planned


# --- what a plan may write ----------------------------------------------------------------------------------------

_OWN = r"(?:/(?:versions|decisions)/[0-9]{6}|/requests/[A-Za-z0-9_-]{8,128})?"
_MOST_ERRORS = 20


def write_errors(writes: Any, *, root: str, key: str, request_id: str) -> list[str]:
    """What is wrong with a plan's writes, or []. One decision of one record: its head, its versions, one new entry and
    one new request record; each written once; an entry and a request record created, never written over; each in the
    store's form; nothing anywhere else, a link neither (phase 2 has none)."""
    if not isinstance(writes, list) or not writes:
        return ["a plan writes its record's documents"]
    head, own = planner.record_path(root, key), re.compile(re.escape(planner.record_path(root, key)) + _OWN)
    out: list[str] = []
    seen: dict[str, str] = {}
    for i, write in enumerate(writes):
        if not isinstance(write, dict) or set(write) != {"op", "path", "data"}:
            out.append(f"writes[{i}]: not a write")
            continue
        op, path, data = write["op"], write["path"], write["data"]
        if op not in ("create", "set"):
            out.append(f"writes[{i}]: {op!r} is neither a create nor a set")
        if not isinstance(path, str) or not own.fullmatch(path) or not planner.is_store_path(
                path, root=root, key=key, episode_root=None):
            out.append(f"writes[{i}]: not one of this record's documents")
            continue
        if path in seen:
            out.append(f"writes[{i}]: {path} is written twice")
        seen[path] = op
        if ("/decisions/" in path or "/requests/" in path) and op != "create":
            out.append(f"writes[{i}]: {path} is created, never written over")
        if not isinstance(data, dict) or set(data) != {"doc", "meta"}:
            out.append(f"writes[{i}]: not in the store's form")
        else:
            out += [f"writes[{i}].{error}" for error in firestore_value_errors(data)]
    if head not in seen:
        out.append("the record's head is not written")
    if sum("/decisions/" in path for path in seen) != 1:
        out.append("a plan adds one entry to the log")
    if seen.get(planner.request_path(root, key, request_id)) != "create":
        out.append("the request is recorded with what it wrote")
    if sum("/requests/" in path for path in seen) != 1:
        out.append("a plan records one request")
    return out[:_MOST_ERRORS]


def require_writes(writes: Any, *, root: str, key: str, request_id: str) -> None:
    errors = write_errors(writes, root=root, key=key, request_id=request_id)
    if errors:
        raise StoreDefect(STORE_WRITES, "the plan's writes are not one decision of this record", errors=errors)


# Firestore's own rules for what a document may hold (documented; checked on the emulator in step 2.5): fields 20 deep at
# most (the emulator took 21 levels, preflight P5), no array directly inside an array, 64-bit integers, field names of at
# most 1,500 bytes and not of the form ``__…__``. The store also writes no value that JSON cannot hold.
MAX_DEPTH = 20
_INT64 = 2**63
_FIELD_NAME_BYTES = 1500
_RESERVED = re.compile(r"__.*__", re.DOTALL)


def firestore_value_errors(data: dict[str, Any]) -> list[str]:
    """What of a document Firestore would refuse at the commit, or the store does not write; [] when nothing is."""
    out: list[str] = []

    def name_error(name: Any) -> str | None:
        if not isinstance(name, str) or not name:
            return "a field name is a word"
        try:
            size = len(name.encode("utf-8"))
        except UnicodeEncodeError:
            return "a field name is UTF-8"
        if size > _FIELD_NAME_BYTES:
            return f"a field name of {size} bytes"
        return "a field name of the form __…__" if _RESERVED.fullmatch(name) else None

    def walk(value: Any, where: str, depth: int, in_array: bool) -> None:
        """``depth``: of the field ``where`` (``a.b.c`` is 3; an array's item is one more than its array)."""
        if len(out) >= _MOST_ERRORS:
            return
        if depth > MAX_DEPTH:
            out.append(f"{where}: nested deeper than {MAX_DEPTH}")
        elif value is None or isinstance(value, bool):
            return
        elif isinstance(value, int):
            if not -_INT64 <= value < _INT64:
                out.append(f"{where}: an integer beyond 64 bits")
        elif isinstance(value, float):
            if not math.isfinite(value):
                out.append(f"{where}: a number JSON cannot hold")
        elif isinstance(value, str):
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                out.append(f"{where}: a text that is not UTF-8")
        elif isinstance(value, (dict, list)):
            if isinstance(value, list):
                if in_array:
                    out.append(f"{where}: an array directly inside an array")
                for i, inner in enumerate(value):
                    walk(inner, f"{where}[{i}]", depth + 1, True)
            else:
                for name, inner in value.items():
                    error = name_error(name)
                    if error:
                        out.append(f"{where}: {error}")
                    else:
                        walk(inner, f"{where}.{name}", depth + 1, False)
        else:
            out.append(f"{where}: a {type(value).__name__}, which the store does not write")

    if not isinstance(data, dict):
        return ["a document is a map"]
    for name, value in data.items():
        error = name_error(name)
        if error:
            out.append(error)
        else:
            walk(value, name, 1, False)
    return out[:_MOST_ERRORS]


def stage_writes(transaction: Any, document: Callable[[str], Any], writes: list[dict[str, Any]]) -> None:
    """Hands each planned write to the transaction as it is: a create or a set (never merged), in the plan's order, nothing
    added and nothing else. ``document`` makes a reference of a path. Every write is looked at before the first is staged."""
    if not isinstance(writes, list) or any(not isinstance(w, dict) or w.get("op") not in ("create", "set") for w in writes):
        raise StoreDefect(STORE_WRITES, "a plan's writes are creates and sets")
    for write in writes:
        ref = document(write["path"])
        if write["op"] == "create":
            transaction.create(ref, write["data"])
        else:
            transaction.set(ref, write["data"])


# --- what an error means ------------------------------------------------------------------------------------------

# The google-cloud-firestore message when a transaction's attempts are used up (2.34.1); the SDK raises it as a ValueError
# chained from the last Aborted. The same reading as M0's identity save (``firestore._is_retry_exhaustion``).
_RETRIES_EXHAUSTED = "Failed to commit transaction in "


def transaction_error(exc: BaseException) -> BaseException:
    """The error that ended a transaction. The SDK rolls back before it raises, so when that rollback fails too, its error
    is raised with the one before it as its context: the earliest one says what happened. The gRPC error each of the SDK's
    errors is made from is not one of them. (The same reading as ``firestore._transaction_error``.)"""
    import grpc

    ended: BaseException = exc
    at: BaseException | None = exc
    while at is not None:
        if not isinstance(at, grpc.RpcError):
            ended = at
        at = at.__context__
    return ended


def is_retry_exhaustion(exc: BaseException) -> bool:
    return type(exc) is ValueError and isinstance(exc.__cause__, gexc.Aborted) and str(exc).startswith(_RETRIES_EXHAUSTED)


def classify(exc: BaseException) -> str:
    """What an error means for the request:

    - ``refuse``: the planner's or M1-3's refusal (``NOT_IN_PHASE`` too). Nothing was written; not tried again.
    - ``retry``: it collided (``Aborted``, a create that met a document, the SDK's attempts used up), Firestore did not
      answer in time, or the store gave up waiting (``StoreTimeout``). Nothing that was planned can be written twice: the
      request record makes a repeat a repeat. Whether a failure after the commit was sent may hide a stored commit is the
      loop's to settle (``Rc3Step3Store.submit``), not this table's.
    - ``defect``: the store's own check, or Firestore refusing at the commit (``InvalidArgument``). Logged; not tried again.
    - ``configuration``: no permission. Logged; not tried again.
    - ``raise``: anything else, which is a bug.
    """
    ended = transaction_error(exc)
    if isinstance(ended, planner.PlanError):
        return REFUSE
    if isinstance(ended, StoreDefect) or isinstance(ended, gexc.InvalidArgument):
        return DEFECT
    if isinstance(ended, (gexc.Aborted, gexc.AlreadyExists, gexc.DeadlineExceeded, gexc.ServiceUnavailable, StoreTimeout)) or (
            is_retry_exhaustion(ended)):
        return RETRY
    if isinstance(ended, (gexc.PermissionDenied, gexc.Unauthenticated)):
        return CONFIGURATION
    return RAISE


# --- reading (step 2.2) -------------------------------------------------------------------------------------------

_NUMBER = re.compile(r"[0-9]{6}")


@dataclass(frozen=True)
class Snapshot:
    """A record as it was at one moment. ``stored``: ``{"head", "versions", "decisions"}``, each document exactly as it
    was read (the planner's ``stored``), versions and entries in the order of their numbers. ``repeat``: the request record
    that was asked for, as read, or None. ``errors``: each document that stands at an address it does not belong to; it is
    in ``stored`` all the same, for nothing is skipped. ``present``: the address of every document that was there, as
    Firestore named it (what settles a commit in doubt, ``still_in_doubt``). ``scope`` (phase 4, A-07): the project's
    document and its pin as read at the same moment, each None when it is not there; None itself when they were not read
    (a series root: the store reads nothing of one)."""

    stored: dict[str, Any]
    repeat: dict[str, Any] | None
    errors: list[str]
    present: frozenset[str] = frozenset()
    scope: tuple[Any, Any] | None = None
    link: Any = None  # phase 3 (A-06): the project's link to the record, as stored (None: there is none, or not read)


def snapshot_of(head: dict[str, Any] | None, versions_read: list[tuple[str, Any]], decisions_read: list[tuple[str, Any]],
                repeat: dict[str, Any] | None, *, present: Iterable[str] = (),
                scope: tuple[Any, Any] | None = None, link: Any = None) -> Snapshot:
    """What was read, as the planner takes it. ``versions_read`` and ``decisions_read``: (document ID, data) pairs in any
    order. ``present``: the addresses of the documents that were there. Nothing is converted, repaired or left out."""
    errors: list[str] = []
    lists: dict[str, list[Any]] = {}
    for name, items, number in (("versions", versions_read, "version"), ("decisions", decisions_read, "n")):
        ordered = sorted(items, key=lambda item: item[0])
        for doc_id, data in ordered:
            doc = data.get("doc") if isinstance(data, dict) else None
            held = doc.get(number) if isinstance(doc, dict) else None
            if not _NUMBER.fullmatch(doc_id) or doc_id == "000000":
                errors.append(f"{name}/{doc_id}: not the number of a document")
            elif type(held) is not int or f"{held:06d}" != doc_id:
                errors.append(f"{name}/{doc_id}: holds {number} {_short_value(held)}")
        lists[name] = [data for _, data in ordered]
    return Snapshot({"head": head, "versions": lists["versions"], "decisions": lists["decisions"]}, repeat, errors,
                    frozenset(present), scope, link)


def scope_read(snapshot: Snapshot) -> tuple[Any, Any]:
    """The project and its pin, as the snapshot read them. A snapshot that did not read them is a defect of the store."""
    if snapshot.scope is None:
        raise StoreDefect(STORE_SCOPE, "the record was read without its project and pin")
    return snapshot.scope


def _short_value(value: Any) -> str:
    return repr(value) if value is None or isinstance(value, (bool, int, float)) else type(value).__name__


@dataclass(frozen=True)
class RecordRead:
    """A record read for a page. ``history``: M1-3's documents as they are stored, whichever rules wrote them (None when there
    is no record, or its documents are not the store's). ``newer_rules``: written by newer code, so readable and not
    changeable here. ``stored_errors``: documents that are not the store's, or not where they belong. ``seal_errors``: what
    the record's seals say (M1-3's readers). ``history_errors``: the history done again with today's rules; None when it was
    not asked for, since it replays the whole log. Nothing is repaired, whatever is found."""

    exists: bool
    history: dict[str, Any] | None
    newer_rules: bool
    stored_errors: list[str]
    seal_errors: list[str]
    history_errors: list[str] | None


def record_read(snapshot: Snapshot, *, replay: bool = False) -> RecordRead:
    stored, errors = snapshot.stored, list(snapshot.errors)
    if stored["head"] is None:
        if stored["versions"] or stored["decisions"]:
            errors.append("a record's versions or entries without its head")
        return RecordRead(False, None, False, errors, [], [] if replay else None)
    try:
        history = {"head": planner.read_doc(stored["head"]), "versions": [planner.read_doc(d) for d in stored["versions"]],
                   "decisions": [planner.read_doc(d) for d in stored["decisions"]]}
    except planner.PlanError as err:
        return RecordRead(True, None, False, [*errors, str(err)], [], None)
    documents = [stored["head"], *stored["versions"], *stored["decisions"]]
    newer = any(d["meta"]["rules"] > planner.RULES for d in documents)
    return RecordRead(True, history, newer, errors, versions.seal_errors(history),
                      versions.history_errors(history) if replay else None)


# --- writing (step 2.3) -------------------------------------------------------------------------------------------


def same(a: Any, b: Any) -> bool:
    """Equal, and equal in kind: 1 is not 1.0, and True is not 1 (a whole number stored as 2.0 makes a history unreadable,
    preflight P2). Maps are equal whatever the order of their fields; lists in their order."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[name], b[name]) for name in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    return bool(a == b)


def written_over(snapshot: Snapshot, root: str, key: str) -> dict[str, Any]:
    """What each document a plan may set was when the plan was made, by its address: the head and every version. (Entries
    and request records are only ever created.)"""
    out: dict[str, Any] = {}
    if snapshot.stored["head"] is not None:
        out[planner.record_path(root, key)] = snapshot.stored["head"]
    for stored in snapshot.stored["versions"]:
        out[planner.version_path(root, key, stored["doc"]["version"])] = stored
    return out


def watched_of(snapshot: Snapshot, root: str, key: str) -> dict[str, Any]:
    """What a record's write depends on without writing it (phase 3): the project's link to the record, as it was read
    (None: there was none). A change or a discard is planned with it, so it must be the same at the commit."""
    if planner.from_series(root):
        return {}
    return {planner.link_path(root, key): snapshot.link}


def changed_watch(watched: dict[str, Any], now: dict[str, tuple[bool, Any]]) -> str | None:
    """The first document a write depends on that is not what it was read as, or None. ``watched``: each as read (None:
    absent); ``now``: each in the transaction, as (exists, data)."""
    for path, was in watched.items():
        exists, data = now[path]
        if (was is None) != (not exists) or (was is not None and not same(data, was)):
            return path
    return None


def changed_target(writes: list[dict[str, Any]], before: dict[str, Any], now: dict[str, tuple[bool, Any]]) -> str | None:
    """The first document a plan writes that is no longer what the plan was made from, or None. ``now``: what each is in
    the transaction, as (exists, data). One to be created must still be absent; one to be set must still be there and the
    same, in kind too."""
    for write in writes:
        exists, data = now[write["path"]]
        if write["op"] == "create":
            if exists:
                return write["path"]
        elif not exists or write["path"] not in before or not same(data, before[write["path"]]):
            return write["path"]
    return None


class _Changed(Exception):
    """Inside the write transaction: a document the plan writes changed after the plan was made. Nothing is staged."""

    def __init__(self, path: str):
        super().__init__(path)
        self.path = path


class StoreTimeout(Exception):
    """A Firestore operation that did not end within its time (``bounded``). It was abandoned; if it was a commit, it may
    still be applied."""


IN_DOUBT = "IN_DOUBT"  # a commit of this call may be stored, and no reading has settled it


def result_of_ending(exc: BaseException, attempts: int) -> StoreResult:
    """What an error that ended a read or a write transaction makes of the request, as far as that attempt goes. Whether a
    commit of it may be stored is never this table's to say: the loop keeps every commit that was handed to Firestore in
    doubt until a reading settles it (``Rc3Step3Store.submit``). Defects and refused access are logged; anything the table
    does not know is raised."""
    ended = transaction_error(exc)
    if isinstance(ended, _Changed):
        return StoreResult(BUSY, code=COLLIDED, detail={"path": ended.path, "written": False}, attempts=attempts)
    meaning = classify(exc)
    if meaning == RETRY:
        cause = ended.__cause__ if is_retry_exhaustion(ended) else ended  # the SDK's "attempts used up" names its cause
        return StoreResult(BUSY, code=type(cause).__name__, detail={"written": False}, attempts=attempts)
    if meaning == REFUSE:
        return result_of_refusal(ended, attempts)
    if meaning == DEFECT and isinstance(ended, StoreDefect):
        logger.error("[RC3-STEP3-STORE] a defect stopped a write: %s %s", ended.code, ended.detail)
        return result_of_refusal(ended, attempts)
    if meaning in (DEFECT, CONFIGURATION):
        logger.error("[RC3-STEP3-STORE] Firestore refused a write: %s: %s", type(ended).__name__, ended)
        return StoreResult(REFUSED, code=FIRESTORE_REFUSED, detail={"error": type(ended).__name__,
                                                                   "message": str(ended)[:500]},
                           defect=meaning == DEFECT, attempts=attempts)
    raise exc


# --- retries and time (step 2.4, and its reviews) ------------------------------------------------------------------

# The M0 identity save's numbers (``firestore.py``, O-14), which let 12 of 12 simultaneous saves through on the emulator
# where the SDK's own retry let 1 of 6 (preflight P6, P6b). Whether they fit a real Firestore is case 21, not shown.
ATTEMPTS = 8  # in all, reading and planning again each time
FIRST_WAIT_S = 2.0  # the limit of the wait before the second attempt; doubled for each further one, up to
MAX_WAIT_S = 8.0
DEADLINE_S = 20.0  # no attempt begins after this
# What is bounded in time, and what is not. Each Firestore operation the store runs is abandoned after CALL_S: the read of a
# record (``snapshot``, also when called on its own, and so ``read_record``), one write transaction, and the reading that
# settles a commit in doubt. Within ``submit`` none runs past TOTAL_S from the request's start: the page's proxy ends a
# request at 60 s. The SDK's own retries run inside these operations and are cut off with them: the transaction-level retry
# is off (``max_attempts=1``), but the commit call keeps its transport retry (``ServiceUnavailable``, ``ResourceExhausted``),
# which no public setting of the SDK turns off; a commit it sends again is in doubt like any other. NOT bounded: planning,
# which runs in a planning thread that cannot be stopped (decision B; step 2.6, below), and the end of an operation the
# store abandoned (it is cancelled and never waited for; the SDK may still roll it back, on its own, after the store has
# answered). All four numbers are provisional (decision B): only a real Firestore and the backend's machine can confirm them.
CALL_S = 10.0
TOTAL_S = 40.0

def _consume(task: asyncio.Future) -> None:
    """The end of an abandoned operation is not waited for; its error, if any, is taken so that it is not reported."""
    if not task.cancelled():
        task.exception()


async def bounded(operation: Callable[[], Any], seconds: float) -> Any:
    """Runs one Firestore operation for at most ``seconds``. One that has not ended by then is cancelled and abandoned (the
    SDK's rollback may still run in it, on its own); it is never waited for, so nothing here lasts longer than ``seconds``.
    ``StoreTimeout`` when the time is up or none is left."""
    if seconds <= 0:
        raise StoreTimeout("no time left")
    task = asyncio.ensure_future(operation())
    try:
        done, _ = await asyncio.wait({task}, timeout=seconds)
    except asyncio.CancelledError:
        task.cancel()
        task.add_done_callback(_consume)
        raise
    if task in done:
        return task.result()
    task.cancel()
    task.add_done_callback(_consume)
    raise StoreTimeout(f"no answer within {seconds:.1f} s")


def wait_before(attempt: int, left: float, draw: Callable[[float, float], float]) -> float | None:
    """How long to wait before attempt ``attempt`` (the first never waits), or None when it may not begin: the attempts
    are used up, or no time is left. ``left``: of the request's time. ``draw(a, b)``: a random number between a and b."""
    if attempt <= 1:
        return 0.0
    if attempt > ATTEMPTS or left <= 0:
        return None
    return draw(0.0, min(MAX_WAIT_S, FIRST_WAIT_S * 2 ** (attempt - 2), left))


# --- planning off the event loop (step 2.6) ------------------------------------------------------------------------

# Planning replays a record's history (twice for a change: decision B), which is the processor's work and nothing else. On
# the event loop it held every other request of the worker for as long (case 19; step 2.5 finding S25-2: twelve plans at the
# fields line held a read past CALL_S). So the store plans, and replays a record read for a page, in threads of its own: the
# GIL is shared, so a plan still slows the loop, but it no longer stops it. A thread cannot be stopped (decision 7 §5.2; the
# phase 2 plan, section 8): a plan runs to its end whatever becomes of the request that asked for it, so none is given up
# after any time; one that took over SLOW_PLAN_S is logged as a warning, every other at debug (a request's own timing line
# stays its one line). A plan still waiting for a thread when its request is cancelled never starts. Whether planning moves
# to processes, which can be stopped, is decided with decision B's numbers (T4, step 2.7). Both numbers are provisional.
PLAN_THREADS = 2  # per process: one long plan does not hold every other, and the loop shares the GIL with only two
SLOW_PLAN_S = 1.0
PLAN_THREAD_NAME = "rc3-step3-plan"
_planning: ThreadPoolExecutor | None = None
_planning_made = threading.Lock()
_T = TypeVar("_T")


def planning_threads() -> ThreadPoolExecutor:
    """The process's planning threads (``PLAN_THREADS``), made when first needed and kept for the life of the process."""
    global _planning
    with _planning_made:
        if _planning is None:
            _planning = ThreadPoolExecutor(max_workers=PLAN_THREADS, thread_name_prefix=PLAN_THREAD_NAME)
        return _planning


async def off_the_loop(threads: Executor, work: Callable[[], _T], what: str) -> _T:
    """``work`` in one of ``threads``, timed there: its time on the clock and of the processor, and how long it waited for a
    thread (logged at debug; over ``SLOW_PLAN_S``, as a warning). What it returns is returned here, and what it raises is
    raised here. Nothing stops it once it has begun; cancelled while it still waits for a thread, it never begins."""
    asked = time.perf_counter()

    def timed() -> _T:
        began, used = time.perf_counter(), time.thread_time()
        try:
            return work()
        finally:
            took = time.perf_counter() - began
            log = logger.warning if took > SLOW_PLAN_S else logger.debug
            log("[RC3-STEP3-STORE] %s took %.3fs (processor %.3fs) in %s, after %.3fs waiting for a thread%s", what, took,
                time.thread_time() - used, threading.current_thread().name, began - asked,
                f"; over {SLOW_PLAN_S:.1f} s, and not stopped" if took > SLOW_PLAN_S else "")

    return await asyncio.get_running_loop().run_in_executor(threads, timed)


# --- commits in doubt (the re-review of step 2.4) ------------------------------------------------------------------


@dataclass(frozen=True)
class Doubt:
    """A commit of this call that was handed to Firestore and that no reading has settled. ``cause``: the error that ended
    it. ``record``: the request record it would store; its time (``at``) is this call's own plan's, so it tells this call's
    commit from another call's of the same request. ``creates``: the address of every other document it would create.
    ``answer``: what its plan answers, which is the answer its record stores."""

    cause: str
    record: Any
    creates: frozenset[str]
    answer: dict[str, Any] = field(default_factory=dict)


def doubt_of(writes: list[dict[str, Any]], request_at: str, cause: str, answer: dict[str, Any] | None = None) -> Doubt:
    """The commit in doubt that carried ``writes`` (and whose plan answered ``answer``). ``request_at``: the address of this
    request's record."""
    record = next((w["data"] for w in writes if w["op"] == "create" and w["path"] == request_at), None)
    return Doubt(cause, record, frozenset(w["path"] for w in writes if w["op"] == "create" and w["path"] != request_at),
                 dict(answer or {}))


def own_doubt(record: Any, doubts: list[Doubt]) -> Doubt | None:
    """The commit of this call whose request record ``record`` is: equal, in kind too, to what this call planned, its time
    included; None when it is no commit of this call's. (Two calls of one request planned at the same microsecond cannot be
    told apart.)"""
    if record is None:
        return None
    return next((d for d in doubts if d.record is not None and same(record, d.record)), None)


def is_mine(record: Any, doubts: list[Doubt]) -> bool:
    """The request record found is the one a commit of this call would store (``own_doubt``)."""
    return own_doubt(record, doubts) is not None


def still_in_doubt(doubts: list[Doubt], present: frozenset[str] | set[str]) -> list[Doubt]:
    """The commits in doubt that one reading at one moment, in which this request's record was NOT there, leaves open. A
    commit any of whose created documents was there can never be applied: Firestore applies a create only while its document
    is absent (the SDK sends it so), and a commit whole or not at all. Nor was it applied before, for its request record would
    be there (the store never deletes one). Every other commit stays in doubt: its record's absence proves nothing."""
    return [d for d in doubts if not (d.creates & present)]


def found_written(planned: dict[str, Any], attempts: int) -> StoreResult:
    """This call's own commit, whose answer was lost, settled by its request record: written. The record keeps the answer,
    not the plan's notes."""
    return StoreResult(WRITTEN, answer=dict(planned["answer"]), detail={"found": "its request record", "notes": "not kept"},
                       attempts=attempts)


def in_doubt(result: StoreResult, doubts: list[Doubt]) -> StoreResult:
    """A result that would say "not written", while a commit of this call may still be stored: never claimed. It becomes
    ``busy`` / ``IN_DOUBT``, with what ended the latest commit in doubt and what the last attempt came to."""
    if not doubts or result.outcome in (WRITTEN, REPEAT):
        return result
    return StoreResult(BUSY, code=IN_DOUBT, detail={"written": "unknown", "commit": doubts[-1].cause, "then": result.code},
                       attempts=result.attempts)



# --- phase 3 (A-06): an episode's links, resolved and answered ---------------------------------------------------------

RESOLVE, ANSWER, PLAN, USE = "resolve", "answer", "plan", "use"
LINK_KINDS = (RESOLVE, ANSWER, PLAN, USE)
LINK_REQUESTS = "rc3LinkRequests"
LINK_MOST_WRITES = 450  # Firestore commits at most 500 writes; a resolve that would make more is refused, never cut
_LINK_REQUEST_FIELDS = {RESOLVE: frozenset({"requestId", "kind", "reason", "run"}),
                        ANSWER: frozenset({"requestId", "kind", "reason", "run", "questionIds", "reply"}),
                        PLAN: frozenset({"requestId", "kind", "reason", "run", "links"}),
                        USE: frozenset({"requestId", "kind", "reason", "recordKey", "stateKey"})}
OWNERS_LINKS = (ANSWER, USE)  # the owner's own word on an episode's IDs: an approver, with a session reference
# FR-D1 (CD-81): who may write links its caller planned. The server's own writers only, never a person or a model: the
# first records' start (M1-5's importer). ``by`` is the server's, never the request's.
PLAN_WRITERS = frozenset({"script:import"})
TOO_MANY = "TOO_MANY"  # a plan request that would take more writes than one commit holds: refused whole, never cut
_EMPTY = {"head": None, "versions": [], "decisions": []}


def link_request_path(episode_root: str, request_id: str) -> str:
    """A link request's record: ``projects/{p}/rc3LinkRequests/{requestId}``, created once, holding its hash and answer."""
    return f"{planner._episode_root(episode_root)}/{LINK_REQUESTS}/{planner._segment(request_id, planner._REQUEST_ID, 'request ID')}"


def link_request_of(body: Any) -> dict[str, Any]:
    """A resolve, an answer or a plan as the server sends it (a dict it built: a run's entries from ``resolver.entries``,
    never a page's). Refused unless it has exactly its fields, a request ID and a reason; a plan's ``links``, each
    ``{recordKey, ids: [{id, stateKey, from}]}``, with at least one ID each. A use names a record and one of its versions."""
    kind = body.get("kind") if isinstance(body, dict) else None
    if kind not in LINK_KINDS or set(body) != _LINK_REQUEST_FIELDS[kind] or not isinstance(body.get("run", []), list) or (
            not facts_filled(body["reason"])) or not all(_is_entry(e) for e in body.get("run", [])):
        raise planner.PlanError("REQUEST", "a resolve, an answer or a plan, with exactly its fields", kind=kind)
    if kind == ANSWER and not isinstance(body["reply"], dict):
        raise planner.PlanError("REQUEST", "an answer carries the owner's reply", kind=kind)
    if kind == USE and not (facts_filled(body["recordKey"]) and facts_filled(body["stateKey"])):
        raise planner.PlanError("REQUEST", "a use names a record and the version it uses", kind=kind)
    if kind == PLAN and not _is_planned(body["links"]):
        raise planner.PlanError("REQUEST", "a plan carries the links it adds IDs to, each ID with its state and source",
                                kind=kind)
    planner._segment(body["requestId"], planner._REQUEST_ID, "request ID")
    planner._require_depth(body)
    return copy.deepcopy(body)


def _is_entry(entry: Any) -> bool:
    """One entry of a run, as ``rc3_step3_resolver.entries`` makes it."""
    return (isinstance(entry, dict) and set(entry) == {"name", "type", "role", "from", "ids"} and isinstance(entry["name"], str)
            and isinstance(entry["type"], str) and entry["from"] in ("glossary", "script") and isinstance(entry["ids"], list)
            and bool(entry["ids"]) and all(isinstance(v, dict) and set(v) == {"id", "ageCategory"} and facts_filled(v["id"])
                                           for v in entry["ids"]))


def _is_planned(links: Any) -> bool:
    """A plan's ``links``, as its caller planned them: at least one, each a record key and the IDs it adds."""
    return isinstance(links, list) and bool(links) and all(
        isinstance(link, dict) and set(link) == {"recordKey", "ids"} and isinstance(link["recordKey"], str)
        and isinstance(link["ids"], list) and bool(link["ids"]) and all(
            isinstance(i, dict) and set(i) == {"id", "stateKey", "from"} and facts_filled(i["id"])
            and (i["stateKey"] is None or isinstance(i["stateKey"], str)) and isinstance(i["from"], str)
            for i in link["ids"]) for link in links)


def facts_filled(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def link_request_hash(body: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class EpisodeRead:
    """An episode at one moment (one read-only transaction): its project and pin, its links, guard and answer log
    (``episode``, ``answers``), each linked record's documents (``records``: the planner's ``stored``), every record key
    under the root (``taken``), and the link request record asked for (``repeat``)."""

    scope: tuple[Any, Any]
    episode: linkplan.Episode
    answers: list[dict[str, Any]]
    records: dict[str, dict[str, Any]]
    taken: frozenset[str]
    repeat: dict[str, Any] | None


@dataclass(frozen=True)
class PackageRead:
    """An episode as the package (S3-107, contract K-3) is built from it, read at one moment. Nothing in it is interpreted:
    what counts is the package's to say.

    ``links``: the episode's links (M1-2's documents) by record key. ``histories``: each linked record's history, M1-3's
    documents as ``history_of`` reads them (None: no record of that key is in the project). ``unreadable``: the linked keys
    whose documents are not as the store writes them, or were written by newer rules (never repaired, never in
    ``histories``). ``marks``: for each key in ``histories``, the identity mark each approve entry carries (A-08's
    ``meta``), by the version it approved; None for an entry that carries none."""

    links: dict[str, dict[str, Any]]
    histories: dict[str, dict[str, Any] | None]
    unreadable: frozenset[str]
    marks: dict[str, dict[int, str | None]]


def approval_marks(stored: dict[str, Any]) -> dict[int, str | None]:
    """The identity mark of each approve entry of a record whose documents ``history_of`` has read, by the version it
    approved; None where an entry carries none. A mark the approver rule never writes (``approvers.IDENTITY`` is the only
    one) is refused (``STORED``): the record is then unreadable, never trusted (A-19 review L2)."""
    out: dict[int, str | None] = {}
    for entry in stored["decisions"]:
        if entry["doc"].get("kind") == versions.APPROVE:
            identity = entry["meta"].get("identity")
            if identity is not None and identity != approvers.IDENTITY:
                raise planner.PlanError("STORED", "an approval carries a mark the approver rule does not write")
            out[entry["doc"].get("version")] = identity
    return out


def package_read_of(read: EpisodeRead) -> PackageRead:
    """An episode read as the package takes it. Nothing is repaired: a record whose documents are not the store's is named
    in ``unreadable``."""
    histories: dict[str, dict[str, Any] | None] = {}
    marks: dict[str, dict[int, str | None]] = {}
    unreadable: set[str] = set()
    for key, stored in read.records.items():
        try:
            history, marks[key] = planner.history_of(stored), approval_marks(stored)
        except planner.PlanError:
            unreadable.add(key)
            continue
        histories[key] = history
    return PackageRead(copy.deepcopy(read.episode.links), copy.deepcopy(histories), frozenset(unreadable), marks)


def current_records(read: EpisodeRead) -> tuple[dict[str, dict[str, Any]], dict[str, set[str]], dict[str, int]]:
    """Each linked record as it stands now (M1-3's ``current``), every state key each ever held, and each one's number of
    decisions. Refused when a record cannot be read (``HISTORY``: never repaired)."""
    current, states, heads = {}, {}, {}
    for key, stored in read.records.items():
        history = planner.history_of(stored)
        if history is None or versions.history_errors(history):
            raise planner.PlanError("HISTORY", "a linked record's history cannot be read", key=key)
        current[key] = versions.current(history)
        states[key] = linkplan.states_ever(history)
        heads[key] = history["head"]["decisions"]
    return current, states, heads


def link_writes_errors(writes: list[dict[str, Any]], root: str) -> list[str]:
    """What is wrong with a link request's writes: each stays in the project's own documents, each path once, every value
    one Firestore takes, and not too many for one commit."""
    out: list[str] = []
    base = planner._episode_root(root)
    for w in writes:
        path = w.get("path") if isinstance(w, dict) else None
        if not isinstance(path, str) or not path.startswith(base + "/") or w.get("op") not in ("create", "set"):
            out.append(f"{path}: not a write of this project")
        elif errors := firestore_value_errors(w["data"]):
            out.append(f"{path}: {errors[0]}")
    if len({w.get("path") for w in writes if isinstance(w, dict)}) != len(writes):
        out.append("a document written twice")
    if len(writes) > LINK_MOST_WRITES:
        out.append(f"{len(writes)} writes in one commit")
    return out


class Rc3Step3Store:
    """The store, on the Firestore client it is given. In phase 2 only tests give it one, of a local emulator. ``now``: the
    server's clock; ``monotonic``, ``sleep`` and ``draw``: the clock, the wait and the random draw of the retries. Tests give
    their own; nothing else does. ``approvers`` (phase 5): the approver allowlist; by default the server's configuration
    (``rc3_step3_approvers.configured``: empty unless configured, so nobody decides)."""

    def __init__(self, client: Any, *, now: Callable[[], datetime] | None = None,
                 monotonic: Callable[[], float] | None = None, sleep: Callable[[float], Any] | None = None,
                 draw: Callable[[float, float], float] | None = None, planning: Executor | None = None,
                 approvers: Iterable[str] | None = None) -> None:
        if client is None:
            raise ValueError("the store is given its Firestore client")
        if isinstance(approvers, str):  # one ID, or a configured value: never taken as its letters
            raise ValueError("the approvers are given as user IDs, not as one string")
        self._approvers = approvers_of(approvers)
        self._client, self._now, self._planning = client, now, planning
        self._monotonic, self._sleep, self._draw = monotonic or time.monotonic, sleep or asyncio.sleep, draw or random.uniform

    def _threads(self) -> Executor:
        """Where this store plans: the threads it was given (tests), else the process's own (``planning_threads``)."""
        return self._planning if self._planning is not None else planning_threads()

    async def _plan(self, request: dict[str, Any], *, root: str, by: str, at: str, stored: dict[str, Any],
                    repeat: dict[str, Any] | None, decider: Decider = NOBODY,
                    links: Iterable[Any] = (), texts: versions.Texts | None = None) -> dict[str, Any]:
        """``plan_request`` in a planning thread (step 2.6): the event loop goes on meanwhile."""
        work = functools.partial(plan_request, request, root=root, by=by, at=at, stored=stored, repeat=repeat,
                                 decider=decider, links=links, texts=texts)
        return await off_the_loop(self._threads(), work, f"{root}/{request.get('recordKey')}: planning")

    def _limit(self, started: float) -> float:
        """The time one Firestore operation may take now: CALL_S, and never past TOTAL_S from the request's start."""
        return min(CALL_S, TOTAL_S - (self._monotonic() - started))

    async def submit(self, raw: bytes, *, root: str, by: str, session_ref: str | None = None,
                     texts: versions.Texts | None = None) -> StoreResult:
        """Carries out one request, received as bytes, for the record under ``root``, asked by ``by`` (both the server's
        word). ``texts``: the story texts its quotes are checked against, as the server read them (never a page's). What the request says is refused before anything is read. Then, at most ``ATTEMPTS`` times and none begun
        after ``DEADLINE_S``: the record is read, the request planned on it (a repeat is answered from its stored record;
        what the record says is refused before any transaction that writes), and the plan written in one transaction.

        An attempt that collided before its commit, or a read Firestore did not answer, is tried again from the start, after
        a random wait. **Any failure once the commit was handed to Firestore leaves that commit in doubt**, whatever the
        answer: it may be stored (the answer may even be to the transport's second sending of it). It is settled only by a
        reading of one moment: at once, this request's record and the documents the commit would create, read afresh; then
        every later reading of the record. This call's own record is ``written``; the same request's record of another call
        is ``repeat``; another request's under its ID is ``REQUEST_MISMATCH``; with no record, a commit one of whose created
        documents is there can never be applied, and no longer counts. While a commit is in doubt no result says "not
        written": any other end is ``busy`` / ``IN_DOUBT``, an unknown error included (of Firestore, of planning or of the
        clock); this call's own record found is ``written`` before anything is planned. Each Firestore operation is bounded
        in time (``CALL_S``, ``TOTAL_S``)."""
        started = self._monotonic()
        try:
            request = intake(raw)
            scope.require_open(root)  # phase 4: a series' records are out of reach (Q13 condition 4); nothing is read
            decider = decider_of(request, by, self._approvers, session_ref)  # phase 5: the server's word only
        except planner.PlanError as err:
            return self._done(result_of_refusal(err, 0), root, None, started)
        key, request_id = request["recordKey"], request["requestId"]
        tries, attempts, last = 0, 0, None
        doubts: list[Doubt] = []
        while (wait := wait_before(tries + 1, DEADLINE_S - (self._monotonic() - started), self._draw)) is not None:
            if wait:
                await self._sleep(wait)
            tries += 1
            try:
                snap = await bounded(lambda: self._snapshot(root, key, request_id), self._limit(started))
            except planner.PlanError as err:
                return self._done(in_doubt(result_of_refusal(err, attempts), doubts), root, key, started)
            except Exception as exc:  # noqa: BLE001 - a read Firestore did not answer is tried again; the table decides
                last, final = self._ending(exc, attempts, doubts, root, key)
                if final:
                    return self._done(last, root, key, started)
                continue
            if snap.errors:
                logger.error("[RC3-STEP3-STORE] %s/%s holds documents where they do not belong: %s", root, key, snap.errors)
            own = own_doubt(snap.repeat, doubts)
            # With this request's record there, no commit of this call can be applied any more (each would create that
            # record): it was this call's own, another call's, or another request's. Without it, a commit stays in doubt
            # unless a document it would create is there.
            doubts = [] if snap.repeat is not None else still_in_doubt(doubts, snap.present)
            if own is not None:  # this call's own commit is stored: written, with the answer its record keeps; nothing is
                return self._done(found_written({"answer": own.answer}, attempts), root, key, started)  # planned
            try:
                request_at = planner.request_path(root, key, request_id)
                project, pin = scope_read(snap)
                scope.scope_of(root, project, pin)  # phase 4: the project is there, and its records live here
                if snap.errors and snap.repeat is None:  # a repeat is answered from its record, whatever else is there
                    raise planner.PlanError("STORED", "a document stands where it does not belong", errors=snap.errors)
                at = server_time(self._now)
                planned = await self._plan(request, root=root, by=by, at=at, stored=snap.stored, repeat=snap.repeat,
                                           decider=decider, links=[] if snap.link is None else [snap.link],
                                           texts=texts)
                if planned["outcome"] == "write":  # the project's first write pins its root (phase 4)
                    planned = {**planned, "writes": [*planned["writes"],
                                                     *scope.scope_writes(root, project, pin, by=by, at=at)]}
            except (planner.PlanError, StoreDefect) as err:
                if isinstance(err, StoreDefect) or err.code == "HISTORY":
                    logger.error("[RC3-STEP3-STORE] %s refused, nothing written: %s %s", root, err.code, err.detail)
                return self._done(in_doubt(result_of_refusal(err, attempts), doubts), root, key, started)
            except Exception as exc:  # noqa: BLE001 - a bug of planning, or a clock without its zone: raised only when no
                if not doubts:  # commit of this call can be stored; while one may be, an uncertain result says so
                    raise
                logger.error("[RC3-STEP3-STORE] %s/%s: an unknown error while a commit is in doubt: %r", root, key, exc)
                return self._done(in_doubt(StoreResult(BUSY, code=type(exc).__name__, attempts=attempts), doubts), root,
                                  key, started)
            if planned["outcome"] == "repeat":  # another call of this request stored it (this call's own is answered above)
                return self._done(result_of_plan(planned, attempts), root, key, started)
            attempts += 1
            sent: list[bool] = []
            try:
                await bounded(lambda: self._write(planned["writes"], written_over(snap, root, key), sent,
                                                  watched_of(snap, root, key)), self._limit(started))
            except Exception as exc:  # noqa: BLE001 - every ending is looked up in the table (_ending says what is raised)
                if sent:  # handed to Firestore: in doubt, whatever came back, until a reading settles it
                    ended = transaction_error(exc)
                    cause = ended.__cause__ if is_retry_exhaustion(ended) else ended
                    doubts = [*doubts, doubt_of(planned["writes"], request_at, type(cause).__name__, planned["answer"])]
                    settled, doubts = await self._settle(request, root, by, snap, doubts, request_at, attempts, started,
                                                         decider)
                    if settled is not None:
                        return self._done(settled, root, key, started)
                last, final = self._ending(exc, attempts, doubts, root, key)
                if final:
                    return self._done(last, root, key, started)
                continue
            return self._done(result_of_plan(planned, attempts), root, key, started)
        ended_with = StoreResult(BUSY, code=last.code if last is not None else None,
                                 detail={**(last.detail if last is not None else {}), "written": False}, attempts=attempts)
        return self._done(in_doubt(ended_with, doubts), root, key, started)

    def _ending(self, exc: BaseException, attempts: int, doubts: list[Doubt], root: str,
                key: str) -> tuple[StoreResult, bool]:
        """What an error that ended an attempt makes of the request, and whether the request ends with it (a collision or a
        read without an answer is tried again). While a commit of this call is in doubt, an end that would say "not written"
        is ``IN_DOUBT``. An error the table does not know is a bug: raised when no commit of this call can be stored; while
        one may be, it is logged and the request ends ``busy`` / ``IN_DOUBT``, for a raise would hide what may be stored."""
        try:
            result = result_of_ending(exc, attempts)
        except Exception as raised:  # noqa: BLE001 - the table's "raise"
            if not doubts:
                raise
            ended = transaction_error(raised)
            logger.error("[RC3-STEP3-STORE] %s/%s: an unknown error while a commit is in doubt: %r", root, key, ended)
            return in_doubt(StoreResult(BUSY, code=type(ended).__name__, attempts=attempts), doubts), True
        if result.outcome == BUSY:
            return result, False
        return in_doubt(result, doubts), True

    async def _settle(self, request: dict[str, Any], root: str, by: str, snap: Snapshot, doubts: list[Doubt],
                      request_at: str, attempts: int, started: float,
                      decider: Decider = NOBODY) -> tuple[StoreResult | None, list[Doubt]]:
        """After a failure once a commit was handed to Firestore: this request's record (at ``request_at``) and every
        document the commits in doubt would create, read afresh at one moment, within what is left of the request's time
        (``_limit``: CALL_S, never past TOTAL_S). This request's record there settles the request: ``written`` when it is the
        record a commit of this call stores (answered from what this call planned, with no planning that could fail in
        between); else the planner says ``repeat`` (another call of the same request stored it) or refuses (another request
        holds its ID). No commit of this call can be applied after it. Otherwise None, with the commits still in doubt: all
        of them when the reading failed or found no time left, else those none of whose created documents was there."""
        paths = [request_at, *sorted(set().union(*(d.creates for d in doubts)))]
        try:
            found = await bounded(lambda: self._read_now(paths), self._limit(started))
        except Exception:  # noqa: BLE001 - whatever stopped the reading, the commits stay in doubt
            return None, doubts
        record = found.get(request_at)
        if record is None:
            return None, still_in_doubt(doubts, {path for path, data in found.items() if data is not None})
        own = own_doubt(record, doubts)
        if own is not None:
            return found_written({"answer": own.answer}, attempts), []
        # Not this call's: no commit of this call can be applied now, so an unknown error of planning below is raised
        try:
            again = await self._plan(request, root=root, by=by, at=server_time(self._now), stored=snap.stored, repeat=record,
                                     decider=decider)
        except (planner.PlanError, StoreDefect) as err:
            return result_of_refusal(err, attempts), []
        return result_of_plan(again, attempts), []

    async def _read_now(self, paths: list[str]) -> dict[str, Any]:
        """Documents read at one moment, in one read-only transaction: each one's data, or None when it is not there."""
        refs = [self._client.document(path) for path in paths]

        @async_transactional
        async def read(transaction: Any) -> list[Any]:
            return [await ref.get(transaction=transaction, timeout=CALL_S) for ref in refs]

        found = await read(self._client.transaction(read_only=True, max_attempts=1))
        return {path: (doc.to_dict() if doc.exists else None) for path, doc in zip(paths, found, strict=True)}

    def _done(self, result: StoreResult, root: str, key: str | None, started: float) -> StoreResult:
        """The timing log of a request: what became of it, after how many write transactions, in how long."""
        took = self._monotonic() - started
        log = logger.warning if result.outcome == BUSY else logger.info
        log("[RC3-STEP3-STORE] %s/%s %s %s after %d write attempts in %.3fs", root, key, result.outcome, result.code or "",
            result.attempts, took)
        return result

    async def _write(self, writes: list[dict[str, Any]], before: dict[str, Any], sent: list[bool],
                     watched: dict[str, Any] | None = None) -> None:
        """One write transaction, without the SDK's transaction retry: every document the plan writes, and every one it
        depends on (``watched``, phase 3), is read first (all reads come before any write) and compared with what the plan
        was made from; only then are the writes staged. ``sent`` is marked once they are staged: from then on the commit
        may be handed to Firestore."""
        watched = {} if watched is None else watched
        refs = {path: self._client.document(path) for path in [*(w["path"] for w in writes), *watched]}

        @async_transactional
        async def write(transaction: Any) -> None:
            now: dict[str, tuple[bool, Any]] = {}
            for path, ref in refs.items():
                found = await ref.get(transaction=transaction, timeout=CALL_S)
                now[path] = (found.exists, found.to_dict() if found.exists else None)
            path = changed_target(writes, before, now) or changed_watch(
                {p: w for p, w in watched.items() if p not in {x["path"] for x in writes}}, now)
            if path is not None:
                raise _Changed(path)
            stage_writes(transaction, refs.__getitem__, writes)
            sent.append(True)

        await write(self._client.transaction(max_attempts=1))

    async def snapshot(self, root: str, key: str, request_id: str | None = None) -> Snapshot:
        """A record at one moment (``_snapshot``), within CALL_S: ``StoreTimeout`` when Firestore has not answered by then
        (the read is abandoned, never waited for)."""
        return await bounded(lambda: self._snapshot(root, key, request_id), CALL_S)

    async def _snapshot(self, root: str, key: str, request_id: str | None = None) -> Snapshot:
        """A record at one moment, read in one read-only transaction: its head, every version and entry, and the request
        record of ``request_id``. Read one by one, a commit in between could give a head the log does not make. The
        addresses are the planner's, so a root, key or request ID it refuses reads nothing (``ADDRESS``). Not bounded in
        time itself: ``snapshot`` and ``submit`` bound it."""
        head_ref = self._client.document(planner.record_path(root, key))
        request_ref = None if request_id is None else self._client.document(planner.request_path(root, key, request_id))
        # Phase 4: a project root's project and pin, at the same moment (a series root's records are never read for use)
        scope_refs = None if planner.from_series(root) else (
            self._client.document(scope.project_root(planner.episode_of(root))),
            self._client.document(scope.pin_path(planner.episode_of(root))),
            self._client.document(planner.link_path(root, key)))  # phase 3: the project's link to the record

        @async_transactional
        async def read(transaction: Any) -> tuple[Any, Any, Any, Any, Any]:
            head = await head_ref.get(transaction=transaction, timeout=CALL_S)
            versions_read = await head_ref.collection("versions").get(transaction=transaction, timeout=CALL_S)
            decisions_read = await head_ref.collection("decisions").get(transaction=transaction, timeout=CALL_S)
            repeat = None if request_ref is None else await request_ref.get(transaction=transaction, timeout=CALL_S)
            around = None if scope_refs is None else [await ref.get(transaction=transaction, timeout=CALL_S)
                                                      for ref in scope_refs]
            return head, versions_read, decisions_read, repeat, around

        head, versions_read, decisions_read, repeat, around = await read(
            self._client.transaction(read_only=True, max_attempts=1))
        present = [head_ref.path] if head.exists else []
        present += [s.reference.path for s in (*versions_read, *decisions_read)]
        if repeat is not None and repeat.exists:
            present.append(request_ref.path)
        if around is not None:
            present += [ref.path for ref, doc in zip(scope_refs[1:], around[1:], strict=True) if doc.exists]
        return snapshot_of(head.to_dict() if head.exists else None, [(s.id, s.to_dict()) for s in versions_read],
                           [(s.id, s.to_dict()) for s in decisions_read],
                           repeat.to_dict() if repeat is not None and repeat.exists else None, present=present,
                           scope=None if around is None else tuple(d.to_dict() if d.exists else None for d in around[:2]),
                           link=None if around is None or not around[2].exists else around[2].to_dict())

    async def read_record(self, root: str, key: str, *, replay: bool = False) -> RecordRead:
        """A record for a page. ``replay``: also do its history again with today's rules (it costs a replay). The read is
        bounded like any other (``snapshot``: CALL_S); what is made of it, the replay included, is made in a planning thread
        (step 2.6). Phase 4: a series root is refused before anything is read, and a project's record only while the
        project is there and its records live under ``root`` (``SERIES_GATE_CLOSED``, ``NO_PROJECT``, ``SCOPE_MOVED``:
        ``PlanError``)."""
        scope.require_open(root)
        snap = await self.snapshot(root, key)
        scope.scope_of(root, *scope_read(snap))
        return await off_the_loop(self._threads(), functools.partial(record_read, snap, replay=replay),
                                  f"{root}/{key}: reading for a page")

    # --- phase 3 (A-06): an episode's links ------------------------------------------------------------------------

    async def _read_episode(self, root: str, request_id: str | None) -> EpisodeRead:
        """An episode at one moment, in one read-only transaction: the project and its pin, every link (the places' too),
        the guard, the answer log, every record head under the root, each linked record's versions and entries, and the
        link request record of ``request_id``. A project root only (a series' records are never read)."""
        project_id = scope.project_of(root)
        client = self._client
        refs = {"project": client.document(scope.project_root(project_id)), "pin": client.document(scope.pin_path(project_id)),
                "guard": client.document(linkplan.guard_path(root))}
        request_ref = None if request_id is None else client.document(link_request_path(root, request_id))

        @async_transactional
        async def read(transaction: Any) -> tuple[Any, ...]:
            got = {name: await ref.get(transaction=transaction, timeout=CALL_S) for name, ref in refs.items()}
            links = await client.collection(linkplan.links_collection(root)).get(transaction=transaction, timeout=CALL_S)
            answers = await client.collection(f"{root}/rc3LinkAnswers").get(transaction=transaction, timeout=CALL_S)
            heads = [*(await client.collection(f"{root}/rc3Characters").get(transaction=transaction, timeout=CALL_S)),
                     *(await client.collection(f"{root}/rc3Items").get(transaction=transaction, timeout=CALL_S))]
            logs = {}
            for link in links:
                if linkplan.is_place(link.id):  # a place's link (D-2): no record to read
                    continue
                head_ref = client.document(planner.record_path(root, link.id))
                logs[link.id] = (await head_ref.collection("versions").get(transaction=transaction, timeout=CALL_S),
                                 await head_ref.collection("decisions").get(transaction=transaction, timeout=CALL_S))
            repeat = None if request_ref is None else await request_ref.get(transaction=transaction, timeout=CALL_S)
            return got, links, answers, heads, logs, repeat

        got, links, answers, heads, logs, repeat = await read(client.transaction(read_only=True, max_attempts=1))
        data = {name: (doc.to_dict() if doc.exists else None) for name, doc in got.items()}
        episode = linkplan.episode_of(root, [(d.id, d.to_dict()) for d in links], data["guard"])
        by_key = {h.id: h.to_dict() for h in heads}
        records_read = {}
        for key, (versions_read, decisions_read) in logs.items():
            snap = snapshot_of(by_key.get(key), [(d.id, d.to_dict()) for d in versions_read],
                               [(d.id, d.to_dict()) for d in decisions_read], None)
            if snap.errors:
                raise planner.PlanError("STORED", "a linked record holds documents where they do not belong", key=key)
            records_read[key] = snap.stored
        return EpisodeRead((data["project"], data["pin"]), episode,
                           linkplan.answer_log([(d.id, d.to_dict()) for d in answers], episode.answers), records_read,
                           frozenset(by_key), repeat.to_dict() if repeat is not None and repeat.exists else None)

    def _plan_link_request(self, body: dict[str, Any], read: EpisodeRead, root: str, by: str, at: str,
                           decider: Decider) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any], dict[str, Any]]:
        """A resolve or an answer planned on what was read: every write of its one commit, its answer, what the writes
        may set over (``before``) and what they depend on (``watched``: every linked record's head)."""
        current, states, heads = current_records(read)
        common = {"run": body.get("run", []), "taken": set(read.taken), "request_id": body["requestId"], "by": by, "at": at,
                  "reason": body["reason"]}
        if body["kind"] == RESOLVE:
            done = linkplan.plan_resolve(root, read.episode, current, read.answers, **common)
        elif body["kind"] == PLAN:
            done = linkplan.plan_planned(root, read.episode, current, run=body["run"], links=body["links"], by=by, at=at,
                                         reason=body["reason"])
        elif body["kind"] == USE:
            done = linkplan.plan_use(root, read.episode, current, record_key=body["recordKey"], state_key=body["stateKey"],
                                     by=by, at=at, reason=body["reason"])
        else:
            done = linkplan.plan_answer(root, read.episode, current, read.answers, question_ids=body["questionIds"],
                                        reply=body["reply"], states_used=states, heads=heads, marks=decider.marks, **common)
        writes: list[dict[str, Any]] = []
        before = linkplan.written_over(root, read.episode)
        for item in done.records:
            request = item["request"]
            stored = read.records.get(request["recordKey"], _EMPTY)
            link = read.episode.stored.get(request["recordKey"])
            # what an answer creates or changes is no decision: its owner, never its marks (those are the answer log's)
            planned = plan_request(request, root=root, by=item["by"], at=at, stored=stored, repeat=None,
                                   decider=Decider(owner_id=decider.owner_id), links=[] if link is None else [link])
            writes += planned["writes"]
            if stored["head"] is not None:
                before = {**before, **written_over(Snapshot(stored, None, []), root, request["recordKey"])}
        writes += done.links
        answer = {"kind": body["kind"], **done.answer}
        if writes:
            writes += scope.scope_writes(root, *read.scope, by=by, at=at)
            writes.append({"op": "create", "path": link_request_path(root, body["requestId"]), "data": planner.wrap(
                {"requestId": body["requestId"], "hash": link_request_hash(body), "kind": body["kind"], "by": by, "at": at,
                 "answer": answer})})
        if body["kind"] == PLAN and len(writes) > LINK_MOST_WRITES:
            raise planner.PlanError(TOO_MANY, "more writes than one commit holds", writes=len(writes), most=LINK_MOST_WRITES)
        if errors := link_writes_errors(writes, root):
            raise StoreDefect(STORE_WRITES, "a link request's writes are not its project's", errors=errors[:_MOST_ERRORS])
        watched = {planner.record_path(root, key): stored["head"] for key, stored in read.records.items()
                   if planner.record_path(root, key) not in {w["path"] for w in writes}}
        return writes, answer, before, watched

    async def submit_links(self, body: dict[str, Any], *, root: str, by: str, session_ref: str | None = None) -> StoreResult:
        """A resolve or an answer for the episode whose project is ``root`` (phase 3, A-06), done once, in one transaction.

        - ``resolve`` (``{requestId, kind, reason, run}``): the run's entries (``rc3_step3_resolver.entries``) read against the
          episode; attached IDs go into their links, each new entry gets its record (created by ``by``) and link; questions
          write nothing and are counted in the answer (``questions`` gives them).
        - ``answer`` (``{requestId, kind, reason, run, questionIds, reply}``): the owner's answer to the question of that run
          about exactly ``questionIds``, the run resolved again first. Only an approver answers, with a session reference.
        - ``plan`` (``{requestId, kind, reason, run, links}``, FR-D1): IDs the server planned (the first records' start:
          sheet links to older cards' IDs, phase 2's attachments), added to the links of records this episode uses
          (``rc3_step3_link_plan.plan_planned``). Only a writer of ``PLAN_WRITERS``; refused whole beyond one commit
          (``TOO_MANY``).
        - ``use`` (``{requestId, kind, reason, recordKey, stateKey}``, owner decision 2026-12-19): the owner says which
          version of a person this episode uses (``rc3_step3_link_plan.plan_use``). As an answer: an approver, with a
          session reference.

        Both are refused when they would give one ID to two records (A6), a link would not fit its record, or the episode
        is not as the store writes it. The commit reads every document it writes and every linked record's head, and finds
        them as the plan was made, else it is planned again (at most ``ATTEMPTS``, none begun after ``DEADLINE_S``). A
        failure once the commit was handed to Firestore leaves that commit in doubt, as ``submit`` does, until one reading
        settles it: its request record (``written``, or ``repeat`` for another call of the same request), or a document it
        would create taken by another commit (it can never be applied). Meanwhile it is tried again; while one is in doubt
        no result says "not written" (``busy`` / ``IN_DOUBT``)."""
        started = self._monotonic()
        try:
            body = link_request_of(body)
            if body["kind"] == PLAN and by not in PLAN_WRITERS:
                raise planner.PlanError("PLAN_WRITER", "only the server's own writers add planned links", by=by)
            scope.require_open(root)
            closing = {**body, "kind": planner.APPROVE} if body["kind"] in OWNERS_LINKS else body  # an answer decides
            decider = decider_of(closing, by, self._approvers, session_ref)
            if body["kind"] in OWNERS_LINKS and facts_writer(by) != "owner":
                raise planner.PlanError(NOT_APPROVER, "only the owner says who an ID is")
        except planner.PlanError as err:
            return self._done(result_of_refusal(err, 0), root, None, started)
        tries, attempts, last = 0, 0, None
        doubts: list[Doubt] = []  # this call's commits that may be stored, each with the documents it would create
        request_at = link_request_path(root, body["requestId"])
        while (wait := wait_before(tries + 1, DEADLINE_S - (self._monotonic() - started), self._draw)) is not None:
            if wait:
                await self._sleep(wait)
            tries += 1
            try:
                read = await bounded(lambda: self._read_episode(root, body["requestId"]), self._limit(started))
                scope.scope_of(root, *read.scope)
                if read.repeat is not None:  # this call's own commit (its time), another call's, or another request's
                    return self._done(link_settled(read.repeat, body, by, doubts, attempts), root, None, started)
                at = server_time(self._now)
                writes, answer, before, watched = await off_the_loop(
                    self._threads(), functools.partial(self._plan_link_request, body, read, root, by, at, decider),
                    f"{root}: planning a {body['kind']}")
            except (planner.PlanError, StoreDefect) as err:
                if isinstance(err, StoreDefect) or err.code in ("HISTORY", linkplan.EPISODE_STORED):
                    logger.error("[RC3-STEP3-STORE] %s %s refused, nothing written: %s %s", root, body["kind"], err.code,
                                 err.detail)
                if doubts:  # a commit of this call may be stored: only a reading may say it is not
                    settled, doubts = await self._settle_links(request_at, body, by, doubts, attempts, started)
                    if settled is not None:
                        return self._done(settled, root, None, started)
                return self._done(in_doubt(result_of_refusal(err, attempts), doubts), root, None, started)
            except Exception as exc:  # noqa: BLE001 - a read Firestore did not answer is tried again; the table decides
                last, final = self._ending(exc, attempts, doubts, root, "links")
                if final:
                    return self._done(last, root, None, started)
                continue
            if not writes:  # nothing to write: the run says nothing new, or only asks
                return self._done(in_doubt(StoreResult(WRITTEN, answer=answer, attempts=attempts), doubts), root, None,
                                  started)
            attempts += 1
            sent: list[bool] = []
            try:
                await bounded(lambda: self._write(writes, before, sent, watched), self._limit(started))
            except Exception as exc:  # noqa: BLE001 - every ending is looked up in the table
                if sent:  # handed to Firestore: in doubt, whatever came back, until a reading settles it
                    ended = transaction_error(exc)
                    cause = ended.__cause__ if is_retry_exhaustion(ended) else ended
                    doubts = [*doubts, doubt_of(writes, request_at, type(cause).__name__, answer)]
                    settled, doubts = await self._settle_links(request_at, body, by, doubts, attempts, started)
                    if settled is not None:
                        return self._done(settled, root, None, started)
                last, final = self._ending(exc, attempts, doubts, root, "links")
                if final:
                    return self._done(last, root, None, started)
                continue
            return self._done(StoreResult(WRITTEN, answer=answer, attempts=attempts), root, None, started)
        ended_with = StoreResult(BUSY, code=last.code if last is not None else None,
                                 detail={**(last.detail if last is not None else {}), "written": False}, attempts=attempts)
        return self._done(in_doubt(ended_with, doubts), root, None, started)

    async def _settle_links(self, request_at: str, body: dict[str, Any], by: str, doubts: list[Doubt], attempts: int,
                            started: float) -> tuple[StoreResult | None, list[Doubt]]:
        """The commits of this call in doubt, read afresh at one moment: the request record and every document they would
        create. The request record there settles the request (``link_settled``). Without it, a commit one of whose
        created documents another commit took can never be applied and no longer counts; the others stay in doubt (all
        of them when the reading failed)."""
        paths = [request_at, *sorted(set().union(*(d.creates for d in doubts)))]
        try:
            found = await bounded(lambda: self._read_now(paths), self._limit(started))
        except Exception:  # noqa: BLE001 - whatever stopped the reading, the commits stay in doubt
            return None, doubts
        record = found.get(request_at)
        if record is None:
            return None, still_in_doubt(doubts, {path for path, data in found.items() if data is not None})
        return link_settled(record, body, by, doubts, attempts), []

    async def read_for_package(self, root: str) -> PackageRead:
        """The episode as the package (S3-107, K-3) is built from it, read only, in one read-only transaction: its links,
        each linked record's history and the identity marks of its approvals (``PackageRead``). Refused as a read is for its scope (a series root, a project
        that is not there or whose records moved: ``PlanError``); nothing is written."""
        scope.require_open(root)
        read = await bounded(lambda: self._read_episode(root, None), CALL_S)
        scope.scope_of(root, *read.scope)
        return await off_the_loop(self._threads(), functools.partial(package_read_of, read), f"{root}: package read")

    def refuses(self, by: str) -> bool:
        """Whether this store refuses every request of ``by`` (phase 5): a person who is not on its approver allowlist. A
        machine writer is never refused here. Asked by a caller that writes in a machine's name for a person (first
        records), so that the person meets the same bar as for a change of their own."""
        return approvers.is_refused_person(by, self._approvers)

    async def read_for_import(self, root: str) -> dict[str, Any]:
        """What M1-5's import plan reads of Step 3 (first records, CD-79), read only, at one moment, in one read-only
        transaction (the one ``submit_links`` and ``questions`` read with): ``known``, every linked record as it stands now
        with its link, as the resolver takes them; ``answers``, the answer log; ``taken``, every record key under the root,
        sorted; ``logs`` (FRR-1), for each linked record, its number of decisions and its first decision's kind, writer,
        time and reason (what tells a record the importer created and nobody changed since). Refused as a read is for its
        scope (a series root, a project that is not there or whose records moved), and when a linked record cannot be
        read (``HISTORY``: never repaired); nothing is written."""
        scope.require_open(root)
        read = await bounded(lambda: self._read_episode(root, None), CALL_S)
        scope.scope_of(root, *read.scope)
        current, _, heads = current_records(read)
        logs = {}
        for key, stored in read.records.items():
            first = planner.history_of(stored)["decisions"][0]
            logs[key] = {"decisions": heads[key], "first": {name: first.get(name) for name in ("kind", "by", "at", "reason")}}
        return {"known": linkplan.known_of(read.episode, current), "answers": copy.deepcopy(read.answers),
                "taken": sorted(read.taken), "logs": logs}

    async def questions(self, root: str, run: list[dict[str, Any]]) -> dict[str, Any]:
        """What a run says against the episode, read only (for the page): the resolver's report, its questions among it
        (the places' apart, ``places``: no page answers them yet), and ``uses``: which version of each record each linked ID
        stands for (``{recordKey: {stateKey: [id]}}``). Refused as a write would be for its scope and its
        episode; nothing is written."""
        scope.require_open(root)
        read = await bounded(lambda: self._read_episode(root, None), CALL_S)
        scope.scope_of(root, *read.scope)
        current, _, _ = current_records(read)
        known = linkplan.known_of(read.episode, current)
        report = await off_the_loop(self._threads(), functools.partial(
            resolver.resolve, copy.deepcopy(run), known, answers=read.answers,
            places=copy.deepcopy(list(read.episode.places.values()))), f"{root}: questions")
        uses: dict[str, dict[str, list[str]]] = {}
        for key, link in read.episode.links.items():
            for entry in link["ids"]:
                if entry["stateKey"] is not None:
                    uses.setdefault(key, {}).setdefault(entry["stateKey"], []).append(entry["id"])
        return {**report, "uses": uses}


def facts_writer(by: Any) -> str:
    return by.partition(":")[0] if isinstance(by, str) else ""


def link_settled(stored: Any, body: dict[str, Any], by: str, doubts: list[Doubt], attempts: int) -> StoreResult:
    """A link request whose record is there: ``written`` (``found``) when it is the record a commit of this call planned
    (``own_doubt``: equal, its time included), else the stored answer as a ``repeat``; another request's under its ID is
    refused."""
    try:
        repeated = link_repeat(stored, body, by, attempts)
    except planner.PlanError as err:
        return result_of_refusal(err, attempts)
    if own_doubt(stored, doubts) is not None:
        return StoreResult(WRITTEN, answer=repeated.answer, detail={"found": "its request record"}, attempts=attempts)
    return repeated


def link_repeat(stored: Any, body: dict[str, Any], by: str, attempts: int) -> StoreResult:
    """The answer of a resolve or an answer that was done before; another request under its ID is refused."""
    done = planner.read_doc(stored)
    if (done.get("requestId"), done.get("hash"), done.get("by")) != (body["requestId"], link_request_hash(body), by):
        raise planner.PlanError("REQUEST_MISMATCH", "this request ID was used for another request")
    return StoreResult(REPEAT, answer=dict(done["answer"]), attempts=attempts)
