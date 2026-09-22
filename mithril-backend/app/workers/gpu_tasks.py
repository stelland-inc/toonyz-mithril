"""Task entry points on the GPU brokers (#868, WP2; residency split #868 amendment).

Mirrors the swallow-everything shape of `tasks.py`'s judge-gate tasks
(`run_gate7_judge_job` et al.): a GPU evaluator failure must never DLQ or affect the
source job it evaluates. Unlike those, `gpu_eval` is itself a tracked job (submit/status/
cancel exist so a stuck run is queryable and cancellable) — so on failure this writes
FAILED onto its *own* job doc, then still returns normally instead of re-raising.

Two entry points, one per queue (`gpu_broker_vlm` / `gpu_broker_light`), both running the
identical body — the queue a job lands on is a residency decision (`EVALUATOR_QUEUE` in
`handlers/gpu_eval_generation.py`), not a difference in how it's processed.
"""

import logging

from app.observability import isolate_job_scope
from app.workers.gpu_broker import gpu_broker_light, gpu_broker_vlm

logger = logging.getLogger(__name__)


async def _run_gpu_eval_job(job_id: str) -> dict:
    """
    GPU evaluator task body. Runs in a GPU worker container, consuming one of
    "mithril_eval_gpu" / "mithril_eval_gpu_light" — never the CPU worker's "mithril_jobs".

    Args:
        job_id: The gpu_eval job's Firestore ID (NOT the job being evaluated —
            that is `JobDocument.gpu_eval_source_job_id`)

    Returns:
        dict with the evaluator's result, or {"status": "gpu_eval_error", ...} on
        failure. Never raises — see module docstring.
    """
    from app.services.firestore import get_job_queue_service
    from app.workers.handlers.gpu_eval_generation import process_gpu_eval

    try:
        result = await process_gpu_eval(job_id)
        logger.info(f"[GPU-EVAL-TASK] Job {job_id} completed")
        return {"job_id": job_id, "status": "completed", **result}
    except Exception as e:
        logger.exception(f"[GPU-EVAL-TASK] Job {job_id} raised unexpectedly")
        try:
            from app.models.job import JobStatus

            await get_job_queue_service().update_gpu_eval_job(
                job_id, status=JobStatus.FAILED, error=str(e)
            )
        except Exception:
            logger.exception(f"[GPU-EVAL-TASK] Job {job_id} also failed to record its own failure")
        return {"job_id": job_id, "status": "gpu_eval_error", "error": str(e)}


@gpu_broker_vlm.task
@isolate_job_scope
async def process_gpu_eval_job(job_id: str) -> dict:
    """VLM-residency entry point (GPU 0-2). Default queue — see `gpu_broker.gpu_broker` alias."""
    return await _run_gpu_eval_job(job_id)


@gpu_broker_light.task
@isolate_job_scope
async def process_gpu_eval_job_light(job_id: str) -> dict:
    """Light-residency entry point (GPU 3): identity/appearance evaluators, no 32B checkpoint."""
    return await _run_gpu_eval_job(job_id)
