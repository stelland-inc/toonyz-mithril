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
from app.core import rc4_place_pack as place_pack
from app.core import rc4_room_page as room_page
from app.core.rc3_step3_access import EVERY_PROJECT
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


def opted_in_projects(project_id: str | None = None) -> frozenset[str]:
    """Question C: the server's opt-in list (``rc4_room_records_projects``), each ID trimmed. A malformed ID and the
    frozen evidence project are never on it. The store's import is handed this set (review B-3), never one a route
    makes up. A list open to every project (``*``) holds the ``project_id`` asked about."""
    listed = [p.strip() for p in str(get_settings().rc4_room_records_projects).split(",")]
    listed += [project_id] if EVERY_PROJECT in listed and project_id else []
    return frozenset(p for p in listed if _PROJECT_ID.fullmatch(p) and p not in store_module.FROZEN)


def opted_in(project_id: str) -> bool:
    """Question C: only a project on the server's opt-in list (or any, when the list is ``*``), and never the frozen
    evidence project."""
    return isinstance(project_id, str) and project_id in opted_in_projects(project_id)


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
    kind: Literal["", "room", "openings", "objects", "zones", "bindings", "views", "items", "designs"] = ""  # review L1
    entryId: str = Field(default="", max_length=130)  # noqa: N815


class PackImport(_Request):
    """Review H5: bring the measured layout of one room of a place's world record in as suggestions."""
    placeKey: str = Field(pattern=r"^BG:[A-Za-z0-9_:.-]{1,120}$")  # noqa: N815
    worldRoomId: str = Field(min_length=1, max_length=64)  # noqa: N815
    linked: dict[str, str] = Field(default_factory=dict, max_length=20)  # world room ID -> room record key


_PACK_KIND = Literal["room", "openings", "objects", "zones", "bindings", "views", "items", "designs"]


class PackEntry(BaseModel):
    kind: _PACK_KIND
    value: dict[str, Any]


class PackSet(_Request):
    """Review H5: the owner writes one place pack entry as their own design (a correction, or one made by hand).
    World builder review H2: ``also`` holds the entries written with it in the same change (one new version, all or
    none): a design and the placement that uses it; an outline and the mounted objects whose wall numbers it moves."""
    kind: _PACK_KIND
    value: dict[str, Any]
    also: list[PackEntry] = Field(default_factory=list, max_length=60)


class PackStart(_Request):
    """Re-review R-1: the owner starts this room's place pack: a layout of its own, or the layout (coordinate frame) of
    a connected place's record (``joinRoomKey``)."""
    joinRoomKey: str = Field(default="", max_length=128)  # noqa: N815


class PackConfirm(_Request):
    """World builder (W7): the owner says a picture still shows the place as its layout is now."""
    viewId: str = Field(min_length=1, max_length=128)  # noqa: N815


class NewSpace(BaseModel):
    """Review H5: a record for a connected space no story background describes (a corridor beyond the door)."""
    projectId: str = Field(min_length=1, max_length=128)  # noqa: N815
    name: str = Field(min_length=1, max_length=80)
    requestId: str = Field(min_length=8, max_length=128)  # noqa: N815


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
        ops = place_pack.bulk_accept_ops(pack)  # review M1: never the pictures, each is looked at and accepted alone
        if not ops:
            raise _refused("NOTHING_TO_ACCEPT", "Nothing in the place pack is a suggestion", status.HTTP_409_CONFLICT)
    else:
        ops = [{"op": f"pack_{body.action}", "kind": body.kind, "id": body.entryId or None}]
    return await _change(root, body, ops, f"the owner decided the place pack ({body.action} {body.kind})", by)


async def _history_as_read(root: str, body: _Request) -> dict[str, Any]:
    """The record as the page read it (any version, pending or not), refused as ``STALE`` when it moved since."""
    try:
        history = await get_store().history(root, body.roomKey)
    except store_module.RoomStoreRefused as err:
        raise _answer(err) from err
    if history is None:
        raise _refused("NO_RECORD", "No such room record", status.HTTP_404_NOT_FOUND)
    if rooms.history_errors(history) or history["head"]["decisions"] != body.decisions:
        raise _refused("STALE", "The room changed since the page read it: read again", status.HTTP_409_CONFLICT)
    return history


def world_reader() -> Any:
    """The world records' reader (the camera solver's measured layouts, ``rc3WorldModels``). Tests put their own here."""
    from app.services.firestore import get_rc3_run_service

    return get_rc3_run_service()


def picture_urls(project_id: str, record: dict[str, Any]) -> dict[str, str]:
    """A world record picture's stored key -> its served address (the project's pictures under ``mithril/<project>/``
    on the CDN); none without a CDN."""
    base = get_settings().cloudfront_url
    if not base:
        return {}
    out = {}
    for p in record.get("pictures") or []:
        key = str(p.get("imageKey") or "")
        if key:
            out[key] = f"{base}/{key if key.startswith('mithril/') else f'mithril/{project_id}/{key}'}"
    return out


@router.get("/pack-sources")
async def pack_sources(project_id: str, user: AuthenticatedUser) -> dict:
    """Review H5: the measured layouts a place pack can be brought in from: each place's rooms by their names."""
    await _allowed(project_id, user, write=False)
    from app.core.rc3_direction import BACKGROUND_PREFIX, _background_places

    reader = world_reader()
    records = await reader.list_world_records(project_id)
    # Re-review N-2: the story backgrounds a place may be (each place a background sheet counts for), by their names
    backgrounds = sorted({(BACKGROUND_PREFIX + place, str(b.get("name") or ""))
                          for b in await reader.list_backgrounds(project_id) if isinstance(b, dict)
                          for place in _background_places(b)})
    return {"backgrounds": [{"assetId": a, "name": n} for a, n in backgrounds], "sources": [{"placeKey": r.get("placeKey"),
                         "rooms": [{"worldRoomId": x.get("roomId"), "label": x.get("label") or ""}
                                   for x in r.get("rooms") or [] if x.get("roomId")]}
                        for r in records if isinstance(r, dict) and r.get("placeKey")]}


@router.post("/pack-import")
async def pack_import(body: PackImport, user: AuthenticatedUser) -> dict:
    """Review H5: the measured layout of one room brought into this record's pending version as suggestions (by the
    importer, never the owner: each is accepted before the room can be approved). Every room a doorway of it joins is
    named by the owner (``linked``). An entry the owner has already decided is kept as it is."""
    root = await _allowed(body.projectId, user, write=True)
    if not approval_on():
        raise _refused("not_available_yet", "The place pack is not available here", status.HTTP_409_CONFLICT)
    history = await _history_as_read(root, body)
    content = room_page.shown_content(history)
    record = await world_reader().get_world_record(body.projectId, body.placeKey)
    if not isinstance(record, dict) or not any(r.get("roomId") == body.worldRoomId for r in record.get("rooms") or []):
        raise _refused("NO_WORLD", "No measured layout of that room", status.HTTP_404_NOT_FOUND)
    kinds: dict[str, list[str]] = {}
    for o in content["objects"]:
        kinds.setdefault(o.get("kindKey"), []).append(o["objectId"])
    object_ids = {w["objectId"]: (w["objectId"] if any(o["objectId"] == w["objectId"] for o in content["objects"])
                                  else kinds[w["objectId"]][0])
                  for w in record.get("objects") or [] if w.get("room") == body.worldRoomId and (
                      any(o["objectId"] == w["objectId"] for o in content["objects"])
                      or len(kinds.get(w["objectId"]) or []) == 1)}
    frame = "frm_" + re.sub(r"[^a-z0-9_]", "_", body.placeKey.split(":", 1)[1].lower())[:56]
    current = content.get("pack") if content.get("schema") == rooms.SCHEMA_V2 else None
    try:
        suggested = place_pack.from_world(record, body.worldRoomId, {**body.linked, body.worldRoomId: body.roomKey},
                                          (current or {}).get("frameId") or frame, by=room_import.IMPORTER,
                                          at=_now(), object_ids=object_ids,
                                          urls=picture_urls(body.projectId, record))
    except place_pack.PackError as err:
        raise _refused(err.code, str(err), 422) from err
    if not all(own_picture(body.projectId, v["imageRef"]) for v in suggested["views"]):
        raise _refused("PICTURE_URL", "A measured picture is not one of this project's own pictures", 422)
    ops: list[dict[str, Any]] = [] if current else [{"op": "pack_start", "frameId": suggested["frameId"]}]
    decided = {(k, e.get(place_pack._KEY_OF.get(k, ""))) for k in place_pack.KINDS[1:]
               for e in (current or {}).get(k) or [] if e.get("origin") == place_pack.DESIGN}
    if suggested["room"] and not ((current or {}).get("room") or {}).get("origin") == place_pack.DESIGN:
        ops.append({"op": "pack_set", "kind": "room", "value": _value(suggested["room"])})
    ops += [{"op": "pack_set", "kind": k, "value": _value(e)} for k in place_pack.KINDS[1:]
            for e in suggested[k] if (k, e.get(place_pack._KEY_OF[k])) not in decided]
    if not ops:
        raise _refused("NOTHING_TO_IMPORT", "Every entry of this layout is decided already", status.HTTP_409_CONFLICT)
    try:
        return await get_store().submit(root, body.roomKey, "change", by=room_import.IMPORTER, at=_now(),
                                        request_id=body.requestId, requested_by=writer(user),
                                        args={"ops": ops, "decisions": body.decisions,
                                              "reason": f"measured layout of {body.worldRoomId} brought in"},
                                        client=client_of())
    except store_module.RoomStoreRefused as err:
        raise _answer(err) from err


def _value(entry: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in entry.items() if k not in ("origin", "by", "at")}


def own_picture(project_id: str, url: Any) -> bool:
    """Re-review R-8 / N-3: a place picture is one of this project's own stored pictures: on a host the server trusts
    for stored pictures (the CDN or the pictures bucket), under this project's own folder."""
    from urllib.parse import urlparse

    from app.services.s3 import _get_trusted_hostnames

    parsed = urlparse(str(url or ""))
    folders = (f"/mithril/{project_id}/", f"/rc3/{project_id}/", f"/mithril/rc3/{project_id}/")
    return parsed.scheme == "https" and parsed.hostname in _get_trusted_hostnames() and parsed.path.startswith(folders)


@router.get("/pack-staging")
async def pack_staging(project_id: str, room_key: str, run_id: str, user: AuthenticatedUser) -> dict:
    """World builder (section 3): the story spots and staging doors of the run's newest Direction for the scenes set in
    this room's places, so the owner picks them instead of typing IDs. Empty with ``direction: None`` before a
    Direction exists."""
    root = await _allowed(project_id, user, write=False)
    try:
        history = await get_store().history(root, room_key)
    except store_module.RoomStoreRefused as err:
        raise _answer(err) from err
    if history is None:
        raise _refused("NO_RECORD", "No such room record", status.HTTP_404_NOT_FOUND)
    content = room_page.shown_content(history) or {}
    places = [b["assetId"] for b in ((content.get("pack") or {}).get("bindings") or [])]
    from app.core import rc3_step3_approvers
    from app.core import rc4_fact_gate as gate
    from app.services import rc4_fact_gate as fact_gate_service

    directions = await world_reader().list_directions(project_id, run_id)
    when = lambda d: str(d.get("updatedAt") or d.get("createdAt") or "")  # noqa: E731
    if not get_settings().rc4_fact_gate_enabled:  # review M8: the switch off reads exactly as before
        newest = max(directions, key=when, default=None)
        lists = fact_gate_service.staging_lists(newest, places) if newest else {"zones": [], "doors": []}
        return {"direction": bool(newest), "places": places, **lists}
    # Slice 3: the Direction the owner approved as it is now, when there is one; otherwise the newest (a run being
    # written). The reply says which, so a list read from an unapproved Direction is never taken for the approved one.
    approvers = rc3_step3_approvers.configured()
    approved = [d for d in directions if gate.owner_approved(d, approvers)]
    chosen = max(approved or directions, key=when, default=None)
    lists = fact_gate_service.staging_lists(chosen, places) if chosen else {"zones": [], "doors": []}
    return {"direction": bool(chosen), "directionSource": ("approved" if approved else "newest") if chosen else None,
            "places": places, **lists}


@router.post("/pack-confirm")
async def pack_confirm(body: PackConfirm, user: AuthenticatedUser) -> dict:
    """World builder (W7): a stale picture confirmed by the owner against the layout as it is now (stamped again at the
    next approval)."""
    root = await _allowed(body.projectId, user, write=True)
    if not approval_on():
        raise _refused("not_available_yet", "The place pack is not available here", status.HTTP_409_CONFLICT)
    await _history_as_read(root, body)
    return await _change(root, body, [{"op": "pack_confirm", "id": body.viewId}],
                         "the owner confirmed a picture against the layout", writer(user))


@router.post("/pack-start")
async def pack_start(body: PackStart, user: AuthenticatedUser) -> dict:
    """Re-review R-1: start the place pack by hand (no measured layout needed); its entries are then set one by one."""
    root = await _allowed(body.projectId, user, write=True)
    if not approval_on():
        raise _refused("not_available_yet", "The place pack is not available here", status.HTTP_409_CONFLICT)
    history = await _history_as_read(root, body)
    if room_page.shown_content(history).get("schema") == rooms.SCHEMA_V2:
        raise _refused("PACK_TWICE", "This room has its place pack already", status.HTTP_409_CONFLICT)
    frame = "frm_" + body.roomKey.lower().removeprefix("room_")[:56]
    if body.joinRoomKey:
        try:
            other = await get_store().history(root, body.joinRoomKey)
        except store_module.RoomStoreRefused as err:
            raise _answer(err) from err
        joined = room_page.shown_content(other) if other else None
        if not joined or joined.get("schema") != rooms.SCHEMA_V2:
            raise _refused("NO_PACK", "That place has no layout to join", status.HTTP_409_CONFLICT)
        frame = joined["pack"]["frameId"]
    return await _change(root, body, [{"op": "pack_start", "frameId": frame}], "the owner started the place pack",
                         writer(user))


@router.post("/pack-set")
async def pack_set(body: PackSet, user: AuthenticatedUser) -> dict:
    """Review H5: the owner writes one pack entry as their own design (checked by the pack's shape; a new version is
    pending until the room is approved again)."""
    root = await _allowed(body.projectId, user, write=True)
    if not approval_on():
        raise _refused("not_available_yet", "The place pack is not available here", status.HTTP_409_CONFLICT)
    history = await _history_as_read(root, body)
    if room_page.shown_content(history).get("schema") != rooms.SCHEMA_V2:
        raise _refused("NO_PACK", "This room has no place pack", status.HTTP_409_CONFLICT)
    entries = [(body.kind, body.value), *((e.kind, e.value) for e in body.also)]
    for kind, value in entries:
        if kind == "views" and not own_picture(body.projectId, value.get("imageRef")):
            raise _refused("PICTURE_URL", "A place picture must be one of this project's own pictures", 422)
        ref = value.get("reference") if kind == "designs" else None
        if isinstance(ref, dict) and ref.get("kind") == "picture" and not own_picture(body.projectId, ref.get("imageRef")):
            # review M4: a design's reference picture is one of this project's own pictures too
            raise _refused("PICTURE_URL", "An object's reference picture must be one of this project's own pictures", 422)
    return await _change(root, body, [{"op": "pack_set", "kind": k, "value": v} for k, v in entries],
                         f"the owner set the place pack's {' and '.join(dict.fromkeys(k for k, _ in entries))}",
                         writer(user))


@router.post("/new-space")
async def new_space(body: NewSpace, user: AuthenticatedUser) -> dict:
    """Review H5: a record for a connected space (named by the owner); its layout is brought in or set afterwards."""
    root = await _allowed(body.projectId, user, write=True)
    if not approval_on():
        raise _refused("not_available_yet", "The place pack is not available here", status.HTTP_409_CONFLICT)
    import hashlib

    key = "room_space_" + hashlib.sha256(f"{body.projectId}:{body.requestId}".encode()).hexdigest()[:12]
    try:
        result = await get_store().submit(root, key, "create", by=writer(user), at=_now(), request_id=body.requestId,
                                          args={"ops": [{"op": "set", "field": "name",
                                                         "value": {"en": body.name.strip()}}],
                                                "reason": "a connected space", "roomType": "unknown",
                                                "setting": "interior"},
                                          client=client_of())
    except store_module.RoomStoreRefused as err:
        raise _answer(err) from err
    return {"roomKey": key, **result}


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
        plan = await store.plan_import(root, body.envId, body.roomId, at=at, opted_in=opted_in_projects(body.projectId))
        result = await store.submit(root, plan["roomKey"], "create", by=room_import.IMPORTER, at=at,
                                    request_id=body.requestId, requested_by=asker,
                                    args={"ops": plan["ops"], "reason": f"brought in from room {body.roomId}"},
                                    client=client_of())
    except store_module.RoomStoreRefused as err:
        raise _answer(err) from err
    return {"roomKey": plan["roomKey"], "questions": plan["questions"], "leftOut": plan["leftOut"], **result}
