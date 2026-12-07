"""Step 4 blocking: where every actor of a direction is, shot by shot (ACTOR_STAGING_BLOCKING_AUDIT.md).

Read only. The plan is computed from the stored staging on every read (``app/core/rc3_blocking.py``), so it is never stale
after an answer to a state review and needs no new direction. No provider is called and nothing is written.

On in every environment, with no setting of its own (owner decision of 2026-11-25): only the RC3 kill-switch, which every
RC3 route is behind, can hide it."""

import logging

from fastapi import APIRouter, HTTPException, status
from fastapi.concurrency import run_in_threadpool

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import SeriesCheckedRoute, require_project_decider, require_series_of_project_access
from app.core import rc3_blocking
from app.services.firestore import get_rc3_run_service
from app.services.rc3_blocking import bible_rooms

logger = logging.getLogger(__name__)

# Phase 0 P0C-SW-1 (SR-26 class): the plan folds in the Background Bible rooms of the series the project points at, so
# the route checks that series too, and a link changed after the check gets the series' shared 403 (P0-4i, SR-30).
router = APIRouter(prefix="/rc3-blocking", tags=["rc3-blocking"], route_class=SeriesCheckedRoute)


@router.get("")
async def get_rc3_blocking(project_id: str, run_id: str, direction_id: str, user: AuthenticatedUser) -> dict:
    """The blocking plan and its findings for one direction."""
    # The page's own rule (an admin, or the project's owner): the plan holds the story's blocking.
    await require_project_decider(project_id, user)
    # Phase 0 P0C-SW-1: owning the project is not owning the series it points at, whose rooms the plan reads.
    await require_series_of_project_access(project_id, user)
    runs = get_rc3_run_service()
    direction = await runs.get_direction(project_id, run_id, direction_id)
    run = await runs.get_run(project_id, run_id) if direction else None
    if not direction or not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "No such direction"})
    rooms = await bible_rooms(runs, project_id)
    # Off the event loop: a long scene is walked once per event.
    return await run_in_threadpool(rc3_blocking.plan, direction, run.get("script"), rooms)
