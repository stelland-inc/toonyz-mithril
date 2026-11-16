"""RC3 approvals applied by the server (audit P0.3, intent rc3-approvals-skip-their-own-checks).

The page used to write ``approval`` straight into Firestore, with Approve enabled while check errors
remained; the backend re-checked the script one stage later and never re-checked the direction.
Approving now goes through these routes: the rule in ``app.core.rc3_workflow`` is applied to the
document as it is now, inside a transaction. With ``RC3_WORKFLOW_CONTRACT_ENABLED`` check errors
block, unless every one may be overridden and the PD gives a reason; without it the rule is the one
the page applied (ready, current digest).
"""

import logging
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_decider
from app.config import get_settings
from app.core import rc3_script, rc3_workflow
from app.core.rc3_workflow import ApprovalRefusedError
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

