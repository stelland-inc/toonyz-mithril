"""Step 3 M4 (S3-302, B-03): the room page's routes, on the room-record store (``rc3_bible_room_store``).

Behind ``rc4_room_records_enabled`` (default off: every route answers 404 ``room_records_off``) and the project opt-in
``rc4_room_records_projects`` (Question C; the frozen evidence project never). Mounted with the RC3 routers, so RC3's
own switch applies first.

**Who asks (C2, SA-1, SA-2).** The person is the verified session's (``AuthenticatedUser``), never the request body's:
``by = owner:<uid>``. Access to the project is checked before any store call: reading needs the project's owner or an
admin (``require_project_access``), writing needs the project's owner (``require_project_owner``), and then the store
applies Store A's approver allowlist itself (``rc3_step3_approvers.configured()``; nothing here passes ``approvers=``).
An import is refused before anything is read for a person who is not on that allowlist, as the store refuses them every
write. Approving and discarding carry the session reference of the request, taken only from SP-1's dependency
(``app.api.rc3_session_ref.SessionReference``: the proxy's internal session header, read only beside the internal secret
and turned at once into its reference), never made here. They answer 409 ``not_available_yet`` after these checks until
the decisions are turned on (CD-29, ``APPROVAL_AVAILABLE``; it waits for A-09's rules, B-PIN-D1 and design A).

**What the page may send.** Not operations: intents. Accept one wall, answer one count question, approve or discard the
pending version. The operations are worked out here (``rc4_room_page``) from the record as read, and the request names
the number of decisions the page read, so they are applied to exactly that state or refused as ``STALE``. A browser
cannot send an arbitrary change, a quote or a value through these routes.
"""

from __future__ import annotations

import functools
import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access, require_project_owner
from app.api.rc3_session_ref import SessionReference, references_can_be_made
from app.config import get_settings
from app.core import rc3_bible_room_import as room_import
from app.core import rc3_bible_room_records as rooms
from app.core import rc3_request_record as request_record
from app.core import rc3_step3_approvers as guard
from app.core import rc4_room_page as room_page
from app.services import rc3_bible_room_store as store_module

router = APIRouter(prefix="/rc4-room-records")

_PROJECT_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")


def _refused(code: str, message: str, http: int, **extra: Any) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message, **extra})


@functools.cache
def get_store() -> store_module.RoomRecordStore:
    """The room-record store on the server's Firestore client, made once. Tests put their own in place of this."""
    from app.services.firestore import get_db

    return store_module.RoomRecordStore(get_db())


def opted_in_projects() -> frozenset[str]:
    """Question C: the server's opt-in list (``rc4_room_records_projects``), each ID trimmed. A malformed ID and the
    frozen evidence project are never on it. The store's import is handed this set (review B-3), never one a route
    makes up."""
    listed = (p.strip() for p in str(get_settings().rc4_room_records_projects).split(","))
    return frozenset(p for p in listed if _PROJECT_ID.fullmatch(p) and p not in store_module.FROZEN)


def opted_in(project_id: str) -> bool:
    """Question C: only a project on the server's opt-in list, and never the frozen evidence project."""
    return isinstance(project_id, str) and project_id in opted_in_projects()


def _forbidden() -> HTTPException:
    """One answer for a project that is not opted in and for a person who may not use it (review B-2, as Stream G's
    G-3): a person who owns neither cannot tell from it which projects are on the opt-in list."""
    return _refused("forbidden", "Room records are not available to you", status.HTTP_403_FORBIDDEN)


async def _allowed(project_id: str, user: AuthenticatedUser, *, write: bool) -> str:
    """The project's root, once the switch, the opt-in list and the person allow it; checked before any store call.
    The opt-in list is asked first, before any project data is read; its refusal and the access refusal are the same
    answer (``_forbidden``)."""
    if not get_settings().rc4_room_records_enabled:
        raise _refused("room_records_off", "Room records are off for this deployment", status.HTTP_404_NOT_FOUND)
    if not opted_in(project_id):
        raise _forbidden()
    try:
        if write:
            await require_project_owner(project_id, user)
        else:
            await require_project_access(project_id, user)
    except HTTPException as err:
        if err.status_code == status.HTTP_403_FORBIDDEN:
            raise _forbidden() from err
        raise
    return f"projects/{project_id}"


def client_of() -> dict[str, str]:
    """P4 (review-d M-1): the client a write belongs to, assigned by the server. No client records exist yet, so it is
    the platform's single internal client, labelled as such (as ``rc3_request_record``); never anything a request sends.
    Isolation by client is not claimed before Phase 3."""
    return {"clientId": request_record.INTERNAL_CLIENT_ID, "clientIdSource": request_record.CLIENT_ID_SOURCE}


def writer(user: AuthenticatedUser) -> str:
    """Who asks, in the store's words: the signed-in person as the server knows them, never the request body."""
    uid = vars(user).get("uid")
    if not isinstance(uid, str) or not uid:
        raise _refused("forbidden", "Sign in to change a room", status.HTTP_403_FORBIDDEN)
    return f"owner:{uid}"


# CD-29 (coordinator, 2026-11-30): approving and discarding are not available yet, as on Stream G's page. SP-1 wires the
# session reference (``SessionReference`` below); turning the decisions on waits for A-09's rules (SA-4, Q13-a),
# B-PIN-D1 and design A. The rest of the path below is ready and tested.
APPROVAL_AVAILABLE = False


def approval_on() -> bool:
    """Slice 2 (D3, fact authority): the decisions are also offered where the place pack is used, with the room records
    switch and the fact gate switch both on (both off by default); elsewhere CD-29 stands."""
    settings = get_settings()
    return APPROVAL_AVAILABLE or bool(settings.rc4_room_records_enabled and settings.rc4_fact_gate_enabled)


def available() -> dict[str, bool]:
    """What the page may offer: the decisions, only once they are turned on and this server can make a session reference
    (as on Stream G's page, review SP-1 L1: a key that is set but unusable refuses every decision)."""
    decides = approval_on() and references_can_be_made()
    return {"approve": decides, "discard": decides}


def _now() -> str:
    from datetime import datetime

    return datetime.now().astimezone().isoformat(timespec="seconds")


def _answer(err: store_module.RoomStoreRefused) -> HTTPException:
    return _refused(err.code, str(err), err.status, **err.extra)


# --- reading ----------------------------------------------------------------------------------------------------


@router.get("")
async def list_rooms(project_id: str, user: AuthenticatedUser) -> dict:
    """The project's room records and the existing rooms an import can start from."""
    root = await _allowed(project_id, user, write=False)
    store = get_store()
    records = []
    for key in await store.record_keys(root):
        read = room_page.page(await store.history(root, key), root=root)
        records.append({"roomKey": key, "state": read["state"], "name": read.get("name"),
                        "approved": read.get("approved"), "pending": read.get("pending")})
    return {"records": records, "rooms": await store.existing_rooms(root)}


@router.get("/record")
async def read_room(project_id: str, room_key: str, user: AuthenticatedUser) -> dict:
    """One room record as the page shows it (``rc4_room_page.page``)."""
    root = await _allowed(project_id, user, write=False)
    try:
        history = await get_store().history(root, room_key)
    except store_module.RoomStoreRefused as err:
        raise _answer(err) from err
    read = room_page.page(history, root=root)
    if read["state"] == "none":
        raise _refused("no_record", "No such room record", status.HTTP_404_NOT_FOUND)
    return {**read, "available": available()}


# --- writing ----------------------------------------------------------------------------------------------------


class _Request(BaseModel):
    projectId: str = Field(min_length=1, max_length=128)  # noqa: N815 (the page's names)
    roomKey: str = Field(min_length=1, max_length=70)  # noqa: N815
    requestId: str = Field(min_length=8, max_length=128)  # noqa: N815
    decisions: int = Field(ge=1)  # the number of decisions the page read


class AcceptWall(_Request):
    wall: str = Field(min_length=1, max_length=1)


class AnswerCount(_Request):
    questionId: str = Field(min_length=1, max_length=70)  # noqa: N815
    keep: list[str] = Field(max_length=99)


class PackDecision(_Request):
    action: Literal["accept", "remove", "accept_all"]
    kind: str = Field(default="", max_length=20)
    entryId: str = Field(default="", max_length=130)  # noqa: N815


class Decide(_Request):
    version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


class ImportRoom(BaseModel):
    projectId: str = Field(min_length=1, max_length=128)  # noqa: N815
    envId: str = Field(min_length=1, max_length=128)  # noqa: N815
    roomId: str = Field(min_length=1, max_length=128)  # noqa: N815
    requestId: str = Field(min_length=8, max_length=128)  # noqa: N815


async def _content_as_read(root: str, body: _Request) -> dict[str, Any]:
    """The content the page showed, read again: refused as ``STALE`` when the record moved since the page read it."""
    try:
        history = await get_store().history(root, body.roomKey)
    except store_module.RoomStoreRefused as err:
        raise _answer(err) from err
    if history is None:
        raise _refused("NO_RECORD", "No such room record", status.HTTP_404_NOT_FOUND)
    if rooms.history_errors(history) or history["head"]["decisions"] != body.decisions:
        raise _refused("STALE", "The room changed since the page read it: read again", status.HTTP_409_CONFLICT)
    if history["head"]["pending"] is None:  # nothing waits for a decision (the shown content is then the approved one)
        raise _refused("NOTHING_PENDING", "No version of this room waits for a decision", status.HTTP_409_CONFLICT)
    return room_page.shown_content(history)


async def _change(root: str, body: _Request, ops: list[dict[str, Any]], reason: str, by: str) -> dict:
    try:
        return await get_store().submit(root, body.roomKey, "change", by=by, at=_now(), request_id=body.requestId,
                                        args={"ops": ops, "decisions": body.decisions, "reason": reason},
                                        client=client_of())
    except store_module.RoomStoreRefused as err:
        raise _answer(err) from err


@router.post("/accept-wall")
async def accept_wall(body: AcceptWall, user: AuthenticatedUser) -> dict:
    """Decide every suggested value on one wall, the objects of an open count question left out."""
    root = await _allowed(body.projectId, user, write=True)
    by = writer(user)
    content = await _content_as_read(root, body)
    try:
        ops = room_page.wall_accept_ops(content, body.wall)
    except rooms.RoomError as err:
        raise _refused(err.code, str(err), 422) from err
    if not ops:
        raise _refused("NOTHING_TO_ACCEPT", "Nothing on this wall is a suggestion", status.HTTP_409_CONFLICT)
    return await _change(root, body, ops, f"the owner accepted wall {body.wall}", by)


@router.post("/answer-count")
async def answer_count(body: AnswerCount, user: AuthenticatedUser) -> dict:
    """The owner's answer to a count question: the objects kept; every other one it asked about is rejected."""
    root = await _allowed(body.projectId, user, write=True)
    by = writer(user)
    content = await _content_as_read(root, body)
    try:
        ops = room_page.count_answer_ops(content, body.questionId, list(body.keep))
    except rooms.RoomError as err:
        raise _refused(err.code, str(err), 422) from err
    return await _change(root, body, ops, "the owner answered how many there are", by)


async def _decide(action: str, body: Decide, user: AuthenticatedUser, session_ref: str | None) -> dict:
    root = await _allowed(body.projectId, user, write=True)
    by = writer(user)
    if not approval_on():  # CD-29: the request's shape and the person are checked; the decision waits for SP-1
        raise _refused("not_available_yet", "Approving and discarding rooms is not available yet",
                       status.HTTP_409_CONFLICT)
    try:
        return await get_store().submit(root, body.roomKey, action, by=by, at=_now(), request_id=body.requestId,
                                        args={"version": body.version, "decisions": body.decisions,
                                              "reason": body.reason},
                                        client=client_of(), session_ref=session_ref)
    except store_module.RoomStoreRefused as err:
        raise _answer(err) from err


@router.post("/pack")
async def pack_decision(body: PackDecision, user: AuthenticatedUser) -> dict:
    """Slice 2 (D8): the owner accepts or removes a place pack entry of the pending version, or accepts every
    suggestion at once (each becomes the owner's design; the version still needs the record's approval). Offered only
    where the decisions are (``approval_on``)."""
    root = await _allowed(body.projectId, user, write=True)
    by = writer(user)
    if not approval_on():
        raise _refused("not_available_yet", "The place pack is not available here", status.HTTP_409_CONFLICT)
    content = await _content_as_read(root, body)
    pack = content.get("pack") if content.get("schema") == rooms.SCHEMA_V2 else None
    if pack is None:
        raise _refused("NO_PACK", "This room has no place pack", status.HTTP_409_CONFLICT)
    if body.action == "accept_all":
        ops = [{"op": "pack_accept", "kind": "room", "id": None}] if (pack.get("room") or {}).get(
            "origin") == "suggested" else []
        ops += [{"op": "pack_accept", "kind": kind, "id": e.get(key)}
                for kind, key in (("openings", "openingId"), ("objects", "objectId"), ("zones", "zoneId"),
                                  ("bindings", "assetId"), ("views", "viewId"), ("items", "objectId"))
                for e in pack.get(kind) or [] if e.get("origin") == "suggested"]
        if not ops:
            raise _refused("NOTHING_TO_ACCEPT", "Nothing in the place pack is a suggestion", status.HTTP_409_CONFLICT)
    else:
        ops = [{"op": f"pack_{body.action}", "kind": body.kind, "id": body.entryId or None}]
    return await _change(root, body, ops, f"the owner decided the place pack ({body.action} {body.kind})", by)


@router.post("/approve")
async def approve_room(body: Decide, user: AuthenticatedUser, session_ref: SessionReference) -> dict:
    """The pending version becomes the approved one, when the count-constraint gate lets it."""
    return await _decide("approve", body, user, session_ref)


@router.post("/discard")
async def discard_room(body: Decide, user: AuthenticatedUser, session_ref: SessionReference) -> dict:
    """The pending version is given up."""
    return await _decide("discard", body, user, session_ref)


@router.post("/import")
async def import_room(body: ImportRoom, user: AuthenticatedUser) -> dict:
    """An existing room brought in as suggestions (S3-304): its plan, then a new record created from it in the
    importer's name, with the person who asked recorded on the request document (``requestedBy``, review B-4). The
    store reads the existing room only for a project on the server's opt-in list (review B-3). The existing room is
    read, never written."""
    root = await _allowed(body.projectId, user, write=True)
    asker = writer(user)
    if guard.approver_id(asker, guard.configured()) is None:  # before any read, as the store refuses them
        raise _refused("NOT_APPROVER", "Only an approver on the server's allowlist brings rooms in",
                       status.HTTP_403_FORBIDDEN)
    store = get_store()
    at = _now()
    try:
        plan = await store.plan_import(root, body.envId, body.roomId, at=at, opted_in=opted_in_projects())
        result = await store.submit(root, plan["roomKey"], "create", by=room_import.IMPORTER, at=at,
                                    request_id=body.requestId, requested_by=asker,
                                    args={"ops": plan["ops"], "reason": f"brought in from room {body.roomId}"},
                                    client=client_of())
    except store_module.RoomStoreRefused as err:
        raise _answer(err) from err
    return {"roomKey": plan["roomKey"], "questions": plan["questions"], "leftOut": plan["leftOut"], **result}
