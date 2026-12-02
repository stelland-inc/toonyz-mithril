"""RC3 direction (03) job API endpoints (#981).

Additive test lane: nothing here touches Story Adaptation, Storyboard or Direction
Analysis. The result is the direction doc
`projects/{projectId}/rc3Runs/{runId}/directions/{jobId}`, which the frontend reads
through Firestore.
"""

import logging
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import (
    rc3_auto_start,
    rc3_background_binding,
    rc3_direction,
    rc3_direction_editor,
    rc3_staging_status,
    rc3_workflow,
)
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3DirectionEditRequest,
    Rc3DirectionEditResponse,
    Rc3DirectionJobStatusResponse,
    Rc3DirectionJobSubmitRequest,
)
from app.prompts.rc3 import contracts
from app.services.firestore import (
    V4_NOT_EDITABLE_MESSAGE,
    Rc3DirectionEditRefused,
    Rc3DirectionRefused,
    changed_sheets,
    get_job_queue_service,
    get_rc3_run_service,
    sheets_changed_message,
)
from app.workers.tasks import process_rc3_direction_job

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-direction-jobs", tags=["rc3-direction-jobs"])


async def _get_owned_job(job_id: str, user: AuthenticatedUser):
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )
    if job.type != JobType.RC3_DIRECTION:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 direction job",
        )
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )
    return job


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_direction_job(
    request: Rc3DirectionJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit an RC3 direction (03) job on a run whose script is approved."""
    logger.info(
        f"[RC3-DIRECTION-API] Received job for project: {request.project_id}, "
        f"run: {request.run_id}, user: {user.uid}"
    )

    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)

    await enforce_spend(user.uid, "rc3_direction")

    try:
        job = await get_job_queue_service().create_rc3_direction_job(request, user.uid)
    except Rc3DirectionRefused as refused:
        code = (
            status.HTTP_404_NOT_FOUND
            if refused.reason == "run_not_found"
            else status.HTTP_409_CONFLICT
        )
        # An auto-start refusal (#1023) names the code and the job already there.
        # sheets_missing (#1025) also carries the lists the page shows.
        detail = rc3_auto_start.refusal_detail(
            refused.reason,
            str(refused),
            refused.job_id,
            {"missing": refused.missing} if refused.missing is not None else None,
        )
        raise HTTPException(status_code=code, detail=detail) from refused

    await process_rc3_direction_job.kiq(job.id)
    logger.info(f"[RC3-DIRECTION-API] Job {job.id} queued")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


_EDIT_STATUS = {
    "direction_not_found": status.HTTP_404_NOT_FOUND,
    "shot_not_found": status.HTTP_404_NOT_FOUND,
    "direction_changed": status.HTTP_409_CONFLICT,
    "direction_not_editable": status.HTTP_409_CONFLICT,
    "script_changed": status.HTTP_409_CONFLICT,
    "sheets_changed": status.HTTP_409_CONFLICT,
    "direction_busy": status.HTTP_409_CONFLICT,
}


def _edit_error(code: str, message: str = "", errors: list[str] | None = None) -> HTTPException:
    """422 unless the code has its own status. ``detail`` is ``{code, message, errors}``."""
    return HTTPException(
        status_code=_EDIT_STATUS.get(code, 422),
        detail={"code": code, "message": message or code, "errors": errors or []},
    )


def _r0_edit_records(doc: dict, stale: dict | None, new_direction: dict, script: dict, assets: list) -> dict:
    """R0.2/R0.3 (D8): what an edit records beside the direction: ``staging_stale`` (the staging now belongs to other
    shots) and ``binding_details`` (each shot's background binding). Each is passed when it says something or clears
    what an earlier edit recorded, so an edit of a direction that never had them writes nothing new."""
    out: dict = {}
    if stale is not None or doc.get("stagingStale"):
        out["staging_stale"] = stale
    details = rc3_background_binding.direction_check(new_direction, script, assets)[1]
    if details or doc.get("bindingDetails"):
        out["binding_details"] = details
    return out


@router.post("/edit", response_model=Rc3DirectionEditResponse)
async def edit_rc3_direction(
    request: Rc3DirectionEditRequest,
    user: AuthenticatedUser,
) -> Rc3DirectionEditResponse:
    """Edit one shot's fields/assets, or reset to the model's direction (#996).

    Synchronous and checked: the change is applied to a copy, run through the schema and
    ``check_direction``, and written only if both pass. No job, credits, model call or S3 read.
    """
    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    from app.core import rc3_script

    service = get_rc3_run_service()
    args = (request.project_id, request.run_id, request.direction_id)
    run = await service.get_run(request.project_id, request.run_id)
    doc = await service.get_direction(*args)
    if run is None or doc is None:
        raise _edit_error("direction_not_found", f"RC3 direction {request.direction_id} not found")
    if doc.get("directionDigest") != request.base_digest:
        raise _edit_error("direction_changed", "The direction changed since it was loaded")
    incremental = get_settings().rc3_workflow_contract_enabled
    # R0.2: a direction edited after staging carries STAGING_STALE; that alone never makes it uneditable.
    own_errors = [e for e in doc.get("checkErrors") or [] if e != rc3_staging_status.STAGING_STALE]
    if doc.get("status") != "ready" or not doc.get("direction") or (own_errors and not incremental):
        raise _edit_error("direction_not_editable", "Only a ready, clean direction can be edited")
    if doc.get("stateValidationSummary") is not None:
        # RC4 SA-P4 P4-C-7b (owner decision B8): a v4 direction's verified scene states, STATE_REVIEW codes and stamps
        # belong to the direction as staged; an edit (or a reset) would leave them stale or erase the codes.
        raise _edit_error("direction_not_editable", V4_NOT_EDITABLE_MESSAGE)
    if not rc3_script.direction_is_current(run, doc):
        raise _edit_error("script_changed", "The script changed after this direction was made")
    changed = await changed_sheets(service, request.project_id, doc)
    if changed:
        raise _edit_error("sheets_changed", sheets_changed_message(changed))
    storyboards = await service.list_storyboards(*args)
    if any(sb.get("status") == "running" for sb in storyboards):
        raise _edit_error("direction_busy", "A storyboard is being made from this direction")

    direction = doc["direction"]
    assets = doc.get("assets") or []
    try:
        if request.reset == "all":
            new_direction, records = rc3_direction.reset_all(
                direction, doc.get("modelDirection")
            )
        elif request.reset == "keep":
            if not request.shot_id:
                raise _edit_error("shot_not_found", "reset=keep needs shot_id")
            new_direction, records = rc3_direction.keep_shot(
                doc, run.get("script") or {}, request.shot_id
            )
        elif request.reset == "shot":
            if not request.shot_id:
                raise _edit_error("shot_not_found", "reset=shot needs shot_id")
            new_direction, records = rc3_direction.reset_shot(
                direction, doc.get("modelDirection"), request.shot_id
            )
        else:
            if not request.shot_id:
                raise _edit_error("shot_not_found", "shot_id is required")
            new_direction, records = rc3_direction.apply_shot_edit(
                direction,
                request.shot_id,
                request.fields or {},
                [a["asset_id"] for a in assets],
            )
    except rc3_direction.Rc3DirectionEditError as exc:
        raise _edit_error(exc.code, str(exc))

    errors = rc3_script.validate("direction", contracts.wrap(new_direction))
    if errors:
        raise _edit_error("check_failed", "The edit fails the direction checks", errors)
    # Step 4 direction reading: a marked direction's shot rules are recomputed like every other check, so an edit
    # that adds a cut is refused for the code it adds, and one that removes it clears the code.
    # An unmarked direction is checked exactly as before (no new arguments at all).
    shot_rules = (
        {"shot_rules": True, "brief": run.get("brief")} if rc3_direction_editor.shot_rules(doc) else {}
    )
    errors = rc3_direction.run_check_direction(new_direction, run.get("script") or {}, assets, **shot_rules)
    remaining: list[str] | None = None
    if incremental:
        # Audit P0.3 (UX-06): refuse only what the edit adds; keep what it did not fix.
        added = rc3_workflow.edit_check(own_errors, errors)
        if added:
            raise _edit_error("check_failed", "The edit adds check errors", added)
        remaining = errors
    elif errors:
        raise _edit_error("check_failed", "The edit fails the direction checks", errors)

    # #1027 S3: the shots whose beat note this action clears. Reset-all clears every shot's.
    if request.reset == "all":
        refresh_ids = [s["shot_id"] for s in new_direction.get("shots") or []]
    else:
        refresh_ids = [request.shot_id]
    shot_beats = rc3_direction.refresh_shot_beats(
        doc, new_direction, run.get("script") or {}, refresh_ids
    )

    new_digest = rc3_direction.direction_digest(new_direction)
    # R0.2 (owner decision D1): an edit of a staged direction leaves its staging for the old shots. Always recorded
    # (``stagingStale``); with the staging guard on it is also a check error that approving needs a reason for.
    stale = rc3_staging_status.staging_stale_record(doc, new_digest, datetime.now(UTC).isoformat())
    if get_settings().rc3_staging_guard_enabled:
        remaining = list(remaining if remaining is not None else errors)
        if stale:
            remaining.append(rc3_staging_status.STAGING_STALE)
    try:
        appended = await service.apply_direction_edit(
            *args,
            request.base_digest,
            new_direction,
            new_digest,
            records,
            request.editor.model_dump(),
            request.reason,
            **({"check_errors": remaining} if remaining is not None else {}),
            **_r0_edit_records(doc, stale, new_direction, run.get("script") or {}, assets),
            shot_beats=shot_beats,
        )
    except Rc3DirectionEditRefused as exc:
        raise _edit_error(exc.reason, str(exc))

    logger.info(
        f"[RC3-DIRECTION-API] Edit on direction {request.direction_id} by {user.uid}: "
        f"{appended} record(s)"
    )
    return Rc3DirectionEditResponse(direction_digest=new_digest, edits_appended=appended)


@router.get("/{job_id}/status", response_model=Rc3DirectionJobStatusResponse)
async def get_rc3_direction_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3DirectionJobStatusResponse:
    """Get the current status of an RC3 direction job."""
    job = await _get_owned_job(job_id, user)

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3DirectionJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.rc3_run_id or "",
        direction_id=job.id,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_rc3_direction_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an RC3 direction job."""
    job = await _get_owned_job(job_id, user)

    cancelled = await get_job_queue_service().mark_cancellation_requested(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for RC3 direction job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
