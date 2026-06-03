"""Story Splitter generation task handler."""

import json
import logging
from datetime import datetime, timezone

from google import genai
from google.genai import types

from app.config import get_settings
from app.core.errors import (
    ErrorCode,
    VideoJobError,
    classify_exception,
)
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.core.validators import validate_story_splitter_output
from app.models.job import JobDocument, JobStatus
from app.services.firestore import get_job_queue_service
from app.services import s3 as s3_service

logger = logging.getLogger(__name__)
settings = get_settings()

MODEL_NAME = "gemini-2.5-pro"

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


# Balance thresholds (Suggestion 2).
# Parts outside [avg * MIN, avg * MAX] trigger a corrective retry.
_BALANCE_MAX_RATIO = 1.8
_BALANCE_MIN_RATIO = 0.4
_BALANCE_MAX_RETRIES = 2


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
        parts, _usage = await _split_story_with_gemini(
            story_text,
            job.guidelines or "",
            job.num_parts or 8,
            api_key
        )
        logger.info(f"[STORY-SPLITTER] {job_id} - Split into {len(parts)} parts")
        validate_story_splitter_output(parts)

        try:
            from app.services.credits import get_credits_service, get_text_cost
            _cost = get_text_cost(MODEL_NAME, _usage.prompt_token_count or 0, _usage.candidates_token_count or 0)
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
        )

        if story_text_s3_key:
            await s3_service.delete_object(story_text_s3_key)

        logger.info(f"[STORY-SPLITTER] {job_id} ========== JOB COMPLETED SUCCESSFULLY ==========")
        return {
            "job_id": job_id,
            "status": "completed",
            "parts_count": len(parts),
        }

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


async def _split_story_with_gemini(
    text: str,
    guidelines: str,
    num_parts: int,
    api_key: str,
) -> tuple[list[dict], object]:
    """
    Two-pass Gemini approach for reliable large-scale splitting.

    Pass 1 (_get_split_sentences): sends full text, asks only for N-1 boundary
    sentences (small output schema). Applies numeric size targets (Suggestion 1),
    narrative transition rules (Suggestion 3), and retries with corrective
    balance feedback when a part is too large or too small (Suggestion 2).

    Pass 2 (_analyze_part x N, concurrent): each part gets its own Gemini call
    with only that part's text. Capped at _ANALYSIS_CONCURRENCY simultaneous
    calls to avoid rate-limit 429s.
    """
    import asyncio

    client = genai.Client(api_key=api_key)

    text_parts, split_usage = await _get_split_sentences(client, text, guidelines, num_parts)
    logger.info(f"[STORY-SPLITTER] Pass 1 complete: {len(text_parts)} parts")

    sem = _get_analysis_semaphore()

    async def _analyze_limited(part_text: str, idx: int) -> list[dict]:
        async with sem:
            return await _analyze_part(client, part_text, guidelines, idx, num_parts)

    analysis_results = await asyncio.gather(
        *[_analyze_limited(part, i) for i, part in enumerate(text_parts)],
        return_exceptions=True,
    )

    parts_with_analysis = []
    for i, (part_text, result) in enumerate(zip(text_parts, analysis_results)):
        if isinstance(result, Exception):
            logger.warning(f"[STORY-SPLITTER] Pass 2 part {i + 1} analysis failed: {result}. Using empty cliffhangers.")
            cliffhangers = []
        else:
            cliffhangers = result
        parts_with_analysis.append({"text": part_text, "cliffhangers": cliffhangers})

    logger.info(f"[STORY-SPLITTER] Pass 2 complete: {len(parts_with_analysis)} parts analyzed")
    return parts_with_analysis, split_usage


async def _get_split_sentences(
    client: genai.Client,
    text: str,
    guidelines: str,
    num_parts: int,
    balance_feedback: str = "",
    _balance_attempt: int = 0,
) -> tuple[list[str], object]:
    """
    Pass 1: ask Gemini only for the N-1 boundary sentences.

    Injects numeric character-count targets and narrative transition rules.
    After splitting, validates part sizes against [avg * MIN, avg * MAX].
    If imbalanced, retries up to _BALANCE_MAX_RETRIES times with corrective
    feedback; balance is re-checked after every retry (not just the first).
    """
    target_chars = len(text) // num_parts
    min_chars = int(target_chars * _BALANCE_MIN_RATIO)
    max_chars = int(target_chars * _BALANCE_MAX_RATIO)

    balance_section = (
        f"\n\n**[이전 분할 결과 피드백 — 반드시 반영하세요]**\n{balance_feedback}"
        if balance_feedback else ""
    )

    system_instruction = (
        f"당신은 텍스트 분할 전문가입니다. 주어진 텍스트를 {num_parts}개의 파트로 나누기 위해,\n"
        f"각 파트(마지막 파트 제외)를 마무리할 **마지막 문장**을 정확히 {num_parts - 1}개 찾아내세요.\n\n"
        f"**[크기 목표 — 최우선 순위]**\n"
        f"파트당 목표 글자 수: 약 {target_chars:,}자\n"
        f"허용 범위: 최소 {min_chars:,}자 ~ 최대 {max_chars:,}자\n"
        f"글자 수 목표를 클리프행어 품질보다 우선시하세요.\n"
        f"{max_chars:,}자를 초과하거나 {min_chars:,}자 미만인 파트가 생기면 안 됩니다.\n\n"
        f"**[내러티브 분할 규칙]**\n"
        f"1. 각 파트는 반드시 최소 1개의 독립적인 내러티브 이벤트(전투, 만남, 갈등, 발견, 반전 등)를 포함해야 합니다.\n"
        f"2. 분할 지점은 이벤트 중간이 아닌, 이벤트와 이벤트 사이의 자연스러운 전환점이어야 합니다.\n"
        f"3. 하나의 이벤트(예: 하나의 전투 장면)가 여러 파트에 분산되는 것을 최대한 피하세요.\n"
        f"4. 페이싱, 사건 밀도, 이야기 리듬을 고려하여 분할하세요.\n"
        f"5. 주요 이벤트를 특정 파트에 집중시키지 마세요. 흥미로운 사건과 갈등은 모든 파트에 고르게 분포되어야 합니다.\n"
        f"6. 각 파트는 스토리보드 제작에 적합하도록 독립적으로 이해 가능한 완결된 내러티브 흐름을 가져야 합니다.\n"
        f"7. 각 파트의 내러티브는 명확해야 합니다. 앞 파트의 맥락 없이는 이해 불가능하게 시작하거나 서사가 중간에 흐지부지 끊기는 분할은 피하세요.\n\n"
        f"**[절대적인 규칙]**\n"
        f"1. \"cliffhangerSentences\" 배열에는 **정확히 {num_parts - 1}개**의 문장이 포함되어야 합니다.\n"
        f"2. 모든 문장은 원본 텍스트에 있는 문장과 **정확히 일치**해야 합니다. 단어, 구두점, 띄어쓰기 등을 절대 변경하지 마십시오.\n"
        f"3. 선택된 각 문장은 그 자체로 독자의 궁금증을 유발하는 클리프행어여야 합니다.\n\n"
        f"사용자 가이드라인: {guidelines or '추가 가이드라인 없음.'}"
        f"{balance_section}"
    )

    response_schema = {
        "type": "OBJECT",
        "properties": {
            "cliffhangerSentences": {
                "type": "ARRAY",
                "description": f"Exactly {num_parts - 1} sentences. Each is the last sentence of a part and must be an exact quote from the source text.",
                "items": {"type": "STRING"},
            },
        },
        "required": ["cliffhangerSentences"],
    }

    prompt = (
        f"다음 전체 스크립트를 {num_parts}개의 파트로 나눌 "
        f"분할 지점({num_parts - 1}개의 문장)을 찾아주세요:\n\n---\n{text}\n---"
    )

    max_sentence_retries = 2
    for sentence_attempt in range(max_sentence_retries + 1):
        response = await _call_gemini_with_retry(client, prompt, system_instruction, response_schema)

        response_text = response.text.strip() if response.text else ""
        if not response_text:
            raise ValueError("Empty response from Gemini API (Pass 1)")

        result = json.loads(response_text)
        cliffhanger_sentences = result.get("cliffhangerSentences", [])

        if not isinstance(cliffhanger_sentences, list) or len(cliffhanger_sentences) != num_parts - 1:
            raise ValueError(
                f"AI returned wrong number of split sentences. "
                f"Expected: {num_parts - 1}, Got: {len(cliffhanger_sentences)}"
            )

        # Locate each sentence in the text and build parts
        text_parts: list[str] = []
        remaining_text = text
        unlocatable: str | None = None

        for sentence in cliffhanger_sentences:
            s = sentence.strip()
            split_point = find_split_point(s, remaining_text)
            if split_point == -1:
                unlocatable = s
                break
            text_parts.append(remaining_text[:split_point].strip())
            remaining_text = remaining_text[split_point:]

        if unlocatable is not None:
            if sentence_attempt < max_sentence_retries:
                logger.warning(
                    f"[STORY-SPLITTER] Pass 1 attempt {sentence_attempt + 1}: "
                    f"could not locate '{unlocatable[:60]}...' — retrying"
                )
                continue
            raise ValueError(
                "AI returned a split sentence that could not be found in the original script. "
                "The AI may have altered the sentence."
            )

        text_parts.append(remaining_text.strip())

        if len(text_parts) != num_parts:
            raise ValueError(f"Part count mismatch: expected {num_parts}, got {len(text_parts)}")

        # Balance validation — always runs; retries up to _BALANCE_MAX_RETRIES times.
        if _balance_attempt < _BALANCE_MAX_RETRIES:
            avg_len = sum(len(p) for p in text_parts) / num_parts
            total_chars = len(text)
            imbalanced = [
                (i + 1, len(p))
                for i, p in enumerate(text_parts)
                if len(p) > avg_len * _BALANCE_MAX_RATIO or len(p) < avg_len * _BALANCE_MIN_RATIO
            ]
            if imbalanced:
                # Compute cumulative positions of each split boundary so feedback
                # can tell Gemini exactly where each split currently sits and where
                # it should move — without imposing hard position targets upfront.
                cumulative = 0
                split_positions = []
                for part in text_parts[:-1]:
                    cumulative += len(part)
                    split_positions.append(cumulative)

                feedback_lines = []
                for part_num, part_len in imbalanced:
                    is_last = part_num == num_parts
                    target_cumulative = int(avg_len * part_num)
                    if part_len > avg_len * _BALANCE_MAX_RATIO:
                        if is_last:
                            current_pos = split_positions[part_num - 2]
                            current_pct = current_pos * 100 // total_chars
                            target_pos = int(avg_len * (num_parts - 1))
                            target_pct = target_pos * 100 // total_chars
                            feedback_lines.append(
                                f"- 파트 {part_num} (마지막 파트): {part_len:,}자 -> 너무 큽니다 (목표: ~{int(avg_len):,}자). "
                                f"{num_parts - 1}번째 분할 문장이 현재 약 {current_pos:,}자 지점 (전체의 {current_pct}%)에 있습니다. "
                                f"약 {target_pos:,}자 지점 (전체의 {target_pct}%) 근처에서 새로운 분할 문장을 찾아주세요."
                            )
                        else:
                            current_pos = split_positions[part_num - 1]
                            current_pct = current_pos * 100 // total_chars
                            target_pct = target_cumulative * 100 // total_chars
                            feedback_lines.append(
                                f"- 파트 {part_num}: {part_len:,}자 -> 너무 큽니다 (목표: ~{int(avg_len):,}자). "
                                f"{part_num}번째 분할 문장이 현재 약 {current_pos:,}자 지점 (전체의 {current_pct}%)에 있습니다. "
                                f"약 {target_cumulative:,}자 지점 (전체의 {target_pct}%) 근처로 이동해주세요."
                            )
                    else:
                        if not is_last:
                            current_pos = split_positions[part_num - 1]
                            current_pct = current_pos * 100 // total_chars
                            target_pct = target_cumulative * 100 // total_chars
                            feedback_lines.append(
                                f"- 파트 {part_num}: {part_len:,}자 -> 너무 작습니다 (목표: ~{int(avg_len):,}자). "
                                f"{part_num}번째 분할 문장이 현재 약 {current_pos:,}자 지점 (전체의 {current_pct}%)에 있습니다. "
                                f"약 {target_cumulative:,}자 지점 (전체의 {target_pct}%) 근처로 이동해주세요."
                            )
                        else:
                            feedback_lines.append(
                                f"- 파트 {part_num} (마지막 파트): {part_len:,}자 -> 너무 작습니다 (목표: ~{int(avg_len):,}자). "
                                f"앞 파트와의 경계를 앞쪽으로 당겨주세요."
                            )
                feedback = (
                    "\n".join(feedback_lines)
                    + f"\n목표 파트당 글자 수: 약 {int(avg_len):,}자"
                )
                logger.warning(
                    f"[STORY-SPLITTER] Balance check failed (attempt {_balance_attempt + 1}) for parts "
                    f"{[p for p, _ in imbalanced]} — retrying with corrective feedback"
                )
                return await _get_split_sentences(
                    client, text, guidelines, num_parts,
                    balance_feedback=feedback,
                    _balance_attempt=_balance_attempt + 1,
                )

        return text_parts, response.usage_metadata

    raise ValueError("Pass 1 failed to produce locatable split sentences after all retries.")


async def _analyze_part(
    client: genai.Client,
    part_text: str,
    guidelines: str,
    part_index: int,
    total_parts: int,
) -> list[dict]:
    """Pass 2: analyze 3 cliffhangers (BEGINNING, MIDDLE, ENDING) for a single part."""
    system_instruction = (
        f"당신은 클리프행어 분석 전문가입니다. 주어진 파트({part_index + 1}/{total_parts})에서\n"
        f"3개의 핵심 클리프행어 포인트를 분석하세요:\n\n"
        f"1. BEGINNING (도입부 훅) - 파트 초반에서 독자를 끌어들이는 문장\n"
        f"2. MIDDLE (중반부) - 파트 중간에서 긴장감을 유지하는 문장\n"
        f"3. ENDING (절단면) - 파트 끝에서 다음 파트로 이어지는 클리프행어 문장\n\n"
        f"**절대적인 규칙:**\n"
        f"1. \"cliffhangers\" 배열에는 **정확히 3개**의 항목이 포함되어야 합니다 (BEGINNING, MIDDLE, ENDING 순서).\n"
        f"2. 모든 \"sentence\"는 원본 텍스트에 있는 문장과 **정확히 일치**해야 합니다.\n"
        f"3. 각 \"reason\"은 왜 이 문장이 해당 위치에서 효과적인 클리프행어인지 한국어로 간결하게 설명해야 합니다.\n\n"
        f"사용자 가이드라인: {guidelines or '추가 가이드라인 없음.'}"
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
    response = await _call_gemini_with_retry(client, prompt, system_instruction, response_schema)
    response_text = response.text.strip() if response.text else ""
    if not response_text:
        logger.warning(f"[STORY-SPLITTER] Empty analysis response for part {part_index + 1}")
        return []
    return json.loads(response_text).get("cliffhangers", [])


async def _call_gemini_with_retry(
    client: genai.Client,
    prompt: str,
    system_instruction: str,
    response_schema: dict,
    max_retries: int = 3,
) -> object:
    """Gemini call with exponential backoff on 503/overload errors."""
    import asyncio

    delay = 2.0
    for attempt in range(max_retries):
        try:
            return await client.aio.models.generate_content(
                model=MODEL_NAME,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json",
                    response_schema=response_schema,
                ),
            )
        except Exception as e:
            error_msg = str(e)
            is_overload = "503" in error_msg or "overloaded" in error_msg or "UNAVAILABLE" in error_msg
            if is_overload and attempt < max_retries - 1:
                logger.warning(f"Gemini attempt {attempt + 1} overloaded, retrying in {delay:.1f}s...")
                await asyncio.sleep(delay)
                delay *= 2
            else:
                raise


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