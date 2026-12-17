"""Production overhaul 12-18: the video-length suggestion for an RC3 run (``app/core/rc3_duration_advice.py``).

Three routes, all for the project's owner or an admin (the page's own rule, ``require_project_access``):

- ``GET  /rc3-duration-advice`` computes the suggestion on every read from the run's script (and the direction, when
  ``direction_id`` is given) and says whether to show it, given the decision stored on the run (``durationAdvice``).
  Nothing is written and no model is called.
- ``POST /rc3-duration-advice/accept`` sets ``run.brief.target_duration_sec`` to the producer's chosen length (checked
  by ``rc3_target_duration``) and records the decision. It is the only way the suggestion changes the length. It
  re-runs nothing: the response lists the later steps made for the old length, for the producer to redo.
- ``POST /rc3-duration-advice/dismiss`` records ``dismissedAt`` so the same suggestion is not shown again.

Never blocks a step: the suggestion is advice, outside ``checkErrors`` and every approval.
"""

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access
from app.core import rc3_duration_advice as advice_core
from app.core.rc3_target_duration import TARGET_DURATION_OUT_OF_RANGE, target_duration_problem
from app.services.firestore import get_rc3_run_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-duration-advice", tags=["rc3-duration-advice"])

FIELD = "durationAdvice"


class Rc3DurationAdviceDecision(BaseModel):
    """Dismiss: ``project_id``, ``run_id`` (and the direction the suggestion was read with, if any)."""

    project_id: str
    run_id: str
    direction_id: str | None = None


class Rc3DurationAdviceAccept(Rc3DurationAdviceDecision):
    """Accept: the length the producer chose, in whole seconds."""

    to_sec: int


def _error(code: int, reason: str, message: str) -> HTTPException:
    return HTTPException(status_code=code, detail={"code": reason, "message": message})


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _target(run: dict[str, Any]) -> Any:
    return (run.get("brief") or {}).get("target_duration_sec")


async def _read(project_id: str, run_id: str, direction_id: str | None) -> tuple[dict, dict | None]:
    runs = get_rc3_run_service()
    run = await runs.get_run(project_id, run_id)
    if not run:
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such run")
    direction = await runs.get_direction(project_id, run_id, direction_id) if direction_id else None
    if direction_id and not direction:
        raise _error(status.HTTP_404_NOT_FOUND, "not_found", "No such direction")
    return run, direction


def _view(run: dict[str, Any], direction: dict | None) -> dict[str, Any]:
    advice = advice_core.advise(run.get("script"), _target(run), direction)
    decision = run.get(FIELD) if isinstance(run.get(FIELD), dict) else None
    return {
        "targetSec": _target(run),
        "advice": advice,
        "show": advice_core.visible(advice, decision),
        "decision": decision,
    }


@router.get("")
async def get_rc3_duration_advice(
    project_id: str, run_id: str, user: AuthenticatedUser, direction_id: str | None = None
) -> dict:
    """The suggestion for one run (and direction), and whether to show it."""
    await require_project_access(project_id, user)
    run, direction = await _read(project_id, run_id, direction_id)
    return _view(run, direction)


async def _made_for_old_length(project_id: str, run_id: str) -> list[str]:
    """Which later steps exist on this run, so were made for the old length."""
    runs = get_rc3_run_service()
    directions = await runs.list_directions(project_id, run_id)
    storyboards = plans = 0
    for direction in directions:
        boards = await runs.list_storyboards(project_id, run_id, direction["id"])
        storyboards += len(boards)
        for board in boards:
            plans += len(await runs.list_video_plans(project_id, run_id, direction["id"], board["id"]))
    return advice_core.redo_steps(len(directions), storyboards, plans)


@router.post("/accept")
async def accept_rc3_duration_advice(request: Rc3DurationAdviceAccept, user: AuthenticatedUser) -> dict:
    """Set the run's length to ``to_sec`` and record the decision. Nothing is re-run."""
    await require_project_access(request.project_id, user)
    problem = target_duration_problem({"target_duration_sec": request.to_sec})
    if problem:
        raise _error(status.HTTP_400_BAD_REQUEST, TARGET_DURATION_OUT_OF_RANGE, problem)
    run, direction = await _read(request.project_id, request.run_id, request.direction_id)
    if run.get("status") == "running":
        raise _error(status.HTTP_409_CONFLICT, "run_running", "The script is still being written")
    from_sec = _target(run)
    advice = advice_core.advise(run.get("script"), from_sec, direction)
    decision = {
        "suggested": advice_core.stored_suggestion(advice) if advice else None,
        "acceptedAt": _now(),
        "fromSec": from_sec,
        "toSec": request.to_sec,
        "by": user.uid,
    }
    await get_rc3_run_service().update_run(
        request.project_id, request.run_id, {"brief.target_duration_sec": request.to_sec, FIELD: decision}
    )
    redo = await _made_for_old_length(request.project_id, request.run_id)
    logger.info(
        f"[RC3-DURATION] run {request.run_id} length {from_sec} -> {request.to_sec} s by {user.uid}; redo {redo}"
    )
    return {"targetSec": request.to_sec, "decision": decision, "redo": redo}


@router.post("/dismiss")
async def dismiss_rc3_duration_advice(request: Rc3DurationAdviceDecision, user: AuthenticatedUser) -> dict:
    """Keep the length and stop showing this suggestion."""
    await require_project_access(request.project_id, user)
    run, direction = await _read(request.project_id, request.run_id, request.direction_id)
    advice = advice_core.advise(run.get("script"), _target(run), direction)
    if not advice:
        raise _error(status.HTTP_409_CONFLICT, "no_advice", "There is no suggestion to dismiss")
    decision = {
        "suggested": advice_core.stored_suggestion(advice),
        "dismissedAt": _now(),
        "fromSec": _target(run),
        "toSec": _target(run),
        "by": user.uid,
    }
    await get_rc3_run_service().update_run(request.project_id, request.run_id, {FIELD: decision})
    return {"targetSec": _target(run), "decision": decision}
