"""Story Splitter generation task handler."""

import logging
import uuid
from contextvars import ContextVar
from typing import Any
from dataclasses import dataclass
from datetime import datetime, timezone

from app.config import get_settings
from app.core.errors import (
    ErrorCode,
    VideoJobError,
    classify_exception,
)
from app.core.episode_slicing import (
    ReadingBatch,
    extend_over_closers,
    is_whole_cut,
    nearest_sentence_end,
    next_batch_end,
)
from app.core.episode_splitting import (
    Episode,
    build_episode_split_qa_report,
    close_final_episode,
    resolve_episodes,
)
from app.core.judge_sampling import should_sample
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.core.validators import validate_story_splitter_output
from app.core.story_splitter import (
    MAX_SPLIT_METADATA_BYTES,
    Candidate,
    SplitSelectionError,
    build_split_metadata,
    select_split_points,
)
from app.models.job import JobDocument, JobStatus
from app.prompts.episode_splitter import (
    ACTIVE_EPISODE_BATCH_SUMMARY_PROMPT,
    ACTIVE_EPISODE_SPLIT_PROMPT,
    BATCH_SUMMARY_RESPONSE_SCHEMA,
    EPISODE_SPLIT_RESPONSE_SCHEMA,
)
from app.prompts.story_splitter import (
    ACTIVE_STORY_SPLITTER_CANDIDATES_PROMPT,
    ACTIVE_STORY_SPLITTER_PASS2_PROMPT,
)
from app.core.llm_stage_selection import with_effort
from app.core.model_routing import route_for_call
from app.providers.llm import get_llm_provider
from app.services.firestore import get_job_queue_service
from app.services.prompt_provenance import record_prompt_call
from app.services import s3 as s3_service
from app.observability import bind_job_context

logger = logging.getLogger(__name__)
settings = get_settings()


def _llm(task: str, provider_attr: str, model_attr: str) -> tuple[Any, str]:
    """12-17: ``(provider, model)`` of a ``task`` call (``app.core.model_routing``). An explicit legacy setting
    (``provider_attr``/``model_attr`` set to a non-default value) still wins, and ``AI_DEFAULT_PROVIDER=gemini`` keeps
    today's call exactly; on OpenAI the provider carries the task's reasoning effort."""
    route = route_for_call(task, getattr(settings, provider_attr), getattr(settings, model_attr),
                           legacy=(provider_attr, model_attr))
    return with_effort(get_llm_provider(route.provider), route.reasoning_effort), route.model


def _routed(provider_attr: str = "story_splitter_llm_provider", model_attr: str = "story_splitter_llm_model") -> Any:
    """12-17: the route of this module's calls (task story_splitting), for what is booked and recorded: the model that answered."""
    return route_for_call("story_splitting", getattr(settings, provider_attr), getattr(settings, model_attr),
                          legacy=(provider_attr, model_attr))

# Concurrency cap for Pass-2 parallel analysis calls (one per part).
# Keeps us safely under QPM rate limits on paid-tier Gemini keys.
_ANALYSIS_CONCURRENCY = 10
_analysis_semaphore: "asyncio.Semaphore | None" = None


def _get_analysis_semaphore() -> "asyncio.Semaphore":
    """Lazy-init so the semaphore binds to the correct running event loop."""
    import asyncio
    global _analysis_semaphore
    if _analysis_semaphore is None:
        _analysis_semaphore = asyncio.Semaphore(_ANALYSIS_CONCURRENCY)
    return _analysis_semaphore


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
        logger.info(f"Cancellation detected for story splitter job {job_id}")
        raise CancellationRequested(f"Job {job_id} was cancelled by user")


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


async def process_story_splitter(
    job_id: str,
    custom_api_key: str | None = None,
    worker_id: str = "worker-1",
) -> dict:
    """
    Split a story into parts with cliffhanger analysis.

    This job:
    1. Calls Gemini to analyze and split the text
    2. Saves split parts to Firestore storySplits document
    3. Updates job status

    Args:
        job_id: The job ID to process
        custom_api_key: Optional custom API key (passed through task queue)
        worker_id: ID of the worker processing this job

    Returns:
        dict with status and result information
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] ========== Starting story splitter job {job_id} ==========")

    # Fetch job from Firestore
    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[STORY-SPLITTER] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    story_text = job.story_text or ""
    story_text_s3_key = getattr(job, "story_text_s3_key", None)
    if story_text_s3_key:
        try:
            story_text = await _download_story_text(story_text_s3_key)
        except Exception as exc:
            logger.error(f"[STORY-SPLITTER] Failed to download story text from S3 for job {job_id}: {exc}")
            raise

    logger.info(f"[STORY-SPLITTER] Job {job_id} loaded: project={job.project_id}, status={job.status}")
    logger.info(f"[STORY-SPLITTER] Text length: {len(story_text)} chars")
    logger.info(f"[STORY-SPLITTER] Num parts: {job.num_parts}")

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
        logger.info(f"[STORY-SPLITTER] {job_id} - Status updated to GENERATING")

        # Check for cancellation before AI call
        await check_cancellation(job_id)

        # Gate 2 (#679): the model decides the episode count itself.
        #
        # The deploy flag is the mode selector — with EPISODE_AUTO_SPLIT_ENABLED on,
        # this stage runs episode mode for every job. There is deliberately no
        # per-user toggle: asking a writer to choose between "AI-decided episodes"
        # and "8 parts" is a choice they have no basis to make.
        #
        # `auto_episodes` on the request stays as an explicit override so probe /
        # eval scripts can force the path on a deploy where the flag is still off.
        # It is OR'd, never AND'd: a job that asks for episode mode always gets it,
        # rather than silently falling back to a fixed part count.
        use_episode_mode = settings.episode_auto_split_enabled or bool(job.auto_episodes)
        # 12-17 (cost ledger): the pass-2 analyses and batch summaries keep their usage here; they were never booked.
        pass_usages: list[tuple[str, object]] = []
        _PASS_USAGES.set(pass_usages)

        episode_outcome: _EpisodeSplitOutcome | None = None
        selection = None
        if use_episode_mode:
            logger.info(f"[STORY-SPLITTER] {job_id} - Episode auto-count mode (Gate 2)")
            parts, episode_outcome = await _split_story_into_episodes(
                job_id,
                story_text,
                job.guidelines or "",
                api_key,
                series_id=job.series_id or "",
                min_chars=job.episode_min_chars or settings.episode_min_chars,
                max_chars=job.episode_max_chars or settings.episode_max_chars,
                max_batch_chars=settings.episode_split_max_batch_chars,
            )
            usages = episode_outcome.usages
            logger.info(
                f"[STORY-SPLITTER] {job_id} - AI decided {len(parts)} episode(s) "
                f"({episode_outcome.start_episode_number}-"
                f"{episode_outcome.last_episode_number}) over "
                f"{len(episode_outcome.batches)} reading batch(es)"
            )
        else:
            # Call Gemini for story splitting
            logger.info(f"[STORY-SPLITTER] {job_id} - Calling Gemini API for story splitting...")
            parts, selection, _usage = await _split_story_with_gemini(
                job_id,
                story_text,
                job.guidelines or "",
                job.num_parts or 8,
                api_key
            )
            usages = [_usage]
            logger.info(f"[STORY-SPLITTER] {job_id} - Split into {len(parts)} parts")

        validate_story_splitter_output(parts)

        try:
            from app.services import cost_ledger
            from app.services.credits import get_credits_service, get_text_cost_from_usage
            _route = _routed()
            for _usage_entry in usages:
                _cost = get_text_cost_from_usage(_route.model, _usage_entry)
                await get_credits_service().record_credit(
                    user_id=job.user_id, project_id=job.project_id,
                    job_id=job.id, job_type=job.type.value,
                    provider_id=f"{_route.provider}_text", cost_usd=_cost,
                    ledger=cost_ledger.job_text_record(job, provider=_route.provider, model=_route.model,
                                                       usage=_usage_entry, task="story_splitting"),
                )
        except Exception:
            logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)
        await _book_pass_usages(job, pass_usages)

        # Check for cancellation after AI call
        await check_cancellation(job_id)

        # Save to project's storySplits document
        logger.debug(f"[STORY-SPLITTER] {job_id} - Uploading split result JSON to S3")
        result_key = s3_service.get_story_splitter_result_key(job.project_id, job_id)
        await s3_service.upload_json_object(result_key, parts)

        logger.debug(f"[STORY-SPLITTER] {job_id} - Updating storySplits document in project")
        metadata = build_split_metadata(parts)
        if metadata.parts is None:
            logger.warning(
                f"[STORY-SPLITTER] {job_id} - Split metadata is {metadata.size_bytes} bytes, "
                f"over the {MAX_SPLIT_METADATA_BYTES}-byte budget even without cliffhangers. "
                f"Writing no partsMetadata; readers fall back to S3 ({result_key})."
            )
        elif metadata.dropped_cliffhangers:
            logger.warning(
                f"[STORY-SPLITTER] {job_id} - Split cliffhangers dropped from partsMetadata "
                f"({metadata.size_bytes} bytes over budget with them). Episode boundaries kept; "
                f"cliffhanger reasons remain in S3 ({result_key})."
            )
        await _save_story_splits(
            job.project_id,
            job.guidelines or "",
            job_id,
            result_key=result_key,
            # [] rather than None on the degraded path: merge=True would otherwise
            # keep a previous split's boundaries next to this split's result key.
            parts_metadata=metadata.parts if metadata.parts is not None else [],
        )
        logger.info(f"[STORY-SPLITTER] {job_id} - storySplits document updated")

        # Update job status and store split_result_s3_key so _load_story_split_parts
        # can reliably find the result via S3 without needing the storySplits doc
        completion_fields: dict = {"split_result_s3_key": result_key}
        if episode_outcome is not None:
            # No part_event_counts / guardrail_violation here: episode boundaries
            # are story-chosen, so there is no fixed part count to balance events
            # across. The omission is recorded explicitly as the
            # `episode_event_balance` not_applicable item inside qa_report, so the
            # rollup sees a skipped rule rather than a missing one.
            completion_fields.update(
                episodes=[e.to_dict() for e in episode_outcome.episodes],
                start_episode_number=episode_outcome.start_episode_number,
                reading_batch_count=len(episode_outcome.batches),
                auto_episodes=True,
                qa_report=episode_outcome.qa_report,
            )
        else:
            # QA: Stage 2 event-balance diagnostics for downstream visibility.
            completion_fields.update(
                part_event_counts=selection.part_event_counts,
                guardrail_violation=selection.guardrail_violation,
            )

        state_machine.transition_to(JobStatus.COMPLETED)
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.COMPLETED,
            progress=1.0,
            **completion_fields,
        )

        # Series Video Guide (#702, spec Part A): the first StorySplitter job for a
        # series generates the frozen guide; later jobs for the same series inherit
        # it and skip regeneration (A.2). Inline call, not a job — fail-open, same
        # discipline as the direction-analysis chain in storyboard_generation.py:
        # this must never fail or block the splitter job itself.
        if settings.series_video_guide_enabled and job.series_id:
            try:
                from app.services.firestore import (
                    get_id_converter_service,
                    get_series_video_guide_service,
                )

                guide_service = get_series_video_guide_service()
                existing_guide = await guide_service.get(job.series_id)
                if existing_guide is not None:
                    logger.info(
                        f"[STORY-SPLITTER] {job_id} - Series {job.series_id} already has a "
                        "frozen video guide; skipping regeneration"
                    )
                else:
                    id_converter_data = await get_id_converter_service().get_data(job.project_id)
                    glossary = (id_converter_data or {}).get("glossary", [])

                    from app.workers.handlers.series_video_guide import (
                        generate_series_video_guide,
                    )

                    guide = await generate_series_video_guide(
                        user_id=job.user_id,
                        project_id=job.project_id,
                        series_id=job.series_id,
                        parts=parts,
                        glossary=glossary,
                        genre_hint=job.genre_hint,
                        api_key=api_key,
                        job_id=job_id,
                    )
                    await guide_service.save(job.series_id, guide, version=1)
                    logger.info(
                        f"[STORY-SPLITTER] {job_id} - Generated and froze Series Video "
                        f"Guide for series {job.series_id}"
                    )
            except Exception:
                logger.warning(
                    f"[STORY-SPLITTER] {job_id} - Failed to generate/check Series Video "
                    f"Guide for series {job.series_id}",
                    exc_info=True,
                )

        # Advance the series counter only after the job is durably completed, so a
        # failed job never burns episode numbers for the series.
        if episode_outcome is not None and job.series_id and episode_outcome.last_episode_number:
            try:
                from app.services.firestore import get_episode_series_service
                await get_episode_series_service().set_last_episode_number(
                    job.series_id, episode_outcome.last_episode_number, job_id=job_id,
                )
            except Exception:
                logger.warning(
                    f"[STORY-SPLITTER] {job_id} - Failed to persist series episode counter",
                    exc_info=True,
                )

        # Gate 2 judge (#679) — warn-only, sampled; never gates this job.
        # Sampled here as well as inside the harness (same deterministic function,
        # same job_id) so unsampled jobs never occupy a broker slot.
        if episode_outcome is not None:
            try:
                if settings.judge_gate2_enabled and should_sample(job_id, settings.judge_gate2_sample_rate):
                    from app.workers.tasks import run_gate2_judge_job
                    await run_gate2_judge_job.kiq(job_id)
                    logger.info(f"[STORY-SPLITTER] {job_id} - Dispatched Gate 2 judge task")
            except Exception as _judge_exc:
                logger.warning(
                    f"[STORY-SPLITTER] {job_id} - Failed to dispatch Gate 2 judge task: {_judge_exc}"
                )

        if story_text_s3_key:
            await s3_service.delete_object(story_text_s3_key)

        logger.info(f"[STORY-SPLITTER] {job_id} ========== JOB COMPLETED SUCCESSFULLY ==========")

        result = {"job_id": job_id, "status": "completed", "parts_count": len(parts)}
        try:
            from app.config import get_settings as _get_settings
            if _get_settings().live_eval_enabled:
                from app.workers.tasks import run_live_eval_job
                await run_live_eval_job.kiq(job_id, job.type.value, result)
                logger.info(f"[STORY-SPLITTER] Dispatched live eval task for job {job_id}")
        except Exception as _eval_exc:
            logger.warning(f"[STORY-SPLITTER] Failed to dispatch live eval task for job {job_id}: {_eval_exc}")

        return result

    except CancellationRequested:
        logger.info(f"[STORY-SPLITTER] {job_id} - Job was cancelled")
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.CANCELLED,
            progress=0.0,
        )
        return {
            "job_id": job_id,
            "status": "cancelled",
        }

    except VideoJobError as e:
        logger.error(f"[STORY-SPLITTER] {job_id} - VideoJobError: {e.code.value} - {e.message}")
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.FAILED,
            error_code=e.code.value,
            error_message=e.message,
            error_retryable=False,
            validation_stage=getattr(e, "_stage", None),
        )
        return {
            "job_id": job_id,
            "status": "failed",
            "error_code": e.code.value,
            "error_message": e.message,
            "retryable": False,
        }

    except Exception as e:
        logger.exception(f"[STORY-SPLITTER] {job_id} - Error during processing: {e}")

        # Classify the error
        error_info = classify_exception(e)

        # Update job status to failed
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.FAILED,
            error_code=error_info.code.value,
            error_message=str(e),
            error_retryable=error_info.retryable,
        )

        return {
            "job_id": job_id,
            "status": "failed",
            "error": str(e),
            "error_code": error_info.code.value,
            "retryable": error_info.retryable,
        }


# Stage 1 candidate-density bounds (see docs/story-splitter-event-balance-spec.md).
_CANDIDATE_MIN_MULTIPLIER = 3   # aim for >= num_parts * 3 candidates
_CANDIDATE_MAX_CAP = 60         # hard ceiling to bound output size / truncation
_CANDIDATE_MAX_RETRIES = 2


async def _split_story_with_gemini(
    job_id: str,
    text: str,
    guidelines: str,
    num_parts: int,
    api_key: str,
) -> tuple[list[dict], object]:
    """
    Three-stage splitting (see docs/story-splitter-event-balance-spec.md).

    Stage 1 (_extract_candidates): one Gemini call over the full text extracts
    every cliffhanger candidate, segments narrative events, and scores intensity.

    Stage 2 (select_split_points, pure code): deterministically choose the N-1
    boundaries that balance event count per part, tiebroken by intensity, with a
    character-length guardrail as a final filter.

    Stage 3 (_analyze_part x N, concurrent): each resulting part gets its own
    Gemini call for BEGINNING/MIDDLE/ENDING cliffhanger analysis. Capped at
    _ANALYSIS_CONCURRENCY simultaneous calls to avoid rate-limit 429s.
    """
    import asyncio

    candidates, total_event_count, split_usage = await _extract_candidates(
        job_id, api_key, text, guidelines, num_parts
    )
    logger.info(
        f"[STORY-SPLITTER] Stage 1 complete: {len(candidates)} candidates, "
        f"{total_event_count} events"
    )

    selection = select_split_points(
        candidates=candidates,
        total_event_count=total_event_count,
        num_parts=num_parts,
        total_chars=len(text),
    )
    if selection.guardrail_violation:
        logger.warning(
            "[STORY-SPLITTER] Stage 2: no guardrail-clean split; using "
            "fewest-violations fallback. part_event_counts="
            f"{selection.part_event_counts}"
        )
    logger.info(
        f"[STORY-SPLITTER] Stage 2 complete: split points at char offsets "
        f"{[b.char_end for b in selection.boundaries]}, "
        f"part_event_counts={selection.part_event_counts}"
    )

    for boundary in selection.boundaries:
        if not is_whole_cut(text, boundary.char_end):
            # Kept: scripts and lists have lines with no final punctuation (#1141 D5).
            at = boundary.char_end
            logger.warning(
                f"[STORY-SPLITTER] {job_id} - Cut at offset {at} is not at a sentence end: "
                f"{text[max(0, at - 10):at]!r} | {text[at:at + 10]!r}"
            )

    # Slice the source at each boundary's char_end into num_parts contiguous parts.
    text_parts: list[str] = []
    prev = 0
    for boundary in selection.boundaries:
        text_parts.append(text[prev:boundary.char_end].strip())
        prev = boundary.char_end
    text_parts.append(text[prev:].strip())

    sem = _get_analysis_semaphore()

    async def _analyze_limited(part_text: str, idx: int) -> list[dict]:
        async with sem:
            return await _analyze_part(job_id, api_key, part_text, guidelines, idx, num_parts)

    analysis_results = await asyncio.gather(
        *[_analyze_limited(part, i) for i, part in enumerate(text_parts)],
        return_exceptions=True,
    )

    parts_with_analysis = []
    for i, (part_text, result) in enumerate(zip(text_parts, analysis_results)):
        if isinstance(result, Exception):
            logger.warning(f"[STORY-SPLITTER] Stage 3 part {i + 1} analysis failed: {result}. Using empty cliffhangers.")
            cliffhangers = []
        else:
            cliffhangers = result
        parts_with_analysis.append({
            "text": part_text,
            "cliffhangers": cliffhangers,
            # QA: narrative events assigned to this part by Stage 2 selection.
            "eventCount": selection.part_event_counts[i],
        })

    logger.info(f"[STORY-SPLITTER] Stage 3 complete: {len(parts_with_analysis)} parts analyzed")
    return parts_with_analysis, selection, split_usage


def _derive_char_ends(
    raw_candidates: list[dict],
    text: str,
) -> list[Candidate]:
    """Re-derive each candidate's source offset in code (never trust the model).

    Candidates are consumed in event order with a forward cursor so that
    repeated sentence text resolves to successive occurrences and offsets stay
    monotonically increasing. Unlocatable candidates are dropped.
    """
    ordered = sorted(
        raw_candidates,
        key=lambda c: (c.get("event_id", 0),),
    )
    result: list[Candidate] = []
    cursor = 0
    for rc in ordered:
        sentence = str(rc.get("sentence", "")).strip()
        if not sentence:
            continue
        rel_end = find_split_point(sentence, text[cursor:])
        if rel_end == -1:
            logger.warning(
                f"[STORY-SPLITTER] Stage 1: dropping unlocatable candidate "
                f"'{sentence[:50]}...'"
            )
            continue
        abs_end = cursor + rel_end
        cursor = abs_end
        try:
            intensity = int(rc.get("intensity_score", 0))
        except (TypeError, ValueError):
            intensity = 0
        result.append(
            Candidate(
                sentence=sentence,
                intensity_score=max(1, min(10, intensity)),
                event_id=int(rc.get("event_id", 0)),
                char_end=abs_end,
            )
        )
    return result


async def _extract_candidates(
    job_id: str,
    api_key: str,
    text: str,
    guidelines: str,
    num_parts: int,
) -> tuple[list[Candidate], int, object]:
    """Stage 1: one Gemini call → cliffhanger candidates + event segmentation.

    Returns (candidates_with_offsets, total_event_count, usage). Retries up to
    _CANDIDATE_MAX_RETRIES when the response yields too few usable candidates or
    too few distinct events to place the required boundaries.
    """
    need = num_parts - 1
    min_candidates = num_parts * _CANDIDATE_MIN_MULTIPLIER
    max_candidates = min(num_parts * 8, _CANDIDATE_MAX_CAP)

    system_instruction = ACTIVE_STORY_SPLITTER_CANDIDATES_PROMPT.render(
        text=text,
        guidelines=guidelines,
        num_parts=num_parts,
        min_candidates=min_candidates,
        max_candidates=max_candidates,
    )

    response_schema = {
        "type": "OBJECT",
        "properties": {
            "candidates": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "sentence": {
                            "type": "STRING",
                            "description": "Exact verbatim quote from the source text.",
                        },
                        "intensity_score": {"type": "INTEGER"},
                        "event_id": {"type": "INTEGER"},
                    },
                    "required": ["sentence", "intensity_score", "event_id"],
                },
            },
            "total_event_count": {"type": "INTEGER"},
        },
        "required": ["candidates", "total_event_count"],
    }

    prompt = (
        f"다음 전체 스크립트를 분석하여 클리프행어 후보와 이벤트를 추출하세요:\n\n"
        f"---\n{text}\n---"
    )

    last_error = "unknown"
    for attempt in range(_CANDIDATE_MAX_RETRIES + 1):
        provider, splitter_model = _llm("story_splitting", "story_splitter_llm_provider", "story_splitter_llm_model")
        result, usage = await provider.generate_structured(
            splitter_model,
            prompt,
            response_schema,
            api_key=api_key,
            system_instruction=system_instruction,
            meta={
                "stage": "story_splitter_candidates",
                "prompt_version": ACTIVE_STORY_SPLITTER_CANDIDATES_PROMPT.version,
            },
        )
        try:
            await record_prompt_call(
                get_job_queue_service(), job_id,
                ACTIVE_STORY_SPLITTER_CANDIDATES_PROMPT, _routed().model,
            )
        except Exception:
            logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)

        raw_candidates = result.get("candidates", [])
        total_event_count = result.get("total_event_count", 0)

        if not isinstance(raw_candidates, list) or not isinstance(total_event_count, int):
            last_error = "malformed candidates/total_event_count"
        elif total_event_count < num_parts:
            last_error = (
                f"total_event_count {total_event_count} < num_parts {num_parts}"
            )
        else:
            candidates = _derive_char_ends(raw_candidates, text)
            eligible_events = {
                c.event_id for c in candidates if 0 <= c.event_id <= total_event_count - 2
            }
            if len(eligible_events) >= need:
                return candidates, total_event_count, usage
            last_error = (
                f"only {len(eligible_events)} usable cut events for {need} boundaries"
            )

        if attempt < _CANDIDATE_MAX_RETRIES:
            logger.warning(
                f"[STORY-SPLITTER] Stage 1 attempt {attempt + 1} insufficient "
                f"({last_error}) — retrying"
            )

    raise ValueError(f"Story splitter Stage 1 failed to produce a usable split: {last_error}")



# 12-17 (cost ledger): pass 2 (``_analyze_part``) and the batch summaries (``_summarize_batch_end``) return no usage to
# their callers, so their paid calls were never booked. Each notes its usage in the job's list (set once per job by
# ``process_story_splitter``; ``asyncio.gather`` copies the context, so concurrent analyses append to the same list),
# and the job books them after its own calls.
_PASS_USAGES: ContextVar[list[tuple[str, object]] | None] = ContextVar("story_splitter_pass_usages", default=None)


def _note_pass_usage(stage: str, usage: object) -> None:
    usages = _PASS_USAGES.get()
    if usages is not None and usage is not None:
        usages.append((stage, usage))


async def _book_pass_usages(job: object, pass_usages: list[tuple[str, object]]) -> None:
    """Book each noted pass call with its ledger record (``gemini_text``, as the job's other calls). Never raises."""
    from app.services import cost_ledger

    # The route that answered (Stream A): with OpenAI the pass ran on the routed model, not the legacy setting.
    route = _routed()
    provider = route.provider
    for stage, usage in pass_usages:
        try:
            ctx = cost_ledger.CostContext.from_job(job, task=stage)
            record = cost_ledger.text_record(ctx, provider=provider, model=route.model,
                                             usage=usage, task=stage, call_key=uuid.uuid4().hex,
                                             source="story_splitter")
            await cost_ledger.book(record, booking_provider_id=f"{provider}_text")
        except Exception:
            logger.warning(f"[STORY-SPLITTER] could not book a {stage} call", exc_info=True)


async def _analyze_part(
    job_id: str,
    api_key: str,
    part_text: str,
    guidelines: str,
    part_index: int,
    total_parts: int,
) -> list[dict]:
    """Pass 2: analyze 3 cliffhangers (BEGINNING, MIDDLE, ENDING) for a single part."""
    system_instruction = ACTIVE_STORY_SPLITTER_PASS2_PROMPT.render(
        guidelines=guidelines,
        part_index=part_index,
        total_parts=total_parts,
    )

    response_schema = {
        "type": "OBJECT",
        "properties": {
            "cliffhangers": {
                "type": "ARRAY",
                "description": "Exactly 3 cliffhangers: BEGINNING, MIDDLE, ENDING in order.",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "sentence": {
                            "type": "STRING",
                            "description": "Exact sentence from the source text.",
                        },
                        "reason": {
                            "type": "STRING",
                            "description": "Korean explanation of why this is an effective cliffhanger.",
                        },
                    },
                    "required": ["sentence", "reason"],
                },
            },
        },
        "required": ["cliffhangers"],
    }

    prompt = f"다음 파트({part_index + 1}/{total_parts})의 클리프행어를 분석해주세요:\n\n---\n{part_text}\n---"
    provider, splitter_model = _llm("story_splitting", "story_splitter_llm_provider", "story_splitter_llm_model")
    result, usage = await provider.generate_structured(
        splitter_model,
        prompt,
        response_schema,
        api_key=api_key,
        system_instruction=system_instruction,
        meta={
            "stage": "story_splitter_pass2",
            "prompt_version": ACTIVE_STORY_SPLITTER_PASS2_PROMPT.version,
        },
    )
    _note_pass_usage("story_splitter_pass2", usage)
    try:
        await record_prompt_call(
            get_job_queue_service(), job_id,
            ACTIVE_STORY_SPLITTER_PASS2_PROMPT, _routed().model,
        )
    except Exception:
        logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)
    return result.get("cliffhangers", [])



# ============================================================================
# Gate 2 (#679) — web-novel episode splitting, AI decides the episode count
# ============================================================================

# Chars of the previous batch's tail fed to the continuity summarizer. The
# summary answers "where did we just leave off", so only the tail matters.
_SUMMARY_TAIL_CHARS = 6000

# Hard ceiling on reading batches, so a pathological locator failure cannot spin
# the worker on a huge manuscript.
_MAX_READING_BATCHES = 40


@dataclass
class _EpisodeSplitOutcome:
    """Everything the completion path needs from the episode-mode split."""

    episodes: list[Episode]
    batches: list[ReadingBatch]
    unresolved: list[dict]
    usages: list[object]
    start_episode_number: int
    qa_report: dict | None

    @property
    def last_episode_number(self) -> int | None:
        return self.episodes[-1].episode_number if self.episodes else None


async def _split_story_into_episodes(
    job_id: str,
    text: str,
    guidelines: str,
    api_key: str,
    *,
    series_id: str,
    min_chars: int,
    max_chars: int,
    max_batch_chars: int,
) -> tuple[list[dict], _EpisodeSplitOutcome]:
    """Episode auto-count split (Gate 2, #679).

    Step 1 — reading-sized slicing (technical): walk the manuscript in batches of
    at most `max_batch_chars`, each cut at a sentence/paragraph boundary. From
    batch 2 on, a short summary of where the previous batch ended is prepended so
    the model does not restart the story.

    Step 2 — episode splitting (story): each batch's model call decides how many
    episodes it contains and marks a verbatim cliffhanger at each episode end.
    Boundaries are re-derived in code from those sentences, so episodes tile the
    source with no gap or overlap by construction.

    The unconsumed tail of a batch (text after its last episode boundary) is
    carried into the next batch rather than forced into a short episode, which is
    why batch starts follow episode boundaries instead of the previous batch end.

    Returns `(parts, outcome)` where `parts` matches the existing StorySplitter
    part contract so downstream stages need no change.
    """
    import asyncio

    from app.services.firestore import get_episode_series_service

    start_episode_number = 1
    if series_id:
        try:
            last = await get_episode_series_service().get_last_episode_number(series_id)
            start_episode_number = last + 1
        except Exception:
            logger.warning(
                f"[STORY-SPLITTER] {job_id} - Failed to read series counter for "
                f"{series_id}; starting at 1", exc_info=True,
            )
    logger.info(
        f"[STORY-SPLITTER] {job_id} - Episode numbering starts at "
        f"{start_episode_number} (series={series_id or 'none'})"
    )

    episodes: list[Episode] = []
    batches: list[ReadingBatch] = []
    unresolved: list[dict] = []
    usages: list[object] = []

    cursor = 0
    batch_index = 0
    previous_summary = ""

    while cursor < len(text) and batch_index < _MAX_READING_BATCHES:
        await check_cancellation(job_id)

        batch_end, cut_kind = next_batch_end(text, cursor, max_batch_chars)
        is_final_batch = batch_end >= len(text)
        batch = ReadingBatch(
            index=batch_index,
            start_char=cursor,
            end_char=batch_end,
            cut_kind=cut_kind,
            has_prev_summary=batch_index > 0,
            summary=previous_summary,
        )
        batches.append(batch)
        logger.info(
            f"[STORY-SPLITTER] {job_id} - Batch {batch_index}: chars "
            f"{cursor}-{batch_end} ({batch.char_count}), cut={cut_kind}, "
            f"final={is_final_batch}"
        )

        next_number = start_episode_number + len(episodes)
        raw_episodes, usage = await _generate_episode_split(
            api_key,
            text[cursor:batch_end],
            guidelines,
            min_chars=min_chars,
            max_chars=max_chars,
            next_episode_number=next_number,
            previous_summary=previous_summary,
            is_final_batch=is_final_batch,
        )
        usages.append(usage)
        try:
            await record_prompt_call(
                get_job_queue_service(), job_id,
                ACTIVE_EPISODE_SPLIT_PROMPT, _routed().model,
            )
        except Exception:
            logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)

        resolution = resolve_episodes(
            raw_episodes,
            text,
            search_start=cursor,
            search_end=batch_end,
            start_episode_number=next_number,
            locate=find_split_point,
        )
        episodes.extend(resolution.episodes)
        unresolved.extend(resolution.unresolved)
        logger.info(
            f"[STORY-SPLITTER] {job_id} - Batch {batch_index}: "
            f"{len(resolution.episodes)} episode(s) resolved, "
            f"{len(resolution.unresolved)} unresolved"
        )

        new_cursor = resolution.cursor
        if new_cursor <= cursor and not is_final_batch:
            # Nothing resolved in this batch. Advancing the cursor without an
            # episode would leave a hole in the coverage, so emit a fallback
            # episode spanning the whole batch. Its empty cliffhanger makes the
            # verbatim auto-check fail, which is exactly the intended signal.
            logger.warning(
                f"[STORY-SPLITTER] {job_id} - Batch {batch_index} produced no "
                f"resolvable cliffhanger; emitting a fallback episode over the "
                f"whole batch"
            )
            episodes.append(
                Episode(
                    episode_number=next_number,
                    start_char_index=cursor,
                    end_char_index=batch_end,
                    char_count=batch_end - cursor,
                    cliffhanger_sentence="",
                    reason="fallback: no cliffhanger in this batch could be located in the source",
                )
            )
            new_cursor = batch_end

        cursor = new_cursor
        batch_index += 1

        if is_final_batch:
            # The batch reached EOF, so there is nothing left to read. Any text
            # after the last episode boundary is a short tail, folded into the
            # final episode by close_final_episode below. Re-entering the loop
            # here would re-read the same tail batch after batch.
            break

        previous_summary = await _summarize_batch_end(
            job_id,
            api_key,
            text[max(batch.start_char, cursor - _SUMMARY_TAIL_CHARS):cursor],
            previous_summary,
        )

    if cursor < len(text) and batch_index >= _MAX_READING_BATCHES:
        logger.warning(
            f"[STORY-SPLITTER] {job_id} - Hit the {_MAX_READING_BATCHES}-batch cap "
            f"with {len(text) - cursor} chars left; the tail is folded into the "
            f"last episode"
        )

    episodes = close_final_episode(
        episodes, text, cursor=cursor, start_episode_number=start_episode_number + len(episodes),
    )

    qa_report = None
    try:
        qa_report = build_episode_split_qa_report(
            job_id,
            episodes,
            text,
            batches=batches,
            max_batch_chars=max_batch_chars,
            min_chars=min_chars,
            max_chars=max_chars,
            start_episode_number=start_episode_number,
            unresolved=unresolved,
        )
        failed = [i["item"] for i in qa_report.get("items", []) if i.get("status") == "fail"]
        logger.info(
            f"[STORY-SPLITTER] {job_id} - Gate 2 QA overall_pass="
            f"{qa_report.get('overall_pass')} failed={failed}"
        )
    except Exception:
        # Observability only — a broken QA harness must never fail the job.
        logger.warning(f"[STORY-SPLITTER] {job_id} - Gate 2 QA report failed", exc_info=True)
        qa_report = None

    # Per-episode BEGINNING/MIDDLE/ENDING analysis, same as the classic path, so
    # the `parts` contract downstream stages consume is identical.
    sem = _get_analysis_semaphore()

    async def _analyze_limited(part_text: str, idx: int) -> list[dict]:
        async with sem:
            return await _analyze_part(job_id, api_key, part_text, guidelines, idx, len(episodes))

    episode_texts = [text[e.start_char_index:e.end_char_index].strip() for e in episodes]
    analysis_results = await asyncio.gather(
        *[_analyze_limited(t, i) for i, t in enumerate(episode_texts)],
        return_exceptions=True,
    )

    parts: list[dict] = []
    for episode, part_text, result in zip(episodes, episode_texts, analysis_results):
        if isinstance(result, Exception):
            logger.warning(
                f"[STORY-SPLITTER] {job_id} - Episode {episode.episode_number} "
                f"analysis failed: {result}. Using empty cliffhangers."
            )
            cliffhangers = []
        else:
            cliffhangers = result
        parts.append({
            "text": part_text,
            "cliffhangers": cliffhangers,
            "episodeNumber": episode.episode_number,
            "cliffhangerSentence": episode.cliffhanger_sentence,
            "charCount": episode.char_count,
        })

    outcome = _EpisodeSplitOutcome(
        episodes=episodes,
        batches=batches,
        unresolved=unresolved,
        usages=usages,
        start_episode_number=start_episode_number,
        qa_report=qa_report,
    )
    return parts, outcome


async def _generate_episode_split(
    api_key: str,
    batch_text: str,
    guidelines: str,
    *,
    min_chars: int,
    max_chars: int,
    next_episode_number: int,
    previous_summary: str,
    is_final_batch: bool,
) -> tuple[list[dict], object]:
    """One model call: how many episodes is this batch, and where does each end?"""
    system_instruction = ACTIVE_EPISODE_SPLIT_PROMPT.render(
        guidelines=guidelines,
        min_chars=min_chars,
        max_chars=max_chars,
        next_episode_number=next_episode_number,
        previous_summary=previous_summary,
        is_final_batch=is_final_batch,
    )
    prompt = (
        f"다음 원고를 읽고 회차를 나누세요:\n\n---\n{batch_text}\n---"
    )
    provider, splitter_model = _llm("story_splitting", "story_splitter_llm_provider", "story_splitter_llm_model")
    result, usage = await provider.generate_structured(
        splitter_model,
        prompt,
        EPISODE_SPLIT_RESPONSE_SCHEMA,
        api_key=api_key,
        system_instruction=system_instruction,
        meta={
            "stage": "episode_split",
            "prompt_version": ACTIVE_EPISODE_SPLIT_PROMPT.version,
        },
    )
    raw = result.get("episodes")
    if not isinstance(raw, list):
        logger.warning("[STORY-SPLITTER] Episode split returned no `episodes` array")
        return [], usage
    return [r for r in raw if isinstance(r, dict)], usage


async def _summarize_batch_end(
    job_id: str,
    api_key: str,
    tail_text: str,
    previous_summary: str,
) -> str:
    """Condense where a batch ended so the next batch continues instead of restarting.

    Never raises: a failed summary degrades continuity for the next batch but
    must not fail the job. The missing summary is caught by the
    `reading_batch_summary_carry` auto-check.
    """
    if not tail_text.strip():
        return previous_summary

    system_instruction = ACTIVE_EPISODE_BATCH_SUMMARY_PROMPT.render(
        previous_summary=previous_summary,
    )
    prompt = f"다음은 방금 읽은 배치의 마지막 부분입니다:\n\n---\n{tail_text}\n---"
    try:
        provider, splitter_model = _llm("story_splitting", "story_splitter_llm_provider", "story_splitter_llm_model")
        result, usage = await provider.generate_structured(
            splitter_model,
            prompt,
            BATCH_SUMMARY_RESPONSE_SCHEMA,
            api_key=api_key,
            system_instruction=system_instruction,
            meta={
                "stage": "episode_batch_summary",
                "prompt_version": ACTIVE_EPISODE_BATCH_SUMMARY_PROMPT.version,
            },
        )
    except Exception:
        logger.warning("[STORY-SPLITTER] Batch continuity summary failed", exc_info=True)
        return previous_summary
    _note_pass_usage("episode_batch_summary", usage)

    try:
        await record_prompt_call(
            get_job_queue_service(), job_id,
            ACTIVE_EPISODE_BATCH_SUMMARY_PROMPT, _routed().model,
        )
    except Exception:
        logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)

    summary = str(result.get("summary") or "").strip()
    characters = result.get("characters")
    if isinstance(characters, list) and characters:
        names = ", ".join(str(c) for c in characters[:12])
        summary = f"{summary}\n등장인물: {names}" if summary else f"등장인물: {names}"
    return summary or previous_summary


async def _save_story_splits(
    project_id: str,
    guidelines: str,
    job_id: str,
    result_key: str | None = None,
    parts_metadata: list[dict] | None = None,
) -> None:
    """
    Save story split metadata to Firestore.

    Args:
        project_id: The project ID
        guidelines: Guidelines used for splitting
        job_id: The job ID
        result_key: S3 key for the generated parts JSON
        parts_metadata: Text-less per-part metadata (#763)
    """
    from app.services.firestore import get_story_splits_service

    story_splits_service = get_story_splits_service()
    await story_splits_service.save_story_splits(
        project_id=project_id,
        guidelines=guidelines,
        job_id=job_id,
        result_key=result_key,
        parts_metadata=parts_metadata,
    )


async def _download_story_text(key: str) -> str:
    """
    Download story text from S3, with backward-compatible fallback.

    Some deployments may have an older s3 module without download_text_object.
    """
    download_text = getattr(s3_service, "download_text_object", None)
    if callable(download_text):
        return await download_text(key)

    logger.warning("[STORY-SPLITTER] download_text_object not found; using fallback S3 download.")
    client = s3_service.get_s3_client()
    target_bucket = s3_service.settings.videos_bucket
    response = client.get_object(Bucket=target_bucket, Key=key)
    body = response["Body"].read()
    if isinstance(body, bytes):
        return body.decode("utf-8")
    return str(body)


def find_split_point(sentence: str, text: str) -> int:
    """
    Locate the end index of a sentence within a larger text.

    Tries exact match, then normalized match (tolerates quote/punctuation variants),
    then a whitespace-free match (tolerates line breaks inside words), then fuzzy
    word-anchor match (handles minor AI rewrites). Every result is extended over the
    terminators and closing marks directly after it, so a cut never leaves a final
    `.` or `”` for the next part (#1141).
    """
    if not sentence or not text:
        return -1

    direct_index = text.find(sentence)
    if direct_index != -1:
        return extend_over_closers(text, direct_index + len(sentence))

    normalized_sentence = _normalize_string(sentence)
    if not normalized_sentence:
        return -1

    normalized_text, index_map = _build_normalized_mapping(text)
    normalized_index = normalized_text.find(normalized_sentence)
    if normalized_index != -1:
        end_normalized_index = normalized_index + len(normalized_sentence) - 1
        if end_normalized_index < len(index_map):
            return extend_over_closers(text, index_map[end_normalized_index] + 1)

    compact_end = _whitespace_free_find_split_point(normalized_sentence, normalized_text, index_map)
    if compact_end != -1:
        return extend_over_closers(text, compact_end)

    fuzzy_end = _fuzzy_find_split_point(normalized_sentence, normalized_text, index_map)
    if fuzzy_end == -1:
        return -1
    fuzzy_end = extend_over_closers(text, fuzzy_end)
    return extend_over_closers(text, nearest_sentence_end(text, fuzzy_end))


# A whitespace-free match must be at least this long, or it could join two words.
_WHITESPACE_FREE_MIN_CHARS = 6


def _whitespace_free_find_split_point(
    norm_sentence: str, norm_text: str, index_map: list[int]
) -> int:
    """Match with all whitespace removed from both sides (line breaks inside words).

    Exact on every character except whitespace. Returns the end offset in the
    original text, or -1.
    """
    compact_sentence = "".join(ch for ch in norm_sentence if not ch.isspace())
    if len(compact_sentence) < _WHITESPACE_FREE_MIN_CHARS:
        return -1

    compact_chars: list[str] = []
    compact_map: list[int] = []
    for position, ch in enumerate(norm_text):
        if ch.isspace():
            continue
        compact_chars.append(ch)
        compact_map.append(index_map[position])

    found = "".join(compact_chars).find(compact_sentence)
    if found == -1:
        return -1
    return compact_map[found + len(compact_sentence) - 1] + 1


def _fuzzy_find_split_point(norm_sentence: str, norm_text: str, index_map: list[int]) -> int:
    """
    Fuzzy fallback: anchor on the first 4 words OR last 4 words, then verify the
    expected-length window has >=82% similarity. Trying both ends handles cases where
    the AI rewrites the beginning but preserves the ending (or vice versa).
    """
    import difflib

    words = norm_sentence.split()
    if len(words) < 3:
        return -1

    norm_sentence_lower = norm_sentence.lower()
    norm_text_lower = norm_text.lower()
    sentence_len = len(norm_sentence)
    FUZZY_THRESHOLD = 0.82

    # Build (anchor_text, char_offset_within_sentence) pairs.
    # char_offset is where the anchor starts inside norm_sentence, so we can back-calculate
    # the estimated window start in norm_text.
    anchor_count = min(4, len(words))
    anchors: list[tuple[str, int]] = []

    # First-word anchor (offset = 0)
    anchors.append((" ".join(words[:anchor_count]), 0))

    # Last-word anchor (offset = position of last anchor_count words in sentence)
    if len(words) > anchor_count:
        suffix = " ".join(words[-anchor_count:])
        suffix_offset = len(norm_sentence) - len(suffix)
        anchors.append((suffix, suffix_offset))

    for anchor, anchor_sentence_offset in anchors:
        anchor_lower = anchor.lower()
        search_start = 0
        while True:
            anchor_pos = norm_text_lower.find(anchor_lower, search_start)
            if anchor_pos == -1:
                break

            window_start = anchor_pos - anchor_sentence_offset
            if window_start < 0:
                search_start = anchor_pos + 1
                continue

            expected_end = window_start + sentence_len
            if expected_end <= len(norm_text):
                candidate = norm_text_lower[window_start:expected_end]
                ratio = difflib.SequenceMatcher(None, norm_sentence_lower, candidate).ratio()
                if ratio >= FUZZY_THRESHOLD:
                    end_idx = expected_end - 1
                    if end_idx < len(index_map):
                        return index_map[end_idx] + 1

            search_start = anchor_pos + 1

    return -1


def _normalize_string(value: str) -> str:
    builder: list[str] = []
    for char in value:
        normalized = _normalize_char(char)
        if normalized:
            builder.append(normalized)
    return "".join(builder)


def _build_normalized_mapping(text: str) -> tuple[str, list[int]]:
    normalized_chars: list[str] = []
    index_map: list[int] = []

    for index, char in enumerate(text):
        normalized = _normalize_char(char)
        if not normalized:
            continue
        for segment in normalized:
            normalized_chars.append(segment)
            index_map.append(index)

    return "".join(normalized_chars), index_map


def _normalize_char(char: str) -> str:
    if char == "\r":
        return ""
    if char in {"​", "﻿"}:
        return ""
    if char in {" ", "\n", "\t", "", ""}:
        return " "
    if char in {"“", "”"}:  # " "
        return '"'
    if char in {"‘", "’"}:  # ' '
        return "'"
    if char in {"—", "–"}:  # -- -
        return "-"
    if char == "…":  # ...
        return "..."
    return char