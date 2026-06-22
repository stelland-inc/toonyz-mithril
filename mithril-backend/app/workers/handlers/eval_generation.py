"""Live eval hook called after a job completes.

run_eval_for_job must NEVER raise — all exceptions are caught and logged
so the parent job's `completed` status is not affected.
"""
from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

# Add repo root to sys.path so `eval.live_eval` resolves when the eval/
# package is present alongside mithril-backend/ in the same repo checkout.
_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _fallback_schema_error(job_type: str, exc: Exception) -> dict[str, Any]:
    return {
        "check": "schema_validation",
        "job_type": job_type,
        "evaluated_at": datetime.now(tz=timezone.utc).isoformat(),
        "passed": False,
        "error_count": 1,
        "errors": [f"eval error: {exc}"],
    }


def _fallback_judge_skipped(job_type: str, exc: Exception) -> dict[str, Any]:
    return {
        "check": "judge",
        "job_type": job_type,
        "evaluated_at": datetime.now(tz=timezone.utc).isoformat(),
        "skipped": True,
        "skip_reason": f"eval error: {exc}",
    }


async def run_eval_for_job(
    job_id: str,
    job_type: str,
    result_dict: dict[str, Any],
) -> None:
    """Run live eval checks and persist scores to Firestore.

    Safe to call from any handler — never raises.
    """
    settings = get_settings()
    logger.info("[EVAL] run_eval_for_job called: job_id=%s job_type=%s live_eval_enabled=%s",
                job_id, job_type, settings.live_eval_enabled)

    if not settings.live_eval_enabled:
        logger.info("[EVAL] live_eval_enabled=False, skipping eval for job %s", job_id)
        return

    # Import eval adapter — may be absent in production Docker images.
    logger.info("[EVAL] sys.path for import: %s", sys.path[:5])
    try:
        from eval.live_eval import run_judge_check, run_schema_check  # type: ignore[import]
        logger.info("[EVAL] eval.live_eval imported successfully")
    except ImportError as exc:
        logger.warning("[EVAL] eval package not available, skipping: %s", exc)
        return

    openai_api_key = settings.live_eval_openai_api_key or ""
    # Internal eval judge — not user-billable; cost intentionally not recorded to credit ledger.
    judge_model = "gpt-4o"

    # Schema check
    logger.info("[EVAL] running schema check for job %s (job_type=%s)", job_id, job_type)
    try:
        schema_score = run_schema_check(job_type, result_dict)
        logger.info("[EVAL] schema check result: %s", schema_score)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[EVAL] run_schema_check raised for job %s: %s", job_id, exc)
        schema_score = _fallback_schema_error(job_type, exc)

    # Judge check
    logger.info("[EVAL] running judge check for job %s", job_id)
    try:
        judge_score = run_judge_check(
            job_type,
            openai_api_key=openai_api_key,
            judge_model=judge_model,
        )
        logger.info("[EVAL] judge check result: %s", judge_score)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[EVAL] run_judge_check raised for job %s: %s", job_id, exc)
        judge_score = _fallback_judge_skipped(job_type, exc)

    # Persist to Firestore
    logger.info("[EVAL] writing eval scores to Firestore for job %s", job_id)
    try:
        from app.services.firestore import get_job_queue_service
        job_queue_service = get_job_queue_service()
        await job_queue_service.write_eval_scores(job_id, schema_score, judge_score)
        logger.info("[EVAL] eval scores written successfully for job %s", job_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[EVAL] write_eval_scores failed for job %s: %s", job_id, exc)
