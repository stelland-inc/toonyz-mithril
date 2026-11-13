"""The PD's story world actions.

W1 (intent rc3-episodes-have-no-order-or-timeline): the series' episode order and each scene's
timeline override, behind ``rc3_story_timeline_enabled``. W2 (intent
rc3-entities-have-no-series-identity): the series identity report and the PD's decisions, behind
``rc3_entity_registry_mode`` (not ``off``). Every write goes through here, never from the client;
who acted comes from the session.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.config import get_settings
from app.core import story_entities, story_position
from app.services.firestore import get_rc3_run_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-world", tags=["rc3-world"])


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
    return _view(await _order_view(request.project_id))


@router.post("/episodes/order")
async def set_order(request: OrderRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The PD's order: the listed projects become episodes 1..n."""
    _require()
    view = await _order_view(request.project_id)
    if len(set(request.order)) != len(request.order):
        raise _error(422, "duplicate_episode", "An episode is listed twice")
    outside = [p for p in request.order if p not in view["projects"]]
    if outside:
        raise _error(422, "not_in_series", f"Not in this series: {', '.join(outside)}")
    await get_rc3_run_service().set_episode_order(view["seriesId"], request.order, _editor(request, user))
    logger.info(f"[RC3-WORLD] episode order of {view['seriesId']} set by {user.uid}")
    return _view(await _order_view(request.project_id))


@router.post("/timeline")
async def set_timeline(request: TimelineRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """The PD sets one scene's timeline, or clears it (null) to use the derived one."""
    _require()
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

    value = request.timeline if request.timeline is not None else DELETE_FIELD
    await runs.update_run(request.project_id, request.run_id, {f"sceneTimelineOverrides.{request.scene_id}": value})
    return {"sceneId": request.scene_id, "timeline": request.timeline}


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
    return _entity_view(await _identity_index(request.project_id), request.project_id)


@router.post("/entities/decision")
async def entity_decision(request: DecisionRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """One PD decision: link two names, mark a name as different in this episode, or confirm a
    recurring item; or undo one. Keys are computed here, never sent by the client."""
    _require_identity()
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
