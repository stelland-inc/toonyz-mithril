"""ID Converter generation task handlers."""

import asyncio
import copy
import hashlib
import json
import logging
from typing import Any
import time
from datetime import datetime, timezone
from functools import partial

from app.config import get_settings
from app.core.errors import (
    ErrorCode,
    VideoJobError,
    classify_exception,
)
from app.core.character_facts_lint import has_gender_cue, lint_present_variant
from app.core.character_registry import apply_rewrites
from app.core import span_tagging
from app.core.id_converter_boundary import find_variant_flips
from app.core.id_converter_qa import build_id_converter_qa_report, repair_tag_prefixes
from app.core.qa_reroll import select_reroll_targets
from app.core.rate_limiter import distributed_rate_limit
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.workers.completion_guard import (
    cancel_check,
    clear_paid_output,
    complete_job,
    mark_paid_output,
    requeue_or_fail,
    resumable_failure,
    settle_error,
    upload_with_retry,
    write_record,
    write_with_retry,
)
from app.core.validators import validate_id_converter_glossary_output, validate_id_converter_batch_chunk_output
from app.models.job import IdConverterBatchJobSubmitRequest, JobDocument, JobStatus
from app.prompts.id_converter import (
    ACTIVE_ID_CONVERTER_CHUNK_PROMPT,
    ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PLACES_PROMPT,
    ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PROMPT,
    ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT,
    ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_PROMPT,
    ACTIVE_ID_CONVERTER_GLOSSARY_EN_PROMPT,
    ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_EN_PROMPT,
    ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_EN_PROMPT,
    ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT,
)
from app.prompts.id_converter_span import ACTIVE_ID_CONVERTER_SPAN_PROMPT
from app.core.llm_stage_selection import with_effort
from app.core.model_routing import route_for_call
from app.providers.llm import get_llm_provider
from app.providers.llm.gemini import LEAST_THINKING_LEVEL
from app.services.firestore import (
    get_character_registry_service,
    get_id_converter_service,
    get_job_queue_service,
    get_place_registry_service,
)
from app.services.prompt_provenance import record_prompt_call
from app.services.s3 import (
    download_json_object,
    download_text_object,
    get_id_converter_chapter_converted_key,
    get_id_converter_chunk_key,
    get_id_converter_converted_key,
    upload_json_object,
    upload_text_object,
)
from app.observability import bind_job_context, current_job_context

logger = logging.getLogger(__name__)

# S-1: where a glossary or batch result is saved before its job's completed write (named in a failed write's message).
ID_CONVERTER_DOCUMENT = "the project's ID converter document"
settings = get_settings()


def _llm(task: str, provider_attr: str, model_attr: str) -> tuple[Any, str]:
    """12-17: ``(provider, model)`` of a ``task`` call (``app.core.model_routing``). An explicit legacy setting
    (``provider_attr``/``model_attr`` set to a non-default value) still wins, and ``AI_DEFAULT_PROVIDER=gemini`` keeps
    today's call exactly; on OpenAI the provider carries the task's reasoning effort."""
    route = route_for_call(task, getattr(settings, provider_attr), getattr(settings, model_attr),
                           legacy=(provider_attr, model_attr))
    return with_effort(get_llm_provider(route.provider), route.reasoning_effort), route.model


def _routed(provider_attr: str = "id_converter_llm_provider", model_attr: str = "id_converter_llm_model") -> Any:
    """12-17: the route of this module's calls (task id_conversion), for what is booked and recorded: the model that answered."""
    return route_for_call("id_conversion", getattr(settings, provider_attr), getattr(settings, model_attr),
                          legacy=(provider_attr, model_attr))

# Targeted-reroll opt-in for Gate 1 QA rules (#664). MEASURE-FIRST: stays empty
# until >=1 week of observe-only data shows a rule fires often enough to justify
# the reroll cost. Add a rule's `item` name (e.g. "single_protagonist") here —
# and supply the per-unit reroll callbacks to run_targeted_reroll — to enable it.
REROLL_RULES: frozenset[str] = frozenset()

# Audit RC3-01: the project types whose A2 tags by reference when settings.rc3_span_tagging_enabled is on.
# #1209: comics always tag by reference: a rewritten text would break the link from a paragraph to its panel.
RC3_COMIC_PROJECT_TYPES = frozenset({"manga-to-video-rc3", "webtoon-to-video-rc3"})
RC3_PROJECT_TYPES = frozenset({"text-to-video-rc3", "webnovel-trailer-rc3"}) | RC3_COMIC_PROJECT_TYPES
SPAN_MODE = "span"  # S3 path: the model lists references, the backend tags the original (app/core/span_tagging.py)
REPAIR_MODE = "repair"  # legacy inline path: the rewritten chunk keeps only its verifiable tags

# Must stay byte-for-byte identical to the frontend
# (src/components/Mithril/IdConverter/idConverterChunks.ts).
CHUNK_SIZE = 5000


def create_chunks(text: str) -> list[dict]:
    """Split raw text into ~CHUNK_SIZE chunks, breaking on the nearest preceding
    newline when possible.

    Byte-for-byte port of the frontend `createChunks` in
    `src/components/Mithril/IdConverter/idConverterChunks.ts`.

    Returns a list of dicts ``{"originalIndex": i, "originalText": ...}``.
    ``translatedText``/``status`` are intentionally omitted — they are filled in
    by ``JobQueueService.create_id_converter_batch_job``.

    Parity note (JS ``lastIndexOf`` vs Python ``rfind``):
    JS ``text.lastIndexOf("\\n", end)`` searches backward and *allows the match
    to start at index ``end``* (fromIndex is inclusive). Python
    ``str.rfind(sub, start, stop)`` treats ``stop`` as exclusive, so to allow a
    match AT ``end`` we search with ``stop = end + 1`` (clamped to ``len(text)``).
    We also bound the search on the left by ``currentIndex`` so the subsequent
    ``lastNewLine > currentIndex`` check has identical semantics to the JS code.
    """
    chunks: list[dict] = []
    current_index = 0
    length = len(text)

    while current_index < length:
        end = min(current_index + CHUNK_SIZE, length)

        # Try to find the nearest newline to break cleanly
        if end < length:
            # JS: text.lastIndexOf("\n", end) — match may start at `end`,
            # so the Python stop bound is `end + 1` (exclusive), clamped.
            last_new_line = text.rfind("\n", current_index, min(end + 1, length))
            if last_new_line > current_index:
                end = last_new_line + 1

        chunks.append({
            "originalIndex": len(chunks),
            "originalText": text[current_index:end],
        })
        current_index = end

    return chunks


def create_chapter_chunks(texts: list[str]) -> list[dict]:
    """Chunk each chapter on its own, so no chunk spans two chapters (#1035).

    Per chapter this is exactly ``create_chunks``; ``originalIndex`` is renumbered
    globally (0..n-1 across chapters) and each chunk gains ``chapterIndex``, its
    chapter's position in ``texts``. Empty chapters yield no chunks.
    """
    chunks: list[dict] = []
    for chapter_index, text in enumerate(texts):
        for chunk in create_chunks(text):
            chunks.append({
                "originalIndex": len(chunks),
                "originalText": chunk["originalText"],
                "chapterIndex": chapter_index,
            })
    return chunks


class CancellationRequested(Exception):
    """Raised when job cancellation is detected."""
    pass


async def check_cancellation(job_id: str) -> None:
    """
    Check if cancellation has been requested for a job.

    Args:
        job_id: The job ID to check

    Raises:
        CancellationRequested: If cancellation was requested
    """
    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if job and job.cancellation_requested:
        logger.info(f"Cancellation detected for ID converter job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


def _chapter_sources(job: JobDocument) -> list[dict] | None:
    """The job's ordered `[{id, key}]` chapter list, or None for a novel job (#1035).

    getattr: jobs from before #1035 (and test doubles) have no such field.
    """
    return getattr(job, "chapter_sources", None) or None


def _original_record(*, source_text: str | None = None, chapter_sources: list[dict] | None = None,
                     chapter_texts: list[str] | None = None) -> dict:
    """Step 3 M1 H-1: ``JobDocument.rc3_original`` for what this batch read: the SHA-256 of its one file, or of each of its
    chapters in ``chapter_sources`` order. A script run is bound only when the original read again then is exactly this,
    so the record comes from this worker's own read and never from a page."""
    def digest(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    if chapter_sources is not None:
        return {"kind": "chapters", "chapters": [{"id": c.get("id"), "digest": digest(text)}
                                                 for c, text in zip(chapter_sources, chapter_texts or [])]}
    return {"kind": "file", "digest": digest(source_text or "")}


async def _load_chapter_texts(job: JobDocument) -> list[str]:
    """Chapter texts of a Single Chapter job, in `chapter_sources` order (#1035)."""
    _require_pictures_bucket()
    return list(await asyncio.gather(*(
        download_text_object(c["key"], bucket=settings.pictures_bucket)
        for c in (_chapter_sources(job) or [])
    )))


async def _load_source_text(job: JobDocument) -> str:
    """Novel text for a job: inline (legacy) or downloaded from S3 via `source_key` (#895).

    The frontend uploads to PICTURES_BUCKET (`NEXT_PUBLIC_AWS_BUCKET_NAME`).
    """
    if _chapter_sources(job):
        # #1035: one glossary call over every chapter, in row order.
        return "\n\n".join(await _load_chapter_texts(job))
    if job.original_text:
        return job.original_text
    if job.source_key:
        _require_pictures_bucket()
        return await download_text_object(job.source_key, bucket=settings.pictures_bucket)
    return ""


def _require_pictures_bucket() -> None:
    # download/upload_text_object fall back to the videos bucket on an empty value,
    # which would silently miss the frontend's upload.
    if not settings.pictures_bucket:
        raise VideoJobError.invalid_request("PICTURES_BUCKET is not configured")


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    """Get API key for Gemini.

    Priority:
    1. Custom API key passed through task queue
    2. Fallback to environment variable settings
    """
    if custom_api_key:
        return custom_api_key

    if not settings.gemini_api_key:
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


# ============================================================================
# Glossary Analysis
# ============================================================================


# Phase 0 P0C-SW-2: what the registry reports say when the job's series was not used.
SERIES_FORBIDDEN = "SeriesForbidden"


async def _usable_series(job: JobDocument) -> tuple[str | None, dict | None]:
    """Phase 0 P0C-SW-2 (SR-26 class, jobs): ``(series, refusal report)``. The job's stored ``series_id`` (the project's
    link read at submit, behind the registry switches), only when the job's ``user_id`` may use that series now
    (``may_use_series``: the series' owner, or an admin by ``mithrilUsers``). Otherwise no series, and the report the
    registries record: ``{"error": "SeriesForbidden"}``, or the failed read's type (a failed read is never access).
    No series on the job: nothing is read."""
    series_id = getattr(job, "series_id", None)
    if not series_id:
        return None, None
    from app.api.rc3_access import may_use_series

    try:
        if await may_use_series(series_id, getattr(job, "user_id", None)):
            return series_id, None
        refusal = SERIES_FORBIDDEN
    except Exception as exc:
        refusal = type(exc).__name__
    logger.warning(f"[ID-CONV-GLOSSARY] {job.id} - the job's series was not used ({refusal}): its user may not use it, "
                   f"or that could not be read")
    return None, {"error": refusal}


async def process_glossary_analysis(
    job_id: str,
    worker_id: str = "worker-1",
    custom_api_key: str | None = None,
) -> dict:
    """
    Analyze text to extract entities/glossary.

    This is a single-shot job that:
    1. Calls Gemini to analyze the text
    2. Saves extracted entities to Firestore idConverter document
    3. Updates job status

    Args:
        job_id: The job ID to process
        worker_id: ID of the worker processing this job
        custom_api_key: Optional custom API key (passed through task queue)

    Returns:
        dict with status and result information
    """
    job_queue_service = get_job_queue_service()
    id_converter_service = get_id_converter_service()

    logger.info(f"[{worker_id}] ========== Starting glossary analysis for job {job_id} ==========")

    # Fetch job from Firestore
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[ID-CONV-GLOSSARY] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    logger.info(f"[ID-CONV-GLOSSARY] Job {job_id} loaded: project={job.project_id}, status={job.status}")
    logger.info(
        f"[ID-CONV-GLOSSARY] Source: "
        f"{'%d chapters' % len(_chapter_sources(job)) if _chapter_sources(job) else 's3 key' if job.source_key else 'inline'}, "
        f"inline length: {len(job.original_text or '')} chars"
    )
    logger.info(f"[ID-CONV-GLOSSARY] Has file URI: {bool(job.file_uri)}")

    # Initialize state machine
    state_machine = JobStateMachine(job_id, job.status)

    # Mark job as being processed by this worker
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    try:
        # Get API key
        api_key = _get_api_key(job, custom_api_key)

        # Transition to GENERATING
        state_machine.transition_to(JobStatus.GENERATING)
        await job_queue_service.update_job_status(job_id, JobStatus.GENERATING, progress=0.2)
        logger.info(f"[ID-CONV-GLOSSARY] {job_id} - Status updated to GENERATING")

        # A re-upload cancels the old job, then overwrites source.txt; a cancelled job
        # must not read the new text (#895).
        await check_cancellation(job_id)
        source_text = await _load_source_text(job)
        logger.info(f"[ID-CONV-GLOSSARY] {job_id} - Source text: {len(source_text)} chars")

        # #968: the source-facts prompt runs on a project's first conversion only.
        use_source_facts = settings.id_converter_glossary_source_facts_enabled and await _is_first_conversion(
            id_converter_service, job.project_id
        )

        # #970: the places glossary rides on the source-facts template, so it needs both gates.
        use_place_tags = use_source_facts and settings.id_converter_place_tags_enabled

        project = await _read_glossary_project(job.project_id)
        english = project.get("outputLanguage") == "en"

        # SR-6: a stored file URI is never attached (the submit route drops it; this covers jobs stored before that and
        # any other writer). The glossary reads only the project's own story text loaded above.
        if job.file_uri is not None:
            logger.warning(
                "[ID-CONV-GLOSSARY] %s - stored file_uri ignored: a conversion reads only the project's own story files",
                job_id,
            )
            if not source_text:
                # Without the URI such a job has no story at all; never spend a model call on an empty text.
                raise VideoJobError.invalid_request("This conversion has no story text of the project's own to read")

        # Call Gemini for glossary analysis
        logger.info(f"[ID-CONV-GLOSSARY] {job_id} - Calling Gemini API for entity extraction...")
        entities, _usage = await _analyze_glossary_with_gemini(
            source_text,
            None,
            api_key,
            source_facts=use_source_facts,
            place_tags=use_place_tags,
            english=english,
        )
        logger.info(f"[ID-CONV-GLOSSARY] {job_id} - ✓ Extracted {len(entities)} entities")
        validate_id_converter_glossary_output(entities)  # an unusable answer is the provider's: still retried
        # CD-102: the paid glossary exists (it is the saved output); from here no failure requeues the job.
        mark_paid_output(state_machine, provider=_routed().provider, glossary=entities)
        if use_source_facts:
            flagged = lint_present_variant(entities)
            if flagged:
                logger.warning(
                    "[ID-CONV-GLOSSARY] %s - present-day _YOUNG without _PRESENT for %d character(s): %s",
                    job_id, len(flagged), flagged,
                )

        try:
            from app.services import cost_ledger
            from app.services.credits import get_credits_service, get_text_cost_from_usage
            _route = _routed()
            _cost = get_text_cost_from_usage(_route.model, _usage)
            await get_credits_service().record_credit(
                user_id=job.user_id, project_id=job.project_id,
                job_id=job.id, job_type=job.type.value,
                provider_id=f"{_route.provider}_text", cost_usd=_cost,
                ledger=cost_ledger.job_text_record(job, provider=_route.provider, model=_route.model, usage=_usage,
                                                   task="id_converter_glossary"),
            )
        except Exception:
            logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)

        try:
            await record_prompt_call(
                job_queue_service,
                job_id,
                _glossary_template(use_source_facts, use_place_tags, english),
                _routed().model,
            )
        except Exception:
            logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)

        # #984: one ID name part per person across the series. Rewrites `entities` in place
        # BEFORE the save, so the stored glossary and the chained batch conversion both see the
        # series spelling. Fail open: any error leaves today's IDs untouched.
        registry_report: dict | None = None
        # Phase 0 P0C-SW-2: the series stored on the job at submit is used (registries, location aliases) only while
        # the job's user may use it; otherwise the job goes on as with no series and the reports say why.
        series_id, series_refused = await _usable_series(job)
        if settings.character_registry_enabled and series_refused:
            registry_report = series_refused
        if settings.character_registry_enabled and series_id:
            try:
                rewrites, registry_report = await get_character_registry_service().resolve(
                    series_id, job.project_id, entities
                )
                if rewrites:
                    apply_rewrites(entities, rewrites)
                logger.info(
                    "[ID-CONV-GLOSSARY] %s - character registry: %d join(s), %d registered, "
                    "%d candidate(s), %d skipped",
                    job_id, len(registry_report["joins"]), len(registry_report["registered"]),
                    len(registry_report["candidates"]), len(registry_report["skipped"]),
                )
            except Exception as exc:
                logger.warning(
                    f"[ID-CONV-GLOSSARY] {job_id} - character registry failed, IDs unchanged",
                    exc_info=True,
                )
                registry_report = {"error": type(exc).__name__}

        # #985: one `L_` slug per place across the series, same mechanism on the place registry.
        # After the character rewrite, before the save, so the stored glossary, the chained batch
        # and #771's location-rename diff in `update_glossary` all see the final IDs. Fail open.
        place_report: dict | None = None
        if settings.place_registry_enabled and series_refused:
            place_report = series_refused
        if settings.place_registry_enabled and series_id:
            try:
                place_rewrites, place_report = await get_place_registry_service().resolve(
                    series_id, job.project_id, entities
                )
                if place_rewrites:
                    apply_rewrites(entities, place_rewrites)
                logger.info(
                    "[ID-CONV-GLOSSARY] %s - place registry: %d join(s), %d registered, %d skipped",
                    job_id, len(place_report["joins"]), len(place_report["registered"]),
                    len(place_report["skipped"]),
                )
            except Exception as exc:
                logger.warning(
                    f"[ID-CONV-GLOSSARY] {job_id} - place registry failed, IDs unchanged",
                    exc_info=True,
                )
                place_report = {"error": type(exc).__name__}

        # S3-006 (R-13): an RC3 project saves the glossary after the prefix repair below, so the stored
        # glossary holds the same IDs as the chained batch, the job's result and the QA report. Every other
        # project (Pipeline A, or a project whose type cannot be read) keeps the old order: save, then repair.
        rc3_project = _is_rc3_project(project)

        async def _copy_glossary_to_s3() -> None:
            # CD-102 spot-check (FP-Medium-1): the glossary is the paid result and its save never landed: a whole copy
            # next to the job's other outputs, its address in the saved output. If that fails too, the whole glossary
            # is still in the S1_SAVED_OUTPUT line.
            key = get_id_converter_converted_key(job.project_id, job_id).rsplit("/", 1)[0] + "/glossary.json"
            try:
                await upload_with_retry(lambda: upload_json_object(key, entities, bucket=settings.pictures_bucket),
                                        job_id=job_id, what="the glossary's copy")
            except Exception:
                logger.exception(
                    "[%s] the glossary's copy could not be saved either; it is in the S1_SAVED_OUTPUT line", job_id,
                )
                return
            mark_paid_output(state_machine, glossary_key=key)

        async def _save_glossary() -> None:
            # Save to project's idConverter document
            logger.debug(f"[ID-CONV-GLOSSARY] {job_id} - Updating idConverter document in project")
            try:
                await write_with_retry(lambda: id_converter_service.update_glossary(  # CD-102: it is the paid result
                    project_id=job.project_id,
                    glossary=entities,
                    current_step="analysis",
                    glossary_job_id=job_id,
                    series_id=series_id,  # P0C-SW-2: the checked series (None when refused); its location aliases
                ), job_id=job_id, what="the glossary")
            except Exception:
                await _copy_glossary_to_s3()
                raise
            logger.info(f"[ID-CONV-GLOSSARY] {job_id} - ✓ idConverter document updated")

        if not rc3_project:
            await _save_glossary()

        # Safe deterministic repair (#658): prepend the correct C_/I_/L_ prefix
        # to variant ids whose entity type is known but whose tag lacks a
        # recognized prefix. Runs before chaining and the QA report, so the batch
        # conversion and the report see the fixed tags; the stored glossary sees
        # them only for an RC3 project (S3-006: every other project was saved
        # above, before this repair). Mutates `entities` in place; non-blocking —
        # failures never gate the job.
        repaired_records: list[dict] = []
        try:
            repaired_records = repair_tag_prefixes(entities)
            if repaired_records:
                logger.info(
                    "[ID-CONV-GLOSSARY] %s - repaired %d tag prefix(es)",
                    job_id, len(repaired_records),
                )
        except Exception:
            logger.warning(f"[ID-CONV-GLOSSARY] {job_id} - tag-prefix repair failed", exc_info=True)
            repaired_records = []

        if rc3_project:
            await _save_glossary()

        # Chain: automatically chunk the source text, create a batch conversion
        # job, and enqueue it so the frontend no longer needs to trigger batch
        # conversion. Failures here must NOT fail the glossary job itself — the
        # frontend manual path can still recover.
        await cancel_check(state_machine, lambda: check_cancellation(job_id), job_id=job_id,
                           cancelled=CancellationRequested)
        await _chain_batch_conversion(job, entities, custom_api_key, source_text)

        # Deterministic rule-check QA harness (#658): non-blocking,
        # observability-only. Any exception here is caught, logged, and
        # results in qa_report=None — it must never fail or gate the job.
        qa_report = None
        try:
            qa_report = build_id_converter_qa_report(
                job_id, entities, source_text=source_text,
                repaired=repaired_records,
                location_owner_qa=settings.id_converter_place_tags_enabled,
                protagonist_from_role=rc3_project,  # S3-006 (C-42): RC3 projects only
            )
            qa_items = qa_report.get("items", [])
            failed_items = [item["item"] for item in qa_items if item.get("status") == "fail"]
            logger.info(
                "[ID-CONV-GLOSSARY] %s - QA harness: overall_pass=%s failed_items=%s",
                job_id, qa_report.get("overall_pass"), failed_items,
            )

            # Targeted per-unit reroll (#664). No-op while REROLL_RULES is empty
            # (measure-first): select_reroll_targets returns [] so nothing is
            # re-called. When a rule is opted in, build the per-entity reroll
            # callbacks and drive run_targeted_reroll here, then rebuild
            # qa_report so any exhausted unit stays surfaced.
            reroll_targets = select_reroll_targets(qa_items, REROLL_RULES)
            if reroll_targets:
                logger.info(
                    "[ID-CONV-GLOSSARY] %s - %d QA rule(s) opted into reroll: %s",
                    job_id, len(reroll_targets),
                    [t.rule_item for t in reroll_targets],
                )
        except Exception:
            logger.warning(f"[ID-CONV-GLOSSARY] {job_id} - QA harness failed to build report", exc_info=True)
            qa_report = None

        # Update job with results (S-1: COMPLETED in memory only once the write lands; the glossary is saved above)
        await complete_job(job_id, state_machine, partial(
            job_queue_service.update_job_status,
            job_id,
            JobStatus.COMPLETED,
            progress=1.0,
            glossary_result=entities,
            qa_report=qa_report,
            character_registry_report=registry_report,
            place_registry_report=place_report,
        ), output={"entity_count": len(entities), "saved_on": ID_CONVERTER_DOCUMENT})

        logger.info(f"[ID-CONV-GLOSSARY] {job_id} ========== JOB COMPLETED SUCCESSFULLY ==========")
        return {
            "job_id": job_id,
            "status": "completed",
            "entities_count": len(entities),
        }

    except CancellationRequested:
        logger.warning(f"[ID-CONV-GLOSSARY] {job_id} - Job was cancelled")
        await _handle_glossary_cancellation(job_id, job, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        logger.error(f"[ID-CONV-GLOSSARY] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        return await _handle_glossary_error(job, e, state_machine, custom_api_key)

    except Exception as e:
        logger.exception(f"[ID-CONV-GLOSSARY] {job_id} - Unexpected error: {type(e).__name__}: {str(e)}")
        video_error = classify_exception(e)
        return await _handle_glossary_error(job, video_error, state_machine, custom_api_key)


async def _chain_batch_conversion(
    job: JobDocument,
    entities: list[dict],
    custom_api_key: str | None,
    source_text: str,
) -> None:
    """Automatically create + enqueue the batch conversion job after glossary
    analysis succeeds.

    Any failure is caught and logged so the glossary job can still complete
    successfully; the frontend manual fallback can then recover.
    """
    job_queue_service = get_job_queue_service()
    id_converter_service = get_id_converter_service()

    # Guard: without source text we cannot chunk (e.g. file_uri-only edge case).
    # Leave the step at "analysis" to preserve the old manual fallback.
    if not source_text:
        logger.warning(
            f"[ID-CONV-GLOSSARY] {job.id} - No original_text available; "
            f"skipping automatic batch chaining (manual fallback preserved)"
        )
        return

    try:
        # Import here to avoid circular import (same pattern as _handle_glossary_error).
        from app.workers.tasks import process_id_converter_batch_job

        # Idempotency guard: if a batch job was already chained on a prior attempt
        # (e.g. the worker died after chaining but before the glossary COMPLETED
        # write, triggering a glossary retry), do not create a duplicate.
        existing = await id_converter_service.get_data(job.project_id)
        if existing and existing.get("batchJobId"):
            logger.info(
                f"[ID-CONV-GLOSSARY] {job.id} - Batch job already chained "
                f"({existing['batchJobId']}); skipping duplicate chaining"
            )
            return

        # #1035: Single Chapter chunks each chapter on its own, so the count must too.
        if _chapter_sources(job):
            chunks = create_chapter_chunks(await _load_chapter_texts(job))
        else:
            chunks = create_chunks(source_text)
        logger.info(
            f"[ID-CONV-GLOSSARY] {job.id} - Chaining batch conversion: "
            f"{len(chunks)} chunk(s) from {len(source_text)} chars"
        )

        if _chapter_sources(job):
            # #1035: same list, same order; the worker chunks per chapter.
            req = IdConverterBatchJobSubmitRequest(
                project_id=job.project_id,
                glossary=entities,
                chapter_sources=_chapter_sources(job),
                api_key=None,
            )
            batch_job = await job_queue_service.create_id_converter_batch_job(
                req, job.user_id, total_chunks=len(chunks)
            )
        elif job.source_key:
            # #895: the batch doc stores the key only; the worker re-chunks from S3.
            req = IdConverterBatchJobSubmitRequest(
                project_id=job.project_id,
                glossary=entities,
                source_key=job.source_key,
                api_key=None,  # real key is forwarded via the task queue, never stored
            )
            batch_job = await job_queue_service.create_id_converter_batch_job(
                req, job.user_id, total_chunks=len(chunks)
            )
        else:
            req = IdConverterBatchJobSubmitRequest(
                project_id=job.project_id,
                glossary=entities,
                chunks=chunks,
                api_key=None,
            )
            batch_job = await job_queue_service.create_id_converter_batch_job(req, job.user_id)

        # Write step + batchJobId to the idConverter doc so the frontend resume
        # path picks it up immediately (avoids the race where the frontend
        # reloads before the batch handler's first chunk write).
        await id_converter_service.update_step(
            project_id=job.project_id,
            current_step="processing",
            batch_job_id=batch_job.id,
        )

        # Enqueue with the SAME custom_api_key the glossary handler received.
        await process_id_converter_batch_job.kiq(batch_job.id, custom_api_key)
        logger.info(
            f"[ID-CONV-GLOSSARY] {job.id} - ✓ Enqueued batch conversion job {batch_job.id}"
        )
    except Exception:
        logger.exception(
            f"[ID-CONV-GLOSSARY] {job.id} - Failed to chain batch conversion; "
            f"glossary job will still complete (manual fallback remains available)"
        )


_GENDER_EVIDENCE_MAX_CHARS = 40
_VALID_GENDERS = ("female", "male", "unknown")


def _glossary_template(source_facts: bool, place_tags: bool = False, english: bool = False):
    """`place_tags` (#970) only takes effect together with `source_facts`: the places
    glossary is a sibling of the source-facts template. `english` (#1122) takes the English sibling."""
    if source_facts and place_tags:
        return (
            ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_EN_PROMPT
            if english
            else ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_PROMPT
        )
    if source_facts:
        return (
            ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_EN_PROMPT
            if english
            else ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT
        )
    return ACTIVE_ID_CONVERTER_GLOSSARY_EN_PROMPT if english else ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT


def _chunk_tag_only_template():
    """Tag-only chunk template, with the #970 LOCATION rules when the gate is ON."""
    if settings.id_converter_place_tags_enabled:
        return ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PLACES_PROMPT
    return ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PROMPT


async def _is_first_conversion(id_converter_service, project_id: str) -> bool:
    """True when the project has no glossary yet (#968, NFR4).

    Checks `glossary` non-empty, not `glossaryVersion`: a pre-#771 glossary has no
    version but must still count as existing. A failed read counts as "not first", so
    the safe v1 prompt runs.
    """
    try:
        data = await id_converter_service.get_data(project_id)
    except Exception:
        logger.warning("[ID-CONV-GLOSSARY] could not read idConverter doc for %s; using v1 prompt", project_id,
                       exc_info=True)
        return False
    return not (data or {}).get("glossary")


async def _read_glossary_project(project_id: str) -> dict:
    """#1122 D7: the project doc, read once per glossary job, before the model call.

    A read that fails stops the job (retryable, so nothing is spent): the project may write in English, and a silent
    Korean fallback would pay for a glossary in the wrong language. A missing project is Korean and not RC3.
    """
    try:
        from app.services.firestore import get_rc3_run_service

        return await get_rc3_run_service().get_project(project_id) or {}
    except Exception as exc:
        logger.warning("[ID-CONV-GLOSSARY] could not read project %s", project_id, exc_info=True)
        raise VideoJobError.internal("output_language_unavailable") from exc


def _is_rc3_project(project: dict) -> bool:
    """S3-006: True for an RC3 project (`projectType` in `RC3_PROJECT_TYPES`, as RC3-01's `_tagging_mode` reads it).

    A `projectType` that is not a string counts as not RC3 (a list or a map in `in` would raise, and the job would fail
    and retry its model call).
    """
    project_type = project.get("projectType")
    return isinstance(project_type, str) and project_type in RC3_PROJECT_TYPES


def _clean_gender_evidence(value) -> str:
    """Verbatim quote, control characters stripped, cut to the 40-char limit."""
    text = "".join(ch for ch in str(value or "") if ch.isprintable()).strip()
    return text[:_GENDER_EVIDENCE_MAX_CHARS]


_ITEM_KINDS = ("object", "clothing", "food_or_drink", "background")
_KEPT_ITEM_KIND = "object"


def _glossary_response_schema(source_facts: bool) -> dict:
    """Glossary response schema. `source_facts` adds the per-variant gender fields (#968)."""
    schema = {
        "type": "object",
        "properties": {
            "entities": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "type": {"type": "string", "enum": ["CHARACTER", "ITEM", "LOCATION"]},
                        "role": {"type": "string", "enum": ["main", "supporting", "extra"]},
                        # #1015: the model labels each ITEM; only `object` items are kept.
                        "itemKind": {"type": "string", "enum": list(_ITEM_KINDS)},
                        "variants": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string"},
                                    "description": {"type": "string"},
                                    "tags": {"type": "array", "items": {"type": "string"}},
                                    "ageCategory": {
                                        "type": "string",
                                        "enum": [
                                            "young_child",
                                            "pre_teen",
                                            "teenager",
                                            "young_adult",
                                            "middle_aged",
                                            "elderly",
                                        ],
                                        "description": "Life stage of the character at this variant. Omit for ITEM/LOCATION or genuinely unknown character age.",
                                    },
                                },
                                "required": ["id", "description"]
                            }
                        }
                    },
                    "required": ["name", "type", "role", "variants"]
                }
            }
        },
        "required": ["entities"]
    }
    if source_facts:
        variant_props = schema["properties"]["entities"]["items"]["properties"]["variants"]["items"]["properties"]
        variant_props["gender"] = {"type": "string", "enum": list(_VALID_GENDERS)}
        variant_props["genderEvidence"] = {
            "type": "string",
            "description": "Verbatim source quote, max 40 chars; empty if unknown.",
        }
    return schema


def _drop_non_object_items(entities: list[dict]) -> list[str]:
    """Remove ITEMs the model labelled clothing, food or background (#1015). In place.

    Clothes are the character's outfit variant, not an item sheet. An ITEM with no or an
    unknown `itemKind` is kept: losing a real prop costs more than one extra sheet. The
    `itemKind` field itself is removed from every entity, so the saved glossary keeps its shape.
    Returns the dropped `name=kind` pairs for the log.
    """
    dropped = []
    kept = []
    for entity in entities:
        kind = entity.pop("itemKind", None)
        if entity.get("type") == "ITEM" and kind in _ITEM_KINDS and kind != _KEPT_ITEM_KIND:
            dropped.append(f"{entity.get('name')}={kind}")
            continue
        kept.append(entity)
    entities[:] = kept
    return dropped


def _postprocess_glossary_entities(entities: list[dict], source_facts: bool, english: bool = False) -> list[str]:
    """Drop non-object ITEMs (#1015); strip fields that only apply to CHARACTERs; normalise
    the #968 gender fields. In place. Returns the dropped ITEMs as `name=kind`."""
    dropped = _drop_non_object_items(entities)
    for entity in entities:
        is_character = entity.get("type") == "CHARACTER"
        if not is_character:
            entity.pop("role", None)
        for variant in entity.get("variants", []):
            if not is_character:
                variant.pop("ageCategory", None)
            if not source_facts:
                continue
            if not is_character:
                variant.pop("gender", None)
                variant.pop("genderEvidence", None)
                continue
            gender = variant.get("gender")
            if gender not in _VALID_GENDERS:
                gender = "unknown"
            evidence = "" if gender == "unknown" else _clean_gender_evidence(variant.get("genderEvidence"))
            # A gender whose quote holds no FR2 cue is a guess with a quote attached; unknown is
            # a valid answer, a guess is not (#968).
            if gender != "unknown" and not has_gender_cue(evidence, gender, english=english):
                gender, evidence = "unknown", ""
            variant["gender"] = gender
            variant["genderEvidence"] = evidence
    return dropped


async def _analyze_glossary_with_gemini(
    text: str,
    file_uri: str | None,
    api_key: str,
    source_facts: bool = False,
    place_tags: bool = False,
    english: bool = False,
) -> list[dict]:
    """Call the LLM to analyze text and extract entities.

    `source_facts` (#968) swaps in the source-facts template and a schema with per-variant
    `gender` / `genderEvidence`. Every template asks for a per-ITEM `itemKind` (#1015); ITEMs
    that are not `object` are dropped here and logged.
    """
    template = _glossary_template(source_facts, place_tags, english)
    prompt = template.render(text=text, file_uri=file_uri)
    response_schema = _glossary_response_schema(source_facts)

    provider, model = _llm("id_conversion", "id_converter_llm_provider", "id_converter_llm_model")
    result, usage = await provider.generate_structured(
        model,
        prompt,
        response_schema,
        api_key=api_key,
        file_uri=file_uri,
        file_mime_type="text/plain",
        max_retries=1,
        meta={"stage": "id_converter_glossary", "prompt_version": template.version},
    )
    entities = result.get("entities", [])
    dropped = _postprocess_glossary_entities(entities, source_facts, english)
    if dropped:
        logger.info(
            "[ID-CONV-GLOSSARY] dropped %d non-object ITEM(s) (%s): %s",
            len(dropped), template.version, ", ".join(dropped),
        )
    return entities, usage


async def _handle_glossary_cancellation(
    job_id: str,
    job: JobDocument,
    state_machine: JobStateMachine,
) -> None:
    """Handle glossary job cancellation."""
    job_queue_service = get_job_queue_service()

    logger.info(f"[{job_id}] Handling glossary cancellation")

    state_machine.transition_to(JobStatus.CANCELLED)
    await job_queue_service.update_job_status(
        job_id,
        JobStatus.CANCELLED,
        cancelled_at=datetime.now(timezone.utc).isoformat(),
    )


async def _handle_glossary_error(
    job: JobDocument,
    error: VideoJobError,
    state_machine: JobStateMachine,
    custom_api_key: str | None = None,
) -> dict:
    """Handle glossary job error with potential retry."""
    from app.workers.tasks import retry_failed_id_converter_job

    job_queue_service = get_job_queue_service()

    logger.error(f"[{job.id}] Glossary error: {error.code.value} - {error.message}")

    # S-1: an error after the job's completed write (keep it completed, mark it), or a completed write that never
    # landed (fail it with its saved output, record as on success): never retried, never raises.
    settled = await settle_error(job_queue_service, job, error, state_machine)
    if settled is not None:
        return settled

    # Create retry state from job
    retry_state = RetryState(
        max_retries=job.max_retries,
        retry_count=job.retry_count,
    )

    # Record this failure
    retry_state.record_failure(error.code.value, error.message)

    # Check if we should retry
    if error.retryable and retry_state.can_retry():
        delay = retry_state.get_next_delay(error.code)
        logger.info(
            f"[{job.id}] Will retry glossary in {delay:.1f}s "
            f"(attempt {retry_state.retry_count}/{retry_state.max_retries})"
        )

        # Update job for retry
        state_machine.transition_to(JobStatus.FAILED)
        await job_queue_service.update_job(
            job.id,
            status=JobStatus.PENDING.value,
            retry_count=retry_state.retry_count,
            error_code=error.code.value,
            error_message=error.message,
            error_retryable=True,
        )

        # Queue retry task with delay and API key
        await retry_failed_id_converter_job.kiq(job.id, delay, custom_api_key)

        return {
            "job_id": job.id,
            "status": "retry_scheduled",
            "retry_after": delay,
            "attempt": retry_state.retry_count,
        }

    else:
        # Move to DLQ
        logger.warning(f"[{job.id}] Moving glossary job to DLQ after {retry_state.retry_count} attempts")

        state_machine.transition_to(JobStatus.FAILED)
        await job_queue_service.update_job_status(
            job.id,
            JobStatus.FAILED,
            error_code=error.code.value,
            error_message=error.message,
            error_retryable=False,
            validation_stage=getattr(error, "_stage", None),
        )

        await job_queue_service.move_to_dlq(
            job.id,
            error.code.value,
            error.message,
            retry_state.failure_history,
        )

        return {
            "job_id": job.id,
            "status": "failed",
            "error_code": error.code.value,
            "error_message": error.message,
            "moved_to_dlq": True,
        }


# ============================================================================
# Batch Conversion
# ============================================================================


async def process_batch_conversion(
    job_id: str,
    worker_id: str = "worker-1",
    custom_api_key: str | None = None,
) -> dict:
    """
    Process all chunks in a batch conversion job.

    Key features:
    - Processes chunks sequentially (each needs context from previous), unless
      ID_CONVERTER_PARALLEL_CHUNKS_ENABLED: then tag-only chunks run concurrently (#898)
      and a boundary check re-runs chunks whose entity variant flips across a boundary
    - Updates progress after each chunk
    - Can resume from completed chunks if job is restarted
    - Updates Firestore idConverter document with converted chunks

    Args:
        job_id: The job ID to process
        worker_id: ID of the worker processing this job
        custom_api_key: Optional custom API key (passed through task queue)

    Returns:
        dict with status and result information
    """
    job_queue_service = get_job_queue_service()
    id_converter_service = get_id_converter_service()

    logger.info(f"[{worker_id}] ========== Starting batch conversion for job {job_id} ==========")

    # Fetch job from Firestore
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[ID-CONV-BATCH] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    # queue_wait_seconds is measured from created_at, which a retried job keeps —
    # on a retry it would include the previous attempt and the backoff, so it is
    # only reported for first attempts. None means unknown, never "instant".
    queue_wait = (current_job_context() or {}).get("queue_wait_seconds")
    retry_count = getattr(job, "retry_count", 0) or 0
    print(
        json.dumps(
            {
                "type": "id_converter_job_start",
                "job_id": job_id,
                "retry_count": retry_count,
                "queue_wait_seconds": (
                    round(queue_wait, 2) if queue_wait is not None and retry_count == 0 else None
                ),
            }
        ),
        flush=True,
    )
    logger.info(f"[ID-CONV-BATCH] Job {job_id} loaded: project={job.project_id}, status={job.status}")
    logger.info(f"[ID-CONV-BATCH] Total chunks: {job.total_chunks}, Completed: {job.completed_chunks}")
    logger.info(f"[ID-CONV-BATCH] Glossary entities: {len(job.glossary_result or [])}")

    # Initialize state machine
    state_machine = JobStateMachine(job_id, job.status)

    # Mark job as being processed by this worker
    await job_queue_service.update_job(job_id, worker_id=worker_id)

    try:
        # Get API key
        api_key = _get_api_key(job, custom_api_key)

        # #895: with `source_key` the job doc holds no chunk text. Chunk the S3 source
        # here (same `create_chunks` the glossary chain used) and keep tagged output in
        # S3, one object per chunk. Without it, fall back to the legacy inline
        # `chunks_data` (jobs created before #895, manual fallback submits).
        chapter_sources = _chapter_sources(job)  # #1035
        use_s3 = bool(job.source_key or chapter_sources)
        original_record = None  # Step 3 M1 H-1: what this batch read; kept below for a span-tagged job only
        if chapter_sources:
            chapter_texts = await _load_chapter_texts(job)
            chunks_data = create_chapter_chunks(chapter_texts)
            original_record = _original_record(chapter_sources=chapter_sources, chapter_texts=chapter_texts)
        elif use_s3:
            _require_pictures_bucket()
            source_text = await download_text_object(job.source_key, bucket=settings.pictures_bucket)
            chunks_data = create_chunks(source_text)
            original_record = _original_record(source_text=source_text)
        else:
            chunks_data = job.chunks_data or []
        total_chunks = len(chunks_data)

        if total_chunks == 0:
            raise VideoJobError.invalid_request("No chunks to process")

        parallel = (
            use_s3
            and settings.id_converter_parallel_chunks_enabled
            and settings.id_converter_tag_only_enabled
        )
        # Audit RC3-01: an RC3 project tags by reference (S3 path) or repairs each rewritten chunk (inline path);
        # None for every other job, which then runs exactly as before.
        tagging_mode = await _tagging_mode(job, job_queue_service, use_s3)
        span_mode = tagging_mode == SPAN_MODE
        if span_mode:
            parallel = False  # each chunk's variant hint comes from the chunk before it
        if span_mode and original_record is not None:
            # Step 3 M1 H-1: the original as this attempt read it, on the job's own document (written by the server
            # alone once Firestore rules R1 are deployed). Every other job writes nothing new.
            await job_queue_service.update_job(job_id, rc3_original=original_record)
        # #898: parallel tagging completes out of order, so resume tracks a set of
        # indexes. Jobs without one (sequential / pre-#898) are a prefix of length
        # completed_chunks. The sequential loop resumes from the contiguous prefix,
        # which covers a job that switched flag off between attempts.
        recorded = getattr(job, "completed_chunk_indexes", None)
        if recorded is not None:
            done_indexes = {j for j in recorded if 0 <= j < total_chunks}
        else:
            done_indexes = set(range(min(job.completed_chunks or 0, total_chunks)))
        start_index = 0
        while start_index in done_indexes:
            start_index += 1

        # Tagged output per chunk for the S3 path. On resume, chunks already done are
        # read back — all of `done_indexes` when parallel, the contiguous prefix when
        # sequential (chunk start_index-1 supplies `prev_text`) — for the final join.
        tagged: list[str] = [""] * total_chunks
        resume_indexes = sorted(done_indexes) if parallel else list(range(start_index))
        if use_s3 and resume_indexes:
            resumed = await asyncio.gather(*(
                download_text_object(
                    get_id_converter_chunk_key(job.project_id, job_id, j),
                    bucket=settings.pictures_bucket,
                )
                for j in resume_indexes
            ))
            for j, text in zip(resume_indexes, resumed):
                tagged[j] = text

        # Transition to GENERATING
        state_machine.transition_to(JobStatus.GENERATING)
        initial_done = len(done_indexes) if parallel else start_index
        initial_progress = initial_done / total_chunks
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.GENERATING,
            progress=initial_progress,
            total_chunks=total_chunks,
            completed_chunks=initial_done,
        )
        logger.info(f"[ID-CONV-BATCH] {job_id} - Status updated to GENERATING, starting from chunk {start_index}")

        # Update idConverter step to processing
        await id_converter_service.update_step(
            project_id=job.project_id,
            current_step="processing",
        )

        # Bookkeeping (credit recording, prompt provenance, progress persist)
        # for chunk i has no bearing on chunk i+1's Gemini call — only
        # `chunks_data[i]["translatedText"]` (kept in memory) feeds i+1's
        # `prev_text`. So each chunk's bookkeeping runs as a background task
        # that overlaps with the *next* chunk's Gemini call instead of
        # blocking it, while the chunk loop itself stays strictly sequential
        # (the actual context dependency). At most one bookkeeping task is
        # ever in flight — awaited at the top of the following iteration —
        # so writes still land in order and a failure surfaces promptly
        # rather than silently at job end.
        chunk_prompt_template = (
            ACTIVE_ID_CONVERTER_SPAN_PROMPT
            if span_mode
            else _chunk_tag_only_template()
            if settings.id_converter_tag_only_enabled
            else ACTIVE_ID_CONVERTER_CHUNK_PROMPT
        )

        async def _persist_chunk_result(
            index: int, usage, chunks_snapshot: list | None, tagged_text: str = ""
        ) -> None:
            try:
                from app.services import cost_ledger
                from app.services.credits import get_credits_service, get_text_cost_from_usage
                _route = _routed()
                _cost = get_text_cost_from_usage(_route.model, usage)
                await get_credits_service().record_credit(
                    user_id=job.user_id, project_id=job.project_id,
                    job_id=job.id, job_type=job.type.value,
                    provider_id=f"{_route.provider}_text", cost_usd=_cost,
                    ledger=cost_ledger.job_text_record(job, provider=_route.provider, model=_route.model, usage=usage,
                                                       task="id_converter_chunk"),
                )
            except Exception:
                logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)

            try:
                await record_prompt_call(
                    job_queue_service,
                    job_id,
                    chunk_prompt_template,
                    _routed().model,
                )
            except Exception:
                logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)

            progress = (index + 1) / total_chunks
            if use_s3 and parallel:
                # Upload BEFORE recording the index, same as below. The lock keeps the
                # written set monotonic: each write is the full current set, so the
                # last write always wins with a superset.
                await upload_text_object(
                    get_id_converter_chunk_key(job.project_id, job_id, index),
                    tagged_text,
                    bucket=settings.pictures_bucket,
                )
                async with persist_lock:
                    done_indexes.add(index)
                    await job_queue_service.update_job(
                        job_id,
                        progress=len(done_indexes) / total_chunks,
                        completed_chunks=len(done_indexes),
                        completed_chunk_indexes=sorted(done_indexes),
                    )
                return
            # CD-102: the chunk's paid text is saved with the bounded retry; once it is saved where a resume reads it
            # back, a retry no longer pays for it (the marker is cleared). R-2: a save that never lands is requeued
            # (the resume pays for this chunk only) while retries remain, then fails the job with the saved chunks.
            try:
                await _save_chunk(index, progress, chunks_snapshot, tagged_text)
            except Exception as exc:
                raise resumable_failure(classify_exception(exc)) from exc
            clear_paid_output(state_machine)

        async def _save_chunk(index: int, progress: float, chunks_snapshot: list | None, tagged_text: str) -> None:
            if use_s3:
                # Upload BEFORE bumping completed_chunks: resume trusts the counter,
                # so the object it points at must already exist.
                await upload_with_retry(lambda: upload_text_object(
                    get_id_converter_chunk_key(job.project_id, job_id, index),
                    tagged_text,
                    bucket=settings.pictures_bucket,
                ), job_id=job_id, what=f"chunk {index}")
                await write_with_retry(lambda: job_queue_service.update_job(
                    job_id,
                    progress=progress,
                    completed_chunks=index + 1,
                    current_chunk_index=index,
                ), job_id=job_id, what=f"chunk {index}'s count")
                return
            await write_with_retry(lambda: job_queue_service.update_job(
                job_id,
                progress=progress,
                completed_chunks=index + 1,
                current_chunk_index=index,
                chunks_data=chunks_snapshot,
            ), job_id=job_id, what=f"chunk {index}")
            await write_with_retry(lambda: id_converter_service.update_chunks(
                project_id=job.project_id,
                chunks=chunks_snapshot,
                batch_job_id=job_id,
            ), job_id=job_id, what=f"the project's chunks after chunk {index}")

        pending_persist: asyncio.Task | None = None

        async def _run_parallel_chunk(i: int, prev_text: str) -> tuple[str, object]:
            """One rate-limited tagging call + validation, with the per-chunk timing log."""
            chunk_text = chunks_data[i].get("originalText", "")
            t_wait = time.monotonic()
            async with distributed_rate_limit("gemini_text"):
                wait_ms = (time.monotonic() - t_wait) * 1000
                t_llm = time.monotonic()
                text, usage = await _convert_chunk_with_gemini(
                    chunk_text, job.glossary_result or [], prev_text, api_key, chunk_prompt_template
                )
                llm_ms = (time.monotonic() - t_llm) * 1000
            print(
                json.dumps(
                    {
                        "type": "id_converter_chunk",
                        "job_id": job_id,
                        "index": i,
                        "chars_in": len(chunk_text),
                        "chars_out": len(text),
                        "llm_ms": round(llm_ms, 1),
                        "wait_ms": round(wait_ms, 1),
                        "parallel": True,
                    }
                ),
                flush=True,
            )
            validate_id_converter_batch_chunk_output({"translatedText": text}, i)
            return text, usage

        async def _tag_chunks_parallel() -> None:
            # `PREVIOUS CONTEXT` is the ORIGINAL tail of chunk i-1 (tag-only output is the
            # same text with IDs, so it carries the same continuity clues), which exists
            # from the start and removes the chunk-to-chunk dependency.
            sem = asyncio.Semaphore(max(1, settings.id_converter_chunk_concurrency))

            async def _one(i: int) -> None:
                async with sem:
                    await check_cancellation(job_id)
                    prev_text = chunks_data[i - 1].get("originalText", "")[-1000:] if i > 0 else ""
                    text, usage = await _run_parallel_chunk(i, prev_text)
                    tagged[i] = text
                    await _persist_chunk_result(i, usage, None, text)

            tasks = [
                asyncio.create_task(_one(i))
                for i in range(total_chunks)
                if i not in done_indexes
            ]
            try:
                await asyncio.gather(*tasks)
            except BaseException:
                # Finished chunks are already in S3 + the index set; drop in-flight ones.
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise

        async def _boundary_check() -> None:
            # In order, so a re-run chunk's new output is what the next boundary is
            # checked against. At most one re-run per boundary, so never more than
            # total_chunks - 1 of them.
            for k in range(total_chunks - 1):
                flips = find_variant_flips(tagged[k], tagged[k + 1], job.glossary_result or [])
                if not flips:
                    continue
                await check_cancellation(job_id)
                before = tagged[k + 1]
                text, usage = await _run_parallel_chunk(k + 1, tagged[k][-1000:])
                tagged[k + 1] = text
                await _persist_chunk_result(k + 1, usage, None, text)
                for flip in flips:
                    print(
                        json.dumps(
                            {
                                "type": "id_converter_boundary_rerun",
                                "job_id": job_id,
                                "index": k + 1,
                                "entity": flip.entity,
                                "from": flip.from_id,
                                "to": flip.to_id,
                                "changed": text != before,
                            }
                        ),
                        flush=True,
                    )

        persist_lock = asyncio.Lock()
        if parallel:
            await _tag_chunks_parallel()
            await _boundary_check()

        span_reports: list[dict] = []
        repair_reports: list[dict] = []
        if span_mode:
            span_reports = await _tag_chunks_by_reference(
                job, chunks_data, tagged, start_index, api_key, _persist_chunk_result, state_machine
            )

        # Process each chunk sequentially (the LLM calls themselves can't be
        # parallelized — each needs the previous chunk's converted tail as
        # context — but see _persist_chunk_result above for what can overlap).
        for i in range(total_chunks if parallel or span_mode else start_index, total_chunks):
            # Check for cancellation before each chunk (CD-102: while the last chunk is being saved, a failed read is
            # not a cancellation)
            t_cancel = time.monotonic()
            await cancel_check(state_machine, lambda: check_cancellation(job_id), job_id=job_id,
                               cancelled=CancellationRequested)
            cancel_check_ms = (time.monotonic() - t_cancel) * 1000

            # Let the previous chunk's bookkeeping finish before this
            # iteration mutates chunks_data again, so writes stay ordered
            # and a bookkeeping failure is raised promptly.
            persist_wait_ms = 0.0
            if pending_persist is not None:
                t_persist = time.monotonic()
                await pending_persist
                persist_wait_ms = (time.monotonic() - t_persist) * 1000
                pending_persist = None

            chunk = chunks_data[i]
            logger.info(f"[ID-CONV-BATCH] {job_id} - Processing chunk {i + 1}/{total_chunks}")

            # Get context from previous chunk
            prev_text = ""
            if use_s3:
                if i > 0:
                    prev_text = tagged[i - 1][-1000:]
                await job_queue_service.update_job(job_id, current_chunk_index=i)
            else:
                if i > 0 and chunks_data[i - 1].get("translatedText"):
                    prev_text = chunks_data[i - 1]["translatedText"][-1000:]

                # Mark chunk as processing
                chunks_data[i]["status"] = "processing"
                await job_queue_service.update_job(
                    job_id,
                    current_chunk_index=i,
                    chunks_data=chunks_data,
                )

            # Convert chunk
            try:
                t_llm = time.monotonic()
                translated_text, _usage = await _convert_chunk_with_gemini(
                    chunk.get("originalText", ""),
                    job.glossary_result or [],
                    prev_text,
                    api_key,
                    chunk_prompt_template,
                )
                llm_ms = (time.monotonic() - t_llm) * 1000
                print(
                    json.dumps(
                        {
                            "type": "id_converter_chunk",
                            "job_id": job_id,
                            "index": i,
                            "chars_in": len(chunk.get("originalText", "")),
                            "chars_out": len(translated_text),
                            "llm_ms": round(llm_ms, 1),
                            "persist_wait_ms": round(persist_wait_ms, 1),
                            "cancel_check_ms": round(cancel_check_ms, 1),
                        }
                    ),
                    flush=True,
                )
                logger.info(f"[ID-CONV-BATCH] {job_id} - ✓ Chunk {i + 1} converted ({len(translated_text)} chars)")
            except Exception as e:
                logger.error(f"[ID-CONV-BATCH] {job_id} - ✗ Chunk {i + 1} failed: {e}")
                if not use_s3:
                    chunks_data[i]["status"] = "error"
                raise

            # Validate translated output before writing to project Firestore
            validate_id_converter_batch_chunk_output(
                {"translatedText": translated_text}, i
            )
            # CD-102: the chunk's paid text exists (an unusable answer above is still retried) and is not saved yet:
            # from here a failure, the repair below included, is not retried
            mark_paid_output(state_machine, provider=_routed().provider, unsaved_chunk=i, saved_chunks=i)
            if tagging_mode == REPAIR_MODE:
                # Audit RC3-01: the original chunk with only the tags it supports; every other change is undone.
                repaired = span_tagging.repair(
                    chunk.get("originalText", ""),
                    translated_text,
                    job.glossary_result or [],
                    "".join(c.get("originalText", "") for c in chunks_data[:i]),
                )
                translated_text = repaired.text
                repair_reports.append({k: v for k, v in repaired.report(i).items() if k != "spans"})
            if use_s3:
                tagged[i] = translated_text
                pending_persist = asyncio.create_task(
                    _persist_chunk_result(i, _usage, None, translated_text)
                )
                continue

            # Update chunk data
            chunks_data[i]["translatedText"] = translated_text
            chunks_data[i]["status"] = "completed"

            # Snapshot before handing off — chunks_data[i + 1] gets mutated
            # (status → processing → completed) on the very next iteration,
            # and it's the same dict objects, so the background task needs
            # its own copy rather than a reference into the live list.
            snapshot = copy.deepcopy(chunks_data)
            pending_persist = asyncio.create_task(_persist_chunk_result(i, _usage, snapshot))

        if pending_persist is not None:
            await pending_persist

        if use_s3:
            # The loop only checks cancellation before each chunk; without this a job
            # cancelled during its last chunk would stamp its output on the new run.
            await check_cancellation(job_id)
            # Same join as the frontend `joinConvertedText` (completed, non-empty, "\n\n"). Span mode (RC3-01):
            # chunks are contiguous slices of the original, so plain concatenation gives back its layout exactly.
            converted_key = get_id_converter_converted_key(job.project_id, job_id)
            await upload_text_object(
                converted_key,
                "".join(tagged) if span_mode else "\n\n".join(t for t in tagged if t),
                bucket=settings.pictures_bucket,
            )
            tag_report: dict | None = None
            if span_mode:
                reports = await _span_reports(job, total_chunks, span_reports)
                tag_report = {"mode": SPAN_MODE, **span_tagging.summarize(reports)}
                await upload_json_object(
                    converted_key.rsplit("/", 1)[0] + "/tag-report.json",
                    {"summary": tag_report, "chunks": reports},
                    bucket=settings.pictures_bucket,
                )
                await job_queue_service.update_job(job_id, tag_report=tag_report)

            def _s3_url(key: str) -> str:
                return f"https://{settings.pictures_bucket}.s3.{settings.aws_region}.amazonaws.com/{key}"

            # #1035: one object per chapter, from that chapter's chunks only, so parts are
            # never cut out of the joined text. A chapter with no text is left out.
            converted_chapters: list[dict] | None = None
            if chapter_sources:
                converted_chapters = []
                for ci, source in enumerate(chapter_sources):
                    # Span mode (RC3-01): a chapter's chunks are contiguous slices, joined with "".
                    chapter_text = ("" if span_mode else "\n\n").join(
                        t for t, c in zip(tagged, chunks_data) if c["chapterIndex"] == ci and t
                    )
                    if not chapter_text:
                        continue
                    chapter_key = get_id_converter_chapter_converted_key(
                        job.project_id, job_id, source["id"]
                    )
                    await upload_text_object(
                        chapter_key, chapter_text, bucket=settings.pictures_bucket
                    )
                    converted_chapters.append(
                        {"id": source["id"], "key": chapter_key, "url": _s3_url(chapter_key)}
                    )
            await id_converter_service.set_converted_text(
                project_id=job.project_id,
                converted_text_key=converted_key,
                converted_text_url=_s3_url(converted_key),
                batch_job_id=job_id,
                converted_chapters=converted_chapters,
                **({"tag_report": tag_report} if tag_report else {}),
            )
        elif repair_reports:
            await job_queue_service.update_job(
                job_id, tag_report={"mode": REPAIR_MODE, **span_tagging.summarize(repair_reports)}
            )

        if not use_s3 and start_index == total_chunks:
            # CD-102 fix pass (CDR Medium-3): an inline resume that had no chunk left to convert: the last chunk's
            # project write may never have landed (its job write did), so the project's chunks are written again
            # from the job's, which hold every chunk's text. A fresh run never gets here (start_index is 0).
            await write_with_retry(lambda: id_converter_service.update_chunks(
                project_id=job.project_id,
                chunks=chunks_data,
                batch_job_id=job_id,
            ), job_id=job_id, what="the project's chunks")

        # Mark complete (S-1: COMPLETED in memory only once the write lands; the converted text is saved above)
        output = {"completed_chunks": total_chunks, "saved_on": ID_CONVERTER_DOCUMENT}
        # The step as on success: if the job's write never lands, the step still moves on to the saved text (S1R-M-2).
        # No failed form: the step never recorded a failure.
        step = partial(id_converter_service.update_step, project_id=job.project_id, current_step="completed")
        await complete_job(job_id, state_machine, partial(
            job_queue_service.update_job_status,
            job_id,
            JobStatus.COMPLETED,
            progress=1.0,
            completed_chunks=total_chunks,
        ), output=output, record=step, record_what="the ID converter step")

        # Update idConverter step to completed
        await write_record(job_id, step, output=output, what="the ID converter step")

        logger.info(f"[ID-CONV-BATCH] {job_id} ========== JOB COMPLETED SUCCESSFULLY ==========")
        return {
            "job_id": job_id,
            "status": "completed",
            "total_chunks": total_chunks,
        }

    except CancellationRequested:
        logger.warning(f"[ID-CONV-BATCH] {job_id} - Job was cancelled at chunk {job.current_chunk_index}")
        await _handle_batch_cancellation(job_id, job, state_machine)
        return {"job_id": job_id, "status": "cancelled"}

    except VideoJobError as e:
        logger.error(f"[ID-CONV-BATCH] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        return await _handle_batch_error(job, e, state_machine, custom_api_key)

    except Exception as e:
        logger.exception(f"[ID-CONV-BATCH] {job_id} - Unexpected error: {type(e).__name__}: {str(e)}")
        video_error = classify_exception(e)
        return await _handle_batch_error(job, video_error, state_machine, custom_api_key)


# --- Audit RC3-01: span tagging for RC3 projects ---------------------------------------------------------------


async def _tagging_mode(job: JobDocument, job_queue_service, use_s3: bool) -> str | None:
    """``"span"`` / ``"repair"`` for an RC3 comic, and for any other RC3 project when ``rc3_span_tagging_enabled`` is
    on, else None (the job runs exactly as before, and nothing is written).

    Decided once and stored on the job, so a retried or resumed job keeps one format. A job that already finished
    chunks without a recorded mode started under the old code and keeps it.
    """
    recorded = getattr(job, "tagging_mode", None)
    if recorded in (SPAN_MODE, REPAIR_MODE):
        return recorded
    if (job.completed_chunks or 0) > 0 or getattr(job, "completed_chunk_indexes", None):
        return None
    try:
        from app.services.firestore import get_rc3_run_service

        project = await get_rc3_run_service().get_project(job.project_id) or {}
    except Exception:
        logger.warning(f"[ID-CONV-BATCH] {job.id} - could not read the project type; tagging as before", exc_info=True)
        return None
    if not _is_rc3_project(project):
        return None
    if not (settings.rc3_span_tagging_enabled or project["projectType"] in RC3_COMIC_PROJECT_TYPES):
        return None
    mode = SPAN_MODE if use_s3 else REPAIR_MODE
    await job_queue_service.update_job(job.id, tagging_mode=mode)
    return mode


def _tag_report_key(project_id: str, job_id: str, index: int) -> str:
    return get_id_converter_chunk_key(project_id, job_id, index).rsplit(".", 1)[0] + ".tags.json"


async def _call_span_tagger(prompt: str, api_key: str):
    """One call, the same provider, model and thinking settings as the chunk call; never repeated by this module."""
    provider, model = _llm("id_conversion", "id_converter_llm_provider", "id_converter_llm_model")
    return await provider.generate_text(
        model,
        prompt,
        api_key=api_key,
        max_retries=1,
        **_chunk_thinking_kwargs(),
        meta={"stage": "id_converter_span", "prompt_version": ACTIVE_ID_CONVERTER_SPAN_PROMPT.version},
    )


async def _tag_chunks_by_reference(job, chunks_data, tagged, start_index, api_key, persist,
                                   state_machine) -> list[dict]:
    """RC3-01 span mode, in order (each chunk's variant hint comes from the chunk before).

    Per chunk: one call that lists references; ``span_tagging.apply_references`` checks them against the original
    chunk and applies the ones that pass; a reply that cannot be read leaves the original chunk. The per-chunk
    report goes to S3 next to the chunk. A provider error still fails the job, as in rewrite mode.
    """
    glossary = job.glossary_result or []
    reports: list[dict] = []
    for i in range(start_index, len(chunks_data)):
        await check_cancellation(job.id)
        original = chunks_data[i].get("originalText", "")
        preceding = "".join(c.get("originalText", "") for c in chunks_data[:i])
        prompt = ACTIVE_ID_CONVERTER_SPAN_PROMPT.render(
            numbered_lines=span_tagging.render_lines(span_tagging.numbered_lines(original)),
            glossary=glossary,
            previous_context=chunks_data[i - 1].get("originalText", "")[-1000:] if i > 0 else "",
            named_so_far=span_tagging.named_entities(preceding, glossary),
            variants_in_use=span_tagging.variants_in_use(tagged[i - 1], glossary) if i > 0 else {},
        )
        t_llm = time.monotonic()
        reply, usage = await _call_span_tagger(prompt, api_key)
        # CD-102: cleared once it is saved (the chunks before it are saved: the loop runs in order)
        mark_paid_output(state_machine, provider=_routed().provider, unsaved_chunk=i, saved_chunks=i)
        llm_ms = (time.monotonic() - t_llm) * 1000
        result = span_tagging.apply_references(original, reply, glossary, preceding)
        tagged[i] = result.text
        report = result.report(i)
        reports.append(report)
        print(
            json.dumps(
                {
                    "type": "id_converter_span_chunk",
                    "job_id": job.id,
                    "index": i,
                    "status": result.status,
                    "accepted": report["accepted"],
                    "rejected": report["rejected"],
                    "unresolved": report["unresolved"],
                    "llm_ms": round(llm_ms, 1),
                }
            ),
            flush=True,
        )
        report_key = _tag_report_key(job.project_id, job.id, i)
        try:  # CD-102 R-2: part of the chunk's save; one that never lands is resumed while retries remain
            await upload_with_retry(lambda: upload_json_object(report_key, report, bucket=settings.pictures_bucket),
                                    job_id=job.id, what=f"chunk {i}'s report")
        except Exception as exc:
            raise resumable_failure(classify_exception(exc)) from exc
        await persist(i, usage, None, result.text)
    return reports


async def _span_reports(job, total_chunks: int, fresh: list[dict]) -> list[dict]:
    """Every chunk's report: this attempt's, and for chunks done before a resume, the one stored in S3."""
    by_index = {r["index"]: r for r in fresh}
    reports = []
    for i in range(total_chunks):
        if i in by_index:
            reports.append(by_index[i])
            continue
        try:
            reports.append(await download_json_object(_tag_report_key(job.project_id, job.id, i), bucket=settings.pictures_bucket))
        except Exception:
            reports.append({"index": i, "status": "unknown", "accepted": 0, "rejected": 0, "unresolved": 0})
    return reports


_thinking_skip_logged = False


def _chunk_thinking_kwargs() -> dict:
    """``thinking_budget`` kwarg for the chunk call, only where it is valid (#897).

    Gemini-only: other providers' ``generate_text`` doesn't take it. Budget 0 is
    accepted by 2.5 Flash (incl. Flash-Lite) but not 2.5 Pro (min 128), so any
    other model skips the budget rather than fail every chunk. Logged once.

    D-5: on the approved Gemini 3.x models (``LEAST_THINKING_LEVEL``) only budget 0
    applies; the provider sends it as the thinking level D-5 sets for the model. The 2.5 Flash
    branch stays for a deploy whose env still pins that model.
    """
    global _thinking_skip_logged
    budget = settings.id_converter_chunk_thinking_budget
    if budget is None:
        return {}
    route = _routed()  # 12-17: the budget is for the model the chunk call runs on
    provider_id, model = route.provider, route.model
    if provider_id == "gemini" and model.startswith("gemini-2.5-flash"):
        return {"thinking_budget": budget}
    if provider_id == "gemini" and model in LEAST_THINKING_LEVEL and budget == 0:
        return {"thinking_budget": 0}
    if not _thinking_skip_logged:
        _thinking_skip_logged = True
        logger.warning(
            "[ID-CONV] chunk thinking budget %s not applied: provider=%s model=%s does not accept it",
            budget, provider_id, model,
        )
    return {}


async def _convert_chunk_with_gemini(
    chunk_text: str,
    glossary: list[dict],
    previous_context: str,
    api_key: str,
    prompt_template=ACTIVE_ID_CONVERTER_CHUNK_PROMPT,
) -> str:
    """Call the LLM to convert (or tag-only, per prompt_template) a single chunk."""
    prompt = prompt_template.render(
        chunk_text=chunk_text, glossary=glossary, previous_context=previous_context
    )

    provider, model = _llm("id_conversion", "id_converter_llm_provider", "id_converter_llm_model")
    return await provider.generate_text(
        model,
        prompt,
        api_key=api_key,
        max_retries=1,
        **_chunk_thinking_kwargs(),
        meta={"stage": "id_converter_chunk", "prompt_version": prompt_template.version},
    )


async def _handle_batch_cancellation(
    job_id: str,
    job: JobDocument,
    state_machine: JobStateMachine,
) -> None:
    """Handle batch job cancellation."""
    job_queue_service = get_job_queue_service()
    id_converter_service = get_id_converter_service()

    logger.info(f"[{job_id}] Handling batch cancellation")

    state_machine.transition_to(JobStatus.CANCELLED)
    await job_queue_service.update_job_status(
        job_id,
        JobStatus.CANCELLED,
        cancelled_at=datetime.now(timezone.utc).isoformat(),
    )

    # Keep the chunks as-is (partially completed state is preserved)
    # The user can see progress and potentially retry later


async def _handle_batch_error(
    job: JobDocument,
    error: VideoJobError,
    state_machine: JobStateMachine,
    custom_api_key: str | None = None,
) -> dict:
    """Handle batch job error with potential retry."""
    from app.workers.tasks import retry_failed_id_converter_job

    job_queue_service = get_job_queue_service()

    logger.error(f"[{job.id}] Batch error at chunk {job.current_chunk_index}: {error.code.value} - {error.message}")

    # S-1: an error after the job's completed write (keep it completed, mark it), or a completed write that never
    # landed (fail it with its saved output, record as on success): never retried, never raises.
    settled = await settle_error(job_queue_service, job, error, state_machine)
    if settled is not None:
        return settled

    # Create retry state from job
    retry_state = RetryState(
        max_retries=job.max_retries,
        retry_count=job.retry_count,
    )

    # Record this failure
    retry_state.record_failure(error.code.value, error.message)

    # Check if we should retry
    if error.retryable and retry_state.can_retry():
        delay = retry_state.get_next_delay(error.code)
        logger.info(
            f"[{job.id}] Will retry batch from chunk {job.completed_chunks} in {delay:.1f}s "
            f"(attempt {retry_state.retry_count}/{retry_state.max_retries})"
        )

        # Update job for retry - keep completed_chunks so we can resume
        state_machine.transition_to(JobStatus.FAILED)

        async def write_pending() -> None:
            await job_queue_service.update_job(
                job.id,
                status=JobStatus.PENDING.value,
                retry_count=retry_state.retry_count,
                error_code=error.code.value,
                error_message=error.message,
                error_retryable=True,
            )

        async def queue() -> None:  # Queue retry task with delay and API key
            await retry_failed_id_converter_job.kiq(job.id, delay, custom_api_key)

        # CD-102 fix pass (CDR Medium-2, spot-check FP-Low-1): a resume after a chunk save that never landed (R-2):
        # the PENDING write gets the bounded retry, the resume is queued once; if either never lands, the job fails
        # with its saved chunks. Any other requeue is one call each, as before.
        failed = await requeue_or_fail(job_queue_service, job, error, state_machine, write_pending, queue)
        if failed is not None:
            return failed

        return {
            "job_id": job.id,
            "status": "retry_scheduled",
            "retry_after": delay,
            "attempt": retry_state.retry_count,
            "completed_chunks": job.completed_chunks,
        }

    else:
        # Move to DLQ
        logger.warning(f"[{job.id}] Moving batch job to DLQ after {retry_state.retry_count} attempts")

        state_machine.transition_to(JobStatus.FAILED)
        await job_queue_service.update_job_status(
            job.id,
            JobStatus.FAILED,
            error_code=error.code.value,
            error_message=error.message,
            error_retryable=False,
            validation_stage=getattr(error, "_stage", None),
        )

        await job_queue_service.move_to_dlq(
            job.id,
            error.code.value,
            error.message,
            retry_state.failure_history,
        )

        return {
            "job_id": job.id,
            "status": "failed",
            "error_code": error.code.value,
            "error_message": error.message,
            "moved_to_dlq": True,
            "completed_chunks": job.completed_chunks,
        }
