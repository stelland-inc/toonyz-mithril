"""Credits API endpoints for querying AI provider usage costs."""

import logging
import uuid
from types import MappingProxyType
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import AdminUser, AuthenticatedUser
from app.api.video_key_access import has_project_access
from app.services import cost_ledger, picture_price
from app.services.credits import get_credit_cost, get_credits_service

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
        "i2v_name_speakers",
        "i2v_split_start_end",
        "i2v_suggest_palette",
        "manga_detect_character_bbox",
        "prop_design_sheet",
        "prop_detect",
        "prop_generate_name",
        "rc3_background_set",  # 12-18: the place-set text of Step 3 (b96107a98)
    }),
    "provider_id": frozenset({"gemini", "z_image_turbo", "openai", "seedream"}),  # image_draw_provider
})
OTHER_LABEL = "other"
# The largest grant or correction one admin action may make, in USD.
MAX_GRANT_USD = 10_000.0


_COUNT = Field(default=None, ge=0, le=MAX_REPORTED_TOKENS)


class AttemptUsage(BaseModel):
    """12-17: one attempt's usage as the frontend reports it (``AiUsage``, CONTRACTS §2): cached and picture input are
    parts of ``input_tokens``, OpenAI reasoning is part of ``output_tokens``, Gemini thoughts are billed on top."""

    input_tokens: int | None = _COUNT
    output_tokens: int | None = _COUNT
    total_tokens: int | None = Field(default=None, ge=0, le=3 * MAX_REPORTED_TOKENS)
    thinking_tokens: int | None = _COUNT
    cached_input_tokens: int | None = _COUNT
    reasoning_tokens: int | None = _COUNT
    input_image_tokens: int | None = _COUNT
    input_text_tokens: int | None = _COUNT
    input_images: int | None = Field(default=None, ge=0, le=100)  # pictures sent, for a model billed by their count
    provider: str | None = Field(default=None, pattern=_LABEL)
    model: str | None = Field(default=None, max_length=128)
    request_id: str | None = Field(default=None, max_length=200)


class ReportedAttempt(BaseModel):
    """12-17: one provider attempt (CONTRACTS §6) of the reported call, retries and failures included."""

    attempt: int = Field(ge=1, le=100)
    provider: str | None = Field(default=None, pattern=_LABEL)
    model: str | None = Field(default=None, max_length=128)
    status: Literal["completed", "failed"]
    usage: AttemptUsage | None = None
    error: str | None = Field(default=None, max_length=500)
    http_status: int | None = Field(default=None, ge=100, le=599)
    error_kind: Literal["timeout", "connection", "http", "invalid_reply", "refused"] | None = None
    request_id: str | None = Field(default=None, max_length=200)
    started_at: str | None = Field(default=None, max_length=40)
    ended_at: str | None = Field(default=None, max_length=40)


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
    # 12-17: the provider that really answered when the frontend's router says (``AiUsage.provider``); the ledger
    # record and the booking's provider follow it (through the closed set), the call site's ``provider_id`` otherwise.
    provider: str | None = Field(default=None, pattern=_LABEL)
    project_id: str | None = Field(default=None, max_length=128)
    # "text" (default, token-based via get_text_cost) or "image" (flat
    # per-image cost via get_credit_cost, same table the job-queue image
    # handlers use) — direct synchronous image routes have no token usage.
    cost_kind: Literal["text", "image"] = "text"
    # 12-17 (cost ledger), all optional so today's callers send the same body. The provider's own usage breakdown:
    # cached and picture input are parts of ``input_tokens`` (OpenAI), reasoning is part of ``output_tokens``.
    cached_input_tokens: int = Field(default=0, ge=0, le=MAX_REPORTED_TOKENS)
    reasoning_tokens: int = Field(default=0, ge=0, le=MAX_REPORTED_TOKENS)
    input_image_tokens: int | None = Field(default=None, ge=0, le=MAX_REPORTED_TOKENS)
    input_text_tokens: int | None = Field(default=None, ge=0, le=MAX_REPORTED_TOKENS)
    # An image call with token usage (OpenAI): priced from it, not from the flat per-image table.
    image_input_tokens_total: int | None = Field(default=None, ge=0, le=MAX_REPORTED_TOKENS)
    image_output_tokens: int | None = Field(default=None, ge=0, le=MAX_REPORTED_TOKENS)
    # What the call was for (a free word, kept on the ledger record only, never a stats key).
    task_type: str | None = Field(default=None, pattern=_LABEL)
    request_id: str | None = Field(default=None, max_length=200)
    # The caller's id for this call (with ``attempt``): a repeated report of the same call is booked once.
    operation_key: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.:-]{1,128}$")
    attempt: int = Field(default=1, ge=1, le=100)
    # A failed call: "failed" with no usage is recorded on the ledger only (never charged); with usage it is charged.
    status: Literal["completed", "failed"] = "completed"
    http_status: int | None = Field(default=None, ge=100, le=599)
    error_kind: Literal["timeout", "connection", "http", "invalid_reply", "refused"] | None = None
    # Every attempt of the call (CONTRACTS §6): one ledger record each; the completed and billed ones are charged, the
    # others recorded only. Without it the body is one attempt, as before.
    attempts: list[ReportedAttempt] | None = Field(default=None, max_length=10)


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
    project_id = body.project_id if body.project_id and await has_project_access(body.project_id, user) else "unknown"
    job_type, provider_id = _closed_label("job_type", body.job_type), _closed_label("provider_id", body.provider_id)
    if body.provider and body.provider != body.provider_id:
        provider_id = _closed_label("provider_id", body.provider)
    job_id = f"direct-{uuid.uuid4()}"
    records = (_attempt_records(body, user.uid, project_id, job_id, job_type) if body.attempts
               else [_direct_record(body, user.uid, project_id, job_id, job_type)])
    # Text: the usage priced as before (``get_text_cost``), with OpenAI's cached input at its own rate when reported;
    # an unpriced model is booked at its provider's dearest known rate, flagged unknown (no longer a silent $0.01).
    # Image: the flat per-image price as before, unless the caller reports the call's token usage.
    total = 0.0
    credits_service = get_credits_service()
    for record in records:
        if not record.charged:
            # 12-17: a failed attempt that returned no usage: on the ledger only, never charged.
            await cost_ledger.record_operation(record)
            continue
        cost = record.cost_usd
        with cost_ledger.ledger_scope(record):
            charged = await credits_service.record_credit(
                user_id=user.uid,
                project_id=project_id,
                job_id=job_id,
                job_type=job_type,
                provider_id=provider_id,
                cost_usd=cost,
                update_job_doc=False,
            )
        if charged is not False:  # a duplicate report of an operation already booked adds nothing
            total += cost
    return {"recorded": True, "cost_usd": round(total, 6)}


def _attempt_records(body: RecordCreditRequest, uid: str, project_id: str, job_id: str,
                     job_type: str) -> list[cost_ledger.CostRecord]:
    """12-17: one record per reported attempt (CONTRACTS §6). A completed attempt that carries no usage of its own takes
    the body's usage (the call's), so a caller that reports usage once is still priced from it."""
    task = body.task_type or body.job_type
    ctx = cost_ledger.CostContext(
        project_id=project_id, user_id=uid, job_type=job_type, task=task,
        call_key=f"{uid}:{body.operation_key}" if body.operation_key else uuid.uuid4().hex,
    )
    body_usage = _body_usage(body)
    has_body_usage = (body.input_tokens + body.output_tokens + body.thinking_tokens) > 0 or bool(
        body.image_output_tokens)
    model = body.model or None
    records: list[cost_ledger.CostRecord] = []
    for reported in body.attempts or []:
        attempt = reported.model_dump()
        if attempt["usage"] is not None:
            attempt["usage"] = {k: v for k, v in attempt["usage"].items() if v is not None}
        elif reported.status == "completed" and has_body_usage:
            attempt["usage"] = body_usage
        a_model = reported.model or model
        if body.cost_kind == "image":
            if reported.status == "completed" and attempt["usage"] is None:
                record = _direct_image_record(body, ctx, task, attempt=reported.attempt,
                                              request_id=reported.request_id)
            else:
                call = cost_ledger.image_call_from_usage(attempt["usage"] or {}, a_model)
                [record] = cost_ledger.image_records(
                    ctx, {**call, "attempts": [attempt]},
                    provider=reported.provider or body.provider or body.provider_id, task=task, source="frontend")
        else:
            [record] = cost_ledger.records_from_attempts(ctx, [attempt], provider=body.provider or body.provider_id,
                                                         model=a_model,
                                                         task=task, source="frontend")
        record.job_id = job_id
        records.append(record)
    return records


def _sent(body: RecordCreditRequest, name: str) -> int | None:
    """A breakdown count the caller sent, else None: the field's default 0 is not a count the provider reported."""
    return getattr(body, name) if name in body.model_fields_set else None


def _body_usage(body: RecordCreditRequest) -> dict:
    """The body's own counts as one usage dict (the ledger's snake_case shape)."""
    if body.cost_kind == "image" and body.image_output_tokens is not None:
        usage = {"input_tokens": body.image_input_tokens_total or 0, "output_tokens": body.image_output_tokens}
        if body.input_image_tokens is not None:
            usage["input_image_tokens"] = body.input_image_tokens
        if body.input_text_tokens is not None:
            usage["input_text_tokens"] = body.input_text_tokens
    else:
        usage = {"input_tokens": body.input_tokens, "output_tokens": body.output_tokens,
                 "thinking_tokens": body.thinking_tokens, "reasoning_tokens": _sent(body, "reasoning_tokens"),
                 "input_image_tokens": body.input_image_tokens}  # None when not reported: never a guessed 0
    usage["cached_input_tokens"] = _sent(body, "cached_input_tokens")
    if body.request_id:
        usage["request_id"] = body.request_id
    return usage


def _direct_record(body: RecordCreditRequest, uid: str, project_id: str, job_id: str,
                   job_type: str) -> cost_ledger.CostRecord:
    """12-17 (cost ledger): the record of one call the frontend reports. With ``operation_key`` its id depends only on
    the caller, the key and the attempt, so a repeated report is booked once; without it every report is new."""
    task = body.task_type or body.job_type
    ctx = cost_ledger.CostContext(
        project_id=project_id, user_id=uid, job_type=job_type, task=task,
        call_key=f"{uid}:{body.operation_key}" if body.operation_key else uuid.uuid4().hex,
    )
    usage = {"input_tokens": body.input_tokens, "output_tokens": body.output_tokens,
             "thinking_tokens": body.thinking_tokens, "cached_input_tokens": _sent(body, "cached_input_tokens"),
             "reasoning_tokens": _sent(body, "reasoning_tokens"), "input_image_tokens": body.input_image_tokens,
             "request_id": body.request_id}
    has_usage = (body.input_tokens + body.output_tokens + body.thinking_tokens) > 0 or body.image_output_tokens
    if body.status == "failed" and not has_usage:
        attempt = {"attempt": body.attempt, "status": "failed", "http_status": body.http_status,
                   "error_kind": body.error_kind, "request_id": body.request_id}
        [record] = cost_ledger.records_from_attempts(ctx, [attempt], provider=body.provider or body.provider_id,
                                                     model=body.model or None, task=task, source="frontend")
    elif body.cost_kind == "image":
        record = _direct_image_record(body, ctx, task)
    else:
        record = cost_ledger.text_record(ctx, provider=body.provider or body.provider_id, model=body.model or None,
                                         usage=usage,
                                         task=task, attempt=body.attempt, source="frontend")
    if body.status == "failed" and record.status == cost_ledger.COMPLETED:
        record.status = cost_ledger.FAILED_CHARGED  # a failed call that still returned usage was billed for it
    record.job_id = job_id
    record.provider_request_id = body.request_id or record.provider_request_id
    record.http_status = body.http_status
    record.error_kind = body.error_kind
    return record


def _direct_image_record(body: RecordCreditRequest, ctx: cost_ledger.CostContext, task: str, *,
                         attempt: int | None = None, request_id: str | None = None) -> cost_ledger.CostRecord:
    """An image call: priced from its token usage when the caller sends it (``image_output_tokens``), else at the
    flat per-image price of its (job type, provider), exactly as before. ``attempt``/``request_id``: the reported
    attempt's (else the body's)."""
    model = body.model or None
    served = body.provider or body.provider_id
    number = attempt or body.attempt
    request = request_id or body.request_id
    if body.image_output_tokens is not None and model:
        call = cost_ledger.image_call_from_usage(_body_usage(body), model)
        records = cost_ledger.image_records(ctx.replace(attempt=number), {**call, "attempts": [
            {"attempt": number, "status": "completed", "request_id": request}]},
            provider=served, task=task, source="frontend")
        return records[0]
    record = cost_ledger.priced_record(
        ctx.replace(attempt=number), provider=served, model=model,
        cost_usd=get_credit_cost(body.job_type, served), estimated=True, task=task,
        cost_source=cost_ledger.flat_image_quote(body.job_type, served).source, source="frontend",
        request_id=request)
    record.output_images = 1
    return record


def _closed_label(field: str, label: str) -> str:
    """``label`` when it is in the closed set of ``field``; otherwise ``OTHER_LABEL``, logged (A6, P4k-SW-1)."""
    if label in DIRECT_CREDIT_LABELS[field]:
        return label
    logger.warning(f"[CREDITS] direct record: {field} {label!r} is not in the closed set; booked as {OTHER_LABEL!r}")
    return OTHER_LABEL


class SpendCheckRequest(BaseModel):
    """Handoff open item: a paid call the app's own server makes (no backend job) asks the #1053 gate first."""

    model_config = ConfigDict(extra="forbid")

    # Only the draws the page's server makes itself; every backend job route runs the gate on its own.
    job_type: Literal["rc3_image_draw"]
    count: int = Field(default=1, ge=1, le=20)


@router.post("/spend-check")
async def check_spend(body: SpendCheckRequest, user: AuthenticatedUser) -> dict:
    """Allowed: ``{"allowed": true}``. Refused: the same 402 a job submit gives (``no_credits`` /
    ``balance_too_low`` with a sentence), so the page shows one refusal for both."""
    from app.api.rc3_spend import enforce_spend

    # the page's server draws only place sheets
    await enforce_spend(user.uid, body.job_type, {"count": body.count, "provider": picture_price.drawn_by(picture_price.PLACE)})
    return {"allowed": True}
