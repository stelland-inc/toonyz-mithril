"""RC3 storyboard (05) job API endpoints (#982).

Additive test lane: nothing here touches Storyboard or Direction Analysis. The result is the
storyboard doc `projects/{projectId}/rc3Runs/{runId}/directions/{directionId}/storyboards/{jobId}`,
which the frontend reads through Firestore.
"""

import copy
import logging
from typing import Any

from fastapi import APIRouter, HTTPException, status

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    require_project_access,
    require_series_of_project_access,
)
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import rc3_auto_start, rc3_storyboard, rc4_approved_picture, rc4_frame_words
from app.models.job import (
    JobError,
    JobSubmitResponse,
    JobType,
    Rc3StoryboardBindingRequest,
    Rc3StoryboardEditRequest,
    Rc3StoryboardEditResponse,
    Rc3StoryboardJobStatusResponse,
    Rc3StoryboardJobSubmitRequest,
)
from app.prompts.rc3 import contracts
from app.services import rc4_shot_record_v2
from app.services.firestore import (
    Rc3StoryboardEditRefused,
    Rc3StoryboardRefused,
    changed_sheets,
    get_job_queue_service,
    get_rc3_run_service,
    sheets_changed_message,
)
from app.services.rc3_running_guard import create_once, refuse_if_running
from app.workers.tasks import process_rc3_storyboard_job

logger = logging.getLogger(__name__)

# Phase 0 P0C-SW-2: the job submit checks the project's series too (its job reads that series); a link changed after
# the check is the series' shared 403 (P0-4i, SR-30).
router = APIRouter(prefix="/rc3-storyboard-jobs", tags=["rc3-storyboard-jobs"], route_class=SeriesCheckedRoute)


async def _get_owned_job(job_id: str, user: AuthenticatedUser):
    job = await get_job_queue_service().get_job(job_id)
    if not job:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Job {job_id} not found",
        )
    if job.type != JobType.RC3_STORYBOARD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Job {job_id} is not an RC3 storyboard job",
        )
    if job.user_id != user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have access to this job",
        )
    return job


@router.post("/submit", response_model=JobSubmitResponse)
async def submit_rc3_storyboard_job(
    request: Rc3StoryboardJobSubmitRequest,
    user: AuthenticatedUser,
) -> JobSubmitResponse:
    """Submit an RC3 storyboard (05) job on an approved direction."""
    logger.info(
        f"[RC3-STORYBOARD-API] Received job for project: {request.project_id}, "
        f"run: {request.run_id}, direction: {request.direction_id}, user: {user.uid}"
    )

    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    await require_series_of_project_access(request.project_id, user)  # Phase 0 P0C-SW-2: the job reads its series

    # Handoff P0-2: a second start of work still running is refused (409 already_running), not charged twice.
    # An auto-start keeps its own refusals (already_started / already_exists, #1023).
    if getattr(request, "auto", None) is None:
        await refuse_if_running(request.project_id, "rc3_storyboard", {"rc3_direction_id": request.direction_id})
    await enforce_spend(user.uid, "rc3_storyboard")  # its text only: it draws no keyframe

    try:
        create = lambda: get_job_queue_service().create_rc3_storyboard_job(request, user.uid)  # noqa: E731
        job = await (
            create_once(request.project_id, "rc3_storyboard", {"rc3_direction_id": request.direction_id}, create)
            if getattr(request, "auto", None) is None
            else create()
        )
    except Rc3StoryboardRefused as refused:
        code = (
            status.HTTP_409_CONFLICT
            if refused.reason
            in (
                "direction_not_approved",
                "shot_input_changed",
                "script_changed",
                "sheets_changed",
                "step3_changed",  # CC-3
                "staging_not_approved",  # stage 2F
                *rc3_auto_start.AUTO_START_CODES,
            )
            else status.HTTP_404_NOT_FOUND
        )
        detail = rc3_auto_start.refusal_detail(refused.reason, str(refused), refused.job_id)
        raise HTTPException(status_code=code, detail=detail) from refused

    await process_rc3_storyboard_job.kiq(job.id)
    logger.info(f"[RC3-STORYBOARD-API] Job {job.id} queued")

    return JobSubmitResponse(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
    )


_EDIT_STATUS = {
    "recompile_unavailable": status.HTTP_503_SERVICE_UNAVAILABLE,  # Slice 4: a read failed, nothing written
    "recompile_off": status.HTTP_409_CONFLICT,
    "recompile_needed": status.HTTP_409_CONFLICT,
    "resync_off": status.HTTP_409_CONFLICT,  # Slice 6
    "resync_needs_rewrite": status.HTTP_409_CONFLICT,
    "resync_unavailable": status.HTTP_503_SERVICE_UNAVAILABLE,
    "resync_direction_not_approved": status.HTTP_409_CONFLICT,  # Slice 6 review R-9: a retry cannot help
    "storyboard_not_found": status.HTTP_404_NOT_FOUND,
    "shot_not_found": status.HTTP_404_NOT_FOUND,
    "storyboard_changed": status.HTTP_409_CONFLICT,
    "storyboard_not_editable": status.HTTP_409_CONFLICT,
    "script_changed": status.HTTP_409_CONFLICT,
    "sheets_changed": status.HTTP_409_CONFLICT,
    "direction_changed": status.HTTP_409_CONFLICT,
    "storyboard_busy": status.HTTP_409_CONFLICT,
    "edit_limit": status.HTTP_409_CONFLICT,
    "positions_asked": status.HTTP_409_CONFLICT,  # stage 5: a question to the person, not a failure
    "frame_approved": status.HTTP_409_CONFLICT,
}


def _edit_error(code: str, message: str = "", errors: list[str] | None = None) -> HTTPException:
    """422 unless the code has its own status. ``detail`` is ``{code, message, errors}``."""
    return HTTPException(
        status_code=_EDIT_STATUS.get(code, 422),
        detail={"code": code, "message": message or code, "errors": errors or []},
    )


@router.post("/edit", response_model=Rc3StoryboardEditResponse)
async def edit_rc3_storyboard(
    request: Rc3StoryboardEditRequest,
    user: AuthenticatedUser,
) -> Rc3StoryboardEditResponse:
    """Edit one frame's text, or reset to the model's storyboard (#997).

    Synchronous and checked: the change is applied to a copy, run through the schema and
    ``check_frames``, and written only if both pass. No job, credits, model call or S3 read.
    """
    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    from app.core import rc3_direction, rc3_script

    service = get_rc3_run_service()
    args = (request.project_id, request.run_id, request.direction_id)
    run = await service.get_run(request.project_id, request.run_id)
    direction = await service.get_direction(*args)
    doc = await service.get_storyboard(*args, request.storyboard_id)
    if run is None or direction is None or doc is None:
        raise _edit_error(
            "storyboard_not_found", f"RC3 storyboard {request.storyboard_id} not found"
        )
    if doc.get("storyboardDigest") != request.base_digest:
        raise _edit_error("storyboard_changed", "The storyboard changed since it was loaded")
    profile = doc.get("providerProfile") or {}
    if (
        doc.get("status") != "ready"
        or not doc.get("storyboard")
        or doc.get("checkErrors")
        or not isinstance(profile.get("reference_limit"), int)
    ):
        raise _edit_error(
            "storyboard_not_editable", "Only a ready, clean storyboard can be edited"
        )
    if not rc3_script.direction_is_current(run, direction):
        raise _edit_error("script_changed", "The script changed after this direction was made")
    changed = await changed_sheets(service, request.project_id, direction)
    if changed:
        raise _edit_error("sheets_changed", sheets_changed_message(changed))
    if not rc3_direction.storyboard_is_current(direction, doc):
        raise _edit_error(
            "direction_changed", "The direction changed after this storyboard was made"
        )
    plans = await service.list_video_plans(*args, request.storyboard_id)
    if any(plan.get("status") == "running" for plan in plans):
        raise _edit_error("storyboard_busy", "A video plan is being made from this storyboard")

    if request.source_ko and (
        request.reset or not set(request.source_ko) <= set(request.fields or {})
    ):
        raise _edit_error("invalid_source_ko", "source_ko must name only fields being edited")

    storyboard = doc["storyboard"]
    contract_on = get_settings().rc4_fact_gate_enabled and get_settings().rc4_render_contract_enabled
    fact_stamps: dict[str, Any] | None = None  # Slice 6: written only by reset=resync
    moves = doc.get(rc4_frame_words.MOVEMENT) or {}  # what a person wrote of what happens during the shots
    new_moves = moves
    fields = dict(request.fields or {})
    moved = {k: fields.pop(k) for k in rc4_frame_words.MOVES if k in fields}
    try:
        if request.reset == "all":
            new_moves = {}
            if moves and storyboard == (doc.get("modelStoryboard") or storyboard):
                new_storyboard, records = copy.deepcopy(storyboard), [
                    {"kind": "reset_all", "shotId": None, "field": None, "before": None, "after": None}]
            else:
                new_storyboard, records = rc3_storyboard.reset_storyboard(storyboard, doc.get("modelStoryboard"))
        elif request.reset == "keep":
            if not request.shot_id:
                raise _edit_error("shot_not_found", "reset=keep needs shot_id")
            new_storyboard, records = rc3_storyboard.keep_frame(doc, direction, request.shot_id)
            if contract_on:
                # Slice 4 (S4-5): a frame whose text contradicts the corrected Direction or the approved facts is not
                # kept as it is; it is compiled again.
                compiled = await _recompile(service, request, direction, storyboard)
                if compiled["fields"]:
                    raise _edit_error("recompile_needed", "This frame's text contradicts the Direction or the approved "
                                      "facts; rewrite it from the Direction instead of keeping it")
        elif request.reset == "recompile":
            # Slice 4 (S4-5): the frame written again from the current Direction and the approved facts: each sentence
            # that contradicts them is removed (an emptied start gets the shot's structured start); nothing is appended.
            if not contract_on:
                raise _edit_error("recompile_off", "Rewriting a frame from the Direction is not switched on")
            if not request.shot_id:
                raise _edit_error("shot_not_found", "reset=recompile needs shot_id")
            compiled = await _recompile(service, request, direction, storyboard)
            if compiled["fields"]:
                new_storyboard, records = rc3_storyboard.apply_frame_edit(storyboard, request.shot_id,
                                                                          compiled["fields"])
                records = [{**r, "kind": "recompile", "removed": compiled["removed"]} for r in records]
            else:
                rc3_storyboard._find_frame(storyboard, request.shot_id)
                new_storyboard = copy.deepcopy(storyboard)
                records = [{"kind": "recompile", "shotId": request.shot_id, "field": None, "before": None,
                            "after": None, "removed": compiled["removed"]}]
        elif request.reset == "resync":
            # Slice 6 (fact synchronisation): the frame brought up to date with the approved records at $0. With the
            # render contract on, Slice 4's recompile first; then the gate's own text checks of the words against the
            # records now. Words that still contradict a fact are refused (the storyboard needs the model again); words
            # that fit are kept, and the versions they were checked against are recorded with the edit. No fact and no
            # approval is written.
            from app.services import rc4_fact_sync as fact_sync_service

            if not fact_sync_service.enabled():
                raise _edit_error("resync_off", "Bringing a frame up to date is not switched on")
            if not request.shot_id:
                raise _edit_error("shot_not_found", "reset=resync needs shot_id")
            compiled = (await _recompile(service, request, direction, storyboard) if contract_on
                        else {"fields": {}, "removed": []})
            if compiled["fields"]:
                new_storyboard, records = rc3_storyboard.apply_frame_edit(storyboard, request.shot_id,
                                                                          compiled["fields"])
                records = [{**r, "kind": "resync", "removed": compiled["removed"]} for r in records]
            else:
                rc3_storyboard._find_frame(storyboard, request.shot_id)
                new_storyboard = copy.deepcopy(storyboard)
                records = [{"kind": "resync", "shotId": request.shot_id, "field": None, "before": None,
                            "after": None, "removed": compiled["removed"]}]
            try:
                checked = await fact_sync_service.resync_check(
                    service, request.project_id, request.run_id, direction, doc, request.shot_id,
                    rc3_storyboard._find_frame(new_storyboard, request.shot_id), direction_id=request.direction_id)
            except fact_sync_service.ResyncDirectionNotApprovedError:
                raise _edit_error("resync_direction_not_approved", "Approve the Direction first, then check this "
                                  "frame's words again")
            except fact_sync_service.ResyncUnavailableError as exc:
                raise _edit_error("resync_unavailable", f"The approved facts could not be read: {exc}")
            if checked["holds"]:
                raise _edit_error("resync_needs_rewrite", "This frame's words contradict an approved fact, or changed "
                                  "since in a way no check covers; write the storyboard again for it", checked["holds"])
            fact_stamps = {request.shot_id: checked["stamp"]}
        elif request.reset == "shot":
            if not request.shot_id:
                raise _edit_error("shot_not_found", "reset=shot needs shot_id")
            new_moves = {k: v for k, v in moves.items() if k != request.shot_id}
            try:
                new_storyboard, records = rc3_storyboard.reset_frame(
                    storyboard, doc.get("modelStoryboard"), request.shot_id
                )
            except rc3_storyboard.Rc3StoryboardEditError as exc:
                if new_moves == moves or exc.code not in ("nothing_to_change", "no_model_storyboard"):
                    raise
                new_storyboard, records = copy.deepcopy(storyboard), [  # only what happens during the shot was edited
                    {"kind": "reset_shot", "shotId": request.shot_id, "field": None, "before": None, "after": None}]
        else:
            if not request.shot_id:
                raise _edit_error("shot_not_found", "shot_id is required")
            new_storyboard, records = storyboard, []
            if fields or not moved:
                try:
                    new_storyboard, records = rc3_storyboard.apply_frame_edit(storyboard, request.shot_id, fields)
                except rc3_storyboard.Rc3StoryboardEditError as exc:
                    if not moved or exc.code != "nothing_to_change":
                        raise
                if records and rc4_approved_picture.enabled(get_settings()) and rc4_approved_picture.of_shot(direction, request.shot_id):
                    # Stage 5: who stands where in the first picture is approved in Step 4. These words change none of it, so the
                    # person is asked first whether they were meant to.
                    if not request.positions_stay:
                        raise _edit_error("positions_asked", "People and doors of this picture are drawn as approved in step 4; "
                                          "say whether this change moves them")
                    records = [{**r, "positionsStay": True} for r in records]
            if moved:
                new_moves, told = rc4_frame_words.edit_movement(doc, direction, request.shot_id, moved)
                records = [*records, *told]
            if not records:
                raise rc3_storyboard.Rc3StoryboardEditError("nothing_to_change")
    except rc3_storyboard.Rc3StoryboardEditError as exc:
        raise _edit_error(exc.code, str(exc))

    errors = rc3_script.validate("storyboard", contracts.wrap(new_storyboard))
    if not errors:
        errors = rc3_storyboard.check_frames(
            new_storyboard,
            direction.get("direction") or {},
            profile["reference_limit"],
            direction.get("assets") or [],
        )
    if errors:
        raise _edit_error("check_failed", "The edit fails the storyboard checks", errors)

    # #1027 S5: the frames whose direction note this action clears. Reset-all clears every one.
    if request.reset == "all":
        refresh_ids = [f["shot_id"] for f in new_storyboard.get("frames") or []]
    else:
        refresh_ids = [request.shot_id]
    shot_directions = rc3_storyboard.refresh_shot_directions(direction, doc, refresh_ids)

    new_digest = rc3_storyboard.storyboard_digest(new_storyboard, new_moves)
    try:
        appended = await service.apply_storyboard_edit(
            *args,
            request.storyboard_id,
            request.base_digest,
            new_storyboard,
            new_digest,
            records,
            request.editor.model_dump(),
            request.reason,
            source_ko_change={
                "reset": None if request.reset in ("recompile", "resync") else request.reset,
                "shot_id": request.shot_id,
                # Slice 4: a recompiled field's Korean reading copy is stale (Slice 6: a resynced one too)
                "fields": {r["field"]: None for r in records if r.get("field")}
                if request.reset in ("recompile", "resync") else fields or None,
                "source_ko": None if request.reset in ("recompile", "resync") else request.source_ko,
            }
            if request.reset != "keep"
            else None,
            shot_directions=shot_directions,
            **({"fact_stamps": fact_stamps} if fact_stamps else {}),
            **({"movement": new_moves} if new_moves != moves else {}),
        )
    except Rc3StoryboardEditRefused as exc:
        raise _edit_error(exc.reason, str(exc))

    logger.info(
        f"[RC3-STORYBOARD-API] Edit on storyboard {request.storyboard_id} by {user.uid}: "
        f"{appended} record(s)"
    )
    # Shot record v2 (rc4_shot_record_v2_enabled): the person's edit is in the record, made in the background. Off: nothing.
    rc4_shot_record_v2.refresh_later(service, *args, reason="storyboard_edit", storyboard_id=request.storyboard_id)
    return Rc3StoryboardEditResponse(storyboard_digest=new_digest, edits_appended=appended)


async def _recompile(service: Any, request: Any, direction: dict[str, Any], storyboard: dict[str, Any]) -> dict[str, Any]:
    """Slice 4 (S4-5): the fields 05's frame gets when compiled again (``rc4_render_contract.recompile_plan``)."""
    from app.services import rc4_render_contract as contract_service

    frame = next((f for f in storyboard.get("frames") or [] if f.get("shot_id") == request.shot_id), None)
    if frame is None:
        raise _edit_error("shot_not_found", f"Shot {request.shot_id} is not in this storyboard")
    try:
        return await contract_service.recompile_plan(
            service, request.project_id, request.run_id, direction, frame, request.shot_id,
            keyframe_fixes=get_settings().rc3_keyframe_fixes_enabled)
    except contract_service.RecompileUnavailableError as exc:
        raise _edit_error("recompile_unavailable", f"The Direction or the approved facts could not be read: {exc}")


@router.post("/binding", response_model=Rc3StoryboardEditResponse)
async def bind_rc3_storyboard_background(
    request: Rc3StoryboardBindingRequest,
    user: AuthenticatedUser,
) -> Rc3StoryboardEditResponse:
    """R0.3 (owner decisions D3, D4): repair one frame's background binding, explicitly.

    ``use_scene_background`` puts the scene's own background on the frame; ``mark_no_background`` records that the shot
    has no background on purpose. The storyboard may have background binding errors, and nothing else; the frame
    must not be approved. The frame checks run again and are written with the change. No job, credits or model call.
    """
    await require_project_access(request.project_id, user)  # Phase 0 P0-4e (SR-16)
    from datetime import UTC, datetime

    from app.config import get_settings
    from app.core import rc3_background_binding, rc3_direction, rc3_script

    service = get_rc3_run_service()
    args = (request.project_id, request.run_id, request.direction_id)
    run = await service.get_run(request.project_id, request.run_id)
    direction = await service.get_direction(*args)
    doc = await service.get_storyboard(*args, request.storyboard_id)
    if run is None or direction is None or doc is None:
        raise _edit_error("storyboard_not_found", f"RC3 storyboard {request.storyboard_id} not found")
    if doc.get("storyboardDigest") != request.base_digest:
        raise _edit_error("storyboard_changed", "The storyboard changed since it was loaded")
    profile = doc.get("providerProfile") or {}
    other_errors = [e for e in doc.get("checkErrors") or []
                    if not e.startswith(f"{rc3_background_binding.FRAME_PREFIX}_BACKGROUND_")]
    if (doc.get("status") != "ready" or not doc.get("storyboard") or other_errors
            or not isinstance(profile.get("reference_limit"), int)):
        raise _edit_error("storyboard_not_editable", "Only a ready storyboard can be repaired")
    if not rc3_script.direction_is_current(run, direction):
        raise _edit_error("script_changed", "The script changed after this direction was made")
    changed = await changed_sheets(service, request.project_id, direction)
    if changed:
        raise _edit_error("sheets_changed", sheets_changed_message(changed))
    if not rc3_direction.storyboard_is_current(direction, doc):
        raise _edit_error("direction_changed", "The direction changed after this storyboard was made")
    frame_doc = await service.get_frame(*args, request.storyboard_id, request.shot_id) or {}
    approval = frame_doc.get("approval") or {}
    if approval and approval.get("imageKey") and approval.get("imageKey") == frame_doc.get("imageKey"):
        raise _edit_error("frame_approved", "This shot's frame is approved; its background cannot change")

    by = request.editor.model_dump()
    try:
        new_storyboard, exceptions, records = rc3_storyboard.apply_binding_action(
            doc["storyboard"], direction, run.get("script"), request.shot_id, request.action,
            doc.get("bindingExceptions"), request.reason, {"id": by["id"], "name": by["name"]},
            datetime.now(UTC).isoformat(),
        )
    except rc3_storyboard.Rc3StoryboardEditError as exc:
        raise _edit_error(exc.code, str(exc))
    errors = rc3_script.validate("storyboard", contracts.wrap(new_storyboard))
    if errors:
        raise _edit_error("check_failed", "The repair fails the storyboard checks", errors)
    check_errors, check_details = rc3_storyboard.full_check(
        new_storyboard, direction, run.get("script"), profile["reference_limit"], exceptions,
        get_settings().rc3_background_binding_check_enabled,
    )
    others = [e for e in check_errors if not e.startswith(f"{rc3_background_binding.FRAME_PREFIX}_BACKGROUND_")]
    if others:
        raise _edit_error("check_failed", "The repair fails the storyboard checks", others)

    new_digest = rc3_storyboard.storyboard_digest(new_storyboard, doc.get(rc4_frame_words.MOVEMENT))
    try:
        appended = await service.apply_storyboard_edit(
            *args, request.storyboard_id, request.base_digest, new_storyboard, new_digest, records, by,
            request.reason,
            binding={"checkErrors": check_errors, "checkDetails": check_details, "bindingExceptions": exceptions},
        )
    except Rc3StoryboardEditRefused as exc:
        raise _edit_error(exc.reason, str(exc))
    logger.info(f"[RC3-STORYBOARD-API] Binding {request.action} on {request.storyboard_id}/{request.shot_id} by {user.uid}")
    rc4_shot_record_v2.refresh_later(service, *args, reason="storyboard_binding", storyboard_id=request.storyboard_id)
    return Rc3StoryboardEditResponse(storyboard_digest=new_digest, edits_appended=appended)


@router.get("/{job_id}/status", response_model=Rc3StoryboardJobStatusResponse)
async def get_rc3_storyboard_job_status(
    job_id: str,
    user: AuthenticatedUser,
) -> Rc3StoryboardJobStatusResponse:
    """Get the current status of an RC3 storyboard job."""
    job = await _get_owned_job(job_id, user)

    error = None
    if job.error_code:
        error = JobError(
            code=job.error_code,
            message=job.error_message or "Unknown error",
            retryable=job.error_retryable or False,
        )

    return Rc3StoryboardJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress=job.progress,
        run_id=job.rc3_run_id or "",
        direction_id=job.rc3_direction_id or "",
        storyboard_id=job.id,
        error=error,
        created_at=job.created_at,
        updated_at=job.updated_at,
        completed_at=job.completed_at,
    )


@router.post("/{job_id}/cancel")
async def cancel_rc3_storyboard_job(
    job_id: str,
    user: AuthenticatedUser,
) -> dict:
    """Request cancellation of an RC3 storyboard job."""
    job = await _get_owned_job(job_id, user)

    cancelled = await get_job_queue_service().mark_cancellation_requested(job_id)
    if not cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job {job_id} cannot be cancelled (status: {job.status.value})",
        )

    logger.info(f"Cancellation requested for RC3 storyboard job {job_id} by user {user.uid}")
    return {
        "job_id": job_id,
        "message": "Cancellation requested",
        "previous_status": job.status.value,
    }
