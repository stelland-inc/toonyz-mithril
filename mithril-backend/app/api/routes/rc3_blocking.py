"""Step 4 blocking: where every actor of a direction is, shot by shot (ACTOR_STAGING_BLOCKING_AUDIT.md).

Read only. The plan is computed from the stored staging on every read (``app/core/rc3_blocking.py``), so it is never stale
after an answer to a state review and needs no new direction. No provider is called and nothing is written."""

import logging

from fastapi import APIRouter, HTTPException, status
from fastapi.concurrency import run_in_threadpool

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_decider
from app.config import get_settings
from app.core import rc3_blocking
from app.services.firestore import get_rc3_run_service
from app.services.rc3_blocking import bible_rooms

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-blocking", tags=["rc3-blocking"])


@router.get("")
async def get_rc3_blocking(project_id: str, run_id: str, direction_id: str, user: AuthenticatedUser) -> dict:
    """The blocking plan and its findings for one direction."""
    if not get_settings().rc3_blocking_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"code": "not_found", "message": "Not available"})
    # The page's own rule (an admin, or the project's owner): the plan holds the story's blocking.
    await require_project_decider(project_id, user, always=True)
    runs = get_rc3_run_service()
    direction = await runs.get_direction(project_id, run_id, direction_id)
    run = await runs.get_run(project_id, run_id) if direction else None
    if not direction or not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "No such direction"})
    rooms = await bible_rooms(runs, project_id)
    # Off the event loop: a long scene is walked once per event.
    return await run_in_threadpool(rc3_blocking.plan, direction, run.get("script"), rooms)
