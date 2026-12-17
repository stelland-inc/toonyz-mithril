"""Credits API endpoints for querying AI provider usage costs."""

import logging
import uuid
from types import MappingProxyType
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.deps import AdminUser, AuthenticatedUser
from app.api.video_key_access import has_project_access
from app.services.credits import get_credit_cost, get_credits_service, get_text_cost

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/credits", tags=["credits"])

# Phase 0 P0-4k (SR-34): the most tokens one reported call may carry, per count. Five times the largest context window
# priced here (2M), so no real call reaches it; it bounds one row at a few hundred dollars, booked to the caller.
MAX_REPORTED_TOKENS = 10_000_000
# A job type or provider name as the callers send them; each becomes a key of the global stats (``stages.{job_type}``,
# ``providers.{provider_id}``), so no dot, slash or other path character.
_LABEL = r"^[A-Za-z0-9_-]{1,64}$"
# Spend-gate slice A6 (P4k-SW-1): the closed set of labels the direct route books under, per field: exactly the labels
# the app's callers send today (the Next.js helpers in ``src/lib/ai/recordCredit.ts`` and their call sites; text calls
# leave the provider at "gemini"). Each label is a key of the one global stats document, so a free label let any
# signed-in caller grow that document without bound. A label outside the set is booked under ``OTHER_LABEL``, never
# refused: the helpers fire and forget, so a refusal would silently drop a real cost (a call site added without its
# label here), while ``other`` keeps the row, the caller's balance and the global total exact and only folds the
# breakdown. A new call site adds its label here; ``tests/test_spend_gate_previews.py`` reads every call site.
DIRECT_CREDIT_LABELS: MappingProxyType[str, frozenset[str]] = MappingProxyType({
    "job_type": frozenset({
        "background",
        "bg_analyze",
        "bg_generate_name",
        "bg_plan_prompts",
        "character_sheet_master",
        "character_sheet_profile",
        "character_style_lock",
        "dataset_evaluate",
        "dataset_repair",
        "i2v_analyze_storyboard",
        "i2v_extract_characters",
        "i2v_split_start_end",
        "i2v_suggest_palette",
        "manga_detect_character_bbox",
        "prop_design_sheet",
        "prop_detect",
        "prop_generate_name",
    }),
    "provider_id": frozenset({"gemini", "z_image_turbo", "openai"}),  # openai: 12-17, image_draw_provider
})
OTHER_LABEL = "other"
# The largest grant or correction one admin action may make, in USD.
MAX_GRANT_USD = 10_000.0


class RecordCreditRequest(BaseModel):
    """Phase 0 P0-4k (SR-34): every count is a whole number from 0 to ``MAX_REPORTED_TOKENS``, so the cost computed from
    them is never negative (a negative count booked a negative cost, which raised the caller's own balance)."""

    model: str = Field(default="", max_length=128)
    input_tokens: int = Field(default=0, ge=0, le=MAX_REPORTED_TOKENS)
    output_tokens: int = Field(default=0, ge=0, le=MAX_REPORTED_TOKENS)
    # Gemini ``thoughtsTokenCount``: billed at the output rate, not in output_tokens.
    thinking_tokens: int = Field(default=0, ge=0, le=MAX_REPORTED_TOKENS)
    job_type: str = Field(pattern=_LABEL)
    provider_id: str = Field(default="gemini", pattern=_LABEL)
    project_id: str | None = Field(default=None, max_length=128)
    # "text" (default, token-based via get_text_cost) or "image" (flat
    # per-image cost via get_credit_cost, same table the job-queue image
    # handlers use) — direct synchronous image routes have no token usage.
    cost_kind: Literal["text", "image"] = "text"


class GrantRequest(BaseModel):
    user_id: str = Field(min_length=1)
    # May be negative (a correction); zero would be a no-op row, so it is refused. Phase 0 P0-4k (SR-34): a finite
    # number within MAX_GRANT_USD either way (a not-a-number grant would leave the balance not a number).
    amount_usd: float = Field(ge=-MAX_GRANT_USD, le=MAX_GRANT_USD, allow_inf_nan=False)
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
    """Record cost for a direct (non-orchestrated) Gemini call reported by the frontend.

    Phase 0 P0-4k (SR-34): the counts are bounded and non-negative (``RecordCreditRequest``), and the service refuses a
    negative or non-finite cost whoever calls it. The row is always the caller's. It names the request's project only
    when the caller may use it (``require_project_access``'s rule: its owner, or an admin by ``mithrilUsers``); any
    other project, missing or malformed, is booked as ``unknown``, the same as no project. The cost is never dropped,
    so naming a project one may not use never avoids a charge, and the answer is the same whatever the project is.

    Spend-gate slice A6 (P4k-SW-1): the cost is computed from the labels as sent (so it is the base's), and the row is
    booked under them only when they are in ``DIRECT_CREDIT_LABELS``; any other label is booked as ``OTHER_LABEL``.
    """
    cost = (
        get_credit_cost(body.job_type, body.provider_id)
        if body.cost_kind == "image"
        else get_text_cost(body.model, body.input_tokens, body.output_tokens, body.thinking_tokens)
    )
    project_id = body.project_id if body.project_id and await has_project_access(body.project_id, user) else "unknown"
    job_type, provider_id = _closed_label("job_type", body.job_type), _closed_label("provider_id", body.provider_id)
    credits_service = get_credits_service()
    await credits_service.record_credit(
        user_id=user.uid,
        project_id=project_id,
        job_id=f"direct-{uuid.uuid4()}",
        job_type=job_type,
        provider_id=provider_id,
        cost_usd=cost,
        update_job_doc=False,
    )
    return {"recorded": True, "cost_usd": round(cost, 6)}


def _closed_label(field: str, label: str) -> str:
    """``label`` when it is in the closed set of ``field``; otherwise ``OTHER_LABEL``, logged (A6, P4k-SW-1)."""
    if label in DIRECT_CREDIT_LABELS[field]:
        return label
    logger.warning(f"[CREDITS] direct record: {field} {label!r} is not in the closed set; booked as {OTHER_LABEL!r}")
    return OTHER_LABEL
