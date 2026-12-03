"""Credits API endpoints for querying AI provider usage costs."""

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.deps import AdminUser, AuthenticatedUser
from app.services.credits import get_credit_cost, get_credits_service, get_text_cost

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/credits", tags=["credits"])


class RecordCreditRequest(BaseModel):
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    # Gemini ``thoughtsTokenCount``: billed at the output rate, not in output_tokens.
    thinking_tokens: int = 0
    job_type: str
    provider_id: str = "gemini"
    project_id: str | None = None
    # "text" (default, token-based via get_text_cost) or "image" (flat
    # per-image cost via get_credit_cost, same table the job-queue image
    # handlers use) — direct synchronous image routes have no token usage.
    cost_kind: str = "text"


class GrantRequest(BaseModel):
    user_id: str = Field(min_length=1)
    # May be negative (a correction); zero would be a no-op row, so it is refused.
    amount_usd: float
    note: str = ""


@router.post("/grants")
async def create_grant(body: GrantRequest, admin: AdminUser) -> dict:
    """Admin: add (or, if negative, take back) USD on an account (#1053 S1, S11)."""
    if body.amount_usd == 0:
        raise HTTPException(status_code=422, detail="amount_usd must not be zero")
    return await get_credits_service().grant(body.user_id, body.amount_usd, body.note, admin.uid)


@router.get("/grants")
async def list_grants(admin: AdminUser, user_id: Annotated[str, Query(min_length=1)]) -> dict:
    """Admin: one account's grant history, newest first."""
    return {"grants": await get_credits_service().list_grants(user_id)}


@router.get("/balances")
async def list_balances(admin: AdminUser) -> dict:
    """Admin: every account's balance, for the Users tab."""
    return {"balances": await get_credits_service().list_balances()}


@router.get("/me")
async def get_my_usage(
    user: AuthenticatedUser,
    project_id: Annotated[str | None, Query()] = None,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Return total credit usage summary for the authenticated user."""
    credits_service = get_credits_service()
    if project_id:
        transactions = await credits_service.get_project_usage(
            user.uid, project_id, start_date=start_date, end_date=end_date
        )
        total_usd = sum(t.get("cost_usd", 0.0) for t in transactions)
        return {
            "user_id": user.uid,
            "project_id": project_id,
            "total_used_usd": round(total_usd, 6),
            "transaction_count": len(transactions),
        }
    return await credits_service.get_user_summary(user.uid, start_date=start_date, end_date=end_date)


@router.get("/project/{project_id}")
async def get_project_usage(
    project_id: str,
    user: AuthenticatedUser,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Return credit transactions for a specific project."""
    credits_service = get_credits_service()
    transactions = await credits_service.get_project_usage(
        user.uid, project_id, start_date=start_date, end_date=end_date
    )

    total_usd = sum(t.get("cost_usd", 0.0) for t in transactions)
    by_provider: dict[str, float] = {}
    by_job_type: dict[str, float] = {}
    for t in transactions:
        p = t.get("provider_id", "unknown")
        jt = t.get("job_type", "unknown")
        by_provider[p] = by_provider.get(p, 0.0) + t.get("cost_usd", 0.0)
        by_job_type[jt] = by_job_type.get(jt, 0.0) + t.get("cost_usd", 0.0)

    return {
        "project_id": project_id,
        "total_used_usd": round(total_usd, 6),
        "transaction_count": len(transactions),
        "by_provider": {k: round(v, 6) for k, v in by_provider.items()},
        "by_job_type": {k: round(v, 6) for k, v in by_job_type.items()},
        "transactions": transactions,
    }


@router.get("/me/stages")
async def get_my_stage_breakdown(
    user: AuthenticatedUser,
    project_id: Annotated[str | None, Query()] = None,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Return credit usage grouped by stage (job_type) for the authenticated user."""
    credits_service = get_credits_service()
    stages = await credits_service.get_stage_breakdown(
        user_id=user.uid, project_id=project_id, start_date=start_date, end_date=end_date
    )
    total_usd = sum(s["total_usd"] for s in stages)
    return {"stages": stages, "total_usd": round(total_usd, 6)}


@router.get("/project/{project_id}/stages")
async def get_project_stage_breakdown(
    project_id: str,
    user: AuthenticatedUser,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Return credit usage grouped by stage (job_type) for a specific project."""
    credits_service = get_credits_service()
    stages = await credits_service.get_stage_breakdown(
        user_id=user.uid, project_id=project_id, start_date=start_date, end_date=end_date
    )
    total_usd = sum(s["total_usd"] for s in stages)
    return {"project_id": project_id, "stages": stages, "total_usd": round(total_usd, 6)}


@router.get("/me/providers")
async def get_my_provider_breakdown(
    user: AuthenticatedUser,
    project_id: Annotated[str | None, Query()] = None,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Return credit usage grouped by provider for the authenticated user."""
    credits_service = get_credits_service()
    providers = await credits_service.get_provider_breakdown(
        user_id=user.uid, project_id=project_id, start_date=start_date, end_date=end_date
    )
    total_usd = sum(p["total_usd"] for p in providers)
    return {"providers": providers, "total_usd": round(total_usd, 6)}


@router.get("/me/projects")
async def get_my_project_breakdown(
    user: AuthenticatedUser,
    project_id: Annotated[str | None, Query()] = None,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Return credit usage grouped by project for the authenticated user."""
    credits_service = get_credits_service()
    projects = await credits_service.get_project_breakdown(
        user_id=user.uid, project_id=project_id, start_date=start_date, end_date=end_date
    )
    total_usd = sum(p["total_usd"] for p in projects)
    return {"projects": projects, "total_usd": round(total_usd, 6)}


@router.get("/me/dashboard")
async def get_my_dashboard(
    user: AuthenticatedUser,
    project_id: Annotated[str | None, Query()] = None,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Return combined dashboard metrics for the authenticated user."""
    credits_service = get_credits_service()
    return await credits_service.get_dashboard(
        user_id=user.uid, project_id=project_id, start_date=start_date, end_date=end_date
    )


# Phase 0 P0-4j (SR-31): the six cross-user usage routes below are an admin's, by ``mithrilUsers`` (``AdminUser``,
# ``require_admin``), never by the role the proxy forwards; checked before any read of the credit transactions.
@router.get("/usage/summary")
async def get_usage_summary(
    admin: AdminUser,
    user_id: Annotated[str | None, Query()] = None,
    project_id: Annotated[str | None, Query()] = None,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Admin: aggregate usage summary across all users, with optional filters."""
    credits_service = get_credits_service()
    return await credits_service.get_all_summary(
        user_id=user_id, project_id=project_id, start_date=start_date, end_date=end_date
    )


@router.get("/usage/providers")
async def get_usage_provider_breakdown(
    admin: AdminUser,
    user_id: Annotated[str | None, Query()] = None,
    project_id: Annotated[str | None, Query()] = None,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Admin: cross-user provider breakdown with optional filters."""
    credits_service = get_credits_service()
    providers = await credits_service.get_provider_breakdown(
        user_id=user_id, project_id=project_id, start_date=start_date, end_date=end_date
    )
    total_usd = sum(p["total_usd"] for p in providers)
    return {"providers": providers, "total_usd": round(total_usd, 6)}


@router.get("/usage/stages")
async def get_usage_stage_breakdown(
    admin: AdminUser,
    user_id: Annotated[str | None, Query()] = None,
    project_id: Annotated[str | None, Query()] = None,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Admin: cross-user stage breakdown with optional filters."""
    credits_service = get_credits_service()
    stages = await credits_service.get_stage_breakdown(
        user_id=user_id,
        project_id=project_id,
        start_date=start_date,
        end_date=end_date,
    )
    total_usd = sum(s["total_usd"] for s in stages)
    return {"stages": stages, "total_usd": round(total_usd, 6)}


@router.get("/usage/projects")
async def get_usage_project_breakdown(
    admin: AdminUser,
    user_id: Annotated[str | None, Query()] = None,
    project_id: Annotated[str | None, Query()] = None,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Admin: cross-user project breakdown with optional filters."""
    credits_service = get_credits_service()
    projects = await credits_service.get_project_breakdown(
        user_id=user_id, project_id=project_id, start_date=start_date, end_date=end_date
    )
    total_usd = sum(p["total_usd"] for p in projects)
    return {"projects": projects, "total_usd": round(total_usd, 6)}


@router.get("/usage/dashboard")
async def get_usage_dashboard(
    admin: AdminUser,
    user_id: Annotated[str | None, Query()] = None,
    project_id: Annotated[str | None, Query()] = None,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
) -> dict:
    """Admin: combined dashboard metrics with optional filters."""
    credits_service = get_credits_service()
    return await credits_service.get_dashboard(
        user_id=user_id, project_id=project_id, start_date=start_date, end_date=end_date
    )


@router.get("/usage")
async def get_usage_breakdown(
    admin: AdminUser,
    user_id: Annotated[str | None, Query()] = None,
    provider_id: Annotated[str | None, Query()] = None,
    job_type: Annotated[str | None, Query()] = None,
    start_date: Annotated[str | None, Query()] = None,
    end_date: Annotated[str | None, Query()] = None,
    limit: int = Query(default=100, le=500),
) -> dict:
    """Admin: filterable usage breakdown across all users."""
    credits_service = get_credits_service()
    transactions = await credits_service.get_usage_breakdown(
        user_id=user_id,
        provider_id=provider_id,
        job_type=job_type,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
    )
    total_usd = sum(t.get("cost_usd", 0.0) for t in transactions)
    return {
        "total_used_usd": round(total_usd, 6),
        "transaction_count": len(transactions),
        "transactions": transactions,
    }


@router.post("/record")
async def record_direct_credit(body: RecordCreditRequest, user: AuthenticatedUser) -> dict:
    """Record cost for a direct (non-orchestrated) Gemini call reported by the frontend."""
    cost = (
        get_credit_cost(body.job_type, body.provider_id)
        if body.cost_kind == "image"
        else get_text_cost(body.model, body.input_tokens, body.output_tokens, body.thinking_tokens)
    )
    credits_service = get_credits_service()
    await credits_service.record_credit(
        user_id=user.uid,
        project_id=body.project_id or "unknown",
        job_id=f"direct-{uuid.uuid4()}",
        job_type=body.job_type,
        provider_id=body.provider_id,
        cost_usd=cost,
        update_job_doc=False,
    )
    return {"recorded": True, "cost_usd": round(cost, 6)}
