"""The PD's story world actions (W1, intent rc3-episodes-have-no-order-or-timeline).

The series' episode order and each scene's timeline override. Every write goes through here, never
from the client. Behind ``rc3_story_timeline_enabled``; who acted comes from the session.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.config import get_settings
from app.core import story_position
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
