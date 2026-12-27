"""RC3 direction (03) job API endpoints (#981).

Additive test lane: nothing here touches Story Adaptation, Storyboard or Direction
Analysis. The result is the direction doc
`projects/{projectId}/rc3Runs/{runId}/directions/{jobId}`, which the frontend reads
through Firestore.
"""

import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    require_project_access,
    require_series_of_project_access,
)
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
    Rc3DirectionJobSubmitResponse,
)
from app.prompts.rc3 import contracts
from app.services import rc4_shot_record_v2
from app.services.firestore import (
    V4_NOT_EDITABLE_MESSAGE,
    Rc3DirectionEditRefused,
    Rc3DirectionRefused,
    changed_sheets,
    get_job_queue_service,
    get_rc3_run_service,
    sheets_changed_message,
)
from app.services.rc3_running_guard import create_once, refuse_if_running
from app.workers.tasks import process_rc3_direction_job

logger = logging.getLogger(__name__)

# Phase 0 P0C-SW-2: the job submit checks the project's series too (its job reads that series); a link changed after
# the check is the series' shared 403 (P0-4i, SR-30).
router = APIRouter(prefix="/rc3-direction-jobs", tags=["rc3-direction-jobs"], route_class=SeriesCheckedRoute)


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


# E-04b (S3-110): the readiness gate's answers. Plain words; the page words its own notice from the code.
STEP3_NOT_READY = "step3_not_ready"
STEP3_OVERRIDE_REASON = "step3_override_reason"
STEP3_OVERRIDE_FORBIDDEN = "step3_override_forbidden"
STEP3_OVERRIDE_MANUAL_ONLY = "step3_override_manual_only"
STEP3_SCRIPT_CHANGED = "step3_script_changed"
_STEP3_MESSAGES = {
    STEP3_NOT_READY: "Direction did not start: some characters are not approved yet. Approve them in the Characters "
                     "step, or start anyway with a written reason.",
    "failed": "Direction did not start: the character records could not be checked. Try again, or start anyway with "
              "a written reason.",
    STEP3_OVERRIDE_REASON: "Write a reason of at least 10 characters (at most 1,000) to start without approval.",
    STEP3_OVERRIDE_FORBIDDEN: "Only a person allowed to approve characters can start Direction without approval.",
    STEP3_OVERRIDE_MANUAL_ONLY: "An automatic start cannot skip the approval check.",
    STEP3_SCRIPT_CHANGED: "Direction did not start: the script changed while it was starting. Start it again.",
}
# The job creation's own words for the two refusals the gate now gives first (``create_rc3_direction_job``).
_RUN_NOT_FOUND = "RC3 run {run_id} not found"
_SCRIPT_NOT_APPROVED = "The run's script is not approved (or changed since)"


def _step3_refusal(code: str, http_status: int, step3: dict[str, Any] | None = None, *,
                   message: str | None = None) -> HTTPException:
    detail: dict[str, Any] = {"code": code, "message": _STEP3_MESSAGES[message or code]}
    if step3 is not None:
        detail["step3"] = step3
    return HTTPException(status_code=http_status, detail=detail)


def _refused_http(refused: Rc3DirectionRefused) -> HTTPException:
    """A refused direction start as the submit has always answered it."""
    code = status.HTTP_404_NOT_FOUND if refused.reason == "run_not_found" else status.HTTP_409_CONFLICT
    # An auto-start refusal (#1023) names the code and the job already there.
    # sheets_missing (#1025) also carries the lists the page shows.
    detail = rc3_auto_start.refusal_detail(
        refused.reason,
        str(refused),
        refused.job_id,
        {"missing": refused.missing} if refused.missing is not None else None,
    )
    return HTTPException(status_code=code, detail=detail)


def _script_approved(run: dict | None) -> bool:
    """The first condition ``create_rc3_direction_job`` refuses on (a run with an approved, unchanged script)."""
    if not isinstance(run, dict):
        return False
    digest = (run.get("views") or {}).get("scriptDigest")
    return bool(run.get("script")) and bool(digest) and (run.get("approval") or {}).get("scriptDigest") == digest


async def _step3_gate(request: Rc3DirectionJobSubmitRequest, user: AuthenticatedUser) -> dict[str, Any]:
    """E-04b (S3-110, Q3 as CD-61 adopts it): the graded readiness gate before Direction, only while
    ``rc3_step3_planning_enabled`` is on (the caller asks). Returns ``{verdict, override, covered}`` for a start that
    may go on (``verdict`` None: the shared Step 3 rule makes the gate not apply here); raises the refusal otherwise.

    In this order, after the route's person check: an override on an automatic start is refused (the automatic start
    follows the gate and never skips it); an override by a person the approver rule does not list is refused, before
    anything is read (so the refusal says nothing of the project's records). Then the run: a missing run, or a script
    not approved, is refused here with the job creation's own code and words (``run_not_found``,
    ``script_not_approved``; E04B-R-M1: never a plain "does not apply", which a run changed before the job creation's
    own read would pass). An automatic start that a running or ready direction already covers is marked ``covered``:
    the job creation then normally refuses it quietly (``already_exists``), and a direction it makes all the same is
    judged after it is made (``_step3_after_create``). Then one package (``rc3_step3_gate.verdict_for``, which names
    the script it judged). A stop (``step3_not_ready``, 409) lists the records by script ID and role; with an override
    that names every listed script ID and gives a valid reason, Direction starts."""
    from app.core import rc3_script, rc3_step3_approvers
    from app.core import rc3_step3_gate as gate
    from app.services import rc3_step3_gate as gate_service

    override = request.step3_override
    if override is not None:
        if request.auto is not None:
            raise _step3_refusal(STEP3_OVERRIDE_MANUAL_ONLY, 422)
        if getattr(user, "uid", None) not in rc3_step3_approvers.configured():
            raise _step3_refusal(STEP3_OVERRIDE_FORBIDDEN, status.HTTP_403_FORBIDDEN)
    runs = get_rc3_run_service()
    run = await runs.get_run(request.project_id, request.run_id)
    if not run:
        raise _refused_http(Rc3DirectionRefused("run_not_found", _RUN_NOT_FOUND.format(run_id=request.run_id)))
    if not _script_approved(run):
        raise _refused_http(Rc3DirectionRefused("script_not_approved", _SCRIPT_NOT_APPROVED))
    if request.auto is not None and rc3_auto_start.blocking_doc(
            await runs.list_directions(request.project_id, request.run_id), "scriptDigest",
            run["views"]["scriptDigest"], covers=lambda doc: rc3_script.direction_is_current(run, doc)):
        return {"verdict": None, "override": {}, "covered": True}
    verdict = await gate_service.verdict_for(request.project_id, run)
    if verdict is None or verdict["status"] != gate.STOP:
        return {"verdict": verdict, "override": {}, "covered": False}
    page = gate.page_view(verdict)
    if override is None:
        raise _step3_refusal(STEP3_NOT_READY, status.HTTP_409_CONFLICT, page,
                             message="failed" if verdict["failed"] is not None else None)
    reason = override.get("reason") if isinstance(override, dict) else None
    ids = override.get("ids") if isinstance(override, dict) else None
    errors = gate.override_errors(verdict, reason, ids)
    if gate.IDS_NOT_COVERED in errors or gate.IDS_INVALID in errors:
        # The list grew since the page showed it (or the page sent no list): show the list again.
        raise _step3_refusal(STEP3_NOT_READY, status.HTTP_409_CONFLICT, page)
    if errors:
        raise _step3_refusal(STEP3_OVERRIDE_REASON, 422)
    return {"verdict": verdict, "override": {"reason": gate.clean_reason(reason), "ids": ids}, "covered": False}


async def _abandon(request: Rc3DirectionJobSubmitRequest, job_id: str, message: str) -> None:
    """A direction the job creation made that the gate will not let start: marked failed, its job failed, never queued.
    Best effort (E04B-D5): a write that fails is logged; the refusal is answered all the same."""
    try:
        await get_rc3_run_service().update_direction(
            request.project_id, request.run_id, job_id, {"status": "failed", "error": {"stage": "step3_gate",
                                                                                       "message": message}})
        await get_job_queue_service().fail_job(job_id, "step3_gate", message, retryable=False)
    except Exception:  # noqa: BLE001 - the direction is not queued either way
        logger.warning(f"[RC3-DIRECTION-API] {job_id}: the direction the gate refused could not be marked failed",
                       exc_info=True)


async def _step3_after_create(request: Rc3DirectionJobSubmitRequest, user: AuthenticatedUser, job: Any,
                              step3: dict[str, Any]) -> dict[str, Any] | None:
    """``_step3_judge_created``, with any failure on the way (a read, the record's write) marking the created direction
    failed before it is passed on, so a direction the gate could not finish judging is never left ``running`` and
    unqueued (spot-check E04B-S-L4, the E04B-D5 class). A refusal has marked it already."""
    try:
        return await _step3_judge_created(request, user, job, step3)
    except HTTPException:
        raise
    except Exception:
        await _abandon(request, job.id, "The approval check could not be completed")
        raise


async def _step3_judge_created(request: Rc3DirectionJobSubmitRequest, user: AuthenticatedUser, job: Any,
                               step3: dict[str, Any]) -> dict[str, Any] | None:
    """E-04b (E04B-R-M1): after ``create_rc3_direction_job``, before anything is queued. The verdict must be on the
    script the created direction holds (its ``scriptDigest``, written from the job creation's own read of the run);
    otherwise the direction is marked failed and the start refused (``step3_script_changed``, 409). A ``covered``
    automatic start whose direction was made all the same (the covering one was gone by then) is judged now, on the run
    as it is, and refused if it stops (an automatic start never overrides). Then the record is stored beside the
    direction. Returns the verdict (None: the gate does not apply)."""
    from app.core import rc3_step3_gate as gate
    from app.services import rc3_direction_step3
    from app.services import rc3_step3_gate as gate_service

    runs = get_rc3_run_service()
    verdict, override = step3["verdict"], step3["override"]
    if step3["covered"]:
        run = await runs.get_run(request.project_id, request.run_id)
        if not _script_approved(run):
            # The script is no longer the approved one the start was made for (spot-check E04B-S-I1): say so.
            await _abandon(request, job.id, _STEP3_MESSAGES[STEP3_SCRIPT_CHANGED])
            raise _step3_refusal(STEP3_SCRIPT_CHANGED, status.HTTP_409_CONFLICT)
        verdict = await gate_service.verdict_for(request.project_id, run)
        if verdict is not None and verdict["status"] == gate.STOP:
            await _abandon(request, job.id, _STEP3_MESSAGES[STEP3_NOT_READY])
            raise _step3_refusal(STEP3_NOT_READY, status.HTTP_409_CONFLICT, gate.page_view(verdict),
                                 message="failed" if verdict["failed"] is not None else None)
    if verdict is None:
        return None
    direction = await runs.get_direction(request.project_id, request.run_id, job.id)
    made = direction.get("scriptDigest") if isinstance(direction, dict) else None
    if not verdict.get("scriptDigest") or made != verdict["scriptDigest"]:
        await _abandon(request, job.id, _STEP3_MESSAGES[STEP3_SCRIPT_CHANGED])
        raise _step3_refusal(STEP3_SCRIPT_CHANGED, status.HTTP_409_CONFLICT)
    # What the gate said, and the override with who, when, its reason and the listed IDs, beside the direction, before
    # the job is queued: a start past a stop is never made without its record (a failed write: _step3_after_create).
    stored = gate.record(verdict, by=user.uid, at=datetime.now(UTC), auto=request.auto is not None,
                         reason=override.get("reason"), ids=override.get("ids"))
    await rc3_direction_step3.put_gate(request.project_id, request.run_id, job.id, stored)
    # E-04c (E04B-D3): and a copy on the direction document for the later screens (status, the override's time,
    # reason and IDs; no user ID), through the run service's own update, never the job creation. Before the job is
    # queued too: a failed write is a failed record (_step3_after_create), so no start past a stop goes unmarked.
    await runs.update_direction(request.project_id, request.run_id, job.id,
                                {gate.DIRECTION_FIELD: gate.direction_copy(stored)})
    return verdict


@router.post("/submit", response_model=Rc3DirectionJobSubmitResponse, response_model_exclude_none=True)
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
    await require_series_of_project_access(request.project_id, user)  # Phase 0 P0C-SW-2: the job reads its series

    # E-04b (S3-110): the readiness gate, only while rc3_step3_planning_enabled is on. Off, nothing here runs: no read,
    # no write, and the answer is today's.
    step3 = await _step3_gate(request, user) if get_settings().rc3_step3_planning_enabled else None

    # Handoff P0-2: a second start of work still running is refused (409 already_running), not charged twice.
    # An auto-start keeps its own refusals (already_started / already_exists, #1023).
    if getattr(request, "auto", None) is None:
        await refuse_if_running(request.project_id, "rc3_direction", {"rc3_run_id": request.run_id})
    await enforce_spend(user.uid, "rc3_direction")

    try:
        create = lambda: get_job_queue_service().create_rc3_direction_job(request, user.uid)  # noqa: E731
        job = await (
            create_once(request.project_id, "rc3_direction", {"rc3_run_id": request.run_id}, create)
            if getattr(request, "auto", None) is None
            else create()
        )
    except Rc3DirectionRefused as refused:
        raise _refused_http(refused) from refused

    verdict = await _step3_after_create(request, user, job, step3) if step3 is not None else None

    await process_rc3_direction_job.kiq(job.id)
    logger.info(f"[RC3-DIRECTION-API] Job {job.id} queued")

    if verdict is not None and verdict["optional"]:
        from app.core import rc3_step3_gate as gate

        return Rc3DirectionJobSubmitResponse(
            job_id=job.id, status=job.status, created_at=job.created_at, step3_gate=gate.page_view(verdict))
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


async def _edit_fact_check(service: Any, request: Any, run: dict, doc: dict,
                           new_direction: dict) -> tuple[HTTPException | None, dict]:
    """Slice 3: ``(the refusal for an edit that adds a blocking fact finding, or None; the edited Direction's check)``
    (``rc4_direction_facts.added``). The Direction before and after the edit are checked against the same approved
    facts; a check that cannot run refuses the edit (fail closed)."""
    from app.core import rc4_direction_facts as dfacts
    from app.services import rc4_fact_gate as fact_gate

    keyframe_fixes = get_settings().rc3_keyframe_fixes_enabled
    try:
        reads = await fact_gate.check_reads(service, request.project_id, request.run_id)
        before = fact_gate.direction_facts(doc, **reads, keyframe_fixes=keyframe_fixes)
        after_doc = {**doc, "direction": new_direction, "directionDigest": rc3_direction.direction_digest(new_direction)}
        after = fact_gate.direction_facts(after_doc, **reads, keyframe_fixes=keyframe_fixes)
    except Exception:  # noqa: BLE001 - fail closed
        logger.warning(f"[RC3-DIRECTION-API] the fact check of an edit of {request.direction_id} failed", exc_info=True)
        after = {"failed": True}
    if after.get("failed"):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail={
            "code": "facts_unreadable", "message": "The edit could not be checked against the approved facts; nothing "
            "was changed. Try again.", "errors": []}), after
    new = dfacts.added(before, after)
    if not new:
        return None, after
    codes = list(dict.fromkeys(f"FACT:{b['code']}:{b['shotId']}" for b in new))
    return HTTPException(status_code=422, detail={
        "code": dfacts.REFUSED, "message": "The edit contradicts approved facts", "errors": codes, "facts": new}), after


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
    # R0.2: a direction edited after staging carries STAGING_STALE; that alone never makes it uneditable.
    own_errors = [e for e in doc.get("checkErrors") or [] if e != rc3_staging_status.STAGING_STALE]
    if doc.get("status") != "ready" or not doc.get("direction"):
        raise _edit_error("direction_not_editable", "Only a ready direction can be edited")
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
    # Audit P0.3 (UX-06): refuse only what the edit adds; keep what it did not fix.
    added = rc3_workflow.edit_check(own_errors, errors)
    if added:
        raise _edit_error("check_failed", "The edit adds check errors", added)
    remaining = list(errors)
    fact_record: dict | None = None
    if get_settings().rc4_fact_gate_enabled:
        # Slice 3: an edit may not write a contradiction of an approved fact (or a first frame one moment too late); one
        # that corrects them is the way to clear them. Only what the edit adds is refused, as for the checks above. The
        # edited Direction's own check is stored with it (``factCheck`` and its ``FACT:`` codes), so the page keeps
        # showing what still blocks it and the camera-side choice (review H1).
        refusal, fact_record = await _edit_fact_check(service, request, run, doc, new_direction)
        if refusal is not None:
            raise refusal
        from app.core import rc4_direction_facts as dfacts

        remaining = [*remaining, *dfacts.codes(fact_record)]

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
            check_errors=remaining,
            **_r0_edit_records(doc, stale, new_direction, run.get("script") or {}, assets),
            shot_beats=shot_beats,
        )
    except Rc3DirectionEditRefused as exc:
        raise _edit_error(exc.reason, str(exc))
    if fact_record is not None:
        new_check = fact_record

        def keep(current: dict | None) -> dict | None:  # review N1: only onto the text this check was made for
            return {"factCheck": new_check} if current and current.get("directionDigest") == new_digest else None

        await service.transact_direction(*args, keep)

    logger.info(
        f"[RC3-DIRECTION-API] Edit on direction {request.direction_id} by {user.uid}: "
        f"{appended} record(s)"
    )
    return Rc3DirectionEditResponse(direction_digest=new_digest, edits_appended=appended)


class Rc3ViewpointRequest(BaseModel):
    """Slice 3: where the camera stands in one shot, the owner's Step 4 decision. ``stand``: a zone ID of the shot's
    staged scene, or the entity ID of a person present at its start (the camera takes their place); None clears it."""

    project_id: str
    run_id: str
    direction_id: str
    base_digest: str
    shot_id: str = Field(min_length=1, max_length=128)
    stand: str | None = Field(default=None, max_length=128)


@router.post("/viewpoint")
async def set_rc3_viewpoint(request: Rc3ViewpointRequest, user: AuthenticatedUser) -> dict:
    """Slice 3 (S03_SH07): the owner states where the camera stands in a shot whose camera side nobody decided
    (``FACT_VIEWPOINT_MISSING``). Kept on the Direction as ``viewpoints[shot] = {stand, by, at}``; the camera hand-off,
    the solver, FRAMING and the clip read it. It is part of what the owner approves (``approval.viewpointsDigest``), so
    the Direction needs approving again after a change. Only with ``rc4_fact_gate_enabled``; a stand naming no zone or
    present person is refused (nothing is guessed). No model call, no cost."""
    # Phase 0 P0-4e (SR-16): a route that writes a project's run checks the project first, by its owner or an admin
    # read from mithrilUsers (never the role the proxy forwards), before anything else.
    await require_project_access(request.project_id, user)
    from app.core import rc3_handoff_carry
    from app.core import rc4_direction_facts as dfacts
    from app.core import rc4_fact_gate as gate

    service = get_rc3_run_service()
    if not get_settings().rc4_fact_gate_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "Viewpoints are not enabled here", "errors": []})
    args = (request.project_id, request.run_id, request.direction_id)
    doc = await service.get_direction(*args)
    if doc is None:
        raise _edit_error("direction_not_found", f"RC3 direction {request.direction_id} not found")
    if doc.get("directionDigest") != request.base_digest:
        raise _edit_error("direction_changed", "The direction changed since it was loaded")
    if not any(s.get("shot_id") == request.shot_id for s in (doc.get("direction") or {}).get("shots") or []
               if isinstance(s, dict)):
        raise _edit_error("shot_not_found", f"Shot {request.shot_id} is not in this direction")
    viewpoints = {k: v for k, v in (doc.get("viewpoints") or {}).items() if isinstance(v, dict)}
    if request.stand:
        viewpoints[request.shot_id] = {"stand": request.stand, "by": user.uid, "at": datetime.now(UTC).isoformat()}
    else:
        viewpoints.pop(request.shot_id, None)
    candidate, _stale = dfacts.checkable({**doc, "viewpoints": viewpoints})
    try:
        facts = rc3_handoff_carry.facts_for_shot(candidate, request.shot_id, viewpoint=True)
    except Exception:  # noqa: BLE001 - an unreadable scene: nothing to place the camera in
        logger.warning(f"[RC3-DIRECTION-API] viewpoint of {request.shot_id}: the staged scene is unreadable",
                       exc_info=True)
        facts = None
    if not facts or "viewpoint" not in facts:
        raise _edit_error("no_staged_scene", f"{request.shot_id} has no staged scene to place the camera in")
    if facts["viewpoint"].get("unknown"):
        raise _edit_error("viewpoint_unknown", f"'{request.stand}' is no zone of {request.shot_id}'s scene and no "
                          "person present at its start")
    # Review H1: the Direction's fact check is made again with the new stand and stored with it (``factCheck``, its
    # ``FACT:`` codes, the stands' digest), so the page shows at once what still blocks the approval; an approved
    # Direction shows as needing approval again (``viewpointsDigest`` differs from its approval's).
    from app.core import rc4_direction_facts as dfacts
    from app.services import rc4_fact_gate as fact_gate

    updated = {**doc, "viewpoints": viewpoints}
    try:
        reads = await fact_gate.check_reads(service, request.project_id, request.run_id)
        record = fact_gate.direction_facts(updated, **reads, keyframe_fixes=get_settings().rc3_keyframe_fixes_enabled)
    except Exception:  # noqa: BLE001 - stored as a failed check, which refuses the approval
        logger.warning(f"[RC3-DIRECTION-API] fact check after a viewpoint of {request.shot_id} failed", exc_info=True)
        record = {"failed": True, "blocking": [], "directionDigest": doc.get("directionDigest")}
    digest = gate.viewpoints_digest(updated)
    before = gate.viewpoints_digest(doc)
    found = [*dfacts.codes(record), *([dfacts.FAILED_CODE] if record.get("failed") else [])]

    def decide(current: dict | None) -> dict | None:
        # Review N1: written only onto the direction this was decided for (same text, same stands), and its other
        # check errors kept as they are at the write (an edit that landed meanwhile refuses this write instead).
        if not current or current.get("directionDigest") != request.base_digest or \
                gate.viewpoints_digest(current) != before:
            return None
        errors = [*(e for e in current.get("checkErrors") or [] if not str(e).startswith("FACT:")), *found]
        return {"viewpoints": viewpoints, "viewpointsDigest": digest, "factCheck": record, "checkErrors": errors}

    written = await service.transact_direction(*args, decide)
    if written is None:
        raise _edit_error("direction_changed", "The direction changed while the camera side was being saved")
    logger.info(f"[RC3-DIRECTION-API] viewpoint of {request.shot_id} in {request.direction_id} set by {user.uid}")
    # Shot record v2 (rc4_shot_record_v2_enabled): the stands are among the record's sources, so it is made again in the
    # background once the stand is written; a refused or failed write returns above and starts nothing. Never holds or
    # changes the answer. Off: nothing.
    rc4_shot_record_v2.refresh_later(service, *args, reason="viewpoint")
    return {"viewpoints": viewpoints, "viewpointsDigest": digest, "viewpoint": facts["viewpoint"],
            "camera": facts.get("camera"), "checkErrors": written["checkErrors"]}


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
