"""The PD's story world actions.

W1 (intent rc3-episodes-have-no-order-or-timeline): the series' episode order and each scene's
timeline override, behind ``rc3_story_timeline_enabled``. W2 (intent
rc3-entities-have-no-series-identity): the series identity report and the PD's decisions, behind
``rc3_entity_registry_mode`` (not ``off``). Every write goes through here, never from the client;
who acted comes from the session.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import SeriesCheckedRoute, require_project_access, require_project_and_series_access
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import (
    rc3_ledger,
    rc3_state_refs,
    story_abilities,
    story_entities,
    story_position,
    story_state,
)
from app.core.series_link import match_checked_series
from app.providers.image.openai import draw_provider_id
from app.services import picture_price
from app.services.firestore import get_rc3_run_service

logger = logging.getLogger(__name__)

# Phase 0 P0-4i (SR-30): a changed series link is the series check's 403.
router = APIRouter(prefix="/rc3-world", tags=["rc3-world"], route_class=SeriesCheckedRoute)


class ProjectRequest(BaseModel):
    project_id: str = Field(min_length=1)
    editor_name: str | None = None


class OrderRequest(ProjectRequest):
    order: list[str] = Field(min_length=1)


class TimelineRequest(ProjectRequest):
    run_id: str = Field(min_length=1)
    # A plain identifier: it becomes a Firestore field path segment.
    scene_id: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    timeline: str | None = None
    # W6: a flashback's "as of": {"start": true}, {"projectId", "sceneId"?}, {} to clear, or absent.
    as_of: dict[str, Any] | None = None


def _error(code: int, reason: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": reason, "message": message})


def _require() -> None:
    if not get_settings().rc3_story_timeline_enabled:
        raise _error(status.HTTP_403_FORBIDDEN, "story_timeline_disabled", "Episode order and timelines are not enabled")


def _editor(request: ProjectRequest, user: Any) -> str:
    return request.editor_name or getattr(user, "name", None) or getattr(user, "email", None) or user.uid


def _view(view: dict[str, Any]) -> dict[str, Any]:
    """The order as the PD reads it: numbered episodes first, then the unplaced ones by name."""
    order, source = view["order"], view["source"]
    episodes = [
        {
            "projectId": project_id,
            "name": meta.get("name") or "",
            "predecessorId": meta.get("predecessorId"),
            "order": order.get(project_id),
            "source": source.get(project_id),
        }
        for project_id, meta in view["projects"].items()
    ]
    episodes.sort(key=lambda e: (e["order"] is None, e["order"] or 0, e["name"], e["projectId"]))
    return {"seriesId": view["seriesId"], "episodes": episodes, "problems": view["problems"]}


async def _order_view(project_id: str) -> dict[str, Any]:
    view = await get_rc3_run_service().episode_order(project_id)
    if not view:
        raise _error(status.HTTP_409_CONFLICT, "no_series", "The project is not in a series")
    return view


@router.post("/episodes")
async def episodes(request: ProjectRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The series' episode order, where it comes from, and what the PD must settle."""
    _require()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-17), P0-4g (SR-26)
    return _view(await _order_view(request.project_id))


@router.post("/episodes/order")
async def set_order(request: OrderRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The PD's order: the listed projects become episodes 1..n, in one guarded transaction (RC4 SA-P4
    N2-1a-3c-2, ``set_episode_order_guarded``), recorded as the authenticated principal (never ``editor_name``).

    Only the series' owner may set it (D-3c-6): ``series/{s}.ownerId`` must equal the authenticated UID exactly; no
    admin, project-owner or member exception. Every refusal on ownership is the same 403 ``forbidden``, decided
    before anything about the listed episodes is checked, so a non-owner learns nothing about the series. The owner
    is read before the transaction, which re-reads the project's series but not its owner (U-6).

    Activation prerequisite: a series without a valid ``ownerId`` must be resolved through the approved owner
    backfill before the timeline gate is enabled for that series. This route never assigns an owner."""
    _require()
    if not _segment(request.project_id):
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such project")
    view = await _order_view(request.project_id)
    runs = get_rc3_run_service()
    owner = await runs.series_owner(view["seriesId"])
    if owner is None:
        logger.warning(f"[RC3-WORLD] episode order of series {view['seriesId']} refused: the series has no valid "
                       "owner; it needs the owner backfill")
    if owner is None or owner != user.uid:
        raise _error(status.HTTP_403_FORBIDDEN, "forbidden", "Only the series' owner can change its episode order")
    if len(set(request.order)) != len(request.order):
        raise _error(422, "duplicate_episode", "An episode is listed twice")
    outside = [p for p in request.order if p not in view["projects"]]
    if outside:
        raise _error(422, "not_in_series", f"Not in this series: {', '.join(outside)}")
    try:
        await runs.set_episode_order_guarded(view["seriesId"], list(request.order), _actor(user), request.project_id)
    except rc3_ledger.LedgerFactRefused as refused:
        raise _refused(refused) from refused
    logger.info(f"[RC3-WORLD] episode order of {view['seriesId']} set by {user.uid}")
    return _view(await _order_view(request.project_id))


@router.post("/timeline")
async def set_timeline(request: TimelineRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The PD sets one scene's timeline, or clears it (null) to use the derived one."""
    _require()
    await require_project_access(request.project_id, user)  # Phase 0 P0-4f (SR-17)
    if request.timeline is not None and request.timeline not in story_position.TIMELINES:
        raise _error(422, "unknown_timeline", f"Unknown timeline {request.timeline!r}")
    runs = get_rc3_run_service()
    run = await runs.get_run(request.project_id, request.run_id)
    if not run:
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such run")
    scenes = {s.get("scene_id") for s in (run.get("script") or {}).get("scenes") or []}
    if request.scene_id not in scenes:
        raise _error(status.HTTP_404_NOT_FOUND, "unknown_scene", f"No scene {request.scene_id} in the script")
    from google.cloud.firestore_v1 import DELETE_FIELD

    anchor = _anchor(request)
    value = request.timeline if request.timeline is not None else DELETE_FIELD
    fields: dict[str, Any] = {f"sceneTimelineOverrides.{request.scene_id}": value}
    if request.timeline != "flashback":
        fields[f"sceneTimelineAnchors.{request.scene_id}"] = DELETE_FIELD
    elif request.as_of is not None:
        fields[f"sceneTimelineAnchors.{request.scene_id}"] = anchor or DELETE_FIELD
    await runs.update_run(request.project_id, request.run_id, fields)
    return {"sceneId": request.scene_id, "timeline": request.timeline, "asOf": anchor}


def _anchor(request: TimelineRequest) -> dict[str, Any] | None:
    """W6: the anchor to store: before the series, or an episode and maybe a scene; {} clears it."""
    if request.as_of is None or request.as_of == {}:
        return None
    if request.timeline != "flashback":
        raise _error(422, "as_of_needs_flashback", "Only a flashback has an 'as of'")
    if request.as_of.get("start"):
        return {"start": True}
    project = request.as_of.get("projectId")
    if not isinstance(project, str) or not project:
        raise _error(422, "bad_as_of", "Give 'start' or an episode's project id")
    scene = request.as_of.get("sceneId")
    return {"projectId": project, "sceneId": scene if isinstance(scene, str) and scene else None}


# --- W2 (intent rc3-entities-have-no-series-identity): series identity --------------------------

# Which PD decisions each kind takes: items join only when confirmed, so they have no split.
_DECISIONS = {
    "C": {"link", "unlink", "split", "unsplit"},
    "L": {"link", "unlink", "split", "unsplit"},
    "I": {"link", "unlink", "confirm_item", "unconfirm_item"},
}
_KIND_ORDER = {"C": 0, "L": 1, "I": 2}


class DecisionRequest(ProjectRequest):
    action: str
    kind: str
    name: str = Field(min_length=1)
    canonical: str | None = None


def _require_identity() -> None:
    if get_settings().rc3_entity_registry_mode == "off":
        raise _error(status.HTTP_403_FORBIDDEN, "entity_registry_disabled", "The entity registry is not enabled")


def _entity_view(index: dict[str, Any], project_id: str) -> dict[str, Any]:
    """The series report as the PD reads it: recurring entities first, by kind."""
    rows = sorted(
        index["entities"].values(),
        key=lambda e: (_KIND_ORDER.get(e["kind"], 9), e["scope"] != "series", -len(e["projects"]), e["name"]),
    )
    registries = index.get("registries") or {}
    return {
        "seriesId": index["seriesId"],
        "projectId": project_id,
        "projects": index["projects"],
        "summary": index["summary"],
        "issues": index["issues"],
        "entities": rows,
        "aliases": {
            letter: (registries.get(kind) or {}).get("nameAliases") or {}
            for letter, kind in story_entities.REGISTRY_OF.items()
        },
        # Names the PD marked as someone or somewhere else in this episode, so they can be undone.
        "splits": {
            letter: list(((registries.get(kind) or {}).get("nameSplits") or {}).get(project_id) or [])
            for letter, kind in story_entities.REGISTRY_OF.items()
        },
    }


async def _identity_index(project_id: str) -> dict[str, Any]:
    index = await get_rc3_run_service().entity_index(project_id)
    if not index:
        raise _error(status.HTTP_409_CONFLICT, "no_series", "The project is not in a series")
    return index


@router.post("/entities")
async def entities(request: ProjectRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """Every character, place and item of the series, the IDs each episode used, and what the PD
    may need to decide."""
    _require_identity()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-17), P0-4g (SR-26)
    return _entity_view(await _identity_index(request.project_id), request.project_id)


@router.post("/entities/decision")
async def entity_decision(request: DecisionRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """One PD decision: link two names, mark a name as different in this episode, or confirm a
    recurring item; or undo one. Keys are computed here, never sent by the client."""
    _require_identity()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-17), P0-4g (SR-26)
    allowed = _DECISIONS.get(request.kind)
    if not allowed:
        raise _error(422, "unknown_kind", f"Unknown kind {request.kind!r}")
    if request.action not in allowed:
        raise _error(422, "unknown_action", f"{request.action!r} does not apply to kind {request.kind}")
    key = story_entities.key_of(request.kind, request.name)
    canonical = story_entities.key_of(request.kind, request.canonical or "") if request.action == "link" else None
    if not key or (request.action == "link" and (not canonical or canonical == key)):
        raise _error(422, "bad_names", "Give two different names to link")
    index = await _identity_index(request.project_id)
    await get_rc3_run_service().set_identity_decision(
        index["seriesId"], request.action, request.kind, key, canonical, request.project_id
    )
    logger.info(f"[RC3-WORLD] {request.action} {request.kind}:{key} in {index['seriesId']} by {user.uid}")
    return _entity_view(await _identity_index(request.project_id), request.project_id)


# --- W3 (intent rc3-lasting-facts-cannot-change-or-end): the PD's ledger decisions ----------------

_LEDGER_ACTIONS = ("approve", "retire", "edit", "end", "add")


class LedgerRequest(ProjectRequest):
    action: str
    entry_id: str | None = None
    # edit and add
    value: str | None = None
    detail: str | None = None
    permanence: str | None = None
    # end
    until_scene_id: str | None = None
    until_project_id: str | None = None
    # add
    entity_id: str | None = None
    name: str | None = None
    attribute: str | None = None
    key: str | None = None
    scene_id: str | None = None
    source_refs: list[str] = Field(default_factory=list)


def _require_world() -> None:
    if not get_settings().rc3_world_state_enabled:
        raise _error(status.HTTP_403_FORBIDDEN, "world_state_disabled", "Ledger v2 is not enabled")


def _clean(text: str | None) -> str:
    return (text or "").strip().rstrip(".")


def _actor(user: Any) -> dict[str, str]:
    """RC4 SA-P4 N2-1a-3c-1 (D-3c-1): who acted, from the authenticated principal only: its UID, and its name, else
    its email, else its UID. Never ``editor_name`` or any other field of the request."""
    return {"uid": user.uid, "name": getattr(user, "name", None) or getattr(user, "email", None) or user.uid}


def _refused(refused: rc3_ledger.LedgerFactRefused) -> HTTPException:
    """D-3c-3: a guarded ledger refusal as the route answers it: its own status, code and message, and its whole
    detail (``candidates``, ``suggested``, ``target``, ``reason``...), made JSON-safe."""
    return HTTPException(status_code=refused.status, detail=jsonable_encoder(
        {"code": refused.code, "message": refused.message, **refused.detail}))


def _segment(value: str | None) -> bool:
    """A Firestore document ID: one non-empty path segment."""
    return isinstance(value, str) and bool(value) and "/" not in value


@router.post("/ledger")
async def ledger(request: LedgerRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The PD approves, retires, corrects or ends a fact, or adds one the source states, each in one guarded
    transaction (RC4 SA-P4 N2-1a-3c-1): ``add`` through ``create_ledger_fact`` (the client fields only); ``approve``
    of a heal through ``approve_ledger_heal`` (bound to ``key``); every other decision through
    ``decide_ledger_entry``. The actor is the authenticated principal, and only the project's owner may write: the
    transaction checks it before reporting a missing entry. A refusal keeps its status, code and detail."""
    _require_world()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-17), P0-4g (SR-26)
    if request.action not in _LEDGER_ACTIONS:
        raise _error(422, "unknown_action", f"Unknown ledger action {request.action!r}")
    if request.permanence is not None and request.permanence not in story_state.PERMANENCE:
        raise _error(422, "unknown_permanence", f"Unknown permanence {request.permanence!r}")
    if not _segment(request.project_id):
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such project")
    if request.action != "add" and not _segment(request.entry_id):
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such ledger entry")
    runs = get_rc3_run_service()
    actor = _actor(user)
    if request.action == "add":
        fact = {"entity_id": request.entity_id, "attribute": request.attribute, "value": request.value,
                "scene_id": request.scene_id, "name": request.name, "key": request.key, "detail": request.detail,
                "permanence": request.permanence, "source_refs": list(request.source_refs)}
        try:
            created = await runs.create_ledger_fact(request.project_id, fact, actor)
        except rc3_ledger.LedgerFactRefused as refused:
            raise _refused(refused) from refused
        logger.info(f"[RC3-WORLD] ledger add {created['entryId']} in {request.project_id} by {user.uid}")
        return {"entryId": created["entryId"], "status": "approved"}
    if request.action == "edit":
        changes = {k: v for k, v in (
            ("value", _clean(request.value) if request.value is not None else None),
            ("detail", _clean(request.detail) if request.detail is not None else None),
            ("permanence", request.permanence),
        ) if v is not None}
        if "value" in changes and not changes["value"]:
            raise _error(422, "missing_fields", "A fact needs a value")
        if not changes:
            raise _error(422, "missing_fields", "Nothing to change")

        def decide(entry: dict[str, Any]) -> dict[str, Any]:
            # The origin is the stored entry's, as the transaction read it.
            return {**changes, "origin": "pd" if entry.get("origin") == "pd" else "staging+pd"}
    elif request.action == "end":
        if not request.until_scene_id:
            raise _error(422, "missing_fields", "Give the scene the fact ends in")
        until = {"projectId": request.until_project_id or request.project_id, "sceneId": request.until_scene_id}

        def decide(entry: dict[str, Any]) -> dict[str, Any]:
            return {"validUntil": dict(until)}
    else:
        decision = "approved" if request.action == "approve" else "retired"

        def decide(entry: dict[str, Any]) -> dict[str, Any]:
            return {"status": decision}
    try:
        if request.action == "approve":
            # Only to choose the path (D-3c-2): never an answer of its own; each path reads and checks again.
            stored = await runs.get_ledger_entry(request.project_id, request.entry_id)
            if stored is not None and story_state.is_healing(story_state.normalize(dict(stored))):
                healed = await runs.approve_ledger_heal(request.project_id, request.entry_id, request.key, actor)
                logger.info(f"[RC3-WORLD] ledger heal approve {request.entry_id} in {request.project_id} by {user.uid}")
                return healed
        decided = await runs.decide_ledger_entry(request.project_id, request.entry_id, actor, decide)
    except rc3_ledger.LedgerFactRefused as refused:
        raise _refused(refused) from refused
    logger.info(f"[RC3-WORLD] ledger {request.action} {request.entry_id} in {request.project_id} by {user.uid}")
    return {k: v for k, v in decided.items() if k != "changed"}


# --- W4 (intent rc3-lasting-state-never-reaches-the-picture): state sheets -------------------------

STATE_SHEET_JOB_TYPE = "rc3_state_sheet"
_STATE_SHEET_ACTIONS = ("list", "draw", "approve", "reject")


class StateSheetRequest(ProjectRequest):
    action: str
    run_id: str | None = None
    direction_id: str | None = None
    asset_id: str | None = None
    state_key: str | None = None
    sheet_id: str | None = None


def _require_state_refs() -> None:
    settings = get_settings()
    if not (settings.rc3_state_refs_enabled and settings.rc3_world_state_enabled):
        raise _error(status.HTTP_403_FORBIDDEN, "state_refs_disabled", "State sheets are not enabled")


def _closest_aspect(image: bytes) -> str:
    """The provider's aspect closest to the base sheet's, so the state sheet keeps its layout."""
    try:
        from io import BytesIO

        from PIL import Image

        width, height = Image.open(BytesIO(image)).size
        ratio = width / height
        return min((("16:9", 16 / 9), ("1:1", 1.0), ("9:16", 9 / 16)), key=lambda a: abs(a[1] - ratio))[0]
    except Exception:
        return "16:9"


async def _book_state_sheet(user_id: str, project_id: str, cost: float) -> None:
    """Book one image edit. Never fails the request: the sheet exists. 12-17: the caller's ``ledger_scope`` gives the
    cost-ledger record its model and usage."""
    try:
        from app.services.credits import get_credits_service

        await get_credits_service().record_credit(
            user_id=user_id, project_id=project_id, job_id="", job_type=STATE_SHEET_JOB_TYPE,
            provider_id=draw_provider_id(task="character_sheet_image"), cost_usd=cost, update_job_doc=False,
        )
    except Exception:
        logger.warning(f"[RC3-WORLD] could not book a state sheet for {project_id}", exc_info=True)


async def _draw_state_sheet(request: StateSheetRequest, user: Any, state: dict[str, Any], source: dict[str, Any],
                            kind: str, sheet: str) -> dict[str, Any]:
    """One paid Gemini image edit of the base sheet, saved as a draft for the PD."""
    from app.core.validators import validate_image_output
    from app.providers.image import gemini_image_provider
    from app.providers.image.openai import draw_provider
    from app.providers.image.base import ImageGenerateRequest
    from app.services.credits import get_credit_cost
    from app.services.s3 import download_image, upload_image
    from app.workers.completion_guard import upload_with_retry

    api_key = get_settings().gemini_api_key or ""
    if not api_key:
        raise _error(status.HTTP_409_CONFLICT, "no_key", "No Gemini API key configured")
    base = await download_image(source["imageRef"])
    # Audit P1.3 (VIS-12): an outfit state changes the clothes, which the plain character edit keeps.
    prompt = rc3_state_refs.edit_prompt(
        rc3_state_refs.OUTFIT if kind == "character" and state.get("outfit") else kind, state["stateText"]
    )
    image_request = ImageGenerateRequest(
        prompt=prompt, edit_image=base, aspect_ratio=_closest_aspect(base), allow_fallback=False
    )
    problem = draw_provider(gemini_image_provider, task="character_sheet_image").validate_request(image_request)
    if problem:
        raise _error(422, "invalid_request", problem)
    cost = get_credit_cost("image", draw_provider_id(task="character_sheet_image"))
    try:
        image = await draw_provider(gemini_image_provider, task="character_sheet_image").generate_image(image_request, api_key)
    except Exception as exc:
        logger.warning(f"[RC3-WORLD] state sheet {sheet} failed", exc_info=True)
        raise _error(status.HTTP_502_BAD_GATEWAY, "provider_error", f"{type(exc).__name__}: {exc}"[:300])
    from app.workers.handlers.rc3_calls import image_call

    call = image_call()
    cost = call["costUsd"]  # Audit P2.2 (VIS-24): the model that drew it, at its price.
    from app.services import cost_ledger

    with cost_ledger.ledger_scope(_image_ledger(user.uid, request.project_id, STATE_SHEET_JOB_TYPE,
                                                "state_sheet_image", call, draw_task="character_sheet_image")):
        await _book_state_sheet(user.uid, request.project_id, cost)
    validate_image_output(image)
    import uuid

    key = f"rc3/{request.project_id}/state-sheets/{sheet}/{uuid.uuid4().hex}.png"
    url = await upload_with_retry(lambda: upload_image(image, key, "image/png"), job_id=key, what="the picture")
    fields = {
        "assetId": state["assetId"], "stateKey": state["stateKey"], "stateText": state["stateText"],
        "kind": kind, "baseImageRef": source["imageRef"], "imageRef": url, "imageKey": key, "prompt": prompt,
        "status": "draft", "drawnBy": _editor(request, user), "costUsd": cost,
        "runId": request.run_id, "directionId": request.direction_id,
    }
    await get_rc3_run_service().set_state_sheet(request.project_id, sheet, fields)
    return {"sheetId": sheet, **fields}


@router.post("/state-sheets")
async def state_sheets(request: StateSheetRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The lasting states a direction's shots need and their sheets; drawing one (paid) and the PD's
    approval. Only approved sheets drawn from the asset's current sheet reach frames and clips."""
    _require_state_refs()
    await require_project_access(request.project_id, user)  # Phase 0 P0-4f (SR-17)
    await picture_price.use_project_model(request.project_id)
    if request.action not in _STATE_SHEET_ACTIONS:
        raise _error(422, "unknown_action", f"Unknown state sheet action {request.action!r}")
    runs = get_rc3_run_service()
    if request.action in ("approve", "reject"):
        sheet = await runs.get_state_sheet(request.project_id, request.sheet_id or "") if request.sheet_id else None
        if not sheet:
            raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such state sheet")
        new_status = "approved" if request.action == "approve" else "rejected"
        # Fact authority (rc4_fact_gate_enabled): the decider's authenticated user ID, recorded by the server (never the
        # client's ``editor_name``), is what the gate checks against the approver allowlist. Off: unchanged.
        # Spot-check L-a: and the picture approved, so a redraw re-approved later with the switch off never inherits it.
        decided_id = ({"decidedById": user.uid, "decidedImageRef": sheet.get("imageRef")}
                      if get_settings().rc4_fact_gate_enabled else {})
        await runs.set_state_sheet(request.project_id, sheet["sheetId"], {"status": new_status,
                                                                         "decidedBy": _editor(request, user),
                                                                         **decided_id})
        return {"sheetId": sheet["sheetId"], "status": new_status}
    if not (request.run_id and request.direction_id):
        raise _error(422, "missing_fields", "Give the run and the direction")
    doc = await runs.get_direction(request.project_id, request.run_id, request.direction_id)
    if not doc:
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such direction")
    sources = doc.get("assetSources") or {}
    kinds = {a.get("asset_id"): a.get("kind") for a in doc.get("assets") or []}
    states = rc3_state_refs.needed(doc.get("shotStates"))
    if request.action == "draw":
        state = next((s for s in states if s["assetId"] == request.asset_id and s["stateKey"] == request.state_key), None)
        if not state:
            raise _error(status.HTTP_404_NOT_FOUND, "unknown_state", "This direction needs no such state")
        if state.get("destroyed"):
            raise _error(status.HTTP_409_CONFLICT, "destroyed", "A destroyed object is not drawn")
        source = sources.get(state["assetId"]) or {}
        if not source.get("imageRef"):
            raise _error(status.HTTP_409_CONFLICT, "no_base_sheet", "The asset has no sheet to start from")
        sheet = rc3_state_refs.sheet_id(state["assetId"], state["stateKey"])
        # #1057 stage 7 follow-up: a paid image draw is refused when the balance cannot cover it (#1053 gate).
        await enforce_spend(user.uid, "rc3_image_draw", {"provider": picture_price.drawn_by("character_sheet_image")})
        return await _draw_state_sheet(request, user, state, source, kinds.get(state["assetId"]) or "prop", sheet)
    from app.services.credits import get_credit_cost

    sheets = {s["sheetId"]: s for s in await runs.list_state_sheets(request.project_id)}
    rows = []
    for state in states:
        source = sources.get(state["assetId"]) or {}
        sheet = sheets.get(rc3_state_refs.sheet_id(state["assetId"], state["stateKey"]))
        rows.append({
            **state,
            "name": source.get("name") or state["assetId"],
            "kind": kinds.get(state["assetId"]) or "prop",
            "baseImageRef": source.get("imageRef") or None,
            "sheetId": rc3_state_refs.sheet_id(state["assetId"], state["stateKey"]),
            "sheet": (
                {"status": sheet.get("status"), "imageRef": sheet.get("imageRef"),
                 "stale": sheet.get("baseImageRef") != source.get("imageRef")}
                if sheet else None
            ),
        })
    return {"states": rows, "costUsd": get_credit_cost("image", draw_provider_id(task="character_sheet_image"))}


# --- W7 (intent rc3-abilities-have-no-shape): ability profiles ---------------------------------------

EFFECT_JOB_TYPE = "rc3_ability_effect"
_ABILITY_ACTIONS = ("list", "save", "approve", "retire", "draw_effect", "candidates")
_TEXT_FIELDS = ("description", "look", "activation", "limits", "range", "duration", "sideEffects", "cost")


class AbilityRequest(ProjectRequest):
    action: str
    ability_id: str | None = None
    profile: dict[str, Any] | None = None


def _require_abilities() -> None:
    settings = get_settings()
    if not (settings.rc3_abilities_enabled and settings.rc3_world_state_enabled):
        raise _error(status.HTTP_403_FORBIDDEN, "abilities_disabled", "Abilities are not enabled")


def _profile_fields(raw: dict[str, Any]) -> dict[str, Any]:
    """The PD's profile, cleaned: text fields trimmed, a level as a number, source ids as a list."""
    owner = str(raw.get("ownerName") or "").strip()
    name = str(raw.get("name") or "").strip()
    if not owner or not name:
        raise _error(422, "missing_fields", "An ability needs its owner and its name")
    refs = [str(r).strip() for r in raw.get("sourceRefs") or [] if str(r).strip()]
    level = raw.get("powerLevel")
    fields: dict[str, Any] = {
        "ownerName": owner,
        "ownerKey": story_entities.key_of("C", owner),
        "name": name,
        **{f: str(raw.get(f) or "").strip() for f in _TEXT_FIELDS},
        "powerLevel": int(level) if isinstance(level, (int, float)) and not isinstance(level, bool) else None,
        "initiallyAvailable": raw.get("initiallyAvailable") is not False,
        "sourceRefs": refs,
        "evidenceStatus": "source" if refs else "pd",
    }
    return fields


def _image_ledger(
    user_id: str, project_id: str, job_type: str, task: str, call: dict[str, Any] | None, *, draw_task: str
) -> Any:
    """12-17: the cost-ledger record of a picture this route drew (None without ``call``). ``draw_task`` is the routing
    task the picture was drawn under, so the record names the provider that really drew it."""
    if call is None:
        return None
    import uuid as _uuid

    from app.services import cost_ledger
    from app.workers.handlers.rc3_calls import image_ledger

    return image_ledger(None, draw_provider_id(task=draw_task), task=task, call=call, ctx=cost_ledger.CostContext(
        project_id=project_id, user_id=user_id, job_type=job_type, task=task, call_key=_uuid.uuid4().hex))


async def _book_effect(user_id: str, project_id: str, cost: float) -> None:
    """Book one effect image. Never fails the request: the image exists. 12-17: the caller's ``ledger_scope`` gives
    the cost-ledger record its model and usage."""
    try:
        from app.services.credits import get_credits_service

        await get_credits_service().record_credit(
            user_id=user_id, project_id=project_id, job_id="", job_type=EFFECT_JOB_TYPE,
            provider_id=draw_provider_id(task="prop_image"), cost_usd=cost, update_job_doc=False,
        )
    except Exception:
        logger.warning(f"[RC3-WORLD] could not book an ability effect for {project_id}", exc_info=True)


async def _profile(project_id: str, ability_id: str | None) -> dict[str, Any]:
    profile = await get_rc3_run_service().get_ability(project_id, ability_id) if ability_id else None
    if not profile:
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such ability")
    return profile


@router.post("/abilities")
async def abilities(request: AbilityRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The series' ability profiles: list, save, approve or retire one, draw its effect reference
    (paid), or read the Character Bible's ability attributes as suggestions."""
    _require_abilities()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-17), P0-4g (SR-26)
    await picture_price.use_project_model(request.project_id)
    if request.action not in _ABILITY_ACTIONS:
        raise _error(422, "unknown_action", f"Unknown ability action {request.action!r}")
    runs = get_rc3_run_service()
    by = _editor(request, user)
    if request.action == "list":
        from app.services.credits import get_credit_cost

        return {"profiles": await runs.list_abilities(request.project_id), "costUsd": get_credit_cost("image", draw_provider_id(task="prop_image"))}
    if request.action == "candidates":
        from app.workers.handlers.rc3_voices import load_masters

        series_id = (await runs.get_project(request.project_id) or {}).get("seriesId")
        match_checked_series(request.project_id, series_id)  # Phase 0 P0-4i (SR-30): the series the route checked
        return {"candidates": story_abilities.candidates(await load_masters(series_id))}
    if request.action == "save":
        fields = _profile_fields(request.profile or {})
        ability_id = request.ability_id or story_abilities.ability_id(fields["ownerKey"], fields["name"])
        existing = await runs.get_ability(request.project_id, ability_id)
        if not existing:
            fields.update({"status": "draft", "createdBy": by})
        await runs.set_ability(request.project_id, ability_id, {**fields, "updatedBy": by})
        return {"abilityId": ability_id, **(existing or {}), **fields}
    profile = await _profile(request.project_id, request.ability_id)
    if request.action in ("approve", "retire"):
        if request.action == "approve" and not str(profile.get("look") or "").strip():
            raise _error(422, "needs_look", "Describe how the ability looks before approving it")
        new_status = "approved" if request.action == "approve" else "retired"
        await runs.set_ability(request.project_id, profile["abilityId"], {"status": new_status, "decidedBy": by})
        return {"abilityId": profile["abilityId"], "status": new_status}
    # #1057 stage 7 follow-up: a paid image draw is refused when the balance cannot cover it (#1053 gate).
    await enforce_spend(user.uid, "rc3_image_draw", {"provider": picture_price.drawn_by("prop_image")})
    return await _draw_effect(request, user, profile)


async def _draw_effect(request: AbilityRequest, user: Any, profile: dict[str, Any]) -> dict[str, Any]:
    """One paid Gemini image of the effect alone, from the profile's look."""
    import uuid

    from app.core.validators import validate_image_output
    from app.providers.image import gemini_image_provider
    from app.providers.image.openai import draw_provider
    from app.providers.image.base import ImageGenerateRequest
    from app.services.credits import get_credit_cost
    from app.services.s3 import upload_image
    from app.workers.completion_guard import upload_with_retry

    look = str(profile.get("look") or "").strip()
    if not look:
        raise _error(422, "needs_look", "Describe how the ability looks before drawing its effect")
    api_key = get_settings().gemini_api_key or ""
    if not api_key:
        raise _error(status.HTTP_409_CONFLICT, "no_key", "No Gemini API key configured")
    image_request = ImageGenerateRequest(
        prompt=story_abilities.effect_prompt(profile), aspect_ratio="16:9", allow_fallback=False
    )
    problem = draw_provider(gemini_image_provider, task="prop_image").validate_request(image_request)
    if problem:
        raise _error(422, "invalid_request", problem)
    cost = get_credit_cost("image", draw_provider_id(task="prop_image"))
    try:
        image = await draw_provider(gemini_image_provider, task="prop_image").generate_image(image_request, api_key)
    except Exception as exc:
        logger.warning(f"[RC3-WORLD] effect for {profile['abilityId']} failed", exc_info=True)
        raise _error(status.HTTP_502_BAD_GATEWAY, "provider_error", f"{type(exc).__name__}: {exc}"[:300])
    from app.workers.handlers.rc3_calls import image_call

    call = image_call()
    cost = call["costUsd"]  # Audit P2.2 (VIS-24): the model that drew it, at its price.
    from app.services import cost_ledger

    with cost_ledger.ledger_scope(_image_ledger(user.uid, request.project_id, EFFECT_JOB_TYPE, "effect_image", call,
                                                    draw_task="prop_image")):
        await _book_effect(user.uid, request.project_id, cost)
    validate_image_output(image)
    key = f"rc3/{request.project_id}/abilities/{profile['abilityId']}/{uuid.uuid4().hex}.png"
    url = await upload_with_retry(lambda: upload_image(image, key, "image/png"), job_id=key, what="the picture")
    fields = {"effectImageRef": url, "effectImageKey": key, "effectLook": look,
              "effectDrawnBy": _editor(request, user), "effectCostUsd": cost}
    await get_rc3_run_service().set_ability(request.project_id, profile["abilityId"], fields)
    return {"abilityId": profile["abilityId"], **fields}


# --- W8 (intent rc3-relationships-and-personas-are-not-data): relationships and identity states -----

RELATIONSHIPS, IDENTITY_STATES = "relationships", "identityStates"


class RelationshipRequest(ProjectRequest):
    action: str
    relationship_id: str | None = None
    profile: dict[str, Any] | None = None


class IdentityStateRequest(ProjectRequest):
    action: str
    state_id: str | None = None
    profile: dict[str, Any] | None = None


def _require_relations() -> None:
    settings = get_settings()
    if not (settings.rc3_relationships_enabled and settings.rc3_world_state_enabled):
        raise _error(status.HTTP_403_FORBIDDEN, "relationships_disabled", "Relationships and identity states are not enabled")


def _refs(raw: dict[str, Any]) -> list[str]:
    return [str(r).strip() for r in raw.get("sourceRefs") or [] if str(r).strip()]


@router.post("/relationships")
async def relationships(request: RelationshipRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The series' relationships: list, save, approve or retire one, or read the Character Bible's
    relationships as suggestions."""
    from app.core import story_relations

    _require_relations()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-17), P0-4g (SR-26)
    if request.action not in ("list", "save", "approve", "retire", "candidates"):
        raise _error(422, "unknown_action", f"Unknown relationship action {request.action!r}")
    runs = get_rc3_run_service()
    by = _editor(request, user)
    if request.action == "list":
        return {"relationships": await runs.list_profiles(request.project_id, RELATIONSHIPS, "relationshipId")}
    if request.action == "candidates":
        from app.workers.handlers.rc3_voices import load_masters

        series_id = (await runs.get_project(request.project_id) or {}).get("seriesId")
        match_checked_series(request.project_id, series_id)  # Phase 0 P0-4i (SR-30): the series the route checked
        return {"candidates": story_relations.candidates(await load_masters(series_id))}
    if request.action == "save":
        raw = request.profile or {}
        from_name, to_name = str(raw.get("fromName") or "").strip(), str(raw.get("toName") or "").strip()
        type_ = str(raw.get("type") or "")
        if type_ not in story_relations.TYPES:
            raise _error(422, "unknown_type", f"Unknown relationship type {type_!r}")
        from_key, to_key = story_entities.key_of("C", from_name), story_entities.key_of("C", to_name)
        if not from_key or not to_key or from_key == to_key:
            raise _error(422, "missing_fields", "A relationship needs two different characters")
        refs = _refs(raw)
        fields = {
            "fromName": from_name, "fromKey": from_key, "toName": to_name, "toKey": to_key, "type": type_,
            "inverse": story_relations.INVERSE.get(type_, type_), "label": str(raw.get("label") or "").strip(),
            "dynamics": str(raw.get("dynamics") or "").strip(), "sourceRefs": refs,
            "evidenceStatus": "source" if refs else "pd",
        }
        relationship_id = request.relationship_id or story_relations.relationship_id(from_key, to_key, type_)
        existing = await runs.get_profile(request.project_id, RELATIONSHIPS, relationship_id, "relationshipId")
        if not existing:
            fields.update({"status": "draft", "createdBy": by})
        await runs.set_profile(request.project_id, RELATIONSHIPS, relationship_id, {**fields, "updatedBy": by})
        return {"relationshipId": relationship_id, **(existing or {}), **fields}
    found = (
        await runs.get_profile(request.project_id, RELATIONSHIPS, request.relationship_id, "relationshipId")
        if request.relationship_id else None
    )
    if not found:
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such relationship")
    new_status = "approved" if request.action == "approve" else "retired"
    await runs.set_profile(request.project_id, RELATIONSHIPS, found["relationshipId"], {"status": new_status, "decidedBy": by})
    return {"relationshipId": found["relationshipId"], "status": new_status}


@router.post("/identity-states")
async def identity_states(request: IdentityStateRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The series' identity states (persona, possession, disguise, form): list, save, approve or
    retire one."""
    from app.core import story_identity

    _require_relations()
    await require_project_and_series_access(request.project_id, user)  # Phase 0 P0-4f (SR-17), P0-4g (SR-26)
    if request.action not in ("list", "save", "approve", "retire"):
        raise _error(422, "unknown_action", f"Unknown identity state action {request.action!r}")
    runs = get_rc3_run_service()
    by = _editor(request, user)
    if request.action == "list":
        return {"identityStates": await runs.list_profiles(request.project_id, IDENTITY_STATES, "stateId")}
    if request.action == "save":
        raw = request.profile or {}
        owner, label = str(raw.get("ownerName") or "").strip(), str(raw.get("label") or "").strip()
        kind = str(raw.get("kind") or "")
        if kind not in story_identity.KINDS:
            raise _error(422, "unknown_kind", f"Unknown identity kind {kind!r}")
        if not owner or not label:
            raise _error(422, "missing_fields", "An identity state needs its owner and its label")
        refs = _refs(raw)
        fields = {
            "ownerName": owner, "ownerKey": story_entities.key_of("C", owner), "kind": kind, "label": label,
            "look": str(raw.get("look") or "").strip(), "voiceId": str(raw.get("voiceId") or "").strip() or None,
            "sourceRefs": refs, "evidenceStatus": "source" if refs else "pd",
        }
        state_id = request.state_id or story_identity.identity_id(fields["ownerKey"], label)
        existing = await runs.get_profile(request.project_id, IDENTITY_STATES, state_id, "stateId")
        if not existing:
            fields.update({"status": "draft", "createdBy": by})
        await runs.set_profile(request.project_id, IDENTITY_STATES, state_id, {**fields, "updatedBy": by})
        return {"stateId": state_id, **(existing or {}), **fields}
    found = (
        await runs.get_profile(request.project_id, IDENTITY_STATES, request.state_id, "stateId")
        if request.state_id else None
    )
    if not found:
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such identity state")
    if request.action == "approve" and not str(found.get("look") or "").strip():
        raise _error(422, "needs_look", "Describe how the state shows before approving it")
    new_status = "approved" if request.action == "approve" else "retired"
    await runs.set_profile(request.project_id, IDENTITY_STATES, found["stateId"], {"status": new_status, "decidedBy": by})
    return {"stateId": found["stateId"], "status": new_status}


# --- Intent rc3-one-background-for-every-zone: the PD's background views --------------------------

_VIEW_ACTIONS = ("list", "draw", "describe", "remove")


class ViewPose(BaseModel):
    """Metres and degrees (clockwise from north) in the approved place record's own layout."""

    model_config = ConfigDict(extra="forbid")

    x: float
    y: float
    yaw: float
    z: float | None = None
    hfov: float | None = None
    pitch: float | None = None


class BackgroundViewRequest(ProjectRequest):
    action: str
    background_id: str | None = None
    view_name: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,31}$")
    description: str | None = Field(default=None, max_length=600)
    # The exact camera of the place's approved layout to draw from (rc3_posed_view); none: as before, words only.
    pose: ViewPose | None = None
    doors: dict[str, Literal["closed", "ajar", "open"]] | None = None


def _require_zone_views() -> None:
    if not get_settings().rc3_zone_views_enabled:
        raise _error(status.HTTP_403_FORBIDDEN, "zone_views_disabled", "Background views are not enabled")


@router.post("/background-views")
async def background_views(request: BackgroundViewRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """A background's views for other zones of its place (the hallway outside a flat's door): list
    them, draw or redraw one (one paid image), change what one shows, or remove one. Keyframes are
    sent the view whose description fits the zone on screen."""
    from app.core import rc3_zone_views
    from app.services import rc3_background_views as views
    from app.services.credits import get_credit_cost

    _require_zone_views()
    await require_project_access(request.project_id, user)  # Phase 0 P0-4f (SR-17)
    await picture_price.use_project_model(request.project_id)
    if request.action not in _VIEW_ACTIONS:
        raise _error(422, "unknown_action", f"Unknown background view action {request.action!r}")
    if not request.background_id:
        raise _error(422, "missing_fields", "Give the background")
    runs = get_rc3_run_service()
    description = _clean(request.description)
    if request.action == "list":
        background = await runs.get_background(request.project_id, request.background_id)
        if not background:
            raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such background")
        medium = rc3_zone_views.medium_angle(background)
        return {
            "backgroundId": request.background_id,
            "mediumImageRef": (medium or {}).get("imageRef") or None,
            "views": rc3_zone_views.pd_views(background),
            "costUsd": get_credit_cost("image", draw_provider_id(task="location_image")),
        }
    if not request.view_name:
        raise _error(422, "missing_fields", "Give the view a name")
    if request.action in ("draw", "describe") and len(description) < 3:
        raise _error(422, "missing_fields", "Describe what the view shows")
    try:
        if request.action == "draw":
            # #1057 stage 7 follow-up: a paid image draw is refused when the balance cannot cover it (#1053 gate).
            await enforce_spend(user.uid, "rc3_image_draw", {"provider": picture_price.drawn_by(picture_price.PLACE)})
            return await views.draw_view(runs, request.project_id, request.background_id, request.view_name,
                                         description, user.uid,
                                         pose=request.pose.model_dump() if request.pose else None, doors=request.doors)
        return await views.change_view(runs, request.project_id, request.background_id, request.view_name,
                                       description if request.action == "describe" else None)
    except views.BackgroundViewError as refused:
        raise _error(refused.status, refused.code, refused.message) from refused
