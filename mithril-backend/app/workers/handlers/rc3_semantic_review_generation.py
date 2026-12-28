"""RC3 semantic review (07) handler (#1059).

One job makes one model call that compares a ready script's meaning with its source, and writes the reply to
``projects/{projectId}/rc3Runs/{runId}/semanticReviews/{jobId}``. Advisory: the run document is read, never written, so
no failure here can reach the script. The pure logic is ``app/core/rc3_semantic_review.py``.

The call is booked on the credits ledger by ``call_stage`` (#1014), also when the reply fails the schema.
"""

import logging
import uuid
from typing import Any

from app.config import get_settings
from app.core import credit_limit, rc3_auto_start, rc3_fidelity, rc3_script
from app.core import rc3_semantic_review as core
from app.core.model_routing import route_for_call
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus
from app.observability import bind_job_context
from app.prompts.rc3_language import SEMANTIC_REVIEW
from app.prompts.rc3_templates import ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT as PROMPT
from app.prompts.rc4_script_scene_rules import with_scene_rules
from app.providers.llm import get_llm_provider
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.services.s3 import download_text_object
from app.workers.handlers.rc3_calls import (
    OUTPUT_LANGUAGE_UNAVAILABLE,
    SUPPORTED_PROVIDERS,
    CallRecorder,
    OutputLanguageUnavailableError,
    RunStoppedError,
    call_stage,
    spend_decision,
    stage_template,
)

logger = logging.getLogger(__name__)

STAGE = "rc3_semantic_review"
# The fidelity contract could not be read; the review goes on without it, as the script did.
CONTRACT_UNREADABLE = {"skipped": "unreadable"}


async def process_rc3_semantic_review(job_id: str) -> dict:
    """Review one script and write its review document."""
    queue = get_job_queue_service()
    job = await queue.get_job(job_id)
    if not job:
        logger.error(f"[RC3-REVIEW] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    runs = get_rc3_run_service()
    run_id = job.rc3_run_id or ""

    async def update_review(fields: dict[str, Any]) -> None:
        # Every write of this job, ``call_stage``'s failure included, goes to the review and never to the run.
        await runs.update_semantic_review(job.project_id, run_id, job_id, fields)

    async def fail(code: str, message: str) -> dict:
        await update_review(
            {"status": core.FAILED, "error": {"stage": None, "code": code, "message": message}}
        )
        await queue.fail_job(job_id, code, message, retryable=False)
        return {"job_id": job_id, "status": "failed", "error": message}

    try:
        return await _review(job, runs, queue, update_review, fail)
    except Exception as exc:
        logger.exception(f"[RC3-REVIEW] Job {job_id} crashed")
        return await fail("internal_error", f"{type(exc).__name__}: {exc}")


async def _contract(runs: Any, job: Any, run: dict[str, Any], text: str) -> tuple[Any, Any]:
    """``(contract, skip record)`` by the edit route's rule; a contract that cannot be read is skipped."""
    if not get_settings().rc3_fidelity_contract_enabled:
        return None, None
    try:
        stored = await runs.get_fidelity_contract(
            job.project_id, (run.get("source") or {}).get("partIndex") or 0
        )
    except Exception:
        logger.warning(f"[RC3-REVIEW] Job {job.id}: could not read the fidelity contract", exc_info=True)
        return None, CONTRACT_UNREADABLE
    return rc3_fidelity.select_contract(stored, rc3_fidelity.run_story(run, text))


async def _review(job: Any, runs: Any, queue: Any, update_review: Any, fail: Any) -> dict:
    settings = get_settings()
    run_id = job.rc3_run_id or ""

    # A job put back on the queue after its work was done must not pay for a second call.
    existing = await runs.get_semantic_review(job.project_id, run_id, job.id) or {}
    if existing.get("status") in core.TERMINAL:
        if existing["status"] == core.FAILED:
            message = (existing.get("error") or {}).get("message") or "The review failed"
            await queue.fail_job(job.id, "provider_error", message, retryable=False)
            return {"job_id": job.id, "status": "failed", "error": message}
        await queue.update_job_status(job.id, JobStatus.COMPLETED)
        return {"job_id": job.id, "status": "completed", "review_status": existing["status"]}

    # 12-17: task content_review (Sol on OpenAI; an explicit RC3_SEMANTIC_REVIEW_LLM_* still wins).
    route = route_for_call(
        "content_review", settings.rc3_semantic_review_llm_provider, settings.rc3_semantic_review_llm_model,
        legacy=("rc3_semantic_review_llm_provider", "rc3_semantic_review_llm_model"))
    provider_id, model = route.provider, route.model
    if provider_id not in SUPPORTED_PROVIDERS:
        return await fail(
            "invalid_request",
            f"RC3 semantic review supports {', '.join(SUPPORTED_PROVIDERS)} only; resolved provider is {provider_id!r}",
        )
    api_key = settings.gemini_api_key or ""
    if provider_id == "gemini" and not api_key:
        return await fail("invalid_request", "No Gemini API key configured")
    if provider_id == "anthropic" and not _anthropic_key(settings):
        return await fail("invalid_request", "No Anthropic API key configured")
    if provider_id == "openai" and not _openai_key(settings):
        return await fail("invalid_request", "No OpenAI API key configured")

    run = await runs.get_run(job.project_id, run_id)
    if run is None or run.get("status") != "ready":
        return await fail("invalid_request", "The run is not a ready script")

    JobStateMachine(job.id, job.status).transition_to(JobStatus.GENERATING)
    await queue.update_job_status(job.id, JobStatus.GENERATING)

    if core.script_digest(run) != job.rc3_script_digest:
        # D12: the script was edited while this waited; a review of the old one is not paid for.
        await update_review({"status": core.SUPERSEDED})
        await queue.update_job_status(job.id, JobStatus.COMPLETED)
        return {"job_id": job.id, "status": "completed", "review_status": core.SUPERSEDED}

    s3_key = (run.get("source") or {}).get("s3Key")
    try:
        text = await download_text_object(s3_key) if s3_key else ""
    except Exception as exc:
        return await fail(
            "source_text_unavailable", f"Failed to read source text: {type(exc).__name__}: {exc}"
        )
    if not text.strip():
        return await fail("source_text_unavailable", "The run has no source text")
    paragraphs = rc3_script.split_paragraphs(text, rc3_script.paragraph_split_mode(run))

    contract, skipped = await _contract(runs, job, run, text)
    previous = core.previous_review(
        await runs.list_semantic_reviews(job.project_id, run_id), job.rc3_script_digest
    )
    recorder = CallRecorder(
        f"rc3/{job.project_id}/{run_id}/semantic-reviews/{job.id}", update_review, job=job
    )
    try:
        base = with_scene_rules(PROMPT, SEMANTIC_REVIEW) if settings.rc4_script_scene_rules_enabled else PROMPT
        template = await stage_template(recorder, base)
    except OutputLanguageUnavailableError as exc:
        logger.warning(f"[RC3-REVIEW] Job {job.id}: could not read the output language: {exc}")
        return await fail(OUTPUT_LANGUAGE_UNAVAILABLE, OUTPUT_LANGUAGE_UNAVAILABLE)
    await update_review(
        {
            "provider": provider_id,
            "model": model,
            "promptVersion": template.version,
            "contractDigest": (contract or {}).get("digest"),
            "contractSkipped": skipped,
            "previousReviewId": previous["id"] if previous else None,
        }
    )

    try:
        reply = await call_stage(
            recorder,
            provider=get_llm_provider(provider_id),
            provider_id=provider_id,
            model=model,
            api_key=api_key,
            template=template,
            stage=STAGE,
            schema_name="review",
            file_name="07_semantic_review.json",
            payload=core.build_payload(run, paragraphs, contract, previous),
            validator=core.reply_errors,
        )
    except RunStoppedError as stop:
        # ``call_stage`` already marked the review failed.
        await queue.fail_job(job.id, "provider_error", str(stop), retryable=False)
        return {"job_id": job.id, "status": "failed", "error": str(stop)}

    await update_review(core.reply_fields(reply))
    await queue.update_job_status(job.id, JobStatus.COMPLETED)
    return {"job_id": job.id, "status": "completed", "review_status": core.DONE}


def _openai_key(settings: Any) -> str:
    """The key the OpenAI provider will resolve for itself."""
    import os

    return settings.openai_api_key or os.environ.get("OPENAI_API_KEY", "")


def _anthropic_key(settings: Any) -> str:
    """The key the Anthropic provider will resolve for itself."""
    import os

    return settings.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY", "")


# --- starting a review ------------------------------------------------------------------


async def enqueue(job: Any) -> None:
    """Queue a created review. When queueing fails the review and its job are marked failed, so the page offers
    another one and the job holds no balance; the error is raised again."""
    from app.workers.tasks import process_rc3_semantic_review_job

    try:
        await process_rc3_semantic_review_job.kiq(job.id)
    except Exception as exc:
        message = f"The review could not be queued: {type(exc).__name__}"
        try:
            await get_rc3_run_service().update_semantic_review(
                job.project_id,
                job.rc3_run_id,
                job.id,
                {"status": core.FAILED, "error": {"stage": None, "code": "queue_failed", "message": message}},
            )
            await get_job_queue_service().fail_job(job.id, "queue_failed", message, retryable=False)
        except Exception:
            logger.warning(f"[RC3-REVIEW] could not mark {job.id} failed", exc_info=True)
        raise


async def start_automatic(script_job: Any, digest: str | None) -> None:
    """D6: start the one automatic review of a script that just became ready. Fail-open: never raises.

    The lock is claimed before anything is created and never released, so a replayed script job starts no second
    review of the same script. The account that made the script pays (D9).
    """
    if not digest:
        return
    try:
        await _start_automatic(script_job, digest)
    except Exception:
        logger.warning(f"[RC3-REVIEW] automatic review of run {script_job.id} not started", exc_info=True)


async def _start_automatic(script_job: Any, digest: str) -> None:
    runs = get_rc3_run_service()
    # The script job's id is the run id.
    project_id, run_id, user_id = script_job.project_id, script_job.id, script_job.user_id
    key = rc3_auto_start.lock_key("semantic_review", run_id, digest)
    claimed = await runs.claim_auto_start(
        project_id,
        run_id,
        key,
        {
            "stage": "semantic_review",
            "trigger": "script_ready",
            "upstreamId": run_id,
            "upstreamDigest": digest,
            "jobId": None,
            "status": "started",
            "createdBy": user_id,
        },
    )
    if not claimed:
        return

    if get_settings().credit_limit_enabled:
        estimate = credit_limit.estimate_usd(STAGE)
        decision = await spend_decision(user_id, estimate, script_job.id)
        if not decision.allowed:
            # D7: no job; the page says why and offers a review by hand.
            await runs.create_semantic_review(
                project_id,
                run_id,
                str(uuid.uuid4()),
                {
                    **core.new_document(digest, core.AUTO, user_id),
                    "status": core.NOT_RUN,
                    "refusalCode": decision.code,
                },
            )
            await runs.finish_auto_start(project_id, run_id, key, None, status="skipped")
            return

    job = await get_job_queue_service().create_rc3_semantic_review_job(
        project_id, run_id, digest, user_id, core.AUTO
    )
    await enqueue(job)
    await runs.finish_auto_start(project_id, run_id, key, job.id)
