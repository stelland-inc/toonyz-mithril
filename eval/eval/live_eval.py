"""Thin importable adapter for live (in-pipeline) eval checks.

These functions are called by the mithril-backend worker after a job
completes, without going through the CLI layer.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from eval.gates.gate1.schema import (
    StoryAdaptationDocument,
    StoryboardResultDoc,
    StorySplitterResultDoc,
)

_MODEL_MAP = {
    "story_adaptation": StoryAdaptationDocument,
    "storyboard": StoryboardResultDoc,
    "story_splitter": StorySplitterResultDoc,
}


def run_schema_check(job_type: str, result_dict: dict[str, Any]) -> dict[str, Any]:
    """Validate *result_dict* against the Pydantic model for *job_type*.

    Returns an EvalScoreSchemaDoc-shaped dict. Never raises.
    """
    base: dict[str, Any] = {
        "check": "schema_validation",
        "job_type": job_type,
        "evaluated_at": datetime.now(tz=timezone.utc).isoformat(),
    }
    model_cls = _MODEL_MAP.get(job_type)
    if model_cls is None:
        return {**base, "passed": True, "error_count": 0, "errors": []}

    try:
        model_cls.model_validate(result_dict)
        return {**base, "passed": True, "error_count": 0, "errors": []}
    except ValidationError as exc:
        errors = [str(e) for e in exc.errors()]
        return {**base, "passed": False, "error_count": len(errors), "errors": errors}
    except Exception as exc:  # noqa: BLE001
        msg = f"Unexpected error during schema check: {exc}"
        return {**base, "passed": False, "error_count": 1, "errors": [msg]}


def run_judge_check(
    job_type: str,
    *,
    openai_api_key: str,
    judge_model: str,
) -> dict[str, Any]:
    """Live judge check — always skipped because there is no control run.

    Returns an EvalScoreJudgeDoc-shaped dict. Never raises, never calls any API.
    """
    return {
        "check": "judge",
        "job_type": job_type,
        "evaluated_at": datetime.now(tz=timezone.utc).isoformat(),
        "skipped": True,
        "skip_reason": "no_control_run",
    }
