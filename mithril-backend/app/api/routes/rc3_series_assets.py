"""Audit P2.5 (SER-05, VIS-22): sheets another episode of the series drew, offered for reuse.

``GET`` lists the offers and the shadow join report; ``POST /use`` copies one offered sheet into
the project (the project's owner or an admin). The offer is recomputed on the server.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    require_project_and_series_access,
    require_project_decider,
    require_series_of_project_access,
)
from app.config import get_settings
from app.services import rc3_series_assets

logger = logging.getLogger(__name__)

# Phase 0 P0-4i (SR-30): a changed series link is the series check's 403.
router = APIRouter(prefix="/rc3-series-assets", tags=["rc3-series-assets"], route_class=SeriesCheckedRoute)


class Rc3SeriesSheetUseRequest(BaseModel):
    project_id: str
    entity_id: str
    from_project_id: str | None = None  # None for a series canon sheet (audit P3.2)
    doc_id: str


def _refused(code: str, message: str, http: int = status.HTTP_409_CONFLICT) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


def _enabled() -> None:
    if not get_settings().rc3_series_assets_enabled:
        raise _refused("series_assets_disabled", "Series assets are off for this deployment", status.HTTP_404_NOT_FOUND)


@router.get("")
async def get_series_assets(project_id: str, user: AuthenticatedUser) -> dict[str, Any]:
    _enabled()
    await require_project_and_series_access(project_id, user)  # Phase 0 P0-4g (SR-22, SR-26)
    found = await rc3_series_assets.view(project_id)
    if not found:
        return {"seriesId": None, "offers": [], "references": [], "join": None}
    return found[0]


@router.post("/use")
async def use_series_sheet(request: Rc3SeriesSheetUseRequest, user: AuthenticatedUser) -> dict[str, Any]:
    _enabled()
    await require_project_decider(request.project_id, user)
    await require_series_of_project_access(request.project_id, user)  # Phase 0 P0-4g (SR-26): the offers' series
    used = await rc3_series_assets.use(
        request.project_id, request.entity_id, request.from_project_id, request.doc_id, user.uid
    )
    if not used:
        raise _refused("no_offer", "That series sheet is no longer offered for this ID")
    logger.info(
        f"[RC3-SERIES] {request.project_id} {request.entity_id} uses {request.from_project_id}/{request.doc_id} "
        f"by {user.uid}"
    )
    return used
