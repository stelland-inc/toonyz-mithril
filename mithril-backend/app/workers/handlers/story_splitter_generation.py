"""Story Splitter generation task handler."""

import logging
from datetime import datetime, timezone

from app.config import get_settings
from app.core.errors import (
    ErrorCode,
    VideoJobError,
    classify_exception,
)
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.core.validators import validate_story_splitter_output
from app.core.story_splitter import (
    Candidate,
    SplitSelectionError,
    select_split_points,
)
from app.models.job import JobDocument, JobStatus
from app.prompts.story_splitter import (
    ACTIVE_STORY_SPLITTER_CANDIDATES_PROMPT,
    ACTIVE_STORY_SPLITTER_PASS2_PROMPT,
)
from app.providers.llm import get_llm_provider
from app.services.firestore import get_job_queue_service
from app.services import s3 as s3_service

logger = logging.getLogger(__name__)
settings = get_settings()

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

        # Call Gemini for story splitting
        logger.info(f"[STORY-SPLITTER] {job_id} - Calling Gemini API for story splitting...")
        parts, selection, _usage = await _split_story_with_gemini(
            story_text,
            job.guidelines or "",
            job.num_parts or 8,
            api_key
        )
        logger.info(f"[STORY-SPLITTER] {job_id} - Split into {len(parts)} parts")
        validate_story_splitter_output(parts)

        try:
            from app.services.credits import get_credits_service, get_text_cost_from_usage
            _cost = get_text_cost_from_usage(settings.story_splitter_llm_model, _usage)
            await get_credits_service().record_credit(
                user_id=job.user_id, project_id=job.project_id,
                job_id=job.id, job_type=job.type.value,
                provider_id="gemini_text", cost_usd=_cost,
            )
        except Exception:
            logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)

        # Check for cancellation after AI call
        await check_cancellation(job_id)

        # Save to project's storySplits document
        logger.debug(f"[STORY-SPLITTER] {job_id} - Uploading split result JSON to S3")
        result_key = s3_service.get_story_splitter_result_key(job.project_id, job_id)
        await s3_service.upload_json_object(result_key, parts)

        logger.debug(f"[STORY-SPLITTER] {job_id} - Updating storySplits document in project")
        await _save_story_splits(
            job.project_id,
            job.guidelines or "",
            job_id,
            result_key=result_key,
        )
        logger.info(f"[STORY-SPLITTER] {job_id} - storySplits document updated")

        # Update job status and store split_result_s3_key so _load_story_split_parts
        # can reliably find the result via S3 without needing the storySplits doc
        state_machine.transition_to(JobStatus.COMPLETED)
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.COMPLETED,
            progress=1.0,
            split_result_s3_key=result_key,
            # QA: Stage 2 event-balance diagnostics for downstream visibility.
            part_event_counts=selection.part_event_counts,
            guardrail_violation=selection.guardrail_violation,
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
        api_key, text, guidelines, num_parts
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
            return await _analyze_part(api_key, part_text, guidelines, idx, num_parts)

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
        provider = get_llm_provider(settings.story_splitter_llm_provider)
        result, usage = await provider.generate_structured(
            settings.story_splitter_llm_model,
            prompt,
            response_schema,
            api_key=api_key,
            system_instruction=system_instruction,
            meta={
                "stage": "story_splitter_candidates",
                "prompt_version": ACTIVE_STORY_SPLITTER_CANDIDATES_PROMPT.version,
            },
        )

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



async def _analyze_part(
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
    provider = get_llm_provider(settings.story_splitter_llm_provider)
    result, _usage = await provider.generate_structured(
        settings.story_splitter_llm_model,
        prompt,
        response_schema,
        api_key=api_key,
        system_instruction=system_instruction,
        meta={
            "stage": "story_splitter_pass2",
            "prompt_version": ACTIVE_STORY_SPLITTER_PASS2_PROMPT.version,
        },
    )
    return result.get("cliffhangers", [])



async def _save_story_splits(
    project_id: str,
    guidelines: str,
    job_id: str,
    result_key: str | None = None,
) -> None:
    """
    Save story split metadata to Firestore.

    Args:
        project_id: The project ID
        guidelines: Guidelines used for splitting
        job_id: The job ID
        result_key: S3 key for the generated parts JSON
    """
    from app.services.firestore import get_story_splits_service

    story_splits_service = get_story_splits_service()
    await story_splits_service.save_story_splits(
        project_id=project_id,
        guidelines=guidelines,
        job_id=job_id,
        result_key=result_key,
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
    then fuzzy word-anchor match (handles minor AI rewrites).
    """
    if not sentence or not text:
        return -1

    direct_index = text.find(sentence)
    if direct_index != -1:
        return direct_index + len(sentence)

    normalized_sentence = _normalize_string(sentence)
    if not normalized_sentence:
        return -1

    normalized_text, index_map = _build_normalized_mapping(text)
    normalized_index = normalized_text.find(normalized_sentence)
    if normalized_index != -1:
        end_normalized_index = normalized_index + len(normalized_sentence) - 1
        if end_normalized_index < len(index_map):
            return index_map[end_normalized_index] + 1

    return _fuzzy_find_split_point(normalized_sentence, normalized_text, index_map)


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