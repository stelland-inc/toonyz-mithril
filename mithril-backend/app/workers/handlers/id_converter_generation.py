"""ID Converter generation task handlers."""

import logging
from datetime import datetime, timezone

from app.config import get_settings
from app.core.errors import (
    ErrorCode,
    VideoJobError,
    classify_exception,
)
from app.core.id_converter_qa import build_id_converter_qa_report, repair_tag_prefixes
from app.core.qa_reroll import select_reroll_targets
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.core.validators import validate_id_converter_glossary_output, validate_id_converter_batch_chunk_output
from app.models.job import IdConverterBatchJobSubmitRequest, JobDocument, JobStatus
from app.providers.llm import get_llm_provider
from app.services.firestore import get_job_queue_service, get_id_converter_service

logger = logging.getLogger(__name__)
settings = get_settings()

# Targeted-reroll opt-in for Gate 1 QA rules (#664). MEASURE-FIRST: stays empty
# until >=1 week of observe-only data shows a rule fires often enough to justify
# the reroll cost. Add a rule's `item` name (e.g. "single_protagonist") here —
# and supply the per-unit reroll callbacks to run_targeted_reroll — to enable it.
REROLL_RULES: frozenset[str] = frozenset()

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

    logger.info(f"[ID-CONV-GLOSSARY] Job {job_id} loaded: project={job.project_id}, status={job.status}")
    logger.info(f"[ID-CONV-GLOSSARY] Text length: {len(job.original_text or '')} chars")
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

        # Call Gemini for glossary analysis
        logger.info(f"[ID-CONV-GLOSSARY] {job_id} - Calling Gemini API for entity extraction...")
        entities, _usage = await _analyze_glossary_with_gemini(
            job.original_text or "",
            job.file_uri,
            api_key
        )
        logger.info(f"[ID-CONV-GLOSSARY] {job_id} - ✓ Extracted {len(entities)} entities")
        validate_id_converter_glossary_output(entities)

        try:
            from app.services.credits import get_credits_service, get_text_cost_from_usage
            _cost = get_text_cost_from_usage(settings.id_converter_llm_model, _usage)
            await get_credits_service().record_credit(
                user_id=job.user_id, project_id=job.project_id,
                job_id=job.id, job_type=job.type.value,
                provider_id="gemini_text", cost_usd=_cost,
            )
        except Exception:
            logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)

        # Save to project's idConverter document
        logger.debug(f"[ID-CONV-GLOSSARY] {job_id} - Updating idConverter document in project")
        await id_converter_service.update_glossary(
            project_id=job.project_id,
            glossary=entities,
            current_step="analysis",
            glossary_job_id=job_id,
        )
        logger.info(f"[ID-CONV-GLOSSARY] {job_id} - ✓ idConverter document updated")

        # Safe deterministic repair (#658): prepend the correct C_/I_/L_ prefix
        # to variant ids whose entity type is known but whose tag lacks a
        # recognized prefix. Runs BEFORE chaining/store so the batch conversion,
        # the stored glossary, and the QA report all see the fixed tags. Mutates
        # `entities` in place; non-blocking — failures never gate the job.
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

        # Chain: automatically chunk the source text, create a batch conversion
        # job, and enqueue it so the frontend no longer needs to trigger batch
        # conversion. Failures here must NOT fail the glossary job itself — the
        # frontend manual path can still recover.
        await _chain_batch_conversion(job, entities, custom_api_key)

        # Deterministic rule-check QA harness (#658): non-blocking,
        # observability-only. Any exception here is caught, logged, and
        # results in qa_report=None — it must never fail or gate the job.
        qa_report = None
        try:
            qa_report = build_id_converter_qa_report(
                job_id, entities, source_text=job.original_text or "",
                repaired=repaired_records,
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

        # Update job with results
        state_machine.transition_to(JobStatus.COMPLETED)
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.COMPLETED,
            progress=1.0,
            glossary_result=entities,
            qa_report=qa_report,
        )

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
    if not job.original_text:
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

        chunks = create_chunks(job.original_text)
        logger.info(
            f"[ID-CONV-GLOSSARY] {job.id} - Chaining batch conversion: "
            f"{len(chunks)} chunk(s) from {len(job.original_text)} chars"
        )

        req = IdConverterBatchJobSubmitRequest(
            project_id=job.project_id,
            glossary=entities,
            chunks=chunks,
            api_key=None,  # real key is forwarded via the task queue, never stored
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


async def _analyze_glossary_with_gemini(
    text: str,
    file_uri: str | None,
    api_key: str
) -> list[dict]:
    """Call the LLM to analyze text and extract entities."""
    system_prompt = """
You are a professional storyboard script analyzer for Webnovels.
Read the provided webnovel text/file.

Your goal is to identify storyboard-relevant entities and classify each character by narrative role.

## What to Extract

1. Characters — all named or visually recurring characters needed for storyboard continuity. Include protagonists, plot-relevant characters, and minor/background characters that appear as identifiable people (named servants, guards, classmates, crowd leaders, recurring attendants, "Guard A" style labels). Do not include completely generic crowds with no stable identity.
2. Recurrent/Symbolic Items — specific named objects with narrative weight (weapons, artifacts, heirlooms, e.g. 'Crystal Ball', 'Demon Sword')
3. Locations — named places that recur or matter to the plot

For each entity, identify its Variants based on persistent, storyboard-relevant visual appearance changes that are clearly supported by the text.

## Variant Rules (CRITICAL)

A variant = a visually distinct state that must be drawn differently and consistently across scenes.
Only create a new variant when one of the 5 conditions below applies. In every other case, always
collapse to the base/present variant.

[Condition 1] Life-stage change (age bracket)
young child (0-6) / pre-teen (7-11) / teenager (12-17) / young adult (18-29) / middle-aged (30-55) /
elderly (56+). Only create a new variant if the character is portrayed in a meaningfully different
life stage. The passage of time within the same life stage does not create a variant.

[Condition 2] Recurring outfit/uniform mode change
A reversible costume mode that alternates depending on situation, e.g. school uniform <-> battle
armor, police uniform <-> casual clothes. Any situational swap the character can plausibly wear
again later falls under this condition.

[Condition 3] Major physical transformation
Cases where the body form itself fundamentally changes, e.g. human <-> undead, before/after a curse.

[Condition 4] Regression / reincarnation split
Cases where the same character's timeline branches, e.g. before death vs. after regression/rebirth.

[Condition 5] Social status / rank-phase change (irreversible)
A change in social status or rank that the text marks with a visible difference and presents as a
lasting change that is NOT shown reverting later in the text — e.g. slave -> freed commoner ->
granted a noble title. Judge only on what the text shows so far; do not assume a future reversal.

  * Distinguishing Condition 2 from Condition 5: if the character could plausibly wear that outfit
  again later (situational, reversible), classify it as Condition 2. If the social standing itself
  changes in one direction and is not shown reverting, classify it as Condition 5.
  * If both Condition 2 and Condition 5 apply to the same change, prefer Condition 5.

DO NOT create a variant for:
- Emotions (anger, crying, joy)
- Actions or poses (running, fighting, sitting)
- Scene-specific states (drunk, tired, scared)
- Temporary injuries (bleeding, bruised) unless the injury is a permanent defining trait
- One-off wardrobe changes that are never reused and do not define a stable visual mode

CRITICAL SPLITTING RULE:
- If the text clearly supports two recurring present-day looks for the same character, keep them as separate variants instead of collapsing them into a generic PRESENT bucket.
- Example: if a character repeatedly appears in police uniform and also repeatedly appears in casual clothes, create both C_NAME_PRESENT_POLICE and C_NAME_PRESENT_CASUAL.
- Use a generic PRESENT/base variant only when the text does NOT support a reliable, recurring subdivision.

If evidence is weak or only appears once, map back to the nearest persistent variant. Temporary contextual states always collapse to the nearest persistent variant.

Examples of CORRECT behavior:
- "Angry John" → JOHN (base variant, not a new ID)
- "Running Elisa" → ELISA_PRESENT (base variant, not a new ID)
- "John as a child" → JOHN_CHILD (new variant: age is persistent)
- "Elisa before execution" → ELISA_BEFORE (new variant: different life-phase)

## Role Classification (CRITICAL — use narrative relevance, NOT appearance frequency)

Assign a `role` to every CHARACTER entity using this two-step process:

Step 1 — Identify protagonists (main)
Ask: "Who is this story fundamentally about?" Limit to 1–3 characters maximum.
- main: Protagonist(s) and co-protagonists whose growth, goals, or fate the central narrative arc revolves around. Usually the POV character and their closest narrative counterpart (e.g. primary love interest, co-hero). If the story could still exist without this character, they are NOT main.
- Note: Central antagonists are `supporting` unless the story is told from their POV. Being the villain does not make someone main.
- Tiebreaker: When uncertain between `main` and `supporting`, always assign `supporting`.

Step 2 — Split remaining characters into supporting vs extra
- supporting: Characters who meaningfully affect the plot, relationships, or protagonist's development — mentors, key allies, recurring rivals, love interests, catalysts for major events. Includes characters with speaking roles only when those lines drive scenes, reveal important information, or shape the protagonist's decisions.
- extra: Minor/background characters with no lasting narrative consequence — named servants, guards, classmates, crowd members, attendants, clerks, messengers, or one-scene bystanders. If the character could be replaced by any generic NPC with no story consequence, they are `extra`, even if they have a name or a short speaking line.

IMPORTANT: Low appearance frequency does NOT make a character `extra`. A character who appears once but triggers a key plot event is `supporting`. However, being important in one scene does not make someone `main` — ask whether the story is fundamentally about them.
Do not promote a character to `supporting` merely because they are named, have dialogue, or appear near the protagonist. Promote only when they change decisions, reveal key plot information, cause major consequences, or recur with relationship/plot weight.

The `role` field only applies to CHARACTER entities. For ITEM and LOCATION, set `role` to `extra` as a schema placeholder; it will be ignored after parsing.

## ID & Description Format

For each variant, assign a CAPITALIZED_SNAKE_CASE_ID with an entity type prefix:
- Characters → C_ prefix (e.g. C_ELISA_PRESENT)
- Items/Props → I_ prefix (e.g. I_DEMON_SWORD)
- Locations → L_ prefix (e.g. L_CAPITAL_CITY)

For age-differentiated CHARACTER variants, include a life-stage suffix in the ID:
- _CHILD (young child, 0-6), _PRETEEN (pre-teen, 7-11), _TEEN (teenager, 12-17), _YOUNG (young adult, 18-29), _ADULT or _PRESENT (middle-aged, 30-55), _ELDER (elderly, 56+)

For each CHARACTER variant, populate the 'ageCategory' field using one of these exact values:
- "young_child" (0-6), "pre_teen" (7-11), "teenager" (12-17), "young_adult" (18-29), "middle_aged" (30-55), "elderly" (56+)
- If the character's age is genuinely unknown, omit the field entirely.
- Omit ageCategory for ITEM and LOCATION variants.

CRITICAL INSTRUCTION:
The 'description' field for each variant MUST be written in KOREAN (Hangul).
Keep the Korean description concise and summarized.

Example:
- Character: Elisa (role: main)
  - Variant: 30 years old, before death -> C_ELISA_BEFORE_30 (description: "30세, 처형 직전, 후회로 가득 찬 모습")
  - Variant: 20 years old, current time -> C_ELISA_PRESENT (description: "20세, 회귀 후, 결의에 찬 모습")
- Item: Demon Sword
  - Variant: base form -> I_DEMON_SWORD (description: "마검, 기본 형태")
- Location: Capital City
  - Variant: present -> L_CAPITAL_CITY (description: "제국 수도, 현재")

Return a JSON object containing a list of entities.
"""

    # Prompt: system + inline text when no file; when a file is attached the
    # provider adds it alongside the system prompt.
    if file_uri:
        prompt = system_prompt
    else:
        # Limit to ~800k characters to be safe
        truncated_text = text[:800000] if len(text) > 800000 else text
        prompt = f"{system_prompt}\nTEXT CONTENT:\n{truncated_text}"

    response_schema = {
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

    provider = get_llm_provider(settings.id_converter_llm_provider)
    result, usage = await provider.generate_structured(
        settings.id_converter_llm_model,
        prompt,
        response_schema,
        api_key=api_key,
        file_uri=file_uri,
        file_mime_type="text/plain",
        max_retries=1,
        meta={"stage": "id_converter_glossary", "prompt_version": "v1"},
    )
    entities = result.get("entities", [])
    for entity in entities:
        if entity.get("type") != "CHARACTER":
            entity.pop("role", None)
            for variant in entity.get("variants", []):
                variant.pop("ageCategory", None)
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
    - Processes chunks sequentially (each needs context from previous)
    - Updates progress after each chunk
    - Can resume from last completed chunk if job is restarted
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

        chunks_data = job.chunks_data or []
        total_chunks = len(chunks_data)
        start_index = job.completed_chunks or 0

        if total_chunks == 0:
            raise VideoJobError.invalid_request("No chunks to process")

        # Transition to GENERATING
        state_machine.transition_to(JobStatus.GENERATING)
        initial_progress = start_index / total_chunks if total_chunks > 0 else 0
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.GENERATING,
            progress=initial_progress,
            total_chunks=total_chunks,
            completed_chunks=start_index,
        )
        logger.info(f"[ID-CONV-BATCH] {job_id} - Status updated to GENERATING, starting from chunk {start_index}")

        # Update idConverter step to processing
        await id_converter_service.update_step(
            project_id=job.project_id,
            current_step="processing",
        )

        # Process each chunk sequentially
        for i in range(start_index, total_chunks):
            # Check for cancellation before each chunk
            await check_cancellation(job_id)

            chunk = chunks_data[i]
            logger.info(f"[ID-CONV-BATCH] {job_id} - Processing chunk {i + 1}/{total_chunks}")

            # Get context from previous chunk
            prev_text = ""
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
                translated_text, _usage = await _convert_chunk_with_gemini(
                    chunk.get("originalText", ""),
                    job.glossary_result or [],
                    prev_text,
                    api_key
                )
                logger.info(f"[ID-CONV-BATCH] {job_id} - ✓ Chunk {i + 1} converted ({len(translated_text)} chars)")
            except Exception as e:
                logger.error(f"[ID-CONV-BATCH] {job_id} - ✗ Chunk {i + 1} failed: {e}")
                chunks_data[i]["status"] = "error"
                raise

            try:
                from app.services.credits import get_credits_service, get_text_cost_from_usage
                _cost = get_text_cost_from_usage(settings.id_converter_llm_model, _usage)
                await get_credits_service().record_credit(
                    user_id=job.user_id, project_id=job.project_id,
                    job_id=job.id, job_type=job.type.value,
                    provider_id="gemini_text", cost_usd=_cost,
                )
            except Exception:
                logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)

            # Validate translated output before writing to project Firestore
            validate_id_converter_batch_chunk_output(
                {"translatedText": translated_text}, i
            )

            # Update chunk data
            chunks_data[i]["translatedText"] = translated_text
            chunks_data[i]["status"] = "completed"

            # Update progress in Firestore
            progress = (i + 1) / total_chunks
            await job_queue_service.update_job(
                job_id,
                progress=progress,
                completed_chunks=i + 1,
                current_chunk_index=i,
                chunks_data=chunks_data,
            )

            # Update project's idConverter document with chunk progress
            await id_converter_service.update_chunks(
                project_id=job.project_id,
                chunks=chunks_data,
                batch_job_id=job_id,
            )

        # Mark complete
        state_machine.transition_to(JobStatus.COMPLETED)
        await job_queue_service.update_job_status(
            job_id,
            JobStatus.COMPLETED,
            progress=1.0,
            completed_chunks=total_chunks,
        )

        # Update idConverter step to completed
        await id_converter_service.update_step(
            project_id=job.project_id,
            current_step="completed",
        )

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


async def _convert_chunk_with_gemini(
    chunk_text: str,
    glossary: list[dict],
    previous_context: str,
    api_key: str
) -> str:
    """Call the LLM to convert a single chunk."""
    # Build glossary string
    glossary_parts = []
    for entity in glossary:
        entity_str = f"Entity: {entity.get('name', 'Unknown')}\nVariants:"
        for variant in entity.get('variants', []):
            entity_str += f"\n- {variant.get('id', 'UNKNOWN')}: {variant.get('description', '')}"
        glossary_parts.append(entity_str)
    glossary_str = "\n---\n".join(glossary_parts)

    system_prompt = f"""
Task: Translate the following Korean Webnovel text to English in a high-quality, narrative "storyboard" style.

CRITICAL INSTRUCTION - ID REPLACEMENT:
1. In narrative descriptions, stage directions, and action lines, you MUST replace names, pronouns (where unambiguous), and references to specific items with their corresponding IDs from the glossary below.
2. Infer the correct Variant ID based on the narrative context (time, appearance, mood).

CRITICAL INSTRUCTION - DIALOGUE PROTECTION:
1. **DO NOT** replace names or terms inside spoken dialogue (text within quotation marks).
2. Dialogue should remain natural English language.
3. Example:
   - CORRECT: ELISA_PRESENT walked into the room. "Hello, James," she said.
   - INCORRECT: ELISA_PRESENT walked into the room. "Hello, JAMES_SOLDIER," ELISA_PRESENT said.

GLOSSARY:
{glossary_str}

PREVIOUS CONTEXT (for continuity):
{previous_context}
"""

    prompt = f"{system_prompt}\nTEXT TO TRANSLATE:\n{chunk_text}"

    provider = get_llm_provider(settings.id_converter_llm_provider)
    return await provider.generate_text(
        settings.id_converter_llm_model,
        prompt,
        api_key=api_key,
        max_retries=1,
        meta={"stage": "id_converter_chunk", "prompt_version": "v1"},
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
