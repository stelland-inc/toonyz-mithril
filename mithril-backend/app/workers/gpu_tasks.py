"""Task entry points on the GPU broker (#868, WP2).

Mirrors the swallow-everything shape of `tasks.py`'s judge-gate tasks
(`run_gate7_judge_job` et al.): a GPU evaluator failure must never DLQ or affect the
source job it evaluates. Unlike those, `gpu_eval` is itself a tracked job (submit/status/
cancel exist so a stuck run is queryable and cancellable) — so on failure this writes
FAILED onto its *own* job doc, then still returns normally instead of re-raising.
"""

import logging

from app.observability import isolate_job_scope
from app.workers.gpu_broker import gpu_broker

logger = logging.getLogger(__name__)


@gpu_broker.task
@isolate_job_scope
async def process_gpu_eval_job(job_id: str) -> dict:
    """
    GPU evaluator task. Runs in the GPU worker container, consuming
    "mithril_eval_gpu" — never the CPU worker's "mithril_jobs" queue.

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
