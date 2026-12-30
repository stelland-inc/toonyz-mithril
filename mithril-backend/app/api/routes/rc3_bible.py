"""RC4 E2-2: the Environment Owner's Background Bible review API (design §4.10, §4.12; E2-D1, E2-D2; Q1-Q11).

Sandbox only. Every request 404s unless ``rc3_enabled`` is on (the RC3 router gate), ``RC3_BIBLE_REVIEW_ENABLED`` is
on, and this process's Firebase project is on ``RC3_BIBLE_REVIEW_FIREBASE_PROJECTS`` (``app/core/rc3_bible_settings``;
all off or empty by default).

- ``GET /rc3-bible/room``: what the owner reviews. The scope owner, or (read-only) the owner of a project with a live
  binding to the room (Q3).
- ``GET /rc3-bible/project-rooms``: the rooms a project's sheets are bound to (Q10). The project's or its series' owner.
- ``POST /rc3-bible/decisions``: one owner decision, in one transaction (``rc3_bible_transactions``). The scope owner
  only: no admin exception, no delegate (E2-D2); the actor is always ``owner:<signed-in uid>``. ``recommend`` stays a
  CLI action (Q4). Frozen rooms (E2-D1) refuse ``select_master``, ``approve``, ``approve_change``, ``revert`` and
  (RC4 E2-4) ``edit_draft_objects`` before anything is read. RC4 E2-4 adds the wall-order edit: ``propose_objects``
  (an approved room's pending version) and ``edit_draft_objects`` (a draft room's new current version), both from an
  ``objects`` list the server composes onto the current version, and ``withdraw_change``.

Writes go only to the Bible. Nothing here reads or writes an E1 record, and no model is called.

RC4 E2-6 adds the room's views, behind ``RC3_BIBLE_VIEWS_ENABLED`` on top of the gates above (off by default):

- ``GET /rc3-bible/views``: coverage per wall, the views with their newest check, a proposal per uncovered wall, the
  models and the estimate of each paid action. Read like ``/room``.
- ``POST /rc3-bible/views/draw`` and ``/views/check`` (paid, the scope owner only): the body must confirm the current
  estimate (``confirmCostUsd``), the request is recorded before the provider is called (a repeat replays and never
  pays twice), the provider runs with the Bible's own model, and the drawn draft view or the check is recorded after.
  Drawing and checking stay allowed on a frozen room: they leave only pending data (V-10).
- ``POST /rc3-bible/views/decision``: approve or reject a draft view (the scope owner only); a frozen room refuses
  ``approve_view``. These routes call a model only on draw and check, and only after the owner confirmed the cost.

RC4 E2-4b adds the read, behind the same flag (S-3):

- ``POST /rc3-bible/views/read`` (paid, the scope owner only): one approved view that faces a wall is read with the
  Bible's vision model and the unchanged place-record prompt, like a check; the read is stored and the layout is not
  changed. An image already read with the same prompt version and model returns that read and calls nothing (S-2).
- ``GET /rc3-bible/views`` adds ``reads``: each read approved view's newest read and its suggestions against the
  current layout version (derived, never stored), and the read's estimate in ``models``.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from app.api.deps import AuthenticatedUser
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import rc3_bible_read as bible_read
from app.core import rc3_bible_review as review
from app.core import rc3_bible_views as bible_views
from app.core.model_routing import route_for
from app.core.rc3_bible_bindings import BindingError, owner_actor
from app.core.rc3_bible_settings import get_bible_settings
from app.services import credits, picture_price
from app.services import rc3_bible_placement as placement
from app.services import rc3_bible_transactions as tx
from app.services import rc3_bible_views as view_service
from app.services.firestore import get_db
from app.services.rc3_background_bible import BibleStore

router = APIRouter(prefix="/rc3-bible", tags=["rc3-bible"])

ROOT = re.compile(r"^(series|projects)/[A-Za-z0-9_-]{1,128}$")
ID = re.compile(r"^[A-Za-z0-9_.-]{1,200}$")
REQUEST_ID = r"^[A-Za-z0-9_-]{8,64}$"

# The pure module's refusal codes by HTTP status; any other BindingError code is a 422.
_CONFLICT_CODES = frozenset({"NO_MASTER", "ALREADY_APPROVED", "APPROVED", "NOT_APPROVED", "PENDING_EXISTS",
                             "NO_PENDING", "NOT_DRAFT", "ROOM_MULTIPLE_MASTERS", "MASTER_SELECTED",
                             "NO_RECOMMENDATION", "NO_DECISIONS", "BINDING_MULTI_ROOM"})
_FORBIDDEN_CODES = frozenset({"OWNER", "ACTOR"})


def _error(code: int, reason: str, message: str, **extra: Any) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": reason, "message": message, **extra})


def _require_open() -> None:
    """Q2: the flag and the Firebase-project allowlist, both required; otherwise the route does not exist."""
    if not get_bible_settings().open_for(get_settings().firebase_project_id):
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "The Background Bible review is not enabled here")


def _check_ids(root: str, *ids: str) -> None:
    if not ROOT.match(root or ""):
        raise _error(422, "invalid_root", "root must be series/{id} or projects/{id}")
    if any(not ID.match(i or "") for i in ids):
        raise _error(422, "invalid_id", "envId and roomId must be plain IDs")


def _db() -> Any:
    return get_db()


async def _owner(db: Any, root: str) -> str | None:
    return await BibleStore(db).owner_of(root)


async def _require_scope_owner(db: Any, root: str, user: Any) -> str:
    """E2-D2: only the scope's Environment Owner decides; ``role: admin`` is no exception."""
    owner_id = await _owner(db, root)
    if not owner_id:
        raise _error(409, "owner_unknown", f"{root} has no ownerId, so no decision can be made")
    if user.uid != owner_id:
        raise _error(403, "not_owner", "Only the environment owner can decide on this room")
    return owner_id


# --- reads ---------------------------------------------------------------------------------------------------------


@router.get("/room")
async def get_room(user: AuthenticatedUser, root: str = Query(...), env_id: str = Query(..., alias="envId"),
                   room_id: str = Query(..., alias="roomId")) -> dict[str, Any]:
    """Everything the owner reviews for one room, with what the state admits now."""
    _require_open()
    _check_ids(root, env_id, room_id)
    db = _db()
    store = BibleStore(db)
    ctx = await store.room_context(root, env_id, room_id)
    room = ctx["room"]
    if room is None or ctx["env"] is None:
        raise _error(404, "not_found", "no such room")
    owner_id = ctx["ownerId"]
    can_decide = bool(owner_id) and user.uid == owner_id
    if not can_decide:  # Q3: owners of projects bound to the room may read it
        bound = sorted({b["projectId"] for b in ctx["bindings"] if b.get("state") != "deprecated"})
        readers = {await _owner(db, f"projects/{p}") for p in bound}
        if user.uid not in readers - {None}:
            raise _error(403, "not_owner", "Only the environment owner, or the owner of a bound project, may read this room")
    frozen = review.room_ref(root, env_id, room_id) in get_bible_settings().frozen_rooms
    versions = ctx["versions"]
    current = versions.get(int(room.get("currentVersion") or 1))
    pending = versions.get(int(room["pendingVersion"])) if room.get("pendingVersion") else None
    return {
        "root": root, "envId": env_id, "roomId": room_id, "ownerId": owner_id, "canDecide": can_decide,
        "decisionVersion": int(room.get("decisionVersion") or 0), "frozen": frozen,
        "allowedActions": review.allowed_actions(room, frozen) if can_decide else [],
        "room": room, "environment": ctx["env"], "currentVersion": current, "pendingVersion": pending,
        "views": ctx["views"], "bindings": ctx["bindings"], "decisions": ctx["decisions"],
        "evidence": ctx["evidence"],
        "checks": {"current": review.approval_checks(current, ctx["views"]),
                   "pending": review.approval_checks(pending, ctx["views"]) if pending else None},
        "reviewChecklist": room.get("reviewChecklist"),
        "approvedBeforeChecklist": review.approved_without_checklist(room),
        "impact": review.impact(room, ctx["bindings"]),  # Q8: frames and clips not measured yet
        # RC4 E2-6: whether the view routes answer here, so the panel shows its views section only then.
        "viewsEnabled": get_bible_settings().views_open_for(get_settings().firebase_project_id),
    }


@router.get("/project-rooms")
async def get_project_rooms(user: AuthenticatedUser, project_id: str = Query(..., alias="projectId")) -> dict[str, Any]:
    """Q10: the rooms a project's sheets are bound to, for its sheets step."""
    _require_open()
    if not ID.match(project_id or ""):
        raise _error(422, "invalid_id", "projectId must be a plain ID")
    db = _db()
    project = await tx.read_doc(db, f"projects/{project_id}")
    if project is None:
        raise _error(404, "not_found", "no such project")
    series_id = project.get("seriesId")
    allowed = {project.get("ownerId")}
    roots = [f"projects/{project_id}"]
    if series_id and ID.match(str(series_id)):
        roots.insert(0, f"series/{series_id}")
        allowed.add(await _owner(db, f"series/{series_id}"))
    if user.uid not in allowed - {None}:
        raise _error(403, "not_owner", "Only the project's or its series' owner may list its rooms")
    return {"projectId": project_id, "roots": roots, "rooms": await tx.project_rooms(db, project_id, roots)}


# --- decisions -----------------------------------------------------------------------------------------------------


class DecisionRequest(BaseModel):
    # Unknown fields are ignored, never used: in particular a client-sent ``by`` cannot set the actor (E2-D2).
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")

    root: str
    env_id: str
    room_id: str
    action: str
    expected_decision_version: int = Field(ge=0)
    request_id: str = Field(pattern=REQUEST_ID)
    reason: str = Field(min_length=1, max_length=2000)
    group: str | None = None
    view_id: str | None = None
    checklist: dict[str, Any] | None = None
    override_reason: str | None = Field(default=None, max_length=2000)
    version: int | dict[str, Any] | None = None
    to: int | None = Field(default=None, ge=0)
    # RC4 E2-4: the wall-order edit (``propose_objects``, ``edit_draft_objects``): every object of the new layout, and
    # the change kind (``correction`` by default, or ``renovation``; story kinds are refused).
    objects: list[dict[str, Any]] | None = Field(default=None, max_length=1000)
    kind: str | None = Field(default=None, max_length=40)


def _args(body: DecisionRequest) -> dict[str, Any]:
    """The pure decision's arguments for the action, with its required fields checked (422 otherwise)."""
    action = body.action

    def need(value: Any, name: str) -> Any:
        if value is None:
            raise _error(422, "missing_fields", f"{action} needs {name}")
        return value

    if action == "select_master":
        return {"group": need(body.group, "group"), "view_id": body.view_id, "reason": body.reason}
    if action in ("approve", "approve_change"):
        args = {"checklist": body.checklist, "override_reason": body.override_reason, "reason": body.reason}
        if action == "approve_change":
            if not isinstance(body.version, int):
                raise _error(422, "missing_fields", "approve_change needs version (the pending version's number)")
            args["version"] = body.version
        return args
    if action == "propose_change":
        if not isinstance(body.version, dict):
            raise _error(422, "missing_fields", "propose_change needs version (the proposed layout)")
        return {"version": body.version, "reason": body.reason}
    if action == "revert":
        return {"to": need(body.to, "to"), "reason": body.reason}
    if action == "reject_recommendation":
        return {"reason": body.reason}
    if action in ("propose_objects", "edit_draft_objects"):  # RC4 E2-4
        return {"objects": need(body.objects, "objects"), "kind": body.kind or "correction", "reason": body.reason}
    if action == "withdraw_change":  # RC4 E2-4
        return {"reason": body.reason}
    raise _error(422, "action_not_allowed", f"{action!r} is not an owner action of this API")


@router.post("/decisions")
async def post_decision(body: DecisionRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """One owner decision, atomically. See the module docstring for the order of checks."""
    _require_open()
    _check_ids(body.root, body.env_id, body.room_id)
    if body.action not in review.API_ACTIONS:
        raise _error(422, "action_not_allowed", f"{body.action!r} is not an owner action of this API")
    frozen = get_bible_settings().frozen_rooms
    refusal = review.frozen_refusal(body.action, review.room_ref(body.root, body.env_id, body.room_id), frozen)
    if refusal:  # E2-D1: before any read
        raise _error(409, refusal["code"], refusal["message"])
    args = _args(body)
    db = _db()
    await _require_scope_owner(db, body.root, user)
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        return await tx.decide(db, root=body.root, env_id=body.env_id, room_id=body.room_id, action=body.action,
                               by=owner_actor(user.uid), at=at, expected_decision_version=body.expected_decision_version,
                               request_id=body.request_id, body_hash=tx.request_hash(body.model_dump(by_alias=True)),
                               frozen=frozen, args=args)
    except tx.DecisionRefusedError as err:
        raise _error(err.status, err.code, err.message, **err.extra) from err
    except BindingError as err:
        code = 403 if err.code in _FORBIDDEN_CODES else 409 if err.code in _CONFLICT_CODES else 422
        raise _error(code, err.code, str(err)) from err


# --- RC4 E2-6: views ---------------------------------------------------------------------------------------------------

# The view rules' refusal codes by HTTP status; any other BindingError code is a 422.
_VIEW_CONFLICT_CODES = frozenset({"WALL_COVERED", "NO_MASTER_VIEW", "VIEW_NOT_DRAFT", "VIEW_UNCHECKED",
                                  "VIEW_CHECK_STALE", "VIEW_FINDINGS_OPEN", "OVERRIDE_UNUSED", "OWNER_UNKNOWN"})
_VIEW_NOT_FOUND_CODES = frozenset({"NO_VIEW"})
WALL = r"^[NESW]$"


def _require_views() -> None:
    """E2-6: the review's gates and the views flag; otherwise the view routes do not exist."""
    _require_open()
    if not get_bible_settings().views_open_for(get_settings().firebase_project_id):
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "Background Bible views are not enabled here")


async def _use_scope_model(root: str) -> None:
    """#1200: a project's room follows the project's picture model; a series has no choice of its own."""
    kind, _, scope_id = root.partition("/")
    await picture_price.use_project_model(scope_id if kind == "projects" else None)


def _view_models() -> dict[str, Any]:
    """The Bible's models (V-1, V-2) and each paid action's estimate; ``None`` for a model that is empty or has no
    price, which is then never called (an unpriced call would book the default). Where places are not drawn by Gemini
    the image model is the one that draws them, so the page names and prices it and the drawing is kept."""
    s = get_bible_settings()
    image, vision = s.rc3_bible_image_model.strip(), s.rc3_bible_vision_model.strip()
    route = route_for(picture_price.PLACE, settings=get_settings())
    if image and route.provider != "gemini":
        image = route.model
    draw = bible_views.draw_estimate(credits.IMAGE_MODEL_PRICING.get(image),
                                     credits.IMAGE_MODEL_THINKING_PRICE.get(image)) if image else None
    if draw is not None:  # a view is drawn from one reference picture
        draw = round(draw + credits.IMAGE_INPUT_PICTURE_USD.get(image, 0.0), 6)
    check = bible_views.check_estimate(credits.TOKEN_PRICING.get(vision)) if vision else None
    read = bible_read.read_estimate(credits.TOKEN_PRICING.get(vision)) if vision else None  # RC4 E2-4b (D-1)
    return {"image": image or None, "vision": vision or None, "drawUsd": draw, "checkUsd": check, "readUsd": read}


async def _reads(db: Any, root: str, env_id: str, views: list[dict[str, Any]],
                 current: dict[str, Any] | None) -> dict[str, Any]:
    """RC4 E2-4b: each approved view's newest read with its suggestions against the current layout (never stored)."""
    out = {}
    for view in views:
        if bible_views.state_of(view) != bible_views.APPROVED or not bible_views.faces(view):
            continue
        latest = bible_read.latest_read(await tx.view_reads(db, root, env_id, view["viewId"]))
        if latest is not None:
            out[view["viewId"]] = {
                **{k: latest.get(k) for k in ("readId", "viewId", "faces", "at", "model", "promptVersion",
                                              "layoutVersion", "costUsd")},
                "light": (latest.get("record") or {}).get("light"),
                "suggestions": bible_read.suggestions(latest, current)}
    return out


def _confirm(estimate: float | None, confirmed: float, what: str) -> None:
    if estimate is None:
        raise _error(409, "model_unavailable", f"no priced model is set for {what}: nothing is called")
    if abs(float(confirmed) - float(estimate)) > 1e-6:
        raise _error(409, "cost_changed", f"the {what} estimate is now ${estimate}: confirm it again",
                     estimateUsd=estimate)


def _view_error(err: BindingError) -> HTTPException:
    code = (403 if err.code in _FORBIDDEN_CODES else 404 if err.code in _VIEW_NOT_FOUND_CODES
            else 409 if err.code in _VIEW_CONFLICT_CODES else 422)
    return _error(code, err.code, str(err))


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@router.get("/views")
async def get_views(user: AuthenticatedUser, root: str = Query(...), env_id: str = Query(..., alias="envId"),
                    room_id: str = Query(..., alias="roomId")) -> dict[str, Any]:
    """E2-6: coverage per wall, the views with their newest check, the proposals, the models and the estimates."""
    _require_views()
    _check_ids(root, env_id, room_id)
    db = _db()
    ctx = await BibleStore(db).room_context(root, env_id, room_id)
    room = ctx["room"]
    if room is None or ctx["env"] is None:
        raise _error(404, "not_found", "no such room")
    owner_id = ctx["ownerId"]
    can_decide = bool(owner_id) and user.uid == owner_id
    if not can_decide:
        bound = sorted({b["projectId"] for b in ctx["bindings"] if b.get("state") != "deprecated"})
        readers = {await _owner(db, f"projects/{p}") for p in bound}
        if user.uid not in readers - {None}:
            raise _error(403, "not_owner", "Only the environment owner, or the owner of a bound project, may read this room")
    current = ctx["versions"].get(int(room.get("currentVersion") or 1))
    await _use_scope_model(root)
    models = _view_models()
    master = bible_views.master_view(room, ctx["views"])
    return {
        "root": root, "envId": env_id, "roomId": room_id, "canDecide": can_decide,
        "frozen": review.room_ref(root, env_id, room_id) in get_bible_settings().frozen_rooms,
        "layoutVersion": int(room.get("currentVersion") or 1), "coverage": bible_views.coverage(ctx["views"]),
        "views": ctx["views"], "proposals": bible_views.proposals(current, ctx["views"]),
        "masterViewId": master["viewId"] if master else None, "models": models,
        "reads": await _reads(db, root, env_id, ctx["views"], current),
    }


class ViewDrawRequest(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")

    root: str
    env_id: str
    room_id: str
    wall: str = Field(pattern=WALL)
    note: str | None = Field(default=None, max_length=2000)
    request_id: str = Field(pattern=REQUEST_ID)
    confirm_cost_usd: float = Field(ge=0)


class ViewCheckRequest(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")

    root: str
    env_id: str
    room_id: str
    view_id: str = Field(pattern=ID.pattern)
    request_id: str = Field(pattern=REQUEST_ID)
    confirm_cost_usd: float = Field(ge=0)


class ViewDecisionRequest(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")

    root: str
    env_id: str
    room_id: str
    action: str
    view_id: str = Field(pattern=ID.pattern)
    request_id: str = Field(pattern=REQUEST_ID)
    reason: str = Field(min_length=1, max_length=2000)
    override_reason: str | None = Field(default=None, max_length=2000)


class ViewReadRequest(ViewCheckRequest):
    """RC4 E2-4b: read one approved view (the same fields as a check)."""


_WHAT = {"draw_view": "drawing", "check_view": "the check", bible_read.READ_ACTION: "the read"}


async def _paid(body: ViewDrawRequest | ViewCheckRequest, user: Any, action: str, args: dict[str, Any],
                estimate: float | None) -> dict[str, Any]:
    """One paid view action: gates, cost confirmation, the owner, step 1 (recorded before any provider call), the
    provider, then step 3. A replay, or a read answered from an earlier read (S-2), returns and calls nothing."""
    _check_ids(body.root, body.env_id, body.room_id)
    _confirm(estimate, body.confirm_cost_usd, _WHAT[action])
    db = _db()
    await _require_scope_owner(db, body.root, user)
    where = {"root": body.root, "env_id": body.env_id, "room_id": body.room_id, "request_id": body.request_id}
    try:
        begun = await tx.begin_view_request(db, **where, action=action, by=owner_actor(user.uid), at=_now(),
                                            body_hash=tx.request_hash(body.model_dump(by_alias=True)),
                                            frozen=get_bible_settings().frozen_rooms,
                                            args={**args, "estimateUsd": estimate})
    except tx.DecisionRefusedError as err:
        raise _error(err.status, err.code, err.message, **err.extra) from err
    except BindingError as err:
        raise _view_error(err) from err
    if begun.get("replayed") and not begun.get("resume"):
        return begun  # done or failed before: nothing is called again
    if begun.get("state") == tx.DONE:
        return begun  # E2-4b S-2: answered from an earlier read of the same image; nothing is called
    try:
        if action == "draw_view" and not begun.get("resume"):
            try:
                drawn = await view_service.draw(begun["plan"], api_key=get_settings().gemini_api_key or "",
                                                owner_uid=user.uid, root=body.root, request_id=body.request_id)
            except view_service.ViewProviderError as err:
                await tx.fail_view_request(db, **where, at=_now(), error=f"{err.code}: {err.message}",
                                           cost_usd=err.cost_usd)
                raise _error(502, err.code, err.message, costUsd=err.cost_usd) from err
            await tx.mark_view_uploaded(db, **where, image_ref=drawn["imageRef"], cost_usd=drawn["costUsd"],
                                        model=drawn["model"])
            return await tx.finish_view_request(db, **where, at=_now())
        if action == "draw_view":  # resume: the image is stored and paid for; only its registration is left
            return await tx.finish_view_request(db, **where, at=_now())
        step = view_service.check if action == "check_view" else placement.read  # a check or an E2-4b read
        try:
            read = await step(begun["plan"], api_key=get_settings().gemini_api_key or "",
                              owner_uid=user.uid, root=body.root, request_id=body.request_id)
        except view_service.ViewProviderError as err:
            await tx.fail_view_request(db, **where, at=_now(), error=f"{err.code}: {err.message}",
                                       cost_usd=err.cost_usd)
            raise _error(502, err.code, err.message, costUsd=err.cost_usd) from err
        try:
            return await tx.finish_view_request(db, **where, at=_now(), reply=read["reply"], cost_usd=read["costUsd"])
        except (tx.DecisionRefusedError, BindingError) as err:  # e.g. the view was approved meanwhile
            message = err.message if isinstance(err, tx.DecisionRefusedError) else str(err)
            await tx.fail_view_request(db, **where, at=_now(), error=message, cost_usd=read["costUsd"])
            raise
    except tx.DecisionRefusedError as err:
        raise _error(err.status, err.code, err.message, **err.extra) from err
    except BindingError as err:
        raise _view_error(err) from err


@router.post("/views/draw")
async def post_view_draw(body: ViewDrawRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """Draw one uncovered wall (paid; the owner confirms the estimate)."""
    _require_views()
    # Phase 0 P0-4f (SR-21): the scope's owner is checked before the spend limit (``_paid`` checks it again).
    _check_ids(body.root, body.env_id, body.room_id)
    await _require_scope_owner(_db(), body.root, user)
    await _use_scope_model(body.root)
    models = _view_models()
    # #1057 stage 7 follow-up: a paid image draw is refused when the balance cannot cover it (#1053 gate).
    await enforce_spend(user.uid, "rc3_image_draw", {"provider": picture_price.drawn_by(picture_price.PLACE)})
    return await _paid(body, user, "draw_view", {"wall": body.wall, "note": body.note or "", "model": models["image"]},
                       models["drawUsd"])


@router.post("/views/check")
async def post_view_check(body: ViewCheckRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """Check one draft view against the layout (paid; the owner confirms the estimate)."""
    _require_views()
    models = _view_models()
    return await _paid(body, user, "check_view", {"viewId": body.view_id, "model": models["vision"]},
                       models["checkUsd"])


@router.post("/views/read")
async def post_view_read(body: ViewReadRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """RC4 E2-4b: read one approved view into suggestions (paid; the owner confirms the estimate)."""
    _require_views()
    models = _view_models()
    return await _paid(body, user, bible_read.READ_ACTION,
                       {"viewId": body.view_id, "model": models["vision"], "promptVersion": placement.PROMPT.version},
                       models["readUsd"])


@router.post("/views/decision")
async def post_view_decision(body: ViewDecisionRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """Approve or reject one draft view. A frozen room refuses ``approve_view`` before anything is read."""
    _require_views()
    _check_ids(body.root, body.env_id, body.room_id)
    if body.action not in ("approve_view", "reject_view"):
        raise _error(422, "action_not_allowed", f"{body.action!r} is not a view decision")
    frozen = get_bible_settings().frozen_rooms
    refusal = bible_views.frozen_refusal(body.action, review.room_ref(body.root, body.env_id, body.room_id), frozen)
    if refusal:
        raise _error(409, refusal["code"], refusal["message"])
    db = _db()
    await _require_scope_owner(db, body.root, user)
    try:
        return await tx.view_decision(db, root=body.root, env_id=body.env_id, room_id=body.room_id, action=body.action,
                                      by=owner_actor(user.uid), at=_now(), request_id=body.request_id,
                                      body_hash=tx.request_hash(body.model_dump(by_alias=True)), frozen=frozen,
                                      args={"viewId": body.view_id, "reason": body.reason,
                                            "overrideReason": body.override_reason})
    except tx.DecisionRefusedError as err:
        raise _error(err.status, err.code, err.message, **err.extra) from err
    except BindingError as err:
        raise _view_error(err) from err
