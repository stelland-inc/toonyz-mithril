"""RC3 approvals applied by the server (audit P0.3, intent rc3-approvals-skip-their-own-checks).

The page used to write ``approval`` straight into Firestore, with Approve enabled while check errors
remained; the backend re-checked the script one stage later and never re-checked the direction.
Approving now goes through these routes: the rule in ``app.core.rc3_workflow`` is applied to the
document as it is now, inside a transaction. With ``RC3_WORKFLOW_CONTRACT_ENABLED`` check errors
block, unless every one may be overridden and the PD gives a reason; without it the rule is the one
the page applied (ready, current digest).
"""

import logging
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_decider, require_project_owner
from app.config import get_settings
from app.core import rc3_derived, rc3_script, rc3_state_review, rc3_workflow
from app.core.rc3_workflow import ApprovalRefusedError
from app.services import rc3_derived_inputs
from app.services.firestore import get_rc3_run_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-approvals", tags=["rc3-approvals"])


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


def _json(approval: dict[str, Any]) -> dict[str, Any]:
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in approval.items()}


def _refused(refused: ApprovalRefusedError) -> HTTPException:
    code = status.HTTP_404_NOT_FOUND if refused.code == "not_found" else status.HTTP_409_CONFLICT
    return HTTPException(status_code=code, detail=refused.detail())


@router.post("/script")
async def approve_rc3_script(request: Rc3ScriptApprovalRequest, user: AuthenticatedUser) -> dict:
    """Approve a run's script."""
    await require_project_decider(request.project_id, user)
    service = get_rc3_run_service()
    strict = get_settings().rc3_workflow_contract_enabled
    approver = {"id": user.uid, "name": request.approver_name}
    try:
        approval = await service.write_approval(
            service.run_ref(request.project_id, request.run_id),
            lambda run: rc3_workflow.approve_script(
                run, request.script_digest, approver, strict=strict, reason=request.reason
            ),
        )
    except ApprovalRefusedError as refused:
        raise _refused(refused) from refused
    logger.info(f"[RC3-APPROVAL] script of run {request.run_id} approved by {user.uid}")
    return {"approval": _json(approval)}


@router.post("/direction")
async def approve_rc3_direction(request: Rc3DirectionApprovalRequest, user: AuthenticatedUser) -> dict:
    """Approve a direction."""
    await require_project_decider(request.project_id, user)
    service = get_rc3_run_service()
    strict = get_settings().rc3_workflow_contract_enabled
    approver = {"id": user.uid, "name": request.approver_name}
    run = await service.get_run(request.project_id, request.run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "The run is gone", "errors": []})
    if not strict:
        # RC4 SA-P4 P4-D-2 (owner decision K-7): a v4 direction is decided by its owner or an admin and approved strictly
        # (approve_direction, inside the transaction), whatever the workflow-contract setting is now.
        current = await service.get_direction(request.project_id, request.run_id, request.direction_id)
        if rc3_workflow.is_v4(current):
            await require_project_decider(request.project_id, user, always=True)
    try:
        approval = await service.write_approval(
            service.direction_ref(request.project_id, request.run_id, request.direction_id),
            lambda doc: rc3_workflow.approve_direction(
                doc, request.direction_digest, approver, strict=strict,
                script_current=rc3_script.direction_is_current(run, doc), reason=request.reason,
            ),
        )
    except ApprovalRefusedError as refused:
        raise _refused(refused) from refused
    logger.info(f"[RC3-APPROVAL] direction {request.direction_id} approved by {user.uid}")
    return {"approval": _json(approval)}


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
    and takes the full path (``_may_change_state``)."""
    if not get_settings().rc3_constrained_staging_v4_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail={"code": "not_found", "message": "State review is not enabled here", "errors": []})
    await require_project_owner(request.project_id, user)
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

    def decide(doc: dict[str, Any], run: dict[str, Any], answers: list[dict[str, Any]], replaced: bool):
        derived = None if fresh is None else rc3_state_review.Derivation(
            *rc3_derived_inputs.derivation_for(fresh, run=run, doc=doc, flags=flags))
        answer, fields = rc3_state_review.answer_item(
            doc, scene_id=request.scene_id, item_id=request.item_id, answer=request.answer, reason=request.reason,
            supersedes=request.supersedes, direction_digest=request.direction_digest,
            beats=rc3_state_review.script_beats(run.get("script")),
            script_current=rc3_script.direction_is_current(run, doc), replaced=replaced, stored_answers=answers,
            by={"uid": user.uid, "role": "owner"}, at=at, ids=ids, derived=derived)
        report.clear()
        report.update(rc3_state_review.answer_report(doc, fields))
        return answer, fields

    try:
        answer, fields = await service.answer_state_review(
            request.project_id, request.run_id, request.direction_id, decide)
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


@router.get("/config")
async def rc3_config(user: AuthenticatedUser) -> dict:
    """Audit P0.3 (UX-07): what this deployment runs, so the page reads one server-side switch
    instead of mirroring each one in a NEXT_PUBLIC flag."""
    settings = get_settings()
    return {
        "qualityProfile": settings.rc3_quality_profile,
        "reviewOverride": settings.rc3_review_override_enabled,
        "workflowContract": settings.rc3_workflow_contract_enabled,
        "exportContract": settings.rc3_export_contract_enabled,
        "providerReadiness": settings.rc3_provider_readiness_enabled,
        "fidelityContract": settings.rc3_fidelity_contract_enabled,
        "shotSpec": settings.rc3_shot_spec_enabled,
        "identityAssets": settings.rc3_identity_assets_enabled,
        "placeSets": settings.rc3_place_sets_enabled,
        "durationPlanner": settings.rc3_duration_planner_enabled,
        "voiceIdentity": settings.rc3_voice_bible_enabled and settings.rc3_voice_identity_enabled,
        "progress": settings.rc3_progress_enabled,
        "seriesAssets": settings.rc3_series_assets_enabled,
        "voiceDelivery": settings.rc3_voice_delivery_enabled,
    }

