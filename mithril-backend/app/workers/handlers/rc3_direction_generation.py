"""RC3 direction (03) handler (#981).

Orchestration only; the pure logic is `app/core/rc3_direction.py` and the prompt is
`app/prompts/rc3_templates.py`. One job runs 03 on the run's approved script with the
run's own model, replaces each shot's `asset_ids` from the sheet snapshot, checks the
result with the package's `check_direction`, and writes the direction doc
`projects/{projectId}/rc3Runs/{runId}/directions/{jobId}`.

Each LLM call is booked on the credits ledger (#1014) at its recorded token usage; booking is fail-open.
Every call's request and reply goes to S3 under `rc3/{projectId}/{runId}/direction/{jobId}/`;
the direction doc holds the payloads and the S3 keys only (1 MiB doc limit).
"""

import logging
from typing import Any

from app.config import get_settings
from app.core import rc3_direction, rc3_script
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.prompts.rc3_shot_budget import budget_report
from app.prompts.rc3_shot_rules import multi_framing_shots
from app.prompts.rc3_templates import direction_template
from app.providers.llm import get_llm_provider
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.workers.handlers.rc3_calls import (
    SUPPORTED_PROVIDERS,
    CallRecorder,
    RunStoppedError,
    call_stage,
)

logger = logging.getLogger(__name__)
settings = get_settings()


async def process_rc3_direction(job_id: str) -> dict:
    """Run RC3 03 for one job and write the direction doc."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-DIRECTION] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    project_id = job.project_id
    run_id = job.rc3_run_id or ""

    async def update_direction(fields: dict[str, Any]) -> None:
        await runs.update_direction(project_id, run_id, job_id, fields)

    recorder = CallRecorder(f"rc3/{project_id}/{run_id}/direction/{job_id}", update_direction, job=job)

    async def fail(code: str, message: str) -> dict:
        await update_direction({"status": "failed", "error": {"stage": None, "message": message}})
        await job_queue_service.fail_job(job_id, code, message, retryable=False)
        return {"job_id": job_id, "status": "failed", "error": message}

    # Any exception the steps below do not handle themselves must still end the job and its
    # doc as failed. The task wrapper only logs, so without this a crash left the job
    # GENERATING and the doc in progress, and the stage loaded forever.
    async def steps() -> dict:
        run = await runs.get_run(project_id, run_id) if run_id else None
        direction_doc = await runs.get_direction(project_id, run_id, job_id) if run_id else None
        if not run or not direction_doc:
            return await fail("invalid_request", "RC3 run or direction document not found")
        if (
            not run.get("script")
            or not run.get("storyPack")
            or not (run.get("views") or {}).get("story")
        ):
            return await fail("invalid_request", "The run has no script to direct")
        if run.get("checkErrors"):
            return await fail(
                "invalid_request",
                "The script fails its checks: " + rc3_script.check_error_message(run),
            )

        model_info = run.get("model") or {}
        provider_id = model_info.get("provider")
        model = model_info.get("model")
        if not provider_id or not model:
            return await fail("invalid_request", "The run does not record the model that wrote it")
        if provider_id not in SUPPORTED_PROVIDERS:
            return await fail(
                "invalid_request",
                f"RC3 direction supports gemini and anthropic only; the run used {provider_id!r}",
            )
        api_key = settings.gemini_api_key or ""
        if provider_id == "gemini" and not api_key:
            return await fail("invalid_request", "No Gemini API key configured")

        state_machine = JobStateMachine(job_id, job.status)
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

        await update_direction({"model": {"provider": provider_id, "model": model}})

        try:
            reply = await call_stage(
                recorder,
                provider=get_llm_provider(provider_id),
                provider_id=provider_id,
                model=model,
                api_key=api_key,
                template=direction_template(
                    settings.rc3_one_framing_enabled, settings.rc3_shot_budget_enabled
                ),
                stage="rc3_direction",
                schema_name="direction",
                file_name="03_direction.json",
                payload=rc3_direction.direction_payload(run),
            )
        except RunStoppedError as stop:
            await job_queue_service.fail_job(job_id, "provider_error", str(stop), retryable=False)
            return {"job_id": job_id, "status": "failed", "error": str(stop)}

        issues = reply["issues"]
        if reply["payload"] is None:
            await update_direction({"status": reply["status"], "issues": issues})
            await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
            return {"job_id": job_id, "status": "completed", "direction_status": reply["status"]}

        assets = direction_doc.get("assets") or []
        direction = rc3_direction.link_asset_ids(
            reply["payload"], run["script"], assets, run.get("sourceItemRefs")
        )
        check_errors = rc3_direction.run_check_direction(direction, run["script"], assets)
        await update_direction(
            {
                "status": reply["status"],
                "direction": direction,
                "issues": issues,
                "checkErrors": check_errors,
                "directionDigest": rc3_direction.direction_digest(direction),
                # Warn-only (batch 1): shots whose text still describes a cut or a 2nd framing.
                **(
                    {"framingWarnings": multi_framing_shots(direction)}
                    if settings.rc3_one_framing_enabled
                    else {}
                ),
                # Warn-only (batch 2): the shot count against target / 5 shots, within 15 %.
                **(
                    {
                        "shotBudget": budget_report(
                            direction, (run.get("brief") or {}).get("target_duration_sec")
                        )
                    }
                    if settings.rc3_shot_budget_enabled
                    else {}
                ),
            }
        )
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {
            "job_id": job_id,
            "status": "completed",
            "direction_status": reply["status"],
            "check_errors": check_errors,
        }

    try:
        return await steps()
    except Exception as exc:
        logger.exception(f"[RC3-DIRECTION] Job {job_id} crashed: {exc}")
        return await fail("internal_error", f"{type(exc).__name__}: {exc}")
