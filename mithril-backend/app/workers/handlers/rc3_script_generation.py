"""RC3 story understanding (01) + adaptation script (02) handler (#980).

Orchestration only; the pure logic is `app/core/rc3_script.py` and the prompts are
`app/prompts/rc3_templates.py`. One job runs 01, then 02, checks the script with the
package's `check_script`, renders the two views, and writes the run doc
`projects/{projectId}/rc3Runs/{jobId}`.

No credit calls: this is an internal admin test lane (spec D5).
Every call's request and reply goes to S3 under `rc3/{projectId}/{runId}/`; the run doc
holds the payloads and the S3 keys only (1 MiB doc limit).
"""

import json
import logging
import time
from typing import Any

from app.config import get_settings
from app.core import rc3_script
from app.core.llm_stage_selection import resolve_max_output_tokens, resolve_stage_llm
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.prompts.rc3_templates import (
    ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT,
    ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
)
from app.providers.llm import get_llm_provider
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.services.s3 import download_text_object, upload_json_object
from app.workers.handlers.original_dialogue import load_id_converter_doc

logger = logging.getLogger(__name__)
settings = get_settings()

SUPPORTED_PROVIDERS = ("gemini", "anthropic")
# Output ceiling asked for on both calls; clamped per model by resolve_max_output_tokens.
MAX_OUTPUT_TOKENS = 65536
# Gemini only: send the package schema through `response_json_schema`. Fallback if the
# provider rejects it is JSON mode with the schema in the prompt (plan step 5).
GEMINI_SCHEMA_FORMAT = "json_schema"


def _thinking_budget_for(model: str) -> int | None:
    """Gemini pro models reject thinking_budget=0; same rule Story Adaptation applies."""
    return None if "pro" in model.lower() else 0


class _RunStoppedError(Exception):
    """End the run early; the failure is already recorded on the run."""


class _RunRecorder:
    """Accumulates the run doc's `calls` list and writes it after every call."""

    def __init__(self, project_id: str, run_id: str) -> None:
        self.project_id = project_id
        self.run_id = run_id
        self.s3_prefix = f"rc3/{project_id}/{run_id}"
        self.calls: list[dict[str, Any]] = []

    async def update(self, fields: dict[str, Any]) -> None:
        await get_rc3_run_service().update_run(self.project_id, self.run_id, fields)

    async def record_call(
        self,
        *,
        stage: str,
        file_name: str,
        prompt_version: str,
        request: dict[str, Any],
        reply: Any,
        usage: dict[str, int] | None,
        latency_ms: int,
        status: str,
        error: str | None,
    ) -> None:
        s3_key = f"{self.s3_prefix}/{file_name}"
        await upload_json_object(
            s3_key,
            {"stage": stage, "request": request, "response": reply, "error": error},
        )
        self.calls.append(
            {
                "stage": stage,
                "s3Key": s3_key,
                "promptVersion": prompt_version,
                "usage": usage,
                "latencyMs": latency_ms,
                "status": status,
            }
        )
        await self.update({"calls": self.calls})


async def _call_stage(
    recorder: _RunRecorder,
    *,
    provider: Any,
    provider_id: str,
    model: str,
    api_key: str,
    template: Any,
    stage: str,
    schema_name: str,
    file_name: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """One structured call. Returns the full-schema-valid reply, else records and raises _RunStoppedError.

    Records the call (request, reply, usage, latency) in every outcome.
    """
    system_text = template.render()
    user_text = json.dumps(payload, ensure_ascii=False)
    if provider_id == "gemini":
        schema = rc3_script.gemini_schema(schema_name)
        extra: dict[str, Any] = {"schema_format": GEMINI_SCHEMA_FORMAT}
    else:
        schema = rc3_script.full_schema(schema_name)
        extra = {}
    request = {
        "provider": provider_id,
        "model": model,
        "system": system_text,
        "user": payload,
        "schema": schema,
    }

    started = time.monotonic()
    reply: Any = None
    usage: dict[str, int] | None = None
    error: str | None = None
    try:
        reply, raw_usage = await provider.generate_structured(
            model,
            user_text,
            schema,
            api_key=api_key,
            system_instruction=system_text,
            max_output_tokens=resolve_max_output_tokens(model, MAX_OUTPUT_TOKENS),
            thinking_budget=_thinking_budget_for(model),
            meta={"stage": stage, "prompt_version": template.version},
            **extra,
        )
        usage = {
            "inputTokens": raw_usage.input_tokens,
            "outputTokens": raw_usage.output_tokens,
            "totalTokens": raw_usage.total_tokens,
        }
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        logger.exception(f"[RC3-SCRIPT] {stage} provider call failed")

    latency_ms = int((time.monotonic() - started) * 1000)

    if error is None:
        schema_errors = rc3_script.validate(schema_name, reply)
        if schema_errors:
            error = "Reply does not match the schema: " + ", ".join(schema_errors[:10])

    await recorder.record_call(
        stage=stage,
        file_name=file_name,
        prompt_version=template.version,
        request=request,
        reply=reply,
        usage=usage,
        latency_ms=latency_ms,
        status="failed" if error else "ok",
        error=error,
    )
    if error:
        await recorder.update({"status": "failed", "error": {"stage": stage, "message": error}})
        raise _RunStoppedError(error)
    return reply


async def process_rc3_script(job_id: str) -> dict:
    """Run RC3 01 then 02 for one job and write the run doc."""
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[RC3-SCRIPT] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    recorder = _RunRecorder(job.project_id, job_id)

    async def fail(code: str, message: str) -> dict:
        await recorder.update({"status": "failed", "error": {"stage": None, "message": message}})
        await job_queue_service.fail_job(job_id, code, message, retryable=False)
        return {"job_id": job_id, "status": "failed", "error": message}

    try:
        text = await download_text_object(job.rc3_text_s3_key) if job.rc3_text_s3_key else ""
    except Exception as exc:
        return await fail(
            "source_text_unavailable",
            f"Failed to read source text: {type(exc).__name__}: {exc}",
        )
    if not text.strip():
        return await fail("invalid_request", "No source text provided")

    try:
        provider_id, model = resolve_stage_llm(
            "story_adaptation",
            settings.story_adaptation_llm_provider,
            settings.story_adaptation_llm_model,
            job.llm_provider,
        )
    except ValueError as exc:
        return await fail("invalid_request", str(exc))
    if provider_id not in SUPPORTED_PROVIDERS:
        return await fail(
            "invalid_request",
            f"RC3 script supports gemini and anthropic only; resolved provider is {provider_id!r}",
        )
    api_key = settings.gemini_api_key or ""
    if provider_id == "gemini" and not api_key:
        return await fail("invalid_request", "No Gemini API key configured")

    state_machine = JobStateMachine(job_id, job.status)
    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

    paragraphs = rc3_script.split_paragraphs(text)
    id_converter_doc = await load_id_converter_doc(job.project_id, f"[RC3-SCRIPT] Job {job_id}")
    glossary = (id_converter_doc or {}).get("glossary") or []
    brief = job.rc3_brief or {}

    await recorder.update(
        {
            "model": {"provider": provider_id, "model": model},
            "source.s3Key": job.rc3_text_s3_key,
            "source.paragraphCount": len(paragraphs),
        }
    )

    provider = get_llm_provider(provider_id)

    try:
        story_reply = await _call_stage(
            recorder,
            provider=provider,
            provider_id=provider_id,
            model=model,
            api_key=api_key,
            template=ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
            stage="rc3_story_understanding",
            schema_name="story",
            file_name="01_story_understanding.json",
            payload={
                "brief": brief,
                "source_bundle": rc3_script.build_source_bundle(paragraphs, glossary),
                "previous_state": None,
            },
        )
        if story_reply["status"] == "blocked":
            await recorder.update({"status": "blocked", "storyIssues": story_reply["issues"]})
            await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
            return {"job_id": job_id, "status": "completed", "run_status": "blocked"}

        story_pack = story_reply["payload"]
        await recorder.update({"storyPack": story_pack, "storyIssues": story_reply["issues"]})

        current = await job_queue_service.get_job(job_id)
        if current and current.cancellation_requested:
            await recorder.update(
                {"status": "failed", "error": {"stage": None, "message": "cancelled"}}
            )
            await job_queue_service.update_job_status(job_id, JobStatus.CANCELLED)
            return {"job_id": job_id, "status": "cancelled"}

        script_reply = await _call_stage(
            recorder,
            provider=provider,
            provider_id=provider_id,
            model=model,
            api_key=api_key,
            template=ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT,
            stage="rc3_adaptation_script",
            schema_name="adaptation",
            file_name="02_adaptation_script.json",
            payload={
                "brief": brief,
                "StoryPack": story_pack,
                "editorial_contract": rc3_script.build_editorial_contract(paragraphs, story_pack),
                "source": paragraphs,
                "timing_feedback": None,
            },
        )
    except _RunStoppedError as stop:
        await job_queue_service.fail_job(job_id, "provider_error", str(stop), retryable=False)
        return {"job_id": job_id, "status": "failed", "error": str(stop)}

    script_issues = script_reply["issues"]
    if script_reply["status"] == "blocked":
        await recorder.update({"status": "blocked", "scriptIssues": script_issues})
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
        return {"job_id": job_id, "status": "completed", "run_status": "blocked"}

    script = script_reply["payload"]
    check_errors = rc3_script.run_check_script(script, paragraphs, story_pack)
    views = rc3_script.render_views(script, story_pack)
    await recorder.update(
        {
            "status": "ready",
            "script": script,
            "scriptIssues": script_issues,
            "checkErrors": check_errors,
            "views": views,
        }
    )
    await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED)
    return {
        "job_id": job_id,
        "status": "completed",
        "run_status": "ready",
        "check_errors": check_errors,
    }
