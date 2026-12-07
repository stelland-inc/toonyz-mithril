"""Step 3 M4 (S3-301, S3-304): the store of the new room records, behind ``rc4_room_records_enabled`` (default off).

The rules are ``rc3_bible_room_records``'s and the import is ``rc3_bible_room_import``'s; this module reads, asks them
what to write, and writes exactly that in one Firestore transaction. It is wired into no route and no worker yet (the
room page is S3-302).

- **Where.** ``projects/{p}/roomRecords/{roomKey}`` (the head) with ``versions/{n}``, ``decisions/{n}`` and
  ``requests/{requestId}``. A new collection: no existing Background Bible document (``environments``,
  ``backgroundBindings``, ``bibleRuns``) is ever written, and nothing outside ``roomRecords`` either, except the
  project's scope pin below.
- **Series.** A series-scoped room is refused for reading and writing (``SERIES_GATE_CLOSED``): Q13-b keeps the new
  series-scoped versions unreadable until design A and the series gate pass.
- **Scope (B-PIN, CD-39, A09-R-M1).** Every write, and the replay of a stored request, first reads the project's
  document and its scope pin in the write transaction and applies Store A's one scope rule (Q13 D, M1-6 phase 4): a
  project whose document names a series is refused (``SERIES_GATE_CLOSED``, or ``SERIES_ID`` when the name is no ID), as
  is a missing project (``NO_PROJECT``) and one whose pin holds another root or is not Store A's (``SCOPE_MOVED``,
  ``PIN_STORED``). The project's first write creates the pin exactly as Store A writes it (``projects/{p}/rc3Step3/scope``,
  created once, never written again, without the client label), in the same transaction; a project pinned already, by
  either store, gets nothing new. The pin is the marker the Firestore rules' membership guard reads (A-09 r3,
  ``hasStep3Records``), so a project with room records cannot join, leave or switch a series. Room records written
  before B-PIN have no pin: like Store A's, they are pinned at the project's next write. An import's dry run checks the
  scope before it reads anything of the project's rooms.
- **Who.** ``by`` is the server's (the session's), never the request's. Approving and discarding check the server's
  approver allowlist, which this store reads itself through Store A's ``rc3_step3_approvers.configured()`` (AR-a, SA-2:
  no caller passes it), never the browser-set Environment Owner; with no allowlist nothing is decided. Each approval and
  discard needs the session reference Store A's ``configured_reference`` makes (``"<keyId>:<hex>"``, SA-1).
  A person who is not on the allowlist writes nothing at all (no other human writes canon before client roles exist);
  a model, a read of a picture or a script may create and change, and only ever suggests.
- **Concurrency.** Each request names the number of decisions it read (``STALE`` otherwise) and a ``requestId``: a
  repeat of the same request replays its stored result, another request under the same id is refused. A version is
  created only where none exists, and set only while the stored one is pending: an approved version is never written.
- **Imports** (S3-304) are dry runs: existing documents are read, never written, and the plan is returned. A project
  is read only when it is on the server's opt-in list (``opted_in``, Question C), checked before any read; the frozen
  evidence project (``FROZEN``) is refused whatever the list says.
"""

from __future__ import annotations

import re
from typing import Any

from google.api_core import exceptions as gexc
from google.cloud import firestore

from app.core import rc3_bible_room_import as room_import
from app.core import rc3_bible_room_records as rooms
from app.core import rc3_step3_approvers as guard
from app.core import rc3_step3_rules as store_rules

COLLECTION = "roomRecords"
# The frozen evidence project: never read for an import, whatever the opt-in list says. The same set as the M1-5 importer's
# (no other module may import that one; a test keeps the two equal).
FROZEN = frozenset({"IvPqLgt2BOLTYtxQHMAu"})
MAX_ATTEMPTS = 5
ACTIONS = ("create", "change", "approve", "discard")
_PROJECT_ROOT = re.compile(r"projects/[A-Za-z0-9_-]{1,128}")
_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{8,128}")
_ENV_OR_ROOM = re.compile(r"[A-Za-z0-9_-]{1,128}")
# P4 (review-d M-1): every roomRecords document carries the client it belongs to, assigned by the server and given by the
# caller (``client``), never read from a request's ``args``. A label from the first write; isolation by client is Phase 3.
CLIENT_FIELDS = ("clientId", "clientIdSource")
_CLIENT_VALUE = re.compile(r"[A-Za-z0-9_:-]{1,64}")


def require_client(client: Any) -> dict[str, str]:
    """The server's client of a request: exactly ``clientId`` and ``clientIdSource``, each a short label."""
    if not (isinstance(client, dict) and set(client) == set(CLIENT_FIELDS)
            and all(isinstance(client[k], str) and _CLIENT_VALUE.fullmatch(client[k]) for k in CLIENT_FIELDS)):
        raise RoomStoreRefused(500, "CLIENT", "a request names the server's client: clientId and clientIdSource")
    return dict(client)


def _unstamped(doc: dict[str, Any]) -> dict[str, Any]:
    """A stored document as the room rules read it: without the client label the store adds to every document. Only
    documents that exist are read (the head after ``exists``, versions and decisions as streamed)."""
    return {k: v for k, v in doc.items() if k not in CLIENT_FIELDS}


class RoomStoreRefused(Exception):  # noqa: N818 (a refusal, not a defect)
    """A request that was not carried out, with its HTTP status and code. Nothing was written."""

    def __init__(self, status: int, code: str, message: str, **extra: Any):
        super().__init__(f"{code}: {message}")
        self.status, self.code, self.extra = status, code, extra


def _enabled() -> bool:
    from app.config import get_settings

    return bool(get_settings().rc4_room_records_enabled)


def require_root(root: Any) -> str:
    """``projects/{p}`` only. A series root is the closed gate of Q13-b."""
    if isinstance(root, str) and root.startswith("series/"):
        raise RoomStoreRefused(403, "SERIES_GATE_CLOSED", "series-scoped room records stay closed until design A")
    if not isinstance(root, str) or not _PROJECT_ROOT.fullmatch(root):
        raise RoomStoreRefused(422, "ROOT", "a room record lives under projects/{id}")
    return root


# B-PIN (CD-39, A09-R-M1): Store A's scope rule and its pin (M1-6 phase 4, A-07), mirrored, not imported: only Store A may
# read its scope and planning modules (the reader boundary its planner tests hold). ``test_rc3_bible_room_store_pin``
# holds every value and every verdict here equal to Store A's, case by case; a change on either side fails it.
PIN_SCHEMA = "rc3Step3Scope/1"
# The rules version Store A's pin records in its ``meta``: Store A's own number, read from the one module that holds it
# (batch gate 14: a copied number fell behind when CD-81 raised it to 3). Recorded, never compared by either scope.
PIN_RULES = store_rules.STORE_RULES
_PIN_FIELDS = frozenset({"schema", "projectId", "root", "by", "at"})
_SCOPE_ID = re.compile(r"(?!__[^/]*__(?:/|\Z))[A-Za-z0-9_-]{1,128}")  # a document ID, as Store A takes one


def pin_path(project_id: str) -> str:
    """The project's scope pin: the one document the rules' membership guard reads."""
    return f"projects/{project_id}/rc3Step3/scope"


def pin_doc(root: str, project_id: str, *, by: str, at: str) -> dict[str, Any]:
    """The pin as Store A writes it, ``{doc, meta}``. ``by`` and ``at`` are checked by the room rules first, with the
    checks Store A's pin uses."""
    return {"doc": {"schema": PIN_SCHEMA, "projectId": project_id, "root": root, "by": by, "at": at},
            "meta": {"rules": PIN_RULES}}


def project_of(root: str) -> str:
    """The project whose records ``root`` (``projects/{id}``) holds; an ID Store A would not take is refused (``ROOT``)."""
    project_id = require_root(root).split("/", 1)[1]
    if not _SCOPE_ID.fullmatch(project_id):
        raise RoomStoreRefused(422, "ROOT", "a room record lives under projects/{id}")
    return project_id


def scope_check(root: str, project: Any, pin: Any) -> None:
    """Store A's verdict on a write under ``root``, given the project's document and its pin as read (each None when it
    is not there). Refused, in Store A's order: no project; a series named in a form that is no ID; a series at all (the
    series gate is closed, Q13 condition 4); a pin that is not Store A's or is another project's; a pin for another
    root. With no pin yet the write goes on, and pins the project."""
    project_id = project_of(root)
    if not isinstance(project, dict):
        raise RoomStoreRefused(404, "NO_PROJECT", "there is no such project", project=project_id)
    series = project.get("seriesId")
    if not (series is None or series == ""):
        if type(series) is not str or not _SCOPE_ID.fullmatch(series):
            raise RoomStoreRefused(409, "SERIES_ID", "the project names its series in a form that is no ID",
                                   project=project_id)
        raise RoomStoreRefused(403, "SERIES_GATE_CLOSED", "a series' records are out of reach until design A",
                               root=f"series/{series}")
    if pin is None:
        return
    doc = pin.get("doc") if isinstance(pin, dict) and set(pin) == {"doc", "meta"} else None
    if not isinstance(doc, dict) or set(doc) != _PIN_FIELDS or doc["schema"] != PIN_SCHEMA or (
            doc["projectId"] != project_id or type(doc["root"]) is not str):
        raise RoomStoreRefused(409, "PIN_STORED", "the project's pin is not one the store writes", project=project_id)
    if doc["root"] != root:
        raise RoomStoreRefused(409, "SCOPE_MOVED", "the project's records are pinned to another root", root=root,
                               pinned=doc["root"])


def record_path(root: str, room_key: str) -> str:
    if not isinstance(room_key, str) or not rooms._ROOM_KEY.fullmatch(room_key):
        raise RoomStoreRefused(422, "ROOM_KEY", "a room key is room_<letters, digits, _>")
    return f"{require_root(root)}/{COLLECTION}/{room_key}"


def is_record_path(path: str, root: str, room_key: str) -> bool:
    """Whether ``path`` is the head, or a document of its own sub-collections, of this one room record."""
    base = record_path(root, room_key)
    return path == base or re.fullmatch(re.escape(base) + r"/(versions|decisions|requests)/[A-Za-z0-9_-]{1,128}",
                                        path) is not None


class RoomRecordStore:
    """The room records of one Firestore client. ``enabled`` defaults to the switch."""

    def __init__(self, db: Any, *, enabled: bool | None = None):
        self.db = db
        self.enabled = _enabled() if enabled is None else bool(enabled)

    def _require_on(self) -> None:
        if not self.enabled:
            raise RoomStoreRefused(404, "ROOM_RECORDS_OFF", "room records are switched off")

    # --- reading --------------------------------------------------------------------------------------------------

    async def _history(self, base: str, transaction: Any = None) -> dict[str, Any] | None:
        head = await self.db.document(base).get(transaction=transaction)
        if not head.exists:
            return None
        versions = [d.to_dict() async for d in self.db.collection(f"{base}/versions").stream(transaction=transaction)]
        decisions = [d.to_dict() async for d in self.db.collection(f"{base}/decisions").stream(transaction=transaction)]
        versions = [_unstamped(d) for d in versions]
        decisions = [_unstamped(d) for d in decisions]
        return {"head": _unstamped(head.to_dict()), "versions": sorted(versions, key=lambda d: d.get("number") or 0),
                "decisions": sorted(decisions, key=lambda d: d.get("n") or 0)}

    async def history(self, root: str, room_key: str) -> dict[str, Any] | None:
        """The stored history of a room record, as read; None when there is none."""
        self._require_on()
        return await self._history(record_path(root, room_key))

    async def record_keys(self, root: str) -> list[str]:
        """S3-302: the keys of the project's room records, sorted (the room page's list)."""
        self._require_on()
        root = require_root(root)
        keys = [d.id async for d in self.db.collection(f"{root}/{COLLECTION}").stream()]
        return sorted(k for k in keys if rooms._ROOM_KEY.fullmatch(k))

    async def existing_rooms(self, root: str) -> list[dict[str, Any]]:
        """S3-302: the project's existing Background Bible rooms an import can start from, read only: each one's
        environment, id, name and current layout version. Nothing is written."""
        self._require_on()
        root = require_root(root)
        out = []
        async for env in self.db.collection(f"{root}/environments").stream():
            if not _ENV_OR_ROOM.fullmatch(env.id):
                continue
            async for room in self.db.collection(f"{root}/environments/{env.id}/rooms").stream():
                data = room.to_dict() or {}
                if _ENV_OR_ROOM.fullmatch(room.id):
                    out.append({"envId": env.id, "roomId": room.id, "name": data.get("name"),
                                "currentVersion": data.get("currentVersion")})
        return sorted(out, key=lambda r: (r["envId"], r["roomId"]))

    async def approved_room(self, root: str, room_key: str, *, production: bool = False) -> dict[str, Any]:
        """K-4: the approved room, or ``not_approved`` (with the switch off too: today's room text is used)."""
        if not self.enabled:
            return {"schema": rooms.READ_SCHEMA, "kind": "rc4.room_record", "state": "not_approved"}
        if isinstance(root, str) and root.startswith("series/"):
            return rooms.approved_room(None, root=root)
        return rooms.approved_room(await self._history(record_path(root, room_key)), root=root, production=production)

    # --- the project's scope (B-PIN) -------------------------------------------------------------------------------

    async def _scope(self, root: str, transaction: Any = None) -> tuple[Any, Any]:
        """The project's document and its scope pin, as read (each None when it is not there), once Store A's scope rule
        lets a room record of ``root`` be written (``scope_check``). Read in the write transaction when one is given."""
        project_id = project_of(root)
        project, pin = [await self.db.document(path).get(transaction=transaction)
                        for path in (f"projects/{project_id}", pin_path(project_id))]
        read = (project.to_dict() if project.exists else None, pin.to_dict() if pin.exists else None)
        scope_check(root, *read)
        return read

    # --- writing --------------------------------------------------------------------------------------------------

    async def submit(self, root: str, room_key: str, action: str, *, by: str, at: str, request_id: str,
                     args: dict[str, Any], client: dict[str, str], session_ref: str | None = None,
                     requested_by: str | None = None) -> dict[str, Any]:
        """One request in one transaction. ``args`` are the request's (ops, version, decisions, reason, …); ``by``,
        ``at``, ``client`` (P4: written on every document) and ``session_ref`` (AR-b's reference, from
        ``configured_reference``) are the server's, and the approver allowlist is read here from the server's
        configuration. ``requested_by`` is the person who asked for a machine's write (an import, review B-4): an
        ``owner:<uid>`` on the allowlist, recorded on the request document as ``requestedBy``. No quote
        is checked here: the text a quote is checked against is not decided (D-1), so an operation with a quote is
        refused (``NO_TEXT``), as M1's store does. B-PIN: the project's scope is checked first in the transaction, a
        replay included (``_scope``), and the project's first write creates its scope pin. Returns ``{decision,
        decisions, replayed, written}`` (``written``: every document this call wrote, the pin included)."""
        self._require_on()
        base = record_path(root, room_key)
        client = require_client(client)
        if action not in ACTIONS:
            raise RoomStoreRefused(422, "ACTION", f"{action!r} is not a room record action")
        if not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id):
            raise RoomStoreRefused(422, "REQUEST_ID", "a request names its id")
        if not isinstance(args, dict):
            raise RoomStoreRefused(422, "ARGS", "a request's arguments are an object")
        approvers = guard.configured()
        if guard.is_refused_person(by, approvers):  # before any read
            raise RoomStoreRefused(403, "NOT_APPROVER", "only an approver on the server's allowlist writes canon")
        if requested_by is not None and guard.approver_id(requested_by, approvers) is None:  # before any read
            raise RoomStoreRefused(403, "NOT_APPROVER", "only an approver on the server's allowlist asks for a write")
        asked = {} if requested_by is None else {"requestedBy": requested_by}
        body = {"action": action, "args": args}
        request_hash = rooms.digest(body)
        request_path = f"{base}/requests/{request_id}"
        db = self.db

        @firestore.async_transactional
        async def _txn(transaction: Any) -> dict[str, Any]:
            around = await self._scope(root, transaction)  # B-PIN: before a replay too, as Store A
            prior = await db.document(request_path).get(transaction=transaction)
            if prior.exists:
                stored = prior.to_dict()
                if (stored.get("requestHash") != request_hash or stored.get("by") != by
                        or stored.get("requestedBy") != requested_by):
                    raise RoomStoreRefused(409, "REQUEST_MISMATCH", "this requestId was used for another request")
                return {**stored["result"], "replayed": True, "written": []}
            history = await self._history(base, transaction)
            planned = _plan(history, room_key, action, args, by=by, at=at, approvers=approvers,
                            session_ref=session_ref)
            stored_versions = {d["number"]: d for d in (history or {}).get("versions", [])}
            writes = [{**w, "path": f"{base}/{w['path']}" if w["path"] else base} for w in planned["writes"]]
            for w in writes:
                if not is_record_path(w["path"], root, room_key):  # never expected: refuse the whole request
                    raise RoomStoreRefused(500, "PATH_REFUSED", f"a room record writes only its own documents: {w['path']}")
                if "/versions/" in w["path"] and w["op"] == "set":
                    was = stored_versions.get(w["data"]["number"])
                    if was is None or was.get("state") != rooms.PENDING:
                        raise RoomStoreRefused(500, "VERSION_LOCKED", "only a pending version is ever written again")
            head = planned["history"]["head"]
            result = {"decision": planned["history"]["decisions"][-1]["n"], "decisions": head["decisions"],
                      "approved": head["approved"], "pending": head["pending"]}
            writes.append({"path": request_path, "op": "create",
                           "data": {"requestId": request_id, "requestHash": request_hash, "by": by, "at": at,
                                    "action": action, "result": result, **asked}})
            # B-PIN: the project's first write creates its pin, exactly as Store A writes it (no client label)
            project_id = project_of(root)
            pinning = [] if around[1] is not None else [{"path": pin_path(project_id),
                                                          "data": pin_doc(root, project_id, by=by, at=at)}]
            for w in writes:
                target = db.document(w["path"])
                data = {**w["data"], **client}  # P4: the server's client on every document, never the request's
                if w["op"] == "create":
                    transaction.create(target, data)
                else:
                    transaction.set(target, data)
            for w in pinning:
                transaction.create(db.document(w["path"]), w["data"])
            return {**result, "replayed": False, "written": [w["path"] for w in (*writes, *pinning)]}

        try:
            return await _txn(db.transaction(max_attempts=MAX_ATTEMPTS))
        except RoomStoreRefused:
            raise
        except rooms.RoomError as err:
            raise RoomStoreRefused(409 if err.code == "STALE" else 422, err.code, str(err), **err.detail) from err
        except gexc.AlreadyExists as err:
            raise RoomStoreRefused(409, "STALE", "another request was recorded first: read again") from err
        except gexc.Aborted as err:
            raise RoomStoreRefused(503, "BUSY", "the room record is busy: try again") from err
        except ValueError as err:
            if isinstance(err.__cause__, gexc.Aborted):
                raise RoomStoreRefused(503, "BUSY", "the room record is busy: try again") from err
            raise

    # --- importing (a dry run) ------------------------------------------------------------------------------------

    async def plan_import(self, root: str, env_id: str, room_id: str, *, at: str, opted_in: frozenset[str],
                          name: dict[str, str] | None = None) -> dict[str, Any]:
        """S3-304: read one existing room and its current layout version, and return the import plan. Nothing is
        written: not the existing room, and not a new record. ``opted_in`` is the server's opt-in list (Question C)."""
        self._require_on()
        project_id = require_root(root).split("/", 1)[1]
        if project_id in FROZEN:  # before any read, whatever the list says
            raise RoomStoreRefused(403, "FROZEN", "the frozen evidence project is never imported")
        if not isinstance(opted_in, (set, frozenset)) or project_id not in opted_in:
            raise RoomStoreRefused(403, "NOT_OPTED_IN", "only a project the owner opted in is read for an import")
        if not (isinstance(env_id, str) and _ENV_OR_ROOM.fullmatch(env_id) and isinstance(room_id, str)
                and _ENV_OR_ROOM.fullmatch(room_id)):
            raise RoomStoreRefused(422, "ROOM", "an existing room is named by its environment and room ids")
        await self._scope(root)  # B-PIN: a project in a series is refused before any of its rooms is read
        room_path = f"{root}/environments/{env_id}/rooms/{room_id}"
        room = (await self.db.document(room_path).get()).to_dict()
        if room is None:
            raise RoomStoreRefused(404, "NO_ROOM", "no such existing room")
        current = room.get("currentVersion") or 1
        version = (await self.db.document(f"{room_path}/versions/{current}").get()).to_dict()
        if version is None:
            raise RoomStoreRefused(404, "NO_VERSION", "the existing room has no current layout version")
        try:
            return room_import.plan_import(room, version, name=name, at=at)
        except (room_import.RoomImportError, rooms.RoomError) as err:
            raise RoomStoreRefused(422, err.code, str(err)) from err


def _plan(history: dict[str, Any] | None, room_key: str, action: str, args: dict[str, Any], *, by: str, at: str,
          approvers: frozenset[str], session_ref: str | None) -> dict[str, Any]:
    reason = args.get("reason")
    if action == "create":
        if history is not None:
            raise RoomStoreRefused(409, "EXISTS", "this room record exists already")
        return rooms.create(room_key, args.get("ops"), by=by, at=at, reason=reason,
                            room_type=args.get("roomType", "unknown"), setting=args.get("setting", "unknown"),
                            recurring=args.get("recurring", True), place_ids=args.get("placeIds") or ())
    if history is None:
        raise RoomStoreRefused(404, "NO_RECORD", "no such room record")
    if action == "change":
        return rooms.change(history, args.get("ops"), decisions=args.get("decisions"), by=by, at=at, reason=reason)
    if action == "approve":
        return rooms.approve(history, version=args.get("version"), decisions=args.get("decisions"), by=by, at=at,
                             reason=reason, approvers=approvers, session_ref=session_ref)
    return rooms.discard(history, version=args.get("version"), decisions=args.get("decisions"), by=by, at=at,
                         reason=reason, approvers=approvers, session_ref=session_ref)
