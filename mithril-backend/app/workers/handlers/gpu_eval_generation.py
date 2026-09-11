"""GPU evaluator dispatch (#868, WP2 of the AWS GPU eval lane).

Runs in the GPU worker container, consumed off `gpu_broker`'s "mithril_eval_gpu" queue.
Dispatches by `gpu_eval_evaluator` name to the module that owns that evaluator (WP5's VLM
intent check, WP7's revision check, ...); this file only owns the plumbing — the gate, job
status, dispatch, and mirroring the result onto the evaluated job's `eval_scores`
subcollection in the same `verdict_doc` shape `judge_qa.run_judge_gate` already writes
there, so `judge_rollup.py` (#870) works over GPU verdicts without a second code path.

Every evaluator is gated the same way the Path B judge gates are: a
`gpu_eval_{name}_enabled` flag and a `gpu_eval_{name}_sample_rate` in `config.py`, both
resolved here so the chaining site never reimplements them and two evaluators cannot end
up with two different answers about what "off" means. An evaluator with no flags is
disabled — a new one is inert until someone opts it in deliberately. Sampling keys on the
*evaluated* job, not this one, so a given source job is consistently in or out of the
sample across gates and across re-runs.

Only a `noop` evaluator is registered today — enough to prove a verdict travels
API -> Redis -> GPU container -> Firestore with no GPU present. Real evaluators register
themselves here as WP5/WP7 land; this module must not grow evaluator logic of its own.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Awaitable, Callable

from app.config import get_settings
from app.core.judge_sampling import should_sample

logger = logging.getLogger(__name__)

EvaluatorFn = Callable[[dict], Awaitable[dict]]


async def _noop_evaluator(payload: dict) -> dict:
    """Proves the lane end-to-end. Always `not_applicable` — it asserts nothing about
    the evaluated clip, so it must never be mistaken for a real verdict."""
    return {
        "verdict": "not_applicable",
        "reason": "noop evaluator (#868 WP2 plumbing) — no real check ran",
        "model": None,
        "details": {"payload_keys": sorted(payload.keys())},
    }


EVALUATORS: dict[str, EvaluatorFn] = {
    "noop": _noop_evaluator,
}

# Residency (#868 amendment): which queue/GPU pool an evaluator belongs to. This is a
# fact about the evaluator (checkpoint size, whether it can share a consumer), not a
# deployment knob, so it lives here in code rather than in config.py. "vlm" is the
# default residency — an evaluator missing from this map (there shouldn't be any) still
# resolves to "vlm" in `resolve_queue_residency` rather than raising, so a residency typo
# degrades to "runs on the busier queue" instead of "never runs."
EVALUATOR_QUEUE: dict[str, str] = {
    "noop": "vlm",
}


def resolve_queue_residency(evaluator: str) -> str:
    """Return "vlm" or "light" for `evaluator`. Unknown evaluators default to "vlm"."""
    return EVALUATOR_QUEUE.get(evaluator, "vlm")


def resolve_gpu_task(evaluator: str):
    """Return the bound Taskiq task for `evaluator`'s residency.

    Import stays local to dodge the gpu_broker/gpu_tasks <-> handler import cycle
    (`gpu_tasks._run_gpu_eval_job` imports this module).
    """
    from app.workers.gpu_tasks import process_gpu_eval_job, process_gpu_eval_job_light

    return process_gpu_eval_job_light if resolve_queue_residency(evaluator) == "light" else process_gpu_eval_job


def resolve_gate(evaluator: str) -> tuple[bool, float]:
    """Return (enabled, sample_rate) for one evaluator from settings.

    Absent flags mean disabled. `getattr` rather than a dict so each evaluator's pair is
    a real, greppable settings field with its own comment, matching the judge_gate* block.
    """
    settings = get_settings()
    enabled = bool(getattr(settings, f"gpu_eval_{evaluator}_enabled", False))
    sample_rate = float(getattr(settings, f"gpu_eval_{evaluator}_sample_rate", 0.0))
    return enabled, sample_rate


async def process_gpu_eval(job_id: str) -> dict:
    """Run one gpu_eval job: gate it, dispatch to its evaluator, write the verdict to the
    evaluated job's eval_scores subcollection, and mark this job's own doc COMPLETED.

    Raises on any failure (unknown evaluator, missing job, write failure) — the caller
    (`gpu_tasks.process_gpu_eval_job`) is what swallows it into a FAILED status instead
    of a DLQ entry / crash loop.

    A gated-out or cancelled run is not a failure: the job completes, and no verdict is
    written to the source job. A missing verdict must never be readable as a pass.
    """
    from app.models.job import JobStatus, JobType
    from app.services.firestore import get_job_queue_service

    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        raise ValueError(f"gpu_eval job {job_id} not found")
    if job.type != JobType.GPU_EVAL:
        raise ValueError(f"job {job_id} is not a gpu_eval job (type={job.type})")

    evaluator_name = job.gpu_eval_evaluator or ""
    evaluator_fn = EVALUATORS.get(evaluator_name)
    if evaluator_fn is None:
        raise ValueError(
            f"unknown gpu_eval evaluator {evaluator_name!r} (known: {sorted(EVALUATORS)})"
        )

    source_job_id = job.gpu_eval_source_job_id

    enabled, sample_rate = resolve_gate(evaluator_name)
    if not enabled:
        logger.info(f"[GPU-EVAL] evaluator={evaluator_name} disabled, skipping job {job_id}")
        return await _finish_without_verdict(job_id, evaluator_name, source_job_id, "disabled")

    # Sample on the evaluated job so a source job is consistently in or out across gates.
    if source_job_id and not should_sample(source_job_id, sample_rate):
        logger.info(
            f"[GPU-EVAL] evaluator={evaluator_name} source job {source_job_id} "
            f"not sampled (rate={sample_rate}), skipping job {job_id}"
        )
        return await _finish_without_verdict(job_id, evaluator_name, source_job_id, "not_sampled")

    if await _cancellation_requested(job_queue_service, job_id):
        logger.info(f"[GPU-EVAL] job {job_id} cancelled before dispatch")
        await job_queue_service.update_job_status(job_id, JobStatus.CANCELLED, progress=0.0)
        return {"evaluator": evaluator_name, "source_job_id": source_job_id, "status": "cancelled"}

    await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

    payload = job.gpu_eval_payload or {}
    result = await evaluator_fn(payload)

    # A real evaluator (WP5's self-consistency voting especially) runs long enough that a
    # cancel can land mid-dispatch. Honour it rather than writing a verdict nobody wants.
    if await _cancellation_requested(job_queue_service, job_id):
        logger.info(f"[GPU-EVAL] job {job_id} cancelled during dispatch; verdict discarded")
        await job_queue_service.update_job_status(job_id, JobStatus.CANCELLED, progress=0.0)
        return {"evaluator": evaluator_name, "source_job_id": source_job_id, "status": "cancelled"}

    verdict_doc = {
        "gate": evaluator_name,
        "sampled": True,
        "verdict": result.get("verdict"),
        "reason": result.get("reason"),
        "model": result.get("model"),
        "details": result.get("details"),
        "evaluated_at": datetime.now(tz=timezone.utc).isoformat(),
        "source": "gpu_eval",
        "gpu_eval_job_id": job_id,
    }

    if source_job_id:
        await job_queue_service.write_judge_verdict(source_job_id, evaluator_name, verdict_doc)
        logger.info(
            f"[GPU-EVAL] evaluator={evaluator_name} wrote verdict for source job {source_job_id}"
        )
    else:
        logger.warning(f"[GPU-EVAL] job {job_id} has no gpu_eval_source_job_id; verdict not mirrored")

    await job_queue_service.update_gpu_eval_job(job_id, status=JobStatus.COMPLETED, verdict=verdict_doc)

    return {"evaluator": evaluator_name, "source_job_id": source_job_id, "verdict": verdict_doc}


async def _cancellation_requested(job_queue_service, job_id: str) -> bool:
    """Re-read the job doc for the cancel flag, same as every long-running handler
    (e.g. `direction_analysis_generation.py:254`)."""
    refreshed = await job_queue_service.get_job(job_id)
    return bool(refreshed and refreshed.cancellation_requested)


async def _finish_without_verdict(
    job_id: str, evaluator: str, source_job_id: str | None, skip_reason: str
) -> dict:
    """Complete a gated-out gpu_eval job without touching the source job's eval_scores.

    The skip is recorded on this job's own doc only. Nothing goes to `eval_scores`: a
    "skipped" entry there would enter the `judge_rollup` sample size and dilute the very
    fire-rate the gate exists to measure.
    """
    from app.models.job import JobStatus
    from app.services.firestore import get_job_queue_service

    skip_doc = {
        "gate": evaluator,
        "sampled": False,
        "skip_reason": skip_reason,
        "evaluated_at": datetime.now(tz=timezone.utc).isoformat(),
        "source": "gpu_eval",
        "gpu_eval_job_id": job_id,
    }
    await get_job_queue_service().update_gpu_eval_job(
        job_id, status=JobStatus.COMPLETED, verdict=skip_doc
    )
    return {"evaluator": evaluator, "source_job_id": source_job_id, "skipped": skip_reason}
