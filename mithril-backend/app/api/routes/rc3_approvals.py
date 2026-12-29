"""RC3 approvals applied by the server (audit P0.3, intent rc3-approvals-skip-their-own-checks).

The page used to write ``approval`` straight into Firestore, with Approve enabled while check errors
remained; the backend re-checked the script one stage later and never re-checked the direction.
Approving now goes through these routes: the rule in ``app.core.rc3_workflow`` is applied to the
document as it is now, inside a transaction. Check errors block, unless every one may be overridden
and the PD gives a reason. A direction's approval also checks its sheets, by the rule
every later step applies (S3-007 R-M1): a changed sheet refuses it, and so do sheets that cannot be read.
"""

import logging
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import (
    SeriesCheckedRoute,
    require_project_access,
    require_project_decider,
    require_project_owner,
    require_series_of_project_access,
)
from app.api.rc3_spend import enforce_spend
from app.config import get_settings
from app.core import rc3_continuity_calibration as cal
from app.core import (
    rc3_derived,
    rc3_direction,
    rc3_export_check,
    rc3_final_approval,
    rc3_keyframe_acceptance,
    rc3_ledger,
    rc3_script,
    rc3_state_review,
    rc3_video,
    rc3_workflow,
    rc4_approved_clip,
    rc4_position_review,
    rc4_staging_versions,
)
from app.core import rc3_source_version as sv
from app.core import rc4_direction_facts as dfacts
from app.core import rc4_direction_rewrite as rc4_direction_rewrite_core
from app.core import rc4_first_frame_voice as first_frame_voice
from app.core import rc4_scene_restage as rc4_scene_restage_core
from app.core import rc4_scene_split as rc4_scene_split_core
from app.core.credit_limit import JOB_ESTIMATE_USD
from app.core.rc3_workflow import ApprovalRefusedError
from app.models.job import JobType
from app.services import firestore as firestore_service
from app.services import (
    picture_price,
    rc3_approved_rooms,
    rc3_derived_inputs,
    rc3_final_approval_inputs,
    rc3_places,
    rc4_scene_restage,
    rc4_shot_agreement,
    rc4_shot_record,
    rc4_shot_record_v2,
)
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.workers.tasks import process_rc4_scene_restage

logger = logging.getLogger(__name__)

# Phase 0 P0-4i (SR-30): a changed series link is the series check's 403 (the state-review answer, P4g-R-SW-1).
router = APIRouter(prefix="/rc3-approvals", tags=["rc3-approvals"], route_class=SeriesCheckedRoute)


class Rc3ScriptApprovalRequest(BaseModel):
    project_id: str
    run_id: str
    script_digest: str
    approver_name: str = Field(default="", max_length=200)
    # Approve anyway: every remaining check error must allow an override (rc3_workflow.REPAIRS).
    reason: str | None = Field(default=None, max_length=500)


class Rc3DirectionApprovalRequest(BaseModel):
    project_id: str
    run_id: str
    direction_id: str
    direction_digest: str
    approver_name: str = Field(default="", max_length=200)
    reason: str | None = Field(default=None, max_length=500)
    # Stage 2F: the Staging the page showed (the Direction's ``stagingRecord.digest``); None when it had none.
    staging_digest: str | None = Field(default=None, max_length=64)


class Rc3StateReviewAnswerRequest(BaseModel):
    """RC4 SA-P4 P4-D-3 (OD-2): one owner answer to one review item of a v4 direction. The answer's identity and time
    come from the server, never from this body."""

    project_id: str
    run_id: str
    direction_id: str
    direction_digest: str
    scene_id: str
    item_id: str
    answer: Literal["keep_inherited", "restage", "accept_staged"]
    reason: str = Field(default="", max_length=500)
    # The item's latest answer as loaded (None for its first): a later answer supersedes it, never another (D-4).
    supersedes: str | None = None


class Rc4PositionReviewRequest(BaseModel):
    project_id: str
    run_id: str
    direction_id: str


class Rc4PositionDecisionRequest(Rc4PositionReviewRequest):
    """Stage 4A: one answer to one question about where people and doors are, as the page showed it (``basis``). Who and when
    come from the server, never from this body."""

    direction_digest: str
    question_id: str = Field(min_length=1, max_length=100)
    basis: str = Field(min_length=1, max_length=100)
    choice: Literal["value", "words", "both_fit", "later"]
    value: str | dict[str, str | None] | None = None
    words: str = Field(default="", max_length=2000)
    target: Literal["staging", "direction"] | None = None
    supersedes: str | None = None


class Rc4SceneRestageRequest(Rc4PositionReviewRequest):
    """Stage 4B: one scene of a Direction. Stage 4C: ``part`` "direction", the words of its shots a decision is about. Stage 4D: "split",
    the scene divided into shots again, and "split_staging", those shots staged."""

    scene_id: str = Field(min_length=1, max_length=200)
    part: Literal["staging", "direction", "split", "split_staging"] = "staging"


class Rc4SceneRestageStartRequest(Rc4SceneRestageRequest):
    """A person's yes: to what the preview showed (``basis``, sent back as it came) for no more than ``max_usd``."""

    basis: dict[str, Any]
    max_usd: float = Field(gt=0, le=5)


class Rc4SceneRestageDecisionRequest(Rc4PositionReviewRequest):
    restaging_id: str = Field(min_length=1, max_length=100)
    action: Literal["approve", "reject", "undo"]


class Rc3ClipVoiceCheckRequest(BaseModel):
    """CC-13 (owner 2026-12-16): the owner listened to a clip that keeps the voice made with the video and found it
    right. Who and when come from the server, never from this body; ``video_key`` is the render that was listened to."""

    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str
    plan_id: str
    shot_id: str
    video_key: str
    approver_name: str = Field(default="", max_length=200)


class Rc3FinalApprovalRequest(BaseModel):
    """#1105: approve one finished cut as its story part's final video."""

    project_id: str
    cut_job_id: str
    approver_name: str = Field(default="", max_length=200)
    reason: str | None = Field(default=None, max_length=500)


class Rc3FinalWithdrawRequest(BaseModel):
    project_id: str
    part_index: int = Field(ge=0)

class Rc3FrameReasonsRequest(BaseModel):
    project_id: str
    run_id: str
    direction_id: str
    storyboard_id: str

class Rc3FrameSeen(BaseModel):
    shot_id: str = Field(min_length=1, max_length=200)
    image_key: str = Field(min_length=1)
    # The reason codes the page showed for this picture: the director accepts these, never one that arrived later.
    seen: list[str] = Field(default_factory=list, max_length=50)


class Rc3FrameApprovalRequest(Rc3FrameReasonsRequest):
    approver_name: str = Field(default="", max_length=200)
    frames: list[Rc3FrameSeen] = Field(min_length=1, max_length=500)


def _json(approval: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in approval.items()}


def _refused(refused: ApprovalRefusedError) -> HTTPException:
    if refused.code == "not_found":
        code = status.HTTP_404_NOT_FOUND
    elif refused.code in (rc3_workflow.SHEETS_UNREADABLE, rc3_workflow.FACTS_UNREADABLE, rc4_shot_agreement.UNCHECKED):
        # S3-007 R-M1: the sheets could not be read; nothing was approved, and trying again may succeed.
        code = status.HTTP_503_SERVICE_UNAVAILABLE
    else:
        code = status.HTTP_409_CONFLICT
    return HTTPException(status_code=code, detail=refused.detail())


def _outdated_script(why: str) -> ApprovalRefusedError:
    """Audit N4: the refusal for a script written from an earlier story (or glossary), worded as the Direction submit's."""
    if why == "glossary_changed":
        return ApprovalRefusedError(
            "script_glossary_outdated",
            "The story's glossary changed after this script was written (glossary_changed), so it can't be approved. "
            "Write the script again with the current glossary.",
        )
    return ApprovalRefusedError(
        "script_source_outdated",
        f"This script was written from an earlier story ({why}), so it can't be approved. Write it again from the "
        "current story.",
    )


@router.post("/script")
async def approve_rc3_script(request: Rc3ScriptApprovalRequest, user: AuthenticatedUser) -> dict:
    """Approve a run's script."""
    await require_project_decider(request.project_id, user)
    service = get_rc3_run_service()
    # Audit N4: never an approval for a script of an earlier story or glossary, whatever the page showed: the rule the
    # Direction submit applies (RC3-03, F5). A run the check cannot place (no record, unreadable) is approved as before.
    run = await service.get_run(request.project_id, request.run_id)
    if run:
        source, why = await firestore_service._script_source_match(request.project_id, run)
        if source == sv.OUTDATED:
            raise _refused(_outdated_script(why))
    approver = {"id": user.uid, "name": request.approver_name}
    try:
        approval = await service.write_approval(
            service.run_ref(request.project_id, request.run_id),
            lambda run: rc3_workflow.approve_script(
                run, request.script_digest, approver, strict=True, reason=request.reason
            ),
        )
    except ApprovalRefusedError as refused:
        raise _refused(refused) from refused
    logger.info(f"[RC3-APPROVAL] script of run {request.run_id} approved by {user.uid}")
    return {"approval": _json(approval)}


@router.post("/clip-voice-check")
async def check_rc3_clip_voice(request: Rc3ClipVoiceCheckRequest, user: AuthenticatedUser) -> dict:
    """CC-13 (owner 2026-12-16): mark the voice of a clip that needs a listen as checked, so the cut may use it. The
    project's owner or an admin only, as every approval; the backend never marks it by itself."""
    await require_project_decider(request.project_id, user)
    checker = {"id": user.uid, "name": request.approver_name}
    try:
        fields = await get_rc3_run_service().write_clip_voice_check(
            request.project_id, request.run_id, request.direction_id, request.storyboard_id, request.plan_id,
            request.shot_id,
            lambda clip: first_frame_voice.check_voice(clip, request.video_key, checker, datetime.now(UTC)),
        )
    except first_frame_voice.VoiceCheckRefusedError as refused:
        raise HTTPException(status_code=refused.status,
                            detail={"code": refused.code, "message": refused.message}) from refused
    logger.info(f"[RC3-APPROVAL] voice of clip {request.shot_id} (plan {request.plan_id}) checked by {user.uid}")
    return {"voiceChecked": _json(fields[first_frame_voice.CHECKED])}


async def _changed_sheets_for_approval(
    service: Any, project_id: str, direction: dict[str, Any] | None
) -> list[str] | None:
    """S3-007 R-M1 (owner decision of 2026-11-24): the sheets that changed since ``direction`` read them, by the rule
    every later step applies (``changed_sheets``: no stored snapshot is current and costs no reads; the pinned image
    counts only for a marked direction with both switches on). Checked on every approval, whatever the switches.

    ``None`` when the sheets could not be read: the approval then fails closed (503 ``sheets_unreadable``), after the
    direction's own checks, so a direction that would be refused anyway says why. A direction that is gone is left to
    the approval itself (404)."""
    if direction is None:
        return []
    try:
        return await firestore_service.changed_sheets(service, project_id, direction)
    except Exception:  # noqa: BLE001 - any failure to read the sheets refuses the approval
        logger.warning(f"[RC3-APPROVAL] sheets of a direction in project {project_id} could not be read", exc_info=True)
        return None


async def _fact_check_for_approval(service: Any, project_id: str, run_id: str,
                                   direction: dict[str, Any] | None) -> dict[str, Any] | None:
    """Slice 3: the Direction checked against the approved facts now (``rc4_fact_gate.direction_facts``), or None with
    ``rc4_fact_gate_enabled`` off (the approval is then exactly as before). A gone Direction is left to the approval."""
    from app.config import get_settings

    if direction is None or not get_settings().rc4_fact_gate_enabled:
        return None
    from app.services import rc4_fact_gate as fact_gate

    try:
        reads = await fact_gate.check_reads(service, project_id, run_id)
        return fact_gate.direction_facts(direction, **reads, keyframe_fixes=get_settings().rc3_keyframe_fixes_enabled)
    except Exception:  # noqa: BLE001 - fail closed: the approval refuses an unchecked Direction
        logger.warning(f"[RC3-APPROVAL] the fact check of a direction in project {project_id} failed", exc_info=True)
        return {"failed": True}


async def _store_fact_check(service: Any, request: Any, direction: dict[str, Any] | None,
                            fact_check: dict[str, Any]) -> None:
    """Slice 3 (review H1): a refused approval stores the check that refused it (``factCheck`` and its ``FACT:``
    codes), so the page shows what blocks the Direction and the camera-side choice, also for a Direction made before
    the check existed. A failed write is logged; the refusal stands either way."""
    if direction is None:
        return
    from app.core import rc4_fact_gate as gate

    text, stands = direction.get("directionDigest"), gate.viewpoints_digest(direction)
    found = [*dfacts.codes(fact_check), *([dfacts.FAILED_CODE] if fact_check.get("failed") else [])]

    def decide(current: dict | None) -> dict | None:
        # Review N1: only onto the direction that was checked; its other check errors as they are at the write.
        if not current or current.get("directionDigest") != text or gate.viewpoints_digest(current) != stands:
            return None
        errors = [*(e for e in current.get("checkErrors") or [] if not str(e).startswith("FACT:")), *found]
        return {"factCheck": fact_check, "checkErrors": errors}

    try:
        await service.transact_direction(request.project_id, request.run_id, request.direction_id, decide)
    except Exception:  # noqa: BLE001 - the refusal is answered anyway
        logger.warning(f"[RC3-APPROVAL] the fact check of {request.direction_id} was not stored", exc_info=True)


@router.post("/direction")
async def approve_rc3_direction(request: Rc3DirectionApprovalRequest, user: AuthenticatedUser) -> dict:
    """Approve a direction."""
    await require_project_decider(request.project_id, user)
    service = get_rc3_run_service()
    approver = {"id": user.uid, "name": request.approver_name}
    run = await service.get_run(request.project_id, request.run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "The run is gone", "errors": []})
    try:
        current = await service.get_direction(request.project_id, request.run_id, request.direction_id)
    except Exception as error:  # noqa: BLE001 - S3-007 R-M1: the sheet check needs the direction; fail closed
        logger.warning(f"[RC3-APPROVAL] direction {request.direction_id} could not be read", exc_info=True)
        raise _refused(rc3_workflow.sheets_unreadable_refusal()) from error
    changed = await _changed_sheets_for_approval(service, request.project_id, current)
    if current is not None:
        # CC-3 (rc4_step3_staleness_enabled): a direction made before an approved Step 3 record changed is not approved.
        # Off: nothing is read.
        from app.services import rc4_step3_staleness

        stale = await rc4_step3_staleness.refusal(service, request.project_id, request.run_id, request.direction_id,
                                                  current)
        if stale is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                                detail={"code": rc4_step3_staleness.STEP3_CHANGED, "message": stale, "errors": []})
    try:  # one truth per shot (rc4_shot_agreement_enabled): checked as it is now, before it decides; off, nothing is read
        await rc4_shot_agreement.before_approval(service, request.project_id, request.run_id, request.direction_id, current, run)
    except Exception as error:  # noqa: BLE001 - fail closed, as the fact check
        logger.warning(f"[RC3-APPROVAL] the shots of direction {request.direction_id} could not be checked", exc_info=True)
        raise _refused(ApprovalRefusedError(rc4_shot_agreement.UNCHECKED, "The shots could not be checked, so the Direction was not "
                                            "approved. Try again.")) from error
    # Prompt optimization Slice 1 (rc4_shot_record_enabled): the shadow shot record made again if the Direction changed since;
    # it never refuses or holds the approval.
    await rc4_shot_record.before_approval(service, request.project_id, request.run_id, request.direction_id, current, run)
    # Slice 3 (rc4_fact_gate_enabled): then the Direction checked against the approved facts, fresh.
    fact_check = await _fact_check_for_approval(service, request.project_id, request.run_id, current)
    try:
        approval = await service.write_approval(
            service.direction_ref(request.project_id, request.run_id, request.direction_id),
            lambda doc: rc3_workflow.approve_direction(
                doc, request.direction_digest, approver, strict=True,
                script_current=rc3_script.direction_is_current(run, doc), reason=request.reason,
                changed_sheets=changed or [], sheets_unreadable=changed is None, fact_check=fact_check,
                staging_seen=request.staging_digest,
            ),
        )
    except ApprovalRefusedError as refused:
        if fact_check is not None and refused.code in (dfacts.REFUSED, rc3_workflow.FACTS_UNREADABLE):
            await _store_fact_check(service, request, current, fact_check)
        raise _refused(refused) from refused
    logger.info(f"[RC3-APPROVAL] direction {request.direction_id} approved by {user.uid}")
    # Shot record v2 (rc4_shot_record_v2_enabled): made again in the background once the approval is written, so a
    # refused approval starts nothing; never holds the answer. Off: nothing.
    rc4_shot_record_v2.refresh_later(service, request.project_id, request.run_id, request.direction_id, reason="approval")
    return {"approval": _json(approval)}


def _require_warn_gate() -> None:
    if not rc3_video._warn_gate():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={
            "code": "not_enabled", "message": "Frame approval with reasons is not enabled here", "errors": []})


def _shot_ids(storyboard: dict[str, Any]) -> list[str]:
    return [f.get("shot_id") for f in (storyboard.get("storyboard") or {}).get("frames") or []]


async def _storyboard_and_frames(service: Any, request: Rc3FrameReasonsRequest) -> tuple[dict, list[dict], frozenset]:
    """The storyboard, its frames, and the background images that failed on doubled items alone (D16)."""
    args = (request.project_id, request.run_id, request.direction_id, request.storyboard_id)
    storyboard = await service.get_storyboard(*args)
    if not storyboard:
        raise _refused(ApprovalRefusedError("not_found", "The storyboard is gone"))
    frames = await service.list_frames(*args)
    doubles_only = await rc3_places.doubles_only_images(service, request.project_id, frames)
    return storyboard, frames, doubles_only


@router.post("/frames/reasons")
async def read_rc3_frame_reasons(request: Rc3FrameReasonsRequest, user: AuthenticatedUser) -> dict:
    """#1120 D7: what keeps each shot's frame from the video plan, by the gate the video plan applies: the facts, then
    the review reasons the approval of the current picture does not acknowledge. Writes nothing; POST only so the page
    reuses the approvals proxy."""
    _require_warn_gate()
    await require_project_decider(request.project_id, user)
    storyboard, frames, doubles_only = await _storyboard_and_frames(get_rc3_run_service(), request)
    qa_expected = rc3_video._acceptance_gate()[1]
    by_shot = {f.get("shotId"): f for f in frames}
    out = []
    for shot_id in _shot_ids(storyboard):
        frame = by_shot.get(shot_id) or {}
        acceptance, reasons = rc3_video.keyframe_blockers(frame, qa_expected, doubles_only=doubles_only)
        approval = rc3_video.current_approval(frame) or {}
        out.append({"shotId": shot_id, "imageKey": frame.get("imageKey"), "status": acceptance["status"],
                    "reasons": reasons, "acknowledged": approval.get("acknowledgedReasons") or []})
    return {"frames": out}


@router.post("/frames")
async def approve_rc3_frames(request: Rc3FrameApprovalRequest, user: AuthenticatedUser) -> dict:
    """#1120 D4: approve frames, recording the review reasons the director saw and accepted. All or none. A frame whose
    reasons are not the ones ``seen`` (a check finished after the page read them) answers 409 ``reasons_changed`` with
    the reasons now, and nothing is written."""
    _require_warn_gate()
    await require_project_decider(request.project_id, user)
    shot_ids = [f.shot_id for f in request.frames]
    if len(set(shot_ids)) != len(shot_ids):
        raise _refused(ApprovalRefusedError("approval_refused", "A shot is listed twice"))
    service = get_rc3_run_service()
    _, _, doubles_only = await _storyboard_and_frames(service, request)  # before the transaction (the cache only grows)
    direction = await service.get_direction(request.project_id, request.run_id, request.direction_id)
    if not direction:
        raise _refused(ApprovalRefusedError("not_found", "The direction is gone"))
    sources = await firestore_service.live_asset_sources(service, request.project_id, direction)
    staged = rc4_staging_versions.staged(direction)
    qa_expected = rc3_video._acceptance_gate()[1]
    changed: list[dict[str, Any]] = []  # rewritten by every attempt of the transaction

    def decide(storyboard: dict[str, Any], frames: dict[str, dict | None]) -> dict[str, dict]:
        changed.clear()
        approvals: dict[str, dict] = {}
        for asked in request.frames:
            frame = frames.get(asked.shot_id)
            if frame is None or asked.shot_id not in _shot_ids(storyboard):
                raise ApprovalRefusedError("not_found", f"Shot {asked.shot_id} has no frame")
            if frame.get("imageKey") != asked.image_key or not rc3_video.frame_image_current(
                    frame, storyboard, sources, staged=staged):
                raise ApprovalRefusedError(
                    "approval_refused", f"The picture of {asked.shot_id} changed. Look at it again.")
            acceptance, reasons = rc3_video.keyframe_blockers(frame, qa_expected, doubles_only=doubles_only)
            if acceptance["status"] == rc3_keyframe_acceptance.FAILED:
                raise ApprovalRefusedError("approval_refused", f"{asked.shot_id} has no usable picture. Draw it again.")
            if set(asked.seen) != {r["code"] for r in reasons}:
                changed.append({"shotId": asked.shot_id, "reasons": reasons})
                continue
            # Every review reason of this picture, so what an earlier approval of it accepted is kept.
            accepted = rc3_keyframe_acceptance.to_review(acceptance, None, warn=True)
            approvals[asked.shot_id] = {
                "imageKey": asked.image_key,
                "storyboardDigest": storyboard.get("storyboardDigest"),
                "approvedBy": {"id": user.uid, "name": request.approver_name},
                "via": "server",
                "reasonsAtApproval": accepted,
                "acknowledgedReasons": list(dict.fromkeys(r["code"] for r in accepted)),
            }
        if changed:
            raise ApprovalRefusedError("reasons_changed", "The check found something new. Look again.")
        return approvals

    try:
        approvals = await service.approve_frames(
            request.project_id, request.run_id, request.direction_id, request.storyboard_id, shot_ids, decide)
    except ApprovalRefusedError as refused:
        answer = _refused(refused)
        if refused.code == "reasons_changed":
            answer.detail["frames"] = changed
        raise answer from refused
    for shot_id, approval in approvals.items():
        if approval["acknowledgedReasons"]:
            logger.info(f"[RC3-FRAME-ACK] {request.project_id} {shot_id} {approval['acknowledgedReasons']}")
    return {"frames": [{"shotId": s, "acknowledgedReasons": a["acknowledgedReasons"]} for s, a in approvals.items()]}


def _id_converter() -> Any:
    """The glossary service, looked up when a reader reaches it (a failure to reach it is a failed read)."""
    from app.services.firestore import get_id_converter_service

    return get_id_converter_service()


async def _may_change_state(request: Rc3StateReviewAnswerRequest, service: Any) -> bool:
    """D2, with P4-E E3b (PE-7, B-1, B-2): whether the answer may change the state, so its derived inputs are read. An
    accept and a change of mind may. So may any answer on a direction whose enforcement snapshot puts a rule at S1: the
    direction is read once, before the transaction, to see (the job writes the snapshot once; the transaction checks the
    direction as it is). A failed read counts as yes: reading the inputs is harmless, and the transaction decides."""
    if request.answer == rc3_state_review.ACCEPT or request.supersedes is not None:
        return True
    try:
        doc = await service.get_direction(request.project_id, request.run_id, request.direction_id)
    except Exception:  # noqa: BLE001 - the transaction reads the direction again and decides
        logger.warning(f"[RC3-APPROVAL] could not read direction {request.direction_id} before its answer",
                       exc_info=True)
        return True
    return rc3_state_review.demotion_active(doc)


def _actor(user: Any) -> dict[str, str]:
    """RC4 SA-P4 N2-3 (Q6-b): who decides a ledger fact, from the authenticated principal only, as the ledger route's
    ``_actor`` (D-3c-1): its UID, and its name, else its email, else its UID. Never a field of the request."""
    return {"uid": user.uid, "name": getattr(user, "name", None) or getattr(user, "email", None) or user.uid}


def _ledger_refused(refused: rc3_ledger.LedgerFactRefused) -> HTTPException:
    """N2-3: a guarded ledger refusal as the route answers it: its own status, code and message, and its whole detail,
    made JSON-safe (as the ledger route answers it, D-3c-3)."""
    return HTTPException(status_code=refused.status, detail=jsonable_encoder(
        {"code": refused.code, "message": refused.message, **refused.detail}))


async def _ledger_path(request: Rc3StateReviewAnswerRequest, service: Any) -> bool:
    """RC4 SA-P4 N2-3: whether the answer takes the guarded ledger path (``rc3_state_review.ledger_operation``): an
    accept of a staged new permanent condition, or an answer that supersedes an accept made through a ledger fact. The
    direction, and the answer ``supersedes`` names, are read once before the transaction to choose; the transaction
    decides again on what it reads and refuses a disagreement (409 ``answer_changed``). A failed read chooses the plain
    path, which refuses an answer that needs the ledger in the same way."""
    if request.answer != rc3_state_review.ACCEPT and request.supersedes is None:
        return False
    try:
        doc = await service.get_direction(request.project_id, request.run_id, request.direction_id)
        superseded = None
        if request.supersedes is not None and request.supersedes and "/" not in request.supersedes:
            ref = service.direction_ref(request.project_id, request.run_id, request.direction_id)
            snapshot = await ref.collection("stateAnswers").document(request.supersedes).get()
            superseded = snapshot.to_dict() if snapshot.exists else None
    except Exception:  # noqa: BLE001 - the transaction reads them again and decides
        logger.warning(f"[RC3-APPROVAL] could not read direction {request.direction_id} before its answer",
                       exc_info=True)
        return False
    return rc3_state_review.ledger_operation(doc or {}, scene_id=request.scene_id, item_id=request.item_id,
                                             answer=request.answer, superseded=superseded)


@router.post("/direction/state-review")
async def answer_rc3_state_review(request: Rc3StateReviewAnswerRequest, user: AuthenticatedUser) -> dict:
    """RC4 SA-P4 P4-D-3 (OD-2; owner decisions D-1 to D-10): the project's owner answers one review item of a v4
    direction. ``keep_inherited`` closes it; ``restage`` records the intent and leaves it open for a re-run. The answer
    is an immutable record; the scene is re-evaluated with the whole chain, and ``checkErrors`` and the summary are
    recomputed, in one transaction. Sandbox only: it exists only where the v4 path is on.

    RC4 SA-P4 P4-D-4d (owner decisions AS-1 to AS-19, D1 to D4): ``accept_staged``. When the answer accepts a staged
    value or supersedes an answer (a change of mind), and the v2 readers are on in this process, the inputs of the
    direction's derived fields are read once before the transaction (``read_for_answer``, AS-15); inside it they are
    fingerprinted with the transaction's own run and direction and handed to ``answer_item`` (``derivation_for``),
    which takes the full path only for an accept or a change of mind about one. Without them an accept stays 422
    ``answer_not_supported``. Every response adds ``changedScenes``, ``newItems`` and ``staleAnswers``
    (``answer_report``, AS-9).

    P4-E E3b (PE-7, B-1, B-2): on a direction whose enforcement snapshot puts a rule at S1, every answer reads the inputs
    and takes the full path (``_may_change_state``).

    RC4 SA-P4 N2-3 (M94; Q6-a to Q6-g, G2): an accept of a staged new permanent condition, or an answer that supersedes
    an accept made through a ledger fact (``_ledger_path``), takes the guarded ledger path: one transaction writes the
    answer, the direction, the owner-origin ledger fact (or retires the withdrawn one) and the series' condition guard
    (``answer_state_review_with_ledger``), with the fact built on the server from the item (``rc3_ledger.
    answer_ledger_fact``) and decided by the authenticated owner (``_actor``). The request carries no ledger field.
    Every other answer takes the plain transaction, unchanged. A guarded ledger refusal keeps its own status and code."""
    if not get_settings().rc3_constrained_staging_v4_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "State review is not enabled here", "errors": []})
    await require_project_owner(request.project_id, user)
    # Phase 0 P0-4g (P4g-R-SW-1): the answer reads the project's series records and writes its guard; owning the project
    # is not owning the series it points at.
    await require_series_of_project_access(request.project_id, user)
    service = get_rc3_run_service()
    at = datetime.now(UTC).isoformat()
    ids = {"projectId": request.project_id, "runId": request.run_id, "directionId": request.direction_id}
    settings = get_settings()
    flags = rc3_derived.flags_from(settings)
    fresh = None
    if settings.rc3_state_v2_readers_enabled and await _may_change_state(request, service):
        # D2: only an answer that may change the state reads the inputs; a D-3 answer makes no read of its own.
        fresh = await rc3_derived_inputs.read_for_answer(get_rc3_run_service, _id_converter, request.project_id,
                                                         request.run_id, flags)
    report: dict[str, Any] = {}  # this request's own, rewritten by every attempt of the transaction
    guarded = await _ledger_path(request, service)  # N2-3: chosen before the transaction, decided again inside it
    actor = _actor(user)

    def fact(item: dict[str, Any], answer_id: str) -> dict[str, Any]:
        return rc3_ledger.answer_ledger_fact(item, answer_id, project_id=request.project_id, run_id=request.run_id,
                                             direction_id=request.direction_id, actor=actor)

    def decide(doc: dict[str, Any], run: dict[str, Any], answers: list[dict[str, Any]], replaced: bool):
        derived = None if fresh is None else rc3_state_review.Derivation(
            *rc3_derived_inputs.derivation_for(fresh, run=run, doc=doc, flags=flags))
        ledger = rc3_state_review.LedgerAnswer(fact=fact if guarded else None)
        answer, fields = rc3_state_review.answer_item(
            doc, scene_id=request.scene_id, item_id=request.item_id, answer=request.answer, reason=request.reason,
            supersedes=request.supersedes, direction_digest=request.direction_digest,
            beats=rc3_state_review.script_beats(run.get("script")),
            script_current=rc3_script.direction_is_current(run, doc), replaced=replaced, stored_answers=answers,
            by={"uid": user.uid, "role": "owner"}, at=at, ids=ids, derived=derived, ledger=ledger)
        # Stage 2F: the answered scenes' new versions and the record that goes with them (off, and none kept: as they are).
        fields = rc4_staging_versions.versioned(doc, fields, at=at, reason="state_review", answerId=answer["answerId"])
        report.clear()
        report.update(rc3_state_review.answer_report(doc, fields))
        return (answer, fields, ledger) if guarded else (answer, fields)

    try:
        if guarded:
            answer, fields = await service.answer_state_review_with_ledger(
                request.project_id, request.run_id, request.direction_id, decide, actor)
        else:
            answer, fields = await service.answer_state_review(
                request.project_id, request.run_id, request.direction_id, decide)
    except rc3_ledger.LedgerFactRefused as refused:
        raise _ledger_refused(refused) from refused
    except rc3_state_review.StateReviewRefusedError as refused:
        if refused.code == "derived_mismatch":
            # AS-13: the stored derived fields are not what their own inputs give (code or inputs drifted).
            logger.error(f"[RC3-APPROVAL] state review of direction {request.direction_id} refused: {refused}")
        raise HTTPException(status_code=refused.status, detail=refused.detail()) from refused
    except rc3_state_review.StateMismatchError as mismatch:
        logger.error(f"[RC3-APPROVAL] state review of direction {request.direction_id} refused: {mismatch}")
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail={"code": "state_mismatch", "message": str(mismatch), "errors": []}) from mismatch
    record = fields["sceneGraphs"][request.scene_id]
    item = next(i for i in record["stateValidation"]["reviewItems"] if i.get("id") == request.item_id)
    logger.info(f"[RC3-APPROVAL] {request.answer} on {request.scene_id}/{request.item_id} of direction "
                f"{request.direction_id} by {user.uid}")
    return {"answer": answer, "item": item, "sceneStatus": record["stateValidation"]["status"],
            "checkErrors": fields["checkErrors"], "stateValidationSummary": fields["stateValidationSummary"],
            **report}


def _position_review_on() -> None:
    if not rc4_position_review.on():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "The position review is not enabled here", "errors": []})


async def _direction_and_run(service: Any, request: Rc4PositionReviewRequest) -> tuple[dict, dict]:
    run = await service.get_run(request.project_id, request.run_id)
    doc = await service.get_direction(request.project_id, request.run_id, request.direction_id) if run else None
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "The Direction is gone", "errors": []})
    return doc, run


@router.post("/direction/position-review")
async def read_rc4_position_review(request: Rc4PositionReviewRequest, user: AuthenticatedUser) -> dict:
    """Stage 4A: where Direction and the staging place people and doors differently, with the answers so far. Reads only."""
    _position_review_on()
    await require_project_access(request.project_id, user)
    service = get_rc3_run_service()
    doc, run = await _direction_and_run(service, request)
    return await _reviewed(service, request, doc, run)


async def _reviewed(service: Any, request: Rc4PositionReviewRequest, doc: dict[str, Any], run: dict[str, Any]) -> dict:
    """The review, and with stage 4B on what of it waits for its scene to be staged again and how the latest one stands."""
    review = rc4_position_review.review(doc, run)
    if rc4_scene_restage_core.on():
        review["restage"] = await rc4_scene_restage.view(service, _restage_ids(request), doc, run)
    return rc4_position_review.in_short(review, doc)


@router.post("/direction/position-review/decision")
async def decide_rc4_position(request: Rc4PositionDecisionRequest, user: AuthenticatedUser) -> dict:
    """Stage 4A: the answer to one question, kept for good. It corrects nothing and calls no model. Whoever may approve the
    Direction may answer. Returns the review as it is after it."""
    _position_review_on()
    await require_project_decider(request.project_id, user)
    service = get_rc3_run_service()
    _, run = await _direction_and_run(service, request)
    decision_id, at = uuid.uuid4().hex, datetime.now(UTC).isoformat()
    after: dict[str, Any] = {}

    def decide(doc: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        decision, fields = rc4_position_review.decided(
            doc, run=run, item=request.question_id, basis=request.basis, direction_digest=request.direction_digest,
            choice=request.choice, value=request.value, words=request.words, target=request.target,
            supersedes=request.supersedes, decision_id=decision_id, by={"uid": user.uid}, at=at)
        after.clear()
        after.update({**doc, **fields})
        return decision, fields

    try:
        await service.decide_position(request.project_id, request.run_id, request.direction_id, decide)
    except rc4_position_review.PositionDecisionError as refused:
        raise HTTPException(status_code=refused.status, detail=refused.detail()) from refused
    logger.info(f"[RC3-APPROVAL] {request.choice} on position question {request.question_id} of direction "
                f"{request.direction_id} by {user.uid}")
    return await _reviewed(service, request, after, run)


def _restage_ids(request: Rc4PositionReviewRequest) -> tuple[str, str, str]:
    return request.project_id, request.run_id, request.direction_id


async def _may_restage(request: Rc4PositionReviewRequest, user: AuthenticatedUser) -> None:
    """Stage 4B: whoever may answer the questions, with the series its staging reads."""
    if not rc4_scene_restage_core.on():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "Staging one scene again is not enabled here", "errors": []})
    await require_project_decider(request.project_id, user)
    await require_series_of_project_access(request.project_id, user)


@router.post("/direction/scene-restaging/preview")
async def preview_rc4_scene_restage(request: Rc4SceneRestageRequest, user: AuthenticatedUser) -> dict:
    """Stage 4B: what staging this scene again would change and cost at most. Free, writes nothing; what could never be approved is
    refused here."""
    await _may_restage(request, user)
    try:
        return await rc4_scene_restage.preview(get_rc3_run_service(), _restage_ids(request), request.scene_id, request.part)
    except rc4_scene_restage_core.SceneRestageError as refused:
        raise HTTPException(status_code=refused.status, detail=refused.detail()) from refused


@router.post("/direction/scene-restaging/start")
async def start_rc4_scene_restage(request: Rc4SceneRestageStartRequest, user: AuthenticatedUser) -> dict:
    """Stage 4B: stage one scene again. PAID, one call at most: the page asked for a yes to ``max_usd`` before it sent this. Returns the
    review as it is after it."""
    await _may_restage(request, user)
    service, ids = get_rc3_run_service(), _restage_ids(request)
    await enforce_spend(user.uid, rc4_scene_restage_core.SPEND, {"usd": request.max_usd})
    try:
        attempt = await rc4_scene_restage.start(service, ids, request.scene_id, user.uid, request.basis, request.max_usd, request.part)
    except rc4_scene_restage_core.SceneRestageError as refused:
        raise HTTPException(status_code=refused.status, detail=refused.detail()) from refused
    try:
        await process_rc4_scene_restage.kiq(*ids, attempt["id"], user.uid)
    except Exception as err:
        # The queue may have taken it although its answer was lost: once a worker has it, it runs and is told as running.
        if await rc4_scene_restage.finish(service, ids, attempt["id"], rc4_scene_restage_core.FAILED, "queue_failed", untaken=True):
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail={
                "code": "queue_failed", "message": "It could not be started. Nothing was charged.", "errors": []}) from err
        logger.warning("[RC4-RESTAGE] %s was taken although the queue answered with an error", attempt["id"], exc_info=True)
    logger.info(f"[RC3-APPROVAL] scene {request.scene_id} of direction {request.direction_id}: {request.part} is made again ({attempt['id']}) by {user.uid}")
    return await _reviewed(service, request, *await _direction_and_run(service, request))


@router.post("/direction/scene-restaging/decision")
async def decide_rc4_scene_restage(request: Rc4SceneRestageDecisionRequest, user: AuthenticatedUser) -> dict:
    """Stage 4B: approve a scene that was staged again, put it away, or undo an approved one. Calls no model. Returns the review as it
    is after it."""
    await _may_restage(request, user)
    service = get_rc3_run_service()
    try:
        await rc4_scene_restage.settle(service, _restage_ids(request), request.restaging_id, request.action, user.uid)
    except rc4_scene_restage_core.SceneRestageError as refused:
        raise HTTPException(status_code=refused.status, detail=refused.detail()) from refused
    logger.info(f"[RC3-APPROVAL] {request.action} of scene restaging {request.restaging_id} of direction {request.direction_id} by {user.uid}")
    return await _reviewed(service, request, *await _direction_and_run(service, request))


def _state_review_config(settings: Any) -> dict[str, Any]:
    """RC4 E4a (owner decision U-E4-3 (d), 2026-11-18): what the page needs to offer review answers: whether the answer
    route is on here (the v4 path), whether ``accept_staged`` can be taken (the v2 readers), and the rules an owner can
    never accept (``rc3_state_v2.NOT_ACCEPTABLE``, OD-1/M97), served from the engine so the page copies no list. The
    list is read through ``rc3_state_review.not_acceptable`` (D-12: the review module is the only way to the engine),
    and only when the route is on, so the engine never loads while it is off."""
    enabled = bool(settings.rc3_constrained_staging_v4_enabled)
    not_acceptable: list[str] = []
    if enabled:
        not_acceptable = rc3_state_review.not_acceptable()
    return {"enabled": enabled, "accept": enabled and bool(settings.rc3_state_v2_readers_enabled),
            "notAcceptable": not_acceptable}


def _age_variants_page_on(settings: Any) -> bool:
    """CC-12: the identity list's rule (``rc4_age_variants.page_on``), read where the config is answered."""
    from app.services import rc4_age_variants

    return rc4_age_variants.page_on(settings)


def _step3_effects(settings: Any) -> dict[str, bool]:
    """CC-14: the character-identity switches that are on (``True`` only; none is listed while off), with the Step 3
    records page on (the foundation and records switches); ``{}`` otherwise. Each is reported as it runs: the page says
    what an approval in Step 3 changes later, never what a switch would do if another were on."""
    if not (settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled):
        return {}
    switches = {
        "staleness": "rc4_step3_staleness_enabled",  # CC-3: later steps refuse a Direction made before a re-approval
        "voices": "rc4_record_voices_enabled",  # CC-7: the approved gender and life stage choose the voice
        "videoPlanLook": "rc4_video_plan_look_enabled",  # CC-6: the video plan describes people by their approved look
        "labels": "rc4_record_names_enabled",  # CC-11: an age word in the picture labels of one person at two ages
        "castIntegrity": "rc4_cast_integrity_enabled",  # CC-8: only the people placed in a shot are drawn in it
    }
    on = {name: True for name, switch in switches.items() if getattr(settings, switch) is True}
    # Review M-3: CC-8 leaves people out of a shot only with the shot spec on (``rc3_frame_generation``); without it the
    # page would say what does not happen.
    if settings.rc3_shot_spec_enabled is not True:
        return {name: True for name in on if name != "castIntegrity"}
    return on


@router.get("/config")
async def rc3_config(user: AuthenticatedUser, project_id: str | None = None) -> dict:
    """Audit P0.3 (UX-07): what this deployment runs, so the page reads one server-side switch
    instead of mirroring each one in a NEXT_PUBLIC flag. ``project_id``: the room page is on only for the projects it is
    opened for, so the place tools stay where it is not (2026-12-19); without it, the switch alone, as before."""
    settings = get_settings()
    return {
        "qualityProfile": settings.rc3_quality_profile,
        "reviewOverride": settings.rc3_review_override_enabled,
        # Always on since intent/1080-rc3-switches-are-too-many-to-set; still sent so an older page reads the same value.
        "workflowContract": True,
        "exportContract": settings.rc3_export_contract_enabled,
        "providerReadiness": settings.rc3_provider_readiness_enabled,
        "fidelityContract": settings.rc3_fidelity_contract_enabled,
        "shotSpec": settings.rc3_shot_spec_enabled,
        "identityAssets": settings.rc3_identity_assets_enabled,
        # Step 3 M0 (S3-001): the foundation switch, and S3-004 b only together with it.
        "step3Foundation": settings.rc3_step3_foundation_enabled,
        "step3SheetPromptGuard": settings.rc3_step3_foundation_enabled and settings.rc3_step3_sheet_prompt_guard_enabled,
        # S3-007 SW-1 (O-10): sheet image pinning is enforced only with the foundation switch on too.
        "step3SheetPin": settings.rc3_step3_foundation_enabled and settings.rc3_step3_sheet_pin_enforcement_enabled,
        # Stream G wave 1 (M1-9, S3-201): the character page on the Step 3 records, only with the foundation switch on too.
        "step3Records": settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled,
        # E-04c (E04B-D3): the Step 3 planning switch, so the page marks a direction started past the character
        # check and a storyboard whose characters changed since its direction. Sent only while on: off, the answer is
        # as before.
        **({"step3Planning": True} if settings.rc3_step3_planning_enabled else {}),
        # Merge of integration/rc4-redesign (owner decision 2026-11-24): sandbox's #1027 per-shot currency, off.
        "perShotCurrency": settings.rc3_per_shot_currency_enabled,
        "placeSets": settings.rc3_place_sets_enabled,
        # S3-302 (B-03): the room page in place of the three room panels.
        "roomRecords": settings.rc4_room_records_enabled and (project_id is None or rc3_approved_rooms.opted_in(project_id)),
        # The place plan's card in Step 3 (2026-12-19). Sent only while on.
        **({"placePlan": True} if settings.rc3_place_plan_enabled else {}),
        # #1186: a project may turn on "use a finished video" (``videoStoryboard`` on the project). Sent only while on.
        **({"videoStoryboard": True} if settings.rc3_video_storyboard_enabled else {}),
        # C-12 (S3-202): character sheets drawn from approved Step 3 records, only with the records switch and the
        # foundation switch on too (the route it reads asks the opt-in list and the person as well).
        "sheetFromRecord": (settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled
                            and settings.rc4_sheet_from_record_enabled),
        # CC-1: the owner's picture pins on the character page, only with the records switch, the foundation switch and
        # the fact gate (review L-3: without the gate no shot waits for a pin, so the page would say what is not so) or
        # the people-only check (G1a), which holds a shot drawn from another picture than the pinned one.
        **({"picturePins": True} if (settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled
                                     and settings.rc4_picture_pins_enabled
                                     and (settings.rc4_fact_gate_enabled or settings.rc4_cast_gate_enabled))
           else {}),
        # CC-2: the owner's crops of a pinned picture, only where the pins show and the identity crops are used.
        **({"approvedCrops": True} if (settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled
                                       and settings.rc4_picture_pins_enabled and settings.rc4_fact_gate_enabled
                                       and settings.rc4_approved_crops_enabled
                                       and settings.rc3_identity_assets_enabled)
           else {}),
        # CC-14: which of the other character-identity switches run, so the Step 3 page says in plain words what an
        # approval there changes later. Only where the Step 3 records page shows, and only the switches that are on; sent
        # only while one is: off, the answer is as before.
        **({"step3Effects": effects} if (effects := _step3_effects(settings)) else {}),
        # CC-5 (D-CC-1): the owner may add outfits to an age on the Step 3 page, and approval asks for the fields a drawing
        # needs. Only where the Step 3 records page shows; sent only while on: off, the answer is as before.
        **({"outfitStates": True} if (settings.rc3_step3_foundation_enabled and settings.rc3_step3_records_enabled
                                      and settings.rc4_step3_outfit_states_enabled) else {}),
        # CC-12 (D-CC-2): a variant's sheet is anchored on its record's base, read with the page's run; only where the
        # Step 3 records can be read (the package); sent only while on, by the identity list's own rule (review L-3).
        **({"ageVariants": True} if _age_variants_page_on(settings) else {}),
        # Slice 4: the render contract (05 rewritten from the Direction), only with the fact gate; sent only while on.
        **({"renderContract": True} if settings.rc4_fact_gate_enabled and settings.rc4_render_contract_enabled
           else {}),
        # Slice 6: fact synchronisation (what was made from an older approved version), only with the fact gate; sent
        # only while on.
        **({"factSync": True} if settings.rc4_fact_gate_enabled and settings.rc4_fact_sync_enabled else {}),
        # Step 6 story audit, part 3: the music follows the story's tension; sent only while on.
        **({"storyMusic": True} if settings.rc4_story_music_enabled else {}),
        # Part 4: a finished cut can be shown to a first viewer; sent only while on.
        **({"firstViewer": True} if settings.rc4_first_viewer_enabled else {}),
        # The Final cut export only merges clips while neither ElevenLabs layer can run (the gates of ``process_rc3_cut``),
        # so the page does not ask about money. Sent only while free: a page that does not hear it asks.
        **({"exportFree": True} if not (settings.rc3_scene_graph_enabled and (
            settings.rc3_sound_bed_enabled or settings.rc3_vocal_layer_enabled)) else {}),
        "durationPlanner": settings.rc3_duration_planner_enabled,
        "voiceIdentity": settings.rc3_voice_bible_enabled and settings.rc3_voice_identity_enabled,
        # VS-8: one Voice Bible profile per life stage.
        "voiceStages": settings.rc3_voice_bible_enabled and settings.rc3_voice_stages_enabled,
        "progress": settings.rc3_progress_enabled,
        "seriesAssets": settings.rc3_series_assets_enabled,
        # #1071: a sheet redraw after a text change edits the current picture.
        "sheetEditRedraw": True,
        "voiceDelivery": settings.rc3_voice_delivery_enabled,
        "stateReview": _state_review_config(settings),
        # Stage 4A: Step 4 asks about the positions Direction and the staging tell differently. Sent only while on.
        **({"positionReview": True} if rc4_position_review.on(settings) else {}),
        # Stage 4B: a scene can be staged again with what was decided; sent only while on.
        **({"sceneRestage": True} if rc4_scene_restage_core.on(settings) else {}),
        **({"directionRewrite": True} if rc4_direction_rewrite_core.on(settings) else {}),
        **({"sceneSplit": True} if rc4_scene_split_core.on(settings) else {}),
        # Stage 6: a clip waits for its own picture, not for every one, and is told by the approved positions; sent only while on.
        **({"clipFromApproved": True} if rc4_approved_clip.enabled(settings) else {}),
        # #1059: the advisory meaning review beside the script approval.
        "semanticReview": True,
        # #1072: the script editor offers correction-category chips.
        "correctionSignals": True,
        # R-1: the storyboard offers "redraw from here, in order" only where frames are drawn in order.
        "sequentialKeyframes": settings.rc3_sequential_keyframes_enabled,
        # R-2: a redraw is sent its neighbours, so the page holds a redraw while a neighbour is being drawn.
        "neighbourRedraw": settings.rc3_neighbour_redraw_enabled,
        # What one storyboard's text is estimated at, so the page says it before the person starts it (it draws nothing).
        "storyboardUsd": JOB_ESTIMATE_USD["rc3_storyboard"],
        # What one keyframe is estimated at: a redraw button says how many it draws and for how much.
        "frameUsd": picture_price.frame_usd(),
        "imageModels": picture_price.page_models(),
        # Owner decision R3: what Make again and Re-voice may cost, from the rates the server books and reserves.
        "clipCost": clip_cost(settings),
        # #1120: with the CD-109 gate on, a judgement is a review reason the director accepts, not a block. Sent only
        # while on: off, the answer is as before.
        **({"keyframeWarn": True} if rc3_video._warn_gate() else {}),
        # #1121: a background's English copy is a set-only rewrite, not a literal translation of its story text.
        "backgroundSetText": settings.rc3_background_set_text_enabled,
    }


def clip_cost(settings: Any) -> dict[str, Any]:
    """Owner decision R3 (2026-11-18): the rates the page estimates a clip action with.

    ``usdPerSec`` is the per-second rate the budget reserves for a Seedance render. A shot with a lip-synced line
    takes up to ``dialogueRenders`` renders (the first, the regenerations, and the closed-mouth render when that
    fallback is on). Voice is ``ttsUsdPerChar`` per character of a new take and ``sttUsdPerHour`` for the checks."""
    renders = 1 + settings.lipsync_max_regenerations
    if settings.rc3_closed_mouth_fallback_enabled:
        renders += 1
    return {
        "usdPerSec": settings.rc3_clip_reserve_usd_per_sec,
        "dialogueRenders": renders,
        "ttsUsdPerChar": settings.elevenlabs_cost_per_char,
        "sttUsdPerHour": settings.elevenlabs_stt_usd_per_hour,
    }


# --- RC4 E4c: the continuity rules, read only (owner decisions U-E4c-1 to U-E4c-7, 2026-11-18) ------------------------

CONTINUITY_HISTORY_LIMIT = 20
_AGGREGATE_VIEW = ("labelled", "falseAlarms", "rate", "readyFor", "sources", "countFrom")


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def continuity_rules_view(record: Any, aggregates: Mapping[str, Any], history: list[Any]) -> dict[str, Any]:
    """RC4 E4c: what the admin's "Continuity rules" tab shows, from the stored enforcement record, the stored per-rule
    aggregates and the record's history. Read only: nothing is written, and a record that cannot be read in full is
    reported ``invalid`` and never passed through or repaired (every rule then shows at S2, as a direction job treats it,
    PE-10). Only the demotable rules are listed, each with its stage; the rules that always need an answer are listed
    by ID. No label, operator name, digest or project ID is returned."""
    status_, revision, updated, stages, entries = "missing", None, None, {}, {}
    if record is not None:
        try:
            stages = cal.validate_record(record)
            status_, revision, updated, entries = "ok", record["revision"], record["updatedAt"], record["rules"]
        except cal.EnforcementError:
            status_ = "invalid"
            stored = record.get("revision") if isinstance(record, Mapping) else None
            revision = stored if isinstance(stored, int) and not isinstance(stored, bool) else None
    rules = []
    for rule in sorted(cal.DEMOTABLE):
        entry = entries.get(rule) if isinstance(entries.get(rule), Mapping) else {}
        aggregate = aggregates.get(rule)
        rules.append({
            "ruleId": rule, "stage": stages.get(rule, cal.S2),
            "since": _text(entry.get("since")), "reason": _text(entry.get("reason")),
            "countFrom": _text(entry.get("countFrom")),
            "aggregate": {k: aggregate.get(k) for k in _AGGREGATE_VIEW} if isinstance(aggregate, Mapping) else None,
        })
    entries_out = []
    for entry in history[:CONTINUITY_HISTORY_LIMIT]:
        if not isinstance(entry, Mapping):
            continue
        by = entry.get("by") if isinstance(entry.get("by"), Mapping) else {}
        changes = [{"rule": _text(c.get("rule")), "from": _text(c.get("from")), "to": _text(c.get("to"))}
                   for c in entry.get("changes") or [] if isinstance(c, Mapping)]
        revision_ = entry.get("revision")
        entries_out.append({"revision": revision_ if isinstance(revision_, int) and not isinstance(revision_, bool) else None,
                            "at": _text(entry.get("at")), "command": _text(entry.get("command")),
                            "by": {"uid": _text(by.get("uid"))}, "changes": changes})
    return {"record": {"status": status_, "revision": revision, "updatedAt": _text(updated)},
            "threshold": {"rate": float(cal.THRESHOLD), "strictlyAbove": True, "minLabels": cal.MIN_LABELS},
            "rules": rules, "alwaysGating": sorted(cal.NEVER_DEMOTED),
            "lastChange": entries_out[0]["at"] if entries_out else None, "history": entries_out}


@router.get("/continuity-rules")
async def rc3_continuity_rules(user: AuthenticatedUser) -> dict:
    """RC4 E4c (U-E4c-1, U-E4c-3, U-E4c-6): the continuity rules' stages and calibration, for admins, read only. It
    exists only where the v4 path is on (404 ``not_found`` otherwise, and the tab hides). The calibration script stays
    the only writer."""
    if (getattr(user, "role", None) or "") != "admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail={"code": "forbidden", "message": "Only an admin can see the continuity rules"})
    if not get_settings().rc3_constrained_staging_v4_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "Continuity rules are not enabled here",
                                    "errors": []})
    service = get_rc3_run_service()
    record = await service.get_continuity_enforcement()
    aggregates = await service.list_continuity_aggregates()
    history = await service.list_continuity_history(CONTINUITY_HISTORY_LIMIT)
    return continuity_rules_view(record, aggregates, history)



# --- #1105: the final approval of a story part -----------------------------------------------------------------------


def _cut_is_deliverable(cut: dict[str, Any]) -> bool:
    """Spec fact 3: with a manifest, the export check's rule; without one, a completed cut with no error."""
    if cut.get("status") != "completed" or not cut.get("videoUrl"):
        return False
    manifest = cut.get("manifest")
    if manifest:
        return rc3_export_check.is_deliverable(manifest)
    return not cut.get("error")


def _not_found(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"code": "not_found", "message": message, "errors": []})


async def _part_sources(runs: Any, project_id: str, heads: dict[int, dict | None], own: int, own_current: bool) -> dict[int, bool]:
    """D12: per part, whether the run of its current approval still matches the story (read before the transaction)."""
    result: dict[int, bool] = {own: own_current}
    for index, head in heads.items():
        current = (head or {}).get("current")
        if index == own or not current:
            continue
        run = await runs.get_run(project_id, (current.get("cut") or {}).get("runId") or "")
        result[index] = bool(run) and await rc3_final_approval_inputs.source_current(project_id, run) != sv.OUTDATED
    return result


@router.post("/final")
async def approve_rc3_final(request: Rc3FinalApprovalRequest, user: AuthenticatedUser) -> dict:
    """Approve a finished cut as its part's final video (spec §6, checks in order, the first failure answers).

    The chain is read once (``rc3_final_approval_inputs.read_chain``), so a sheet read that fails answers 503 before the
    chain checks below, which a script that is not approved would otherwise answer first."""
    await require_project_access(request.project_id, user)
    await require_project_decider(request.project_id, user)
    job = await get_job_queue_service().get_job(request.cut_job_id)
    if not job:
        raise _not_found(f"Job {request.cut_job_id} not found")
    if job.type != JobType.RC3_CUT or job.project_id != request.project_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invalid_request", "message": f"Job {request.cut_job_id} is not a cut of this project", "errors": []},
        )
    runs = get_rc3_run_service()
    ids = (request.project_id, job.rc3_run_id or "", job.rc3_direction_id or "", job.rc3_storyboard_id or "",
           job.rc3_plan_id or "")
    try:
        cut = await runs.get_cut(*ids, request.cut_job_id) or {}
        if not _cut_is_deliverable(cut):
            raise ApprovalRefusedError("cut_not_deliverable", "This cut is not finished or did not pass the export check")
        used = {c.get("shot_id"): c.get("video_key") for c in job.rc3_cut_clips or [] if c.get("shot_id") and c.get("video_key")}
        if not used:
            raise ApprovalRefusedError("cut_draws_unknown", "This cut does not say which takes it used")
        reading = await rc3_final_approval_inputs.read_chain(
            runs, request.project_id, run_id=ids[1], direction_id=ids[2], storyboard_id=ids[3], plan_id=ids[4],
            cut_id=request.cut_job_id, used_draws=used,
        )
        if reading is None:
            raise ApprovalRefusedError("not_found", "The run, direction, storyboard or plan of this cut is gone")
        if not rc3_final_approval_inputs._approved_script(reading.run):
            raise ApprovalRefusedError("script_not_approved", "The script is not approved")
        if reading.source == sv.OUTDATED:
            raise ApprovalRefusedError("script_source_outdated", "The script was written from an earlier story")
        if not rc3_final_approval_inputs._approved_direction(reading.direction):
            raise ApprovalRefusedError("direction_not_approved", "The direction is not approved")
        if not rc3_script.direction_is_current(reading.run, reading.direction):
            raise ApprovalRefusedError("script_changed", "The script changed after this direction was made")
        if reading.changed_sheets:
            raise ApprovalRefusedError(
                "sheets_changed", f"A sheet changed after this direction was made: {', '.join(reading.changed_sheets)}",
                sheets=list(reading.changed_sheets),
            )
        if not rc3_direction.storyboard_is_current(reading.direction, reading.storyboard) or not reading.storyboard_approved_all:
            raise ApprovalRefusedError("storyboard_not_approved", "The storyboard is not approved or not made from this direction")
        if not reading.plan_current:
            raise ApprovalRefusedError("storyboard_changed", "The storyboard changed after this video plan was made")

        candidate = {
            "cut": {
                "runId": ids[1], "directionId": ids[2], "storyboardId": ids[3], "planId": ids[4],
                "cutId": request.cut_job_id, "videoKey": cut.get("videoKey"), "videoUrl": cut.get("videoUrl"),
                "durationSec": cut.get("durationSec"),
            },
            "cutMadeAt": cut.get("createdAt"),
            "pins": reading.pins,
            "pinsHash": rc3_final_approval.pins_hash(reading.pins),
        }
        changes = rc3_final_approval.final_approval_changes(candidate, reading.now)
        if changes:
            refused = ApprovalRefusedError(
                "inputs_changed", "What this cut was made from changed",
                [c["kind"] + (f":{c['id']}" if c.get("id") else "") for c in changes],
            )
            detail = refused.detail()
            detail["changes"] = changes
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)

        codes = reading.codes
        reason, reason_from = rc3_final_approval.resolve_reason(
            codes, (cut.get("manifest") or {}).get("override"), request.reason
        )
        part_index = int((reading.run.get("source") or {}).get("partIndex") or 0)
        count = await rc3_final_approval_inputs.part_count(request.project_id)
        heads = await runs.get_final_heads(request.project_id, count)
        sources = await _part_sources(runs, request.project_id, heads, part_index, reading.source != sv.OUTDATED)
        stored = await runs.write_final_approval(
            request.project_id, part_index,
            {**candidate, "approvedBy": {"id": user.uid, "name": request.approver_name}, "codes": codes,
             "reason": reason, "reasonFrom": reason_from},
            count, sources,
        )
    except ApprovalRefusedError as refused:
        raise _refused(refused) from refused
    logger.info(f"[RC3-APPROVAL] cut {request.cut_job_id} approved as final of part {part_index} by {user.uid}")
    return {"record": jsonable_encoder(stored)}


@router.post("/final/withdraw")
async def withdraw_rc3_final(request: Rc3FinalWithdrawRequest, user: AuthenticatedUser) -> dict:
    """Withdraw a part's final approval; the project's ``finalVideoUrl`` is cleared in the same transaction."""
    await require_project_access(request.project_id, user)
    await require_project_decider(request.project_id, user)
    try:
        stored = await get_rc3_run_service().withdraw_final_approval(
            request.project_id, request.part_index, {"id": user.uid, "name": _actor(user)["name"]}
        )
    except ApprovalRefusedError as refused:
        raise _refused(refused) from refused
    logger.info(f"[RC3-APPROVAL] final approval of part {request.part_index} withdrawn by {user.uid}")
    return {"record": jsonable_encoder(stored)}
