"""Step 3 Stream G wave 1 (M1-9, S3-201): the K-2 record routes the character page needs, thin over the M1 Store.

The page shows one card per person, with each look fact and where it came from. The PD types a value, accepts a
suggestion, approves a version, and answers the questions the resolver raises. What runs here:

- ``GET  /rc3-step3-records``: the project's character records, each as the Store reads it for a page (its version as it
  stands now, what is approved, what waits for approval). Never repaired: a record the Store cannot read is listed as such;
- ``POST /rc3-step3-records/change``: one change of one record, made of the PD's own operations only (type a value,
  accept, edit or reject a suggestion, a design that differs from the story, settle two story statements). Carried out
  by ``Rc3Step3Store.submit`` in the PD's name (``owner:<uid>``, set here and never by the request);
- ``POST /rc3-step3-records/approve``: approve a version, carried out by ``Rc3Step3Store.submit`` (Store Phase 5, A-08);
- ``POST /rc3-step3-records/answer``: the owner's answer to a question the resolver raised, carried out by
  ``Rc3Step3Store.submit_links`` (Store Phase 3, A-06) against the run the server makes from the project's own glossary
  (``rc3_step3_resolver.entries``), never a run from the page. CD-103: with the page's ``run_id``, that run also names
  the people the run's script adds (``server_run``);
- ``POST /rc3-step3-records/start`` (first records, M1V-D1, CD-79): the project's first records, made from what it
  already has by M1-5's plan and written by the Store (``rc3_step3_first_records``: one ``resolve`` of the glossary's
  run in ``script:import``'s name, then the plan's sheets and age suggestions). Not a decision: no session reference;
- ``POST /rc3-step3-records/use`` (owner decision 2026-12-19): which version of a person this episode uses (a bandaged
  leg, or the original again), carried out by ``Rc3Step3Store.submit_links``. A decision: with the session reference;
- ``GET`` and ``POST /rc3-step3-records/carry`` (the same decision): what earlier episodes of the series decided of this
  episode's people, and bringing it in (``rc3_step3_carry``). Only between projects of the one person who asks;
- ``POST /rc3-step3-records/fill`` (the same decision): **the one paid route here**: the cards filled from the story by one
  AI call (``rc3_step3_fill``), started as a task, one at a time per project. The page asks for a yes to the cost first;
- ``POST /rc3-step3-records/guesses``: the guesses that call kept, put on a card as suggestions. Free;
- ``GET  /rc3-step3-records/cast`` (S3-207, G-03): which records share which scenes of the script of one run, for the cast
  side by side. Read through the K-3 package's entry point (``rc3_step3_package.build_for_episode``), the one gated
  reader of the episode's links, with the run's script as the server stores it and no paragraphs; only each scene's
  record keys and the states its IDs stand for are answered. Read only: the page compares the looks itself.

Approve and answer are decisions: each records the reference of the session it was made in (AR-b), which reaches this module only
through SP-1 (``app.api.rc3_session_ref``, CD-34): the proxy's internal header, read only beside the internal secret and
turned at once into its reference. Without one (no key configured, a caller that is not the proxy) the decision is
refused with ``session_ref`` before the Store is called, and the Store refuses it too (``SESSION_REF``). Until SP-1 they
answered 409 ``not_available_yet`` (CD-29, option B).

Every route is off unless ``rc3_step3_records_enabled`` and ``rc3_step3_foundation_enabled`` are both on (404). Then a
project must be on the server's opt-in list (Question C), and the frozen evidence project never is (403 ``forbidden``, the
same answer as a person without access: review G-3). Reading needs
the project's owner or an admin (``require_project_access``); every write needs the owner (``require_project_owner``)
and a user ID on the server's allowlist of people who may change records (``rc3_step3_records_writers``; K-2: proposals
come only from the allowlisted person, D6 approver rule (b)). Empty by default: nobody changes anything. The Store (Phase 5,
Store A) also refuses any person not on its own approver allowlist (``rc3_step3_approver_uids``), so a writer must be on
both; the Store is built with the server's configuration and is never given ``approvers=`` here (SA-2).

**C2 (M1 security review):** the Store trusts ``root`` and ``by`` from its caller. Here ``by`` is always
``owner:<uid of the verified session>`` (``writer``), never from the request; ``root`` is always ``projects/<id>`` of
the project the session was just checked against (``_allowed``: switch, opt-in, then owner or admin for a read, owner
and writers list for a change), before the Store is called.
Records live under ``projects/{id}`` (a project's own records; series records wait for the Q13 gate). Nothing here builds
or changes any image, clip or video request, and nothing here calls a model.

**CD-103 (2026-12-07): people the script adds.** The script writer may name a person the glossary does not have. With the
page's run (``run_id`` on the list and on an answer, checked as a document name before it is read), the server's run is
the glossary's entries and each such person (``rc3_script_characters.script_only``: the resolver's script IDs, audit
C-03), so the owner is **asked** about them ("a new character?") and the existing answer makes the record. Only once the
glossary's own people have their records (the first records): before that a script person answered "new" would keep the
start from making them (the resolver makes a whole entry only where nothing of its kind exists yet). Without ``run_id``,
or for a run that is not there, the glossary's run as before; the start never reads a run.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access, require_project_owner
from app.api.rc3_session_ref import SessionReference, references_can_be_made
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import rc3_script_characters as script_characters
from app.core import rc3_step3_access as access
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_package
from app.core import rc3_step3_readiness as readiness
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_versions as versions
from app.services import rc3_step3_carry as carry_service
from app.services import rc3_step3_fill as fill_service
from app.services import rc3_step3_first_records as first_records
from app.services import rc3_step3_store as store_module

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-step3-records", tags=["rc3-step3-records"])

# The operations the PD makes on the page: their own decisions. A suggestion, a story statement, a state, a rule or an
# alias is never sent from the page (the proposal step and the import make those).
PAGE_OPERATIONS = frozenset({"design", "accept", "reject", "override", "choose"})
# CC-5 (D-CC-1, ``rc4_step3_outfit_states_enabled``): with the switch on the page may also add an outfit to an age, and
# only that: ``{"op": "addState", "kind": "outfit", "modifies": <age stateKey>, "label": {ko|en}, "outfit"?: {ko|en}}``.
# The server makes the state (its key, no fact, no card, applied by ID: ``rc3_step3_readiness.outfit_state``) and, with
# ``outfit``, the owner's design of what it wears; one outfit per change. Approving it is the owner's, like any version.
# Owner decision 2026-12-19: the same person in another condition (cut hair, a bandaged leg) is a version too, added the
# same way with ``kind`` ``condition`` or ``transformation``; ``look`` says what differs: ``{field: {ko|en}}``.
OUTFIT_OPERATION = "addState"
_OUTFIT_FIELDS = frozenset({"op", "kind", "modifies", "label"})
_OUTFIT_TEXT, _LOOK = "outfit", "look"
_VERSION_KINDS = (records.OUTFIT, records.CONDITION, records.TRANSFORMATION)
_LOOK_FIELDS = frozenset({*records.APPEARANCE, *records.APPEARANCE_LISTS})
# Where a record's documents of persons live (the planner's ``record_path`` for a key that is not a prop's).
CHARACTERS = "rc3Characters"
ITEMS, LINKS = "rc3Items", "rc3Links"  # an object's record, and what script IDs it stands for
MOST_RECORDS = 200  # a page lists at most this many records; more is said, never cut silently
# The reasons the server writes when the page gives none (M1-3: every decision of the log says why).
APPROVE_REASON = "approved on the character page"
ANSWER_REASON = "answered on the character page"
USE_REASON = "chosen for this episode on the character page"
# The frozen evidence project: the shared rule's (``rc3_step3_access``), which the package reads too.
FROZEN_PROJECTS = access.FROZEN_PROJECTS
_REQUEST_ID = r"^[A-Za-z0-9_-]{8,128}$"
_RECORD_KEY = r"^[A-Za-z][A-Za-z0-9_]{0,79}$"
_RUN_ID = r"^[A-Za-z0-9_-]{1,128}$"  # a run's document name under ``projects/{id}/rc3Runs``

_store: store_module.Rc3Step3Store | None = None
_client: Any = None


def _refused(code: str, message: str, http: int = status.HTTP_409_CONFLICT) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


def get_client() -> Any:
    """The server's Firestore client, which the Store is given and the list of record keys is read from. Tests put their
    own in ``_client`` (and the Store on it in ``_store``)."""
    global _client
    if _client is None:
        from app.services.firestore import get_db

        _client = get_db()
    return _client


def get_store() -> store_module.Rc3Step3Store:
    """The Store on the server's Firestore client, made once."""
    global _store
    if _store is None:
        _store = store_module.Rc3Step3Store(get_client())
    return _store


def enabled() -> bool:
    """The switch, by the one shared rule (``rc3_step3_access.enabled``) on the server's settings."""
    return access.enabled(get_settings())


def opted_in(project_id: str) -> bool:
    """Question C, by the one shared rule (``rc3_step3_access.opted_in``): only a project on the server's opt-in list,
    and never the frozen evidence project."""
    return access.opted_in(project_id, get_settings())


def _forbidden() -> HTTPException:
    """One answer for a project that is not opted in and for a person who may not use it (review G-3): a person who owns
    neither cannot tell from it which projects are on the opt-in list."""
    return _refused("forbidden", "These records are not available to you", status.HTTP_403_FORBIDDEN)


async def _allowed(project_id: str, user: AuthenticatedUser, *, write: bool) -> str:
    """The root of the project's records, once the switch, the opt-in list and the person allow it. The opt-in list is
    asked first, before any project data is read (Question C, condition 9); its refusal and the access refusal are the
    same answer (``_forbidden``)."""
    if not enabled():
        raise _refused("step3_records_disabled", "Step 3 records are off for this deployment", status.HTTP_404_NOT_FOUND)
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
    # Only the project's owner gets this far on a write, and they know their project is opted in.
    if write and getattr(user, "uid", None) not in get_settings().rc3_step3_records_writers:
        raise _refused("not_a_writer", "Only the people the server lists can change records", status.HTTP_403_FORBIDDEN)
    return f"projects/{project_id}"


def writer(user: AuthenticatedUser) -> str:
    """Who asks, in the Store's words: the signed-in person, as the server knows them."""
    uid = getattr(user, "uid", None)
    if not isinstance(uid, str) or not uid:
        raise _refused("forbidden", "Sign in to change a record", status.HTTP_403_FORBIDDEN)
    return f"owner:{uid}"


# --- reading ------------------------------------------------------------------------------------------------------


def page_record(key: str, read: store_module.RecordRead) -> dict[str, Any] | None:
    """One record as the page shows it, or None when there is no record under the key. A record that cannot be read is
    listed with ``readable: False`` and no content: nothing is repaired or guessed."""
    if not read.exists:
        return None
    problems = [*read.stored_errors, *read.seal_errors]
    out: dict[str, Any] = {"recordKey": key, "readable": False, "changeable": False, "content": None,
                           "approvedVersion": None, "pendingVersion": None, "decisions": 0, "waiting": [],
                           "approvedParts": []}
    # The readers below go by the seal only (M1-3), and an empty ``seal_errors`` is that seal: nothing more is checked.
    if read.history is None or problems:
        return out
    head = read.history["head"]
    approved_version = head["approvedVersion"]
    out.update(
        readable=True,
        changeable=not read.newer_rules,
        content=versions.current(read.history),
        approvedVersion=approved_version,
        pendingVersion=head["pendingVersion"],
        decisions=head["decisions"],
        waiting=versions.waiting(read.history),
        approvedParts=versions.approved(read.history, approved_version)["parts"] if approved_version else [],
    )
    return out


async def record_keys(root: str) -> tuple[list[str], bool]:
    """The keys of the root's character records, sorted, at most ``MOST_RECORDS``; and whether there were more."""
    keys: list[str] = []
    more = False
    async for ref in get_client().collection(f"{root}/{CHARACTERS}").list_documents():
        if len(keys) >= MOST_RECORDS:
            more = True
            break
        keys.append(ref.id)
    return sorted(keys), more


async def items_of(root: str) -> list[dict[str, Any]]:
    """The project's objects as the page shows and approves them: each record with the script IDs its link stands for."""
    client, out = get_client(), []
    async for ref in client.collection(f"{root}/{ITEMS}").list_documents():
        if len(out) >= MOST_RECORDS:
            break
        made = page_record(ref.id, await read_for_page(root, ref.id))
        link = ((await client.document(f"{root}/{LINKS}/{ref.id}").get()).to_dict() or {}).get("doc") or {}
        if made is not None:
            out.append({**made, "ids": [i["id"] for i in link.get("ids") or [] if isinstance(i, dict) and i.get("id")]})
    return sorted(out, key=lambda r: r["recordKey"])


def available(start: bool = False, change: bool = True) -> dict[str, bool]:
    """What the routes carry out. ``change``: whether this person may change the cards (``change_allowed``); one who may
    not is offered no decision either, so the page never asks them for what they cannot do. Approve and answer need a usable session reference key on the server (SA-D7): without
    one every decision is refused, so the page does not offer them (a key that is set but too short included, review L1).
    ``start`` (FRR-5): whether this person may start the first records here (``start_allowed``); only the list says so."""
    decides = change and references_can_be_made()
    return {"read": True, "change": change, "approve": decides, "answer": decides, "start": start}


async def start_allowed(project_id: str, user: AuthenticatedUser, scope_open: bool) -> bool:
    """FRR-5: whether the start would let this person through: the project's scope is open to the Store (no series),
    and the person is its owner, on the writers list and on the Store's approver allowlist. Asked after the list's own
    access check, so it reveals nothing of the opt-in list to anyone who may not read the project."""
    return scope_open and await change_allowed(project_id, user)


async def change_allowed(project_id: str, user: AuthenticatedUser) -> bool:
    """Whether a change by this person would be taken: the project's owner, on the writers list and on the Store's approver
    allowlist. Asked after the access check, as ``start_allowed``."""
    uid = getattr(user, "uid", None)
    if not isinstance(uid, str) or not uid or uid not in get_settings().rc3_step3_records_writers:
        return False
    if get_store().refuses(f"owner:{uid}"):
        return False
    try:
        await require_project_owner(project_id, user)
    except HTTPException as err:
        if err.status_code != status.HTTP_403_FORBIDDEN:
            raise
        return False
    return True


async def read_for_page(root: str, key: str) -> store_module.RecordRead:
    """The Store's read of one record. Store Phase 4 refuses a read the project's scope does not allow (no such project,
    records that moved under a series, the closed series gate): that is a refusal the page words, never a server error."""
    try:
        return await get_store().read_record(root, key)
    except ValueError as err:
        code = getattr(err, "code", None)
        if not isinstance(code, str):
            raise
        raise _refused(code.lower(), "These records cannot be read here") from err


@router.get("")
async def list_records(project_id: str, user: AuthenticatedUser, run_id: str | None = None) -> dict:
    root = await _allowed(project_id, user, write=False)
    checked_run(run_id)
    keys, more = await record_keys(root)
    shown = []
    for key in keys:
        made = page_record(key, await read_for_page(root, key))
        if made is not None:
            shown.append(made)
    questions, uses, scope_open = await open_questions(root, project_id, run_id)
    writes = await change_allowed(project_id, user)
    client = get_client()
    return {"records": shown, "more": more, "questions": questions, "uses": uses,
            "fill": fill_service.for_page(await fill_service.read_fill(client, project_id), shown),
            "carried": await carry_service.note(client, project_id),
            **({"items": await items_of(root)} if get_settings().rc4_source_approvals_enabled else {}),
            "available": available(start=writes and scope_open, change=writes)}


async def open_questions(root: str, project_id: str,
                         run_id: str | None) -> tuple[list[dict[str, Any]], dict[str, dict[str, list[str]]], bool]:
    """The resolver's open questions (first records, CD-79): the run as the server makes it (``server_run``: the
    glossary's, and with ``run_id`` the people its script adds, CD-103; the very run ``/answer`` resolves again) read
    against the episode's links and answer log (Store Phase 3), each in M1-4's own shape, which the page and ``/answer``
    take. Read only. A read the Store refuses for the project's scope, or an episode it cannot read, lists no question
    (logged): the records listing answers as before. The second value: which version each record's IDs stand for in this
    episode (``{recordKey: {stateKey: [id]}}``). The last says whether the Store read the episode at all
    (FRR-5: no start is offered where it cannot)."""
    try:
        entries, report = await run_and_report(root, project_id, run_id)
        if report is None:
            report = await get_store().questions(root, entries)
    except ValueError as err:
        code = getattr(err, "code", None)
        if not isinstance(code, str):
            raise
        logger.info("[STEP3-RECORDS] %s: no questions listed: %s", root, code)
        return [], {}, False
    return report["questions"], report.get("uses") or {}, True


@router.get("/record")
async def read_record(project_id: str, record_key: str, user: AuthenticatedUser) -> dict:
    root = await _allowed(project_id, user, write=False)
    if not re.fullmatch(_RECORD_KEY, record_key or ""):
        raise _refused("record_unknown", "There is no such record", status.HTTP_404_NOT_FOUND)
    made = page_record(record_key, await read_for_page(root, record_key))
    if made is None:
        raise _refused("record_unknown", "There is no such record", status.HTTP_404_NOT_FOUND)
    return {"record": made, "available": available()}


# --- the cast side by side (S3-207, G-03) --------------------------------------------------------------------------


async def read_run(project_id: str, run_id: str) -> dict[str, Any] | None:
    """The run the page shows, as stored (``projects/{id}/rc3Runs/{run}``); None when there is none."""
    from app.services.firestore import get_rc3_run_service

    return await get_rc3_run_service().get_run(project_id, run_id)


def cast_of(package: dict[str, Any]) -> list[dict[str, Any]]:
    """Each scene of a package, in the script's order and numbered from 1, with the records in it in the order its lines
    name them: each record's key and the states its IDs in the scene stand for (sorted; none for a record in the scene
    by a paragraph only). An ID no link holds has no record, so no card: it is left out, and no script ID is answered."""
    lookup = package["lookup"]
    scenes = []
    for number, (scene_id, scene) in enumerate(package["scenes"].items(), start=1):
        cast = []
        for member in scene["cast"]:
            if member["recordKey"] is None:
                continue
            states = {lookup[i]["stateKey"] for i in member["ids"] if i in lookup}
            cast.append({"recordKey": member["recordKey"], "stateKeys": sorted(s for s in states if s is not None)})
        scenes.append({"sceneId": scene_id, "number": number, "cast": cast})
    return scenes


@router.get("/cast")
async def read_cast(project_id: str, run_id: str, user: AuthenticatedUser) -> dict:
    """Which records share which scenes of the run's script. The switch, the opt-in list and the person first
    (``_allowed``); then the run; then the episode's links through the package's entry point, which asks the switch and
    the opt-in again with the server's settings. Paragraphs are not read (no source text is fetched): a record in a scene
    only by a paragraph (``appearsIn``) is not in its cast here."""
    root = await _allowed(project_id, user, write=False)
    if not isinstance(run_id, str) or not re.fullmatch(_RUN_ID, run_id):
        raise _refused("run_unknown", "There is no such script", status.HTTP_404_NOT_FOUND)
    stored = await read_run(project_id, run_id)
    script = stored.get("script") if isinstance(stored, dict) else None
    if not isinstance(script, dict):
        raise _refused("run_unknown", "There is no such script", status.HTTP_404_NOT_FOUND)
    try:
        package = await rc3_step3_package.build_for_episode(get_store(), root, script=script, paragraphs=[])
    except rc3_step3_package.PackageError as err:
        if err.code == rc3_step3_package.OFF:
            raise _refused("step3_records_disabled", "Step 3 records are off for this deployment",
                           status.HTTP_404_NOT_FOUND) from err
        if err.code == rc3_step3_package.NOT_OPTED_IN:
            raise _forbidden() from err
        raise _refused("script_unreadable", "The scenes of this script cannot be read") from err
    except ValueError as err:
        code = getattr(err, "code", None)
        if not isinstance(code, str):
            raise
        raise _refused(code.lower(), "These records cannot be read here") from err
    return {"scenes": cast_of(package)}


# --- changing -----------------------------------------------------------------------------------------------------


class Step3ChangeRequest(BaseModel):
    project_id: str
    record_key: str = Field(pattern=_RECORD_KEY)
    request_id: str = Field(pattern=_REQUEST_ID)
    decisions: int = Field(ge=0)
    ops: list[dict[str, Any]] = Field(min_length=1, max_length=50)
    # Every decision of the log says why (M1-3). The page sends what the PD did, in plain words.
    reason: str = Field(min_length=1, max_length=2000)


def outfit_states_on() -> bool:
    """CC-5: whether the page may add outfits and approval asks for the required fields."""
    return get_settings().rc4_step3_outfit_states_enabled is True


def new_outfit_key(record_key: str, request_id: str) -> str:
    """CC-5: the key of an outfit the page adds, made by the server from the record and the page's request (review I-1):
    a repeat of one request makes the same key, so the Store answers it as before; another request makes another (the
    Store refuses a key that was ever used: ``KEY_USED``)."""
    digest = hashlib.sha256(f"{record_key}\n{request_id}".encode()).hexdigest()
    return f"{readiness.OUTFIT_PREFIX}{digest[:12]}"


def outfit_ops(op: dict[str, Any], record_key: str, request_id: str,
               cards: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """CC-5: the Store's operations for one version the page adds: the state, the sheet card of the age it changes
    (``cards``, by state: its picture is drawn on that card), then what differs in it (``outfit``, or each field of
    ``look``) as the owner's design. Anything else in it is refused, as is a version that is not one (422)."""
    look = op.get(_LOOK, {_OUTFIT_TEXT: op[_OUTFIT_TEXT]} if _OUTFIT_TEXT in op else {})
    if not _OUTFIT_FIELDS <= set(op) <= _OUTFIT_FIELDS | {_OUTFIT_TEXT, _LOOK} or {_OUTFIT_TEXT, _LOOK} <= set(op) or (
            op["kind"] not in _VERSION_KINDS) or not (
            isinstance(op["modifies"], str) and re.fullmatch(_RECORD_KEY, op["modifies"])) or not facts.is_text(
            op["label"]) or not isinstance(look, dict) or not set(look) <= _LOOK_FIELDS or not all(
            facts.is_text(text) for text in look.values()):
        raise _refused("operation", "The page can only add a version to an age, with its name and what differs", 422)
    key = new_outfit_key(record_key, request_id)
    made = [{"op": OUTFIT_OPERATION, **readiness.outfit_state(key, op["modifies"], op["label"], op["kind"])}]
    if (cards or {}).get(op["modifies"]):
        made.append({"op": "sheet", "cardId": cards[op["modifies"]], "stateKey": key})
    for field, text in look.items():
        item = "[+]" if field in records.APPEARANCE_LISTS else ""
        made.append({"op": "design", "where": f"states.{key}.{field}{item}", "text": text})
    return made


async def base_cards(root: str, body: Step3ChangeRequest) -> dict[str, str]:
    """The sheet card of each state of the record, read only when the page adds a version; {} when it cannot be read (the
    version is then drawn on the card of its age all the same: ``rc4_picture_pins.sheet_of``)."""
    if not outfit_states_on() or not any(op.get("op") == OUTFIT_OPERATION for op in body.ops):
        return {}
    read = await read_for_page(root, body.record_key)
    content = versions.current(read.history) if read.history and not read.stored_errors else {}
    return {s["stateKey"]: s["sheet"]["cardId"] for s in content.get("states") or [] if s.get("sheet")}


def change_request(body: Step3ChangeRequest, cards: dict[str, str] | None = None) -> bytes:
    """The Store's ``change`` request, as bytes. Only the PD's own operations; who asks and when are never in it. CC-5:
    with the outfit switch, one outfit added to an age (``outfit_ops``; ``cards``: ``base_cards``)."""
    outfits = outfit_states_on()
    ops: list[dict[str, Any]] = []
    added = 0
    for op in body.ops:
        name = op.get("op") if isinstance(op, dict) else None
        if outfits and name == OUTFIT_OPERATION:
            added += 1
            if added > 1:
                raise _refused("operation", "Add one version at a time", 422)
            ops += outfit_ops(op, body.record_key, body.request_id, cards)
            continue
        if name not in PAGE_OPERATIONS:
            raise _refused("operation", "The page can only type, accept, reject or settle a value",
                           422)
        ops.append(op)
    request = {"requestId": body.request_id, "kind": "change", "recordKey": body.record_key,
               "reason": body.reason, "decisions": body.decisions, "ops": ops}
    return json.dumps(request, ensure_ascii=False).encode("utf-8")


def answered(result: store_module.StoreResult) -> dict:
    """What a Store result is for the page: the answer of a stored decision, else an error it can word."""
    if result.outcome in (store_module.WRITTEN, store_module.REPEAT):
        return {"outcome": result.outcome, "answer": result.answer}
    if result.outcome == store_module.REFUSED and not result.defect:
        raise _refused(str(result.code).lower(), "The record did not take this change")
    if result.outcome == store_module.REFUSED:
        logger.error("[STEP3-RECORDS] the store refused a change for a reason in code: %s", result.code)
        raise _refused("defect", "The change could not be saved", status.HTTP_500_INTERNAL_SERVER_ERROR)
    raise _refused("busy", "The record is busy; try again", status.HTTP_503_SERVICE_UNAVAILABLE)


@router.post("/change")
async def change_record(body: Step3ChangeRequest, user: AuthenticatedUser) -> dict:
    root = await _allowed(body.project_id, user, write=True)
    raw = change_request(body, await base_cards(root, body))
    return answered(await get_store().submit(raw, root=root, by=writer(user)))


# --- decisions: approve and answer (SP-1) ----------------------------------------------------------------------------


class Step3ApproveRequest(BaseModel):
    project_id: str
    record_key: str = Field(pattern=_RECORD_KEY)
    request_id: str = Field(pattern=_REQUEST_ID)
    decisions: int = Field(ge=0)
    version: int = Field(ge=1)
    named: list[str] = Field(min_length=1, max_length=100)
    reason: str = Field(default="", max_length=2000)


class Step3AnswerReply(BaseModel):
    answer: Literal["same", "new", "not_same"]
    record_key: str | None = Field(default=None, pattern=_RECORD_KEY)
    states: dict[str, str | None] | None = None
    ids: list[str] | None = Field(default=None, max_length=100)
    name: dict[str, str] | None = None


class Step3AnswerRequest(BaseModel):
    project_id: str
    request_id: str = Field(pattern=_REQUEST_ID)
    question_ids: list[str] = Field(min_length=1, max_length=100)
    reply: Step3AnswerReply
    # CD-103: the page's run, whose script may name people the glossary does not (``server_run``). None: the glossary's.
    run_id: str | None = Field(default=None, pattern=_RUN_ID)


def _decided_in(session_ref: str | None) -> str:
    """The session reference a decision records, or the refusal that nothing can be decided without one (asked after the
    access checks, before the Store: nothing is read for it)."""
    if session_ref is None:
        raise _refused("session_ref", "Decisions cannot be recorded on this server yet")
    return session_ref


def approve_request(body: Step3ApproveRequest) -> bytes:
    """The Store's ``approve`` request, as bytes. Who asks, when and in which session are never in it."""
    request = {"requestId": body.request_id, "kind": "approve", "recordKey": body.record_key,
               "reason": body.reason.strip() or APPROVE_REASON, "decisions": body.decisions, "version": body.version,
               "named": body.named}
    return json.dumps(request, ensure_ascii=False).encode("utf-8")


def store_reply(reply: Step3AnswerReply) -> dict[str, Any]:
    """The owner's reply in the resolver's words: only what the page gave. A field the kind of answer does not take is
    passed on, so the resolver refuses it, never drops it."""
    given = {"answer": reply.answer, "recordKey": reply.record_key, "states": reply.states, "ids": reply.ids,
             "name": reply.name}
    return {key: value for key, value in given.items() if value is not None}


async def project_glossary(project_id: str) -> Any:
    """The project's glossary as it stands (``idConverter/data``)."""
    from app.services.firestore import get_id_converter_service

    return ((await get_id_converter_service().get_data(project_id)) or {}).get("glossary")


def checked_run(run_id: str | None) -> None:
    """CD-103: a run ID the page sent is a run's document name (as the cast route takes it), refused before anything is
    read; None is no run."""
    if run_id is not None and not re.fullmatch(_RUN_ID, run_id):
        raise _refused("run_unknown", "There is no such script", status.HTTP_404_NOT_FOUND)


def has_new_people(report: dict[str, Any]) -> bool:
    """Whether the glossary's run still has a person the episode has no record of (the resolver's ``new``: nothing of
    their kind exists yet, so the first records were not made)."""
    return any(entry["type"] == resolver.CHARACTER for entry in report["new"])


async def server_run(root: str, project_id: str, run_id: str | None) -> list[dict[str, Any]]:
    """CD-103: the run the list's questions and an answer are read against (``run_and_report``)."""
    return (await run_and_report(root, project_id, run_id))[0]


async def run_and_report(root: str, project_id: str,
                         run_id: str | None) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """CD-103: the run the list's questions and an answer are read against, and the resolver's report of exactly that run
    where reading it was needed (else None). The run the server makes from the project's glossary as it stands
    (``resolver.entries``; the Store resolves it again before it takes an answer: a question that run no longer asks is
    refused); with ``run_id``, also each person the
    run's script names that the glossary does not list (``script_only``, from the run's script and story pack) and no
    link of the episode holds yet, each one an entry of its own that the resolver only ever asks about. Read only.

    - Not while the glossary's own people have no records yet (``has_new_people``, read on the glossary's run alone): their
      first records come first. A script person answered "new" before would keep the start from making them.
    - An ID a link holds already has its record: it is left out, so its name never stands beside the glossary's (a script
      written before Step 1 ran again names its people by their older IDs; the glossary's new ID of the same name is then
      attached by name as before, never asked as "named twice").
    - A run that is not there, or whose script names no one new: the glossary's run."""
    glossary = await project_glossary(project_id)
    entries = resolver.entries(glossary)
    if run_id is None:
        return entries, None
    stored = await read_run(project_id, run_id)
    stored = stored if isinstance(stored, dict) else {}
    added = script_characters.script_only(stored.get("script"), stored.get("storyPack"), glossary)
    if not added:
        return entries, None
    alone = await get_store().questions(root, entries)
    if has_new_people(alone):
        return entries, alone
    whole = resolver.entries(glossary, added)
    report = await get_store().questions(root, whole)
    held = {item["id"] for item in report["held"] if item["from"] == "script"}
    if not held:
        return whole, report
    added = [item for item in added if item["id"] not in held]
    return (resolver.entries(glossary, added), None) if added else (entries, alone)


async def require_ready(root: str, body: Step3ApproveRequest) -> None:
    """CC-5 (G-17): refuse to approve a version of a person that still lacks a field a drawing needs
    (``rc3_step3_readiness.missing_for_approval``: the page's list), read from what the approval would write
(``approval_content``) as the request saw the record. Nothing is
    refused here when the record has changed since (the Store answers ``stale``) or cannot be read (the Store answers)."""
    read = await read_for_page(root, body.record_key)
    if read.history is None or read.stored_errors or read.seal_errors:
        return
    if read.history["head"]["decisions"] != body.decisions:
        return
    # Review H-1: what the approval would write (the named parts, and what was approved before), not the pending version
    content = readiness.approval_content(read.history, body.version, body.named)
    if content is None:
        return
    lacking = {}
    for part in body.named:
        if isinstance(part, str) and part.startswith("state_"):
            missing = readiness.missing_for_approval(content, part[len("state_"):])
            if missing:
                lacking[part] = missing
    if lacking:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={
            "code": "not_ready", "message": "This version still needs information before it can be approved",
            "missing": lacking})


@router.post("/approve")
async def approve_record(body: Step3ApproveRequest, user: AuthenticatedUser, session_ref: SessionReference) -> dict:
    root = await _allowed(body.project_id, user, write=True)
    by = writer(user)
    decided_in = _decided_in(session_ref)
    if outfit_states_on():
        await require_ready(root, body)
    return answered(await get_store().submit(approve_request(body), root=root, by=by, session_ref=decided_in))


@router.post("/answer")
async def answer_question(body: Step3AnswerRequest, user: AuthenticatedUser, session_ref: SessionReference) -> dict:
    root = await _allowed(body.project_id, user, write=True)
    by = writer(user)
    decided_in = _decided_in(session_ref)
    try:
        entries = await server_run(root, body.project_id, body.run_id)
    except ValueError as err:  # CD-103: the episode read for the page's run, refused for the project's scope
        code = getattr(err, "code", None)
        if not isinstance(code, str):
            raise
        raise _refused(code.lower(), "These records cannot be read here") from err
    request = {"requestId": body.request_id, "kind": "answer", "reason": ANSWER_REASON,
               "run": entries, "questionIds": list(body.question_ids),
               "reply": store_reply(body.reply)}
    return answered(await get_store().submit_links(request, root=root, by=by, session_ref=decided_in))


# --- the first records (finding M1V-D1, CD-79) -------------------------------------------------------------------------


class Step3StartRequest(BaseModel):
    project_id: str


# The Store's scope refusals the page words, as the route's codes (anything else of the Store's planner is not importable).
_SCOPE_CODES = frozenset({"SERIES_GATE_CLOSED", "NO_PROJECT", "SERIES_ID", "SCOPE_MOVED", "PIN_STORED"})


@router.post("/start")
async def start_records(body: Step3StartRequest, user: AuthenticatedUser) -> dict:
    """The project's first records, made from what it already has (``rc3_step3_first_records``). Access as for a change
    (switch, opt-in, owner, writers list), and the Store's approver allowlist, which a change of the person's own must
    meet too. No session reference: nothing is decided (every fact is a suggestion; the Store asks a reference only of
    approve, discard, confirm and an answer). What is written is written by ``script:import`` (M1-5); the person who
    started it is logged."""
    root = await _allowed(body.project_id, user, write=True)
    person = writer(user)
    store = get_store()
    if store.refuses(person):
        raise _refused("not_approver", "Only the people the server lists can make records", status.HTTP_403_FORBIDDEN)
    logger.info("[STEP3-START] %s started by %s", root, person)
    try:
        result, summary = await first_records.start(store, root, body.project_id, person)
    except first_records.StartRefused as err:
        logger.warning("[STEP3-START] %s: nothing written: %s", root, err)
        if err.code == first_records.BUSY:
            raise _refused("busy", "The project changed while it was read; try again",
                           status.HTTP_503_SERVICE_UNAVAILABLE) from err
        raise _refused(err.code, "These records cannot be made from this project's data") from err
    except ValueError as err:
        code = getattr(err, "code", None)
        if not isinstance(code, str):
            raise
        if code not in _SCOPE_CODES:
            logger.error("[STEP3-START] %s: the Store refused reading the episode: %s", root, code)
            raise _refused("not_importable", "These records cannot be made from this project's data") from err
        raise _refused(code.lower(), "Records cannot be made for this project here") from err
    done = answered(result)
    # FRR-2: "partial" whenever anything of it was not written (``notWritten``: each count with its own reason, CD-81)
    if any(count > 0 for count in summary["notWritten"].values()):
        outcome = "partial"
    elif any(summary[part] > 0 for part in ("made", "attached", "linked", "filled")):
        outcome = "written"
    else:
        outcome = "nothing_new"
    return {"outcome": outcome, "answer": summary, "stored": done["outcome"]}


# --- the cards of a story told in episodes, and filled from it (owner decision 2026-12-19) ------------------------------


class Step3UseRequest(BaseModel):
    project_id: str
    record_key: str = Field(pattern=_RECORD_KEY)
    state_key: str = Field(pattern=_RECORD_KEY)
    request_id: str = Field(pattern=_REQUEST_ID)


@router.post("/use")
async def use_version(body: Step3UseRequest, user: AuthenticatedUser, session_ref: SessionReference) -> dict:
    """Which version of a person this episode uses from now on."""
    root = await _allowed(body.project_id, user, write=True)
    request = {"requestId": body.request_id, "kind": store_module.USE, "reason": USE_REASON,
               "recordKey": body.record_key, "stateKey": body.state_key}
    return answered(await get_store().submit_links(request, root=root, by=writer(user),
                                                   session_ref=_decided_in(session_ref)))


class Step3CarryRequest(BaseModel):
    project_id: str
    record_keys: list[str] | None = Field(default=None, max_length=MOST_RECORDS)


async def _earlier(work: Any) -> Any:
    """What the carry answers, its Store refusals worded as the list's are."""
    try:
        return await work
    except ValueError as err:
        code = getattr(err, "code", None)
        if not isinstance(code, str):
            raise
        raise _refused(code.lower(), "These records cannot be read here") from err


@router.get("/carry")
async def carry_offers(project_id: str, user: AuthenticatedUser) -> dict:
    """Who could be brought in from an earlier episode, and from which. [] for a person who may not change the cards."""
    await _allowed(project_id, user, write=False)
    if not await change_allowed(project_id, user):
        return {"offers": []}
    found = await _earlier(carry_service.plan(get_client(), get_store(), project_id, writer(user).split(":", 1)[1]))
    return {"offers": carry_service.offer(found)}


@router.post("/carry")
async def carry_cards(body: Step3CarryRequest, user: AuthenticatedUser, session_ref: SessionReference) -> dict:
    await _allowed(body.project_id, user, write=True)
    uid = writer(user).split(":", 1)[1]
    return await _earlier(carry_service.carry(get_client(), get_store(), body.project_id, uid, session_ref,
                                              body.record_keys))


class Step3FillRequest(BaseModel):
    project_id: str
    run_id: str | None = Field(default=None, pattern=_RUN_ID)
    record_keys: list[str] | None = Field(default=None, min_length=1, max_length=MOST_RECORDS)
    guess: bool = False


_FILL_REFUSALS = {
    fill_service.ALREADY_RUNNING: "The cards are being filled already",
    fill_service.NOTHING_OPEN: "Every card has its details already",
    fill_service.NO_STORY: "There is no story text to read yet",
}


@router.post("/fill")
async def fill_cards(body: Step3FillRequest, user: AuthenticatedUser) -> dict:
    """Start filling the cards from the story. Paid: the page asked for a yes to the cost before it sent this, and what is
    refused here is refused before anything is paid."""
    root = await _allowed(body.project_id, user, write=True)
    uid = writer(user).split(":", 1)[1]
    if get_store().refuses(f"owner:{uid}"):
        raise _refused("not_approver", "Only the people the server lists can change records", status.HTTP_403_FORBIDDEN)
    people = await _earlier(fill_service.open_cards(get_store(), body.project_id, body.record_keys))
    if not people:
        raise _refused(fill_service.NOTHING_OPEN, _FILL_REFUSALS[fill_service.NOTHING_OPEN])
    if not await fill_service.story_paragraphs(body.project_id, await fill_service.read_run(body.project_id, body.run_id)):
        raise _refused(fill_service.NO_STORY, _FILL_REFUSALS[fill_service.NO_STORY])
    await enforce_spend(uid, fill_service.core.STAGE)
    try:
        fill = await fill_service.begin(get_client(), body.project_id, uid, record_keys=body.record_keys,
                                        guess=body.guess, run_id=body.run_id)
    except fill_service.FillRefused as err:
        raise _refused(err.code, _FILL_REFUSALS.get(err.code, "The cards cannot be filled now")) from err
    from app.workers.tasks import process_rc3_character_cards

    try:
        await process_rc3_character_cards.kiq(body.project_id, fill["fillId"], uid)
    except Exception as err:
        await fill_service.finish(get_client(), body.project_id, fill["fillId"],
                                  {"status": fill_service.FAILED, "error": "queue_failed"})
        raise _refused("busy", "The work could not be started; try again", status.HTTP_503_SERVICE_UNAVAILABLE) from err
    logger.info("[STEP3-FILL] %s started by %s", root, uid)
    return {"outcome": "started", "fillId": fill["fillId"], "people": len(people)}


class Step3GuessesRequest(BaseModel):
    project_id: str
    record_key: str | None = Field(default=None, pattern=_RECORD_KEY)
    state_key: str | None = Field(default=None, pattern=_RECORD_KEY)


@router.post("/guesses")
async def use_guesses(body: Step3GuessesRequest, user: AuthenticatedUser) -> dict:
    """"Let AI fill it in": what the paid call worked out for a card, put on it as suggestions. Free, nothing approved."""
    await _allowed(body.project_id, user, write=True)
    uid = writer(user).split(":", 1)[1]
    if get_store().refuses(f"owner:{uid}"):
        raise _refused("not_approver", "Only the people the server lists can change records", status.HTTP_403_FORBIDDEN)
    used = await fill_service.use_guesses(get_store(), get_client(), body.project_id, state_key=body.state_key,
                                          record_keys=None if body.record_key is None else [body.record_key])
    return {"outcome": "written" if used["fields"] else "nothing_new", "answer": used}
