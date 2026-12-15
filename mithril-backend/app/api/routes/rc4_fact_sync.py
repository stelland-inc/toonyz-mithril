"""Fact authority, Slice 6: what was made from an older approved version, for the storyboard and video pages
(``GET /rc4-fact-sync``), behind ``rc4_fact_sync_enabled`` with the fact gate (else 404 ``fact_sync_disabled``).

**Gate, in this order, before anything is read:** ``rc3_enabled`` (the RC3 router gate), the switch, the person's
access to the project, then the project's series (its Voice Bible may be the series'). A read only: it writes nothing,
starts nothing and calls no provider. The answer is ``rc4_fact_sync.report``: every item with its status, reasons and
offers (free or paid). A paid offer is only ever shown; the page's own existing actions start anything.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import SeriesCheckedRoute, require_project_access, require_series_of_project_access
from app.services import rc4_fact_sync

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc4-fact-sync", tags=["rc4-fact-sync"], route_class=SeriesCheckedRoute)

_ID = r"^[A-Za-z0-9_-]{1,128}$"


def _refused(code: str, message: str, http: int) -> HTTPException:
    return HTTPException(status_code=http, detail={"code": code, "message": message})


@router.get("")
async def fact_sync(user: AuthenticatedUser, project_id: str = Query(min_length=1, max_length=128),
                    run_id: str = Query(pattern=_ID), direction_id: str = Query(pattern=_ID),
                    storyboard_id: str = Query(pattern=_ID),
                    plan_id: str | None = Query(default=None, pattern=_ID)) -> dict:
    if not rc4_fact_sync.enabled():
        raise _refused("fact_sync_disabled", "Fact synchronisation is off for this deployment",
                       status.HTTP_404_NOT_FOUND)
    await require_project_access(project_id, user)
    await require_series_of_project_access(project_id, user)
    from app.services.firestore import get_rc3_run_service

    runs = get_rc3_run_service()
    direction = await runs.get_direction(project_id, run_id, direction_id)
    storyboard = await runs.get_storyboard(project_id, run_id, direction_id, storyboard_id) if direction else None
    if direction is None or storyboard is None:
        raise _refused("not_found", "No such direction or storyboard", status.HTTP_404_NOT_FOUND)
    return await rc4_fact_sync.episode_report(runs, (project_id, run_id, direction_id, storyboard_id), direction,
                                              storyboard, plan_id=plan_id)
