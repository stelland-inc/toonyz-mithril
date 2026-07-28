"""Shared warn-only judge-QA harness (#673).

Foundation for the Path B judge gates (#674-#677, epic #672). One entry point,
`run_judge_gate`, that every gate handler calls post-completion, fire-and-forget
style, mirroring `eval_generation.run_eval_for_job`.

Never raises: any exception from the caller-supplied `judge_fn` or from the
Firestore write is caught and logged, so the parent job's `completed` status
is never affected. No judge output ever triggers a reroll — reroll is
deterministic-only (#664). Verdicts are written to the existing `eval_scores`
job subcollection; the deterministic `qa_report` is never touched.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from app.core.judge_sampling import should_sample

logger = logging.getLogger(__name__)

JudgeFn = Callable[[], Awaitable[dict[str, Any]]]


async def run_judge_gate(
    job_id: str,
    gate: str,
    judge_fn: JudgeFn,
    enabled: bool,
    sample_rate: float,
) -> None:
    """Run one warn-only judge gate and persist its sampled verdict. Never raises.

    `judge_fn` is only invoked when `enabled` is True and `job_id` is sampled
    at `sample_rate` (see `should_sample`). It must return a dict with
    `verdict`/`reason`/`model` keys — any other shape is tolerated (missing
    keys persist as None). An optional `details` value is persisted verbatim
    for gates whose verdict isn't self-explanatory (Gate 4's dual-model
    per-question answers, #677); gates that omit it store None.
    """
    if not enabled:
        logger.info("[JUDGE_QA] gate=%s disabled, skipping job %s", gate, job_id)
        return

    sampled = should_sample(job_id, sample_rate)
    if not sampled:
        logger.info(
            "[JUDGE_QA] gate=%s job %s not sampled (rate=%s)", gate, job_id, sample_rate
        )
        return

    verdict_doc: dict[str, Any] = {
        "gate": gate,
        "sampled": True,
        "verdict": None,
        "reason": None,
        "model": None,
        "details": None,
        "evaluated_at": datetime.now(tz=timezone.utc).isoformat(),
    }

    try:
        result = await judge_fn()
        verdict_doc["verdict"] = result.get("verdict")
        verdict_doc["reason"] = result.get("reason")
        verdict_doc["model"] = result.get("model")
        verdict_doc["details"] = result.get("details")
    except Exception as exc:  # noqa: BLE001
        logger.warning("[JUDGE_QA] gate=%s judge_fn raised for job %s: %s", gate, job_id, exc)
        verdict_doc["verdict"] = "error"
        verdict_doc["reason"] = f"judge error: {exc}"

    try:
        from app.services.firestore import get_job_queue_service
        job_queue_service = get_job_queue_service()
        await job_queue_service.write_judge_verdict(job_id, gate, verdict_doc)
        logger.info("[JUDGE_QA] gate=%s wrote verdict for job %s", gate, job_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "[JUDGE_QA] write_judge_verdict failed for gate=%s job=%s: %s", gate, job_id, exc
        )
