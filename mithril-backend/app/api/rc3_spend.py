"""Submit-time spend gate for RC3 routes (#1053 S7, S8, S9).

``enforce_spend`` is a no-op while ``CREDIT_LIMIT_ENABLED`` is OFF. When ON it loads the
account's ``user_credits`` doc and admin flag, asks the pure ``credit_limit.check``, and raises
402 ``{code, message, balanceUsd, estimateUsd}`` before the route creates any job doc.
``rc3_cut`` is free and is never checked.
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import HTTPException, status

from app.config import get_settings
from app.core import credit_limit
from app.services.credits import get_credits_service
from app.services.firestore import get_rc3_run_service
from app.services.rc3_inflight import committed_usd

logger = logging.getLogger(__name__)

CtxLoader = Callable[[], Awaitable[dict[str, Any]]]

_MESSAGES = {
    "no_credits": "This account has no credits yet.",
    "balance_too_low": "Not enough balance: ${balance:.2f} left. This step needs ${estimate:.2f}.",
    "balance_too_low_running": (
        "Not enough balance: ${balance:.2f} left, ${committed:.2f} of it held by jobs still "
        "running. This step needs ${estimate:.2f}."
    ),
}


async def enforce_spend(
    user_id: str,
    job_type: str,
    ctx: dict[str, Any] | CtxLoader | None = None,
) -> None:
    """Raise 402 when ``user_id`` cannot afford ``job_type``. ``ctx`` may be an async loader,
    called only when the gate is ON so a gate-OFF submit costs no extra reads."""
    if not get_settings().credit_limit_enabled or job_type in credit_limit.UNCHECKED_JOB_TYPES:
        return
    service = get_credits_service()
    if await service.is_admin(user_id):
        return
    resolved = await ctx() if callable(ctx) else (ctx or {})
    estimate = credit_limit.estimate_usd(job_type, resolved)
    doc = await service.get_user_summary(user_id)
    committed = await committed_usd(user_id) if credit_limit.has_grant(doc) else 0.0
    decision = credit_limit.check(doc, False, estimate, committed)
    if decision.allowed:
        return
    balance = decision.balance_usd
    key = decision.code or "no_credits"
    if key == "balance_too_low" and committed > 0:
        key = "balance_too_low_running"
    message = _MESSAGES[key].format(balance=balance or 0.0, estimate=estimate, committed=committed)
    logger.info(
        f"[RC3-SPEND] refused user={user_id} type={job_type} code={decision.code} "
        f"balance={balance} committed={committed} estimate={estimate}"
    )
    raise HTTPException(
        status_code=status.HTTP_402_PAYMENT_REQUIRED,
        detail={
            "code": decision.code,
            "message": message,
            "balanceUsd": balance,
            "estimateUsd": estimate,
            "committedUsd": committed,
        },
    )


def storyboard_ctx(request: Any) -> CtxLoader:
    """S9: a storyboard's estimate covers the frames it fans out (one per shot)."""

    async def load() -> dict[str, Any]:
        direction = await get_rc3_run_service().get_direction(
            request.project_id, request.run_id, request.direction_id
        )
        shots = ((direction or {}).get("direction") or {}).get("shots") or []
        return {"shot_count": len(shots)}

    return load


def frames_ctx(request: Any) -> CtxLoader:
    """#1057: a storyboard continued past review queues up to one frame per direction shot."""

    async def load() -> dict[str, Any]:
        direction = await get_rc3_run_service().get_direction(
            request.project_id, request.run_id, request.direction_id
        )
        shots = ((direction or {}).get("direction") or {}).get("shots") or []
        return {"count": len(shots)}

    return load


def clip_ctx(request: Any) -> CtxLoader:
    """S10: a clip costs its planned seconds; the plan job holds ``request_duration_sec``."""

    async def load() -> dict[str, Any]:
        plan_doc = await get_rc3_run_service().get_video_plan(
            request.project_id,
            request.run_id,
            request.direction_id,
            request.storyboard_id,
            request.plan_id,
        )
        for job in ((plan_doc or {}).get("plan") or {}).get("jobs") or []:
            if request.shot_id in (job.get("shot_ids") or [])[:1]:
                return {"duration_sec": float(job.get("request_duration_sec") or 0.0)}
        return {"duration_sec": 0.0}

    return load
