"""RC3 video request (06) job API endpoints (#983).

Additive test lane: nothing here touches A's video job. The result is the plan doc
`.../storyboards/{storyboardId}/videoPlans/{jobId}`, which the frontend reads through Firestore.
"""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    require_project_access,
    require_series_of_project_access,
)
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import rc3_auto_start, rc3_video, rc4_approved_clip
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3PlanBudgetRequest,
    Rc3PromptEditRequest,
    Rc3PromptEditResponse,
    Rc3VideoRequestJobStatusResponse,
    Rc3VideoRequestJobSubmitRequest,
)
from app.prompts.rc3 import contracts
from app.services.firestore import (
    Rc3PromptEditRefused,
    Rc3StoryboardRefused,
    changed_sheets,
    get_job_queue_service,
    get_rc3_run_service,
    sheets_changed_message,
)
from app.services.rc3_running_guard import create_once, refuse_if_running
from app.workers.tasks import process_rc3_video_request_job

logger = logging.getLogger(__name__)

# Phase 0 P0C-SW-2: the job submit checks the project's series too (its job reads that series); a link changed after
# the check is the series' shared 403 (P0-4i, SR-30).
router = APIRouter(prefix="/rc3-video-request-jobs", tags=["rc3-video-request-jobs"], route_class=SeriesCheckedRoute)


async def _get_owned_job(job_id: str, user: AuthenticatedUser):
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )
    if job.type != JobType.RC3_VIDEO_REQUEST:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 video request job",
        )
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )
    return job


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_video_request_job(
    request: Rc3VideoRequestJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit an RC3 video request (06) job on an approved storyboard."""
    logger.info(
        f"[RC3-VIDEO-API] Received job for project: {request.project_id}, "
        f"run: {request.run_id}, storyboard: {request.storyboard_id}, user: {user.uid}"
    )

    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    await require_series_of_project_access(request.project_id, user)  # Phase 0 P0C-SW-2: the job reads its series

    # Handoff P0-2: a second start of work still running is refused (409 already_running), not charged twice.
    # An auto-start keeps its own refusals (already_started / already_exists, #1023).
    if getattr(request, "auto", None) is None:
        await refuse_if_running(request.project_id, "rc3_video_request", {"rc3_storyboard_id": request.storyboard_id})
    await enforce_spend(user.uid, "rc3_video_request")

    try:
        create = lambda: get_job_queue_service().create_rc3_video_request_job(request, user.uid)  # noqa: E731
        job = await (
            create_once(request.project_id, "rc3_video_request", {"rc3_storyboard_id": request.storyboard_id}, create)
            if getattr(request, "auto", None) is None
            else create()
        )
    except Rc3StoryboardRefused as refused:
        code = (
            status.HTTP_409_CONFLICT
            if refused.reason in (
                "storyboard_not_approved",
                "budget_unset",
                "script_changed",
                "sheets_changed",
                "step3_changed",  # CC-3
                "staging_not_approved",  # stage 2F
                "direction_changed",
                *rc3_auto_start.AUTO_START_CODES,
            )
            else status.HTTP_404_NOT_FOUND
        )
        extra = None
        if refused.reason == "storyboard_not_approved" and rc3_video._warn_gate():  # #1120
            extra = {"notReady": refused.not_ready or [], "review": refused.review or []}
        detail = rc3_auto_start.refusal_detail(refused.reason, str(refused), refused.job_id, extra)
        raise HTTPException(status_code=code, detail=detail) from refused

    await process_rc3_video_request_job.kiq(job.id)
    logger.info(f"[RC3-VIDEO-API] Job {job.id} queued")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


_EDIT_STATUS = {
    "plan_not_found": status.HTTP_404_NOT_FOUND,
    "shot_not_found": status.HTTP_404_NOT_FOUND,
    "plan_changed": status.HTTP_409_CONFLICT,
    "plan_not_editable": status.HTTP_409_CONFLICT,
    "storyboard_changed": status.HTTP_409_CONFLICT,
    "direction_changed": status.HTTP_409_CONFLICT,
    "script_changed": status.HTTP_409_CONFLICT,
    "sheets_changed": status.HTTP_409_CONFLICT,
    "plan_busy": status.HTTP_409_CONFLICT,
    "edit_limit": status.HTTP_409_CONFLICT,
}

_IN_FLIGHT = ("queued", "submitting", "generating")


def _edit_error(code: str, message: str = "", errors: list[str] | None = None) -> HTTPException:
    """422 unless the code has its own status. ``detail`` is ``{code, message, errors}``."""
    return HTTPException(
        status_code=_EDIT_STATUS.get(code, 422),
        detail={"code": code, "message": message or code, "errors": errors or []},
    )


@router.put("/budget")
async def save_rc3_plan_budget(request: Rc3PlanBudgetRequest, user: AuthenticatedUser) -> dict:
    """Change a plan's cost limit (free: nothing is made). The change is recorded on the plan with who made it."""
    await require_project_access(request.project_id, user)
    await require_series_of_project_access(request.project_id, user)
    runs = get_rc3_run_service()
    ids = (request.project_id, request.run_id, request.direction_id, request.storyboard_id, request.plan_id)
    plan = await runs.get_video_plan(*ids)
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "plan_not_found", "message": "This video plan no longer exists. Reload the page."},
        )
    await runs.update_video_plan(*ids, {
        "budgetUsd": request.budget_usd,
        "budgetChange": {
            "from": plan.get("budgetUsd"),
            "to": request.budget_usd,
            "by": user.uid,
            "at": datetime.now(UTC).isoformat(),
        },
    })
    return {"saved": True, "budget_usd": request.budget_usd}


@router.post("/edit", response_model=Rc3PromptEditResponse)
async def edit_rc3_video_prompt(
    request: Rc3PromptEditRequest,
    user: AuthenticatedUser,
) -> Rc3PromptEditResponse:
    """Edit one shot's video prompt, or reset to the model's (#998).

    Synchronous and checked: the change is applied to a copy of ``generation``, run through
    06's reply check, and written only if it passes. No job, credits, model call or S3 read.
    """
    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    from app.core import rc3_direction, rc3_script

    service = get_rc3_run_service()
    args = (request.project_id, request.run_id, request.direction_id)
    run = await service.get_run(request.project_id, request.run_id)
    direction = await service.get_direction(*args)
    storyboard = await service.get_storyboard(*args, request.storyboard_id)
    plan_doc = await service.get_video_plan(*args, request.storyboard_id, request.plan_id)
    if plan_doc is None or run is None or direction is None or storyboard is None:
        raise _edit_error("plan_not_found", f"RC3 video plan {request.plan_id} not found")
    if (plan_doc.get("promptRevision") or 0) != request.base_revision:
        raise _edit_error("plan_changed", "The prompts changed since they were loaded")
    if (
        plan_doc.get("status") != "ready"
        or not plan_doc.get("plan")
        or not plan_doc.get("generation")
    ):
        raise _edit_error("plan_not_editable", "Only a ready video plan can be edited")
    if not rc3_video.plan_is_current(plan_doc, storyboard):
        raise _edit_error("storyboard_changed", "The storyboard changed after this plan was made")
    if not rc3_script.direction_is_current(run, direction):
        raise _edit_error("script_changed", "The script changed after this direction was made")
    changed = await changed_sheets(service, request.project_id, direction)
    if changed:
        raise _edit_error("sheets_changed", sheets_changed_message(changed))
    if not rc3_direction.storyboard_is_current(direction, storyboard):
        raise _edit_error(
            "direction_changed", "The direction changed after this storyboard was made"
        )
    clips = await service.list_clips(*args, request.storyboard_id, request.plan_id)
    if any(clip.get("status") in _IN_FLIGHT for clip in clips):
        raise _edit_error("plan_busy", "A clip of this plan is being made")

    if request.source_ko is not None and (request.reset or request.prompt is None):
        raise _edit_error("invalid_source_ko", "source_ko goes with a prompt edit only")

    generation = plan_doc["generation"]
    plan = plan_doc["plan"]
    new_plan = None
    try:
        if request.reset == "all":
            new_generation, records = rc3_video.reset_prompts(
                generation, plan_doc.get("modelGeneration")
            )
        elif request.reset == "keep":
            if not request.shot_id:
                raise _edit_error("shot_not_found", "reset=keep needs shot_id")
            new_generation, records = rc3_video.keep_prompt(generation, plan, request.shot_id)
            # #1027 S6: a keep also takes the shot's references from the direction as it is now.
            rebuilt = rc3_video.rebuild_reference_ids(
                plan, direction.get("direction") or {}, request.shot_id,
                (plan_doc.get("frameRefExtras") or {}).get(request.shot_id),
            )
            if rebuilt is not None:
                new_plan = plan = rebuilt
        elif request.reset == "shot":
            if not request.shot_id:
                raise _edit_error("shot_not_found", "reset=shot needs shot_id")
            new_generation, records = rc3_video.reset_prompt(
                generation, plan_doc.get("modelGeneration"), plan, request.shot_id
            )
        else:
            if not request.shot_id:
                raise _edit_error("shot_not_found", "shot_id is required")
            new_generation, records = rc3_video.apply_prompt_edit(
                generation, plan, request.shot_id, request.prompt
            )
    except rc3_video.Rc3PromptEditError as exc:
        raise _edit_error(exc.code, str(exc))

    errors = contracts.check_generation_response(contracts.wrap(new_generation), plan)
    if errors:
        raise _edit_error("check_failed", "The edit fails the video plan checks", errors)

    # #1026 S5: the shots whose note this action clears. Reset-all clears every shot's.
    if request.reset == "all":
        refresh_ids = [j["shot_ids"][0] for j in plan["jobs"]]
    else:
        refresh_ids = [request.shot_id]
    refreshed = rc3_video.refresh_frame_prompts(plan_doc, storyboard, refresh_ids)
    frame_prompts = (
        {sid: refreshed[sid] for sid in refresh_ids if sid in refreshed} if refreshed else None
    )
    shot_contexts = rc3_video.refresh_shot_contexts(
        plan_doc, plan, direction.get("direction") or {}, run.get("script") or {}, refresh_ids
    )

    # Stage 6: a person's words are never written over; what they say otherwise than the approved positions is told on the page.
    warnings: dict[str, dict | None] | None = None
    if rc4_approved_clip.enabled(get_settings()):
        try:
            warnings = rc4_approved_clip.warnings(
                direction, run, await service.list_frames(*args, request.storyboard_id), new_generation, plan, refresh_ids)
        except Exception:  # a note only: their words are saved whatever becomes of it
            logger.exception("[RC3-VIDEO-REQUEST] The edited instruction could not be compared with the approved positions")
            warnings = dict.fromkeys(refresh_ids)

    try:
        new_revision = await service.apply_prompt_edit(
            *args,
            request.storyboard_id,
            request.plan_id,
            request.base_revision,
            new_generation,
            records,
            request.editor.model_dump(),
            request.reason,
            source_ko_change={
                "reset": request.reset,
                "shot_id": request.shot_id,
                "source_ko": request.source_ko,
            }
            if request.reset != "keep"
            else None,
            frame_prompts=frame_prompts,
            shot_contexts=shot_contexts,
            new_plan=new_plan,
            **({"prompt_warnings": warnings} if warnings is not None else {}),
        )
    except Rc3PromptEditRefused as exc:
        raise _edit_error(exc.reason, str(exc))

    logger.info(
        f"[RC3-VIDEO-API] Prompt edit on plan {request.plan_id} by {user.uid}: "
        f"{len(records)} record(s)"
    )
    return Rc3PromptEditResponse(prompt_revision=new_revision, edits_appended=len(records))


@router.get("/{job_id}/status", response_model=Rc3VideoRequestJobStatusResponse)
async def get_rc3_video_request_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3VideoRequestJobStatusResponse:
    """Get the current status of an RC3 video request job."""
    job = await _get_owned_job(job_id, user)

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3VideoRequestJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.rc3_run_id or "",
        direction_id=job.rc3_direction_id or "",
        storyboard_id=job.rc3_storyboard_id or "",
        plan_id=job.id,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_rc3_video_request_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an RC3 video request job."""
    job = await _get_owned_job(job_id, user)

    cancelled = await get_job_queue_service().mark_cancellation_requested(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for RC3 video request job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
