"""The project cost report (12-17, cost ledger): what producing a project's video really cost, read from
``cost_ledger``. Read-only; the project's owner or an admin only (``require_project_access``, the rule every project
route uses)."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.api.deps import AdminUser, AuthenticatedUser
from app.api.rc3_access import require_project_access
from app.services import cost_report

logger = logging.getLogger(__name__)

router = APIRouter(tags=["cost"])

_DAY = r"^\d{4}-\d{2}-\d{2}$"


@router.get("/projects/{project_id}/cost-report")
async def get_project_cost_report(
    project_id: str,
    user: AuthenticatedUser,
    calls: Annotated[bool, Query(description="include the per-call table")] = False,
) -> dict:
    """The project's cost report: totals, estimate against actual, retries and failures, and the cost per call,
    scene, shot, keyframe, approved image, video clip, provider, model and task."""
    await require_project_access(project_id, user)
    try:
        records, truncated = await cost_report.project_records(project_id)
    except Exception as exc:
        logger.warning(f"[COST-REPORT] could not read the ledger of {project_id}", exc_info=True)
        raise HTTPException(status_code=503, detail={"code": "ledger_unavailable",
                                                     "message": "The cost records could not be read"}) from exc
    approved = await cost_report.approved_shot_ids(project_id)
    report = cost_report.build_report(records, approved_shots=approved, include_calls=calls, truncated=truncated)
    return {"project_id": project_id, **report}


@router.get("/cost-ledger/reconciliation")
async def get_cost_reconciliation(admin: AdminUser, day: Annotated[str, Query(pattern=_DAY)]) -> dict:
    """Admin: one day's totals per provider and model with their request ids, all projects, to compare with each
    provider's billing export."""
    try:
        records, truncated = await cost_report.day_records(day)
    except Exception as exc:
        logger.warning(f"[COST-REPORT] could not read the ledger of {day}", exc_info=True)
        raise HTTPException(status_code=503, detail={"code": "ledger_unavailable",
                                                     "message": "The cost records could not be read"}) from exc
    return {"date": day, "rows": cost_report.reconciliation(records), "truncated": truncated}
