"""Direction Analysis generation task handler.

Split into two sequential Gemini calls in the same job (PS-1, #543):
LAYER 1 (Story Master) infers story-level intent per clip with no camera
vocabulary; LAYER 2 (Video Master) converts that intent into Seedance
camera/shot direction. No new job type / route / Firestore-schema changes.
"""

import functools
import logging

import anyio

from app.config import get_settings
from app.core.direction_analysis import build_direction_analysis_result, check_attention_action_motion, check_narrative_action_emitted
from app.core.direction_analysis_qa import build_direction_analysis_qa_report
from app.core.character_ref_format import char_ref_meta, inherit_from_clips, stamp_direction_analysis
from app.core.final_shot import attach_final_shot
from app.core.video_prompt import stamp_video_prompts
from app.core.direction_beats import check_avoid_translated, clip_avoid_rules, clip_seconds
from app.core.reference_binding import placeholders_outside_beats, unknown_placeholder_ids
from app.core.qa_reroll import select_reroll_targets
from app.core.errors import VideoJobError, classify_exception
from app.core.state_machine import JobStateMachine
from app.models.job import JobDocument, JobStatus
from app.prompts.direction_analysis import (
    ACTIVE_DIRECTION_ANALYSIS_STORY_PROMPT,
    ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT,
    STORY_ANALYSIS_SCHEMA,
    VIDEO_DIRECTION_SCHEMA,
    _build_story_prompt,
    _build_video_prompt_input,
    build_clip_narrative_lookup,
    build_direction_type_lookup,
    build_movement_speed_lookup,
    build_roster_lookup,
    build_shot_count_lookup,
    index_story_results,
)
from app.core.llm_stage_selection import with_effort
from app.core.model_routing import route_for_call
from app.providers.llm import get_llm_provider
from app.services import cost_ledger
from app.services.credits import get_credits_service, get_text_cost_from_usage
from app.services.examples import query_direction_examples
from app.services.firestore import get_db, get_job_queue_service, get_storyboard_service
from app.services.prompt_provenance import record_prompt_call
from app.observability import bind_job_context
from app.workers.completion_guard import complete_job, fail_after_paid, settle_error

logger = logging.getLogger(__name__)
settings = get_settings()

# Targeted-reroll opt-in for Gate 6 QA rules (#664). MEASURE-FIRST: stays empty
# until >=1 week of observe-only data shows a rule fires often enough to justify
# the reroll cost. Add a rule's `item` name (e.g. "banned_words") here — and
# supply the per-clip reroll callbacks to run_targeted_reroll — to turn it on.
REROLL_RULES: frozenset[str] = frozenset()

# LAYER 2 (Video Master) emits per-clip: 4 dynamic descriptions + static +
# narrative_action (~900 chars each after the KO rewrite was dropped). gemini-2.5-pro
# thinking tokens share the output budget, so an uncapped call over a long story can
# still starve the JSON and truncate it. Two guards:
#   - max_output_tokens reserves room so thinking can never starve the JSON.
#   - batching backstops outlier-long stories; a typical story (<= batch size) runs in
#     one call, so the 8.8K-char system prompt is not re-sent per batch.
_VIDEO_MASTER_BATCH_SIZE = 12
# Headroom for thinking + JSON of one batch (never let thinking starve the output).
_VIDEO_MASTER_MAX_OUTPUT_TOKENS = 32768


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    if custom_api_key:
        return custom_api_key
    if not settings.gemini_api_key:
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


def _log_pattern_beat_constraints(clips: list[dict], story_results: list[dict]) -> None:
    """Log whether each `patternBeat` produced a Layer 1 `constraint_notes` (#813).

    Layer 1's output is never persisted — it is handed to Layer 2 in memory and
    discarded — so without this line a beat that the Story Master ignored and a
    beat that Layer 2 later dropped look identical from Firestore. Only clips
    carrying a beat are logged; an unpatterned project stays silent.

    Read it with: docker compose logs worker | grep "L1 beat"
    """
    beats = {
        (c["__scene_index"], c["__clip_index"]): c.get("patternBeat")
        for c in clips
        if c.get("patternBeat")
    }
    if not beats:
        return
    notes_seen = 0
    for r in story_results:
        key = (r.get("scene_index"), r.get("clip_index"))
        beat = beats.get(key)
        if not beat:
            continue
        notes = (r.get("story_analysis") or {}).get("constraint_notes")
        if notes:
            notes_seen += 1
        logger.info(
            "[DIRECTION-ANALYSIS] L1 beat clip %s-%s beat=%r constraint_notes=%r",
            key[0], key[1], beat, notes,
        )
    logger.info(
        "[DIRECTION-ANALYSIS] L1 beat summary: %d/%d beat-tagged clips produced constraint_notes",
        notes_seen, len(beats),
    )


def _saved_output(job: JobDocument, part_index: int | None, total: int, written: list[str]) -> dict:
    """What the clips already hold: the clips whose analysis was written (``"<scene>-<clip>"``) and their count."""
    return {"project_id": job.project_id, "part_index": part_index, "clips_total": total,
            "clips_updated": len(written), "clips_written": list(written)}


async def _dispatch_hard_scene_tagging(job_id: str, completed: int) -> None:
    """Hard-scene tagging (#971): warn-only, a separate task. Called after this job is COMPLETED.

    Never raises: an exception here would reach the retry loop's `except` and fail a job that
    has already completed.
    """
    try:
        if settings.hard_scene_tagging_enabled and completed:
            from app.workers.tasks import run_hard_scene_tagging_job
            await run_hard_scene_tagging_job.kiq(job_id)
            logger.info(f"[DIRECTION-ANALYSIS] {job_id} - Dispatched hard-scene tagging task")
    except Exception as exc:
        logger.warning(f"[DIRECTION-ANALYSIS] {job_id} - Failed to dispatch hard-scene tagging task: {exc}")


class _PaidStepFailed(Exception):
    """CD-101: a store step after a paid call of this attempt failed. Never retried: a retry calls Gemini again."""

    def __init__(self, cause: Exception):  # str() is the cause's: BaseException keeps the constructor's args
        self.cause = cause


async def _cancel_requested(job_queue_service, job_id: str) -> bool:
    """The cancellation check after a paid call: cancels the job when asked to. Its failure is ``_PaidStepFailed``."""
    try:
        refreshed = await job_queue_service.get_job(job_id)
        if refreshed and refreshed.cancellation_requested:
            await job_queue_service.cancel_job(job_id)
            return True
        return False
    except Exception as exc:
        raise _PaidStepFailed(exc) from exc


async def _fail_after_paid_output(job_queue_service, job, error: Exception, state_machine, output) -> dict:
    """CD-101: a failure after a paid call of this attempt; never retried, never raises.

    A COMPLETED write that never landed (or an error after it landed) is settled as S-1 does (``settle_error``: FAILED
    with the saved output and a DLQ entry, or a post-completion mark); anything else fails the job, not retryable,
    with the clips already written as its saved output.
    """
    cause = error.cause if isinstance(error, _PaidStepFailed) else error
    classified = cause if isinstance(cause, VideoJobError) else classify_exception(cause)
    settled = await settle_error(job_queue_service, job, classified, state_machine)
    if settled is not None:
        return settled
    return await fail_after_paid(job_queue_service, job.id, cause, output=output, state_machine=state_machine)


async def process_direction_analysis(
    job_id: str,
    custom_api_key: str | None = None,
    worker_id: str = "worker-1",
) -> dict:
    """
    Perform direction analysis on all storyboard clips for a project.

    Pipeline:
    1. PENDING -> GENERATING: Read clips from Firestore
    2. Gemini call A (Story Master, LAYER 1) -> parse story_analysis per clip
    3. Gemini call B (Video Master, LAYER 2) -> parse video_direction per clip
    4. Write direction_analysis + sora/veo prompts back to each clip
    5. GENERATING -> COMPLETED

    Args:
        job_id: The job ID to process
        custom_api_key: Optional custom API key
        worker_id: ID of the worker processing this job

    Returns:
        dict with status and result information
    """
    job_queue_service = get_job_queue_service()
    storyboard_service = get_storyboard_service()

    logger.info(f"[{worker_id}] ========== Starting direction analysis job {job_id} ==========")

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[DIRECTION-ANALYSIS] Job {job_id} not found")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    part_index = job.part_index  # None for legacy single-part projects

    # Read all clips — prefer per-part path when part_index is set
    clips = await storyboard_service.get_all_clips(job.project_id, part_index)
    if not clips and part_index is not None:
        # Fallback: flat path (projects migrated before per-part storage)
        clips = await storyboard_service.get_all_clips(job.project_id)
    if not clips:
        await job_queue_service.fail_job(job_id, "invalid_request", "No storyboard clips found", retryable=False)
        return {"job_id": job_id, "status": "failed", "error": "No storyboard clips found"}

    logger.info(f"[DIRECTION-ANALYSIS] Found {len(clips)} clips for project {job.project_id}")

    # Load StoryAdaptation adapted scenes for style seeding
    adapted_scenes_by_index: dict[int, dict] = {}
    try:
        db = get_db()
        pidx = job.part_index if job.part_index is not None else 0
        # Prefer the authoritative per-part doc (matches what story_adaptation_generation
        # writes and the frontend getPartRef). Fall back to the legacy root doc for
        # pre-migration projects.
        sa_ref = (
            db.collection("projects")
            .document(job.project_id)
            .collection("storyAdaptation")
            .document("data")
            .collection("parts")
            .document(f"part_{pidx}")
        )
        sa_doc = await sa_ref.get()
        if not sa_doc.exists:
            sa_ref = (
                db.collection("projects")
                .document(job.project_id)
                .collection("storyAdaptation")
                .document("data")
            )
            sa_doc = await sa_ref.get()
        if sa_doc.exists:
            sa_data = sa_doc.to_dict() or {}
            for i, scene in enumerate(sa_data.get("adaptedScenes", [])):
                adapted_scenes_by_index[i] = scene
            logger.info(f"[DIRECTION-ANALYSIS] Loaded {len(adapted_scenes_by_index)} adapted scenes for style seeding")
        else:
            logger.info(f"[DIRECTION-ANALYSIS] No StoryAdaptation data found for project {job.project_id}, proceeding without style seeds")
    except Exception as sa_exc:
        logger.warning(f"[DIRECTION-ANALYSIS] Could not load StoryAdaptation data: {sa_exc}")

    # Per-clip causal narrative lookup (#612, epic #610). Clips with no clipNarrative
    # are simply absent from the lookup -> Layer 1/2 entry builders degrade to the
    # existing imagePrompt-only inference for those clips.
    # Per-scene storyboard clip counts guard the clipIndex join: transformation scenes
    # are forced to 2 storyboard clips while stage 05 keeps N adapted clips, so a scene
    # with mismatched counts must degrade to imagePrompt-only (see build_clip_narrative_lookup).
    storyboard_clip_counts: dict[int, int] = {}
    for c in clips:
        storyboard_clip_counts[c["__scene_index"]] = storyboard_clip_counts.get(c["__scene_index"], 0) + 1
    clip_narrative_lookup = build_clip_narrative_lookup(
        adapted_scenes_by_index or None, storyboard_clip_counts
    )
    logger.info(
        f"[DIRECTION-ANALYSIS] Resolved clip_narrative for {len(clip_narrative_lookup)}/{len(clips)} clips"
    )

    # Camera-layer movement-speed constraint (#638, epic #634 slice-1). Same
    # clipIndex-mismatch guard as clip_narrative — reuses storyboard_clip_counts.
    movement_speed_lookup = build_movement_speed_lookup(
        adapted_scenes_by_index or None, storyboard_clip_counts
    )
    logger.info(
        f"[DIRECTION-ANALYSIS] Resolved movement_speed for {len(movement_speed_lookup)}/{len(clips)} clips"
    )

    # Multi-shot clips (#667/#668), OFF by default. Same clipIndex-mismatch guard.
    shot_count_lookup = (
        build_shot_count_lookup(adapted_scenes_by_index or None, storyboard_clip_counts)
        if settings.multi_shot_clips_enabled
        else {}
    )
    if shot_count_lookup:
        logger.info(
            f"[DIRECTION-ANALYSIS] Resolved shot_count>=2 for {len(shot_count_lookup)}/{len(clips)} clips"
        )

    # Direction type per scene (#921/#923): the scene's stamped type, else the work's type from
    # the stage-1 genre. Picks the beat pacing / camera / avoid rules in the Layer 2 prompt.
    work_genre = await job_queue_service.get_work_genre(job.project_id)
    direction_type_lookup = build_direction_type_lookup(
        adapted_scenes_by_index or None, set(storyboard_clip_counts), work_genre
    )
    clip_by_key = {(c["__scene_index"], c["__clip_index"]): c for c in clips}

    # Character roster per clip (#965, epic #962). Same clipIndex-mismatch guard as above.
    roster_lookup = build_roster_lookup(adapted_scenes_by_index or None, storyboard_clip_counts)

    state_machine = JobStateMachine(job_id, job.status)
    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

    await job_queue_service.update_direction_analysis_progress(job_id, len(clips), 0)

    api_key = _get_api_key(job, custom_api_key)

    if job.skip_rag:
        rag_context = ""
        logger.info(f"[DIRECTION-ANALYSIS] RAG skipped (skip_rag=True) for job {job_id}")
    else:
        clip_query_text = " ".join(
            c.get("story", "") or c.get("imagePromptA", "") or c.get("imagePrompt", "")
            for c in clips[:5]
        )
        rag_context = await anyio.to_thread.run_sync(
            functools.partial(
                query_direction_examples,
                clip_query_text[:400],
                api_key,
                heldout_project_ids=settings.heldout_project_ids,
            )
        )

    common_rules = settings.common_prompt_rules_enabled  # #977: read once per job, both passes and every retry
    # #978: the format comes from the scene stamps Storyboard wrote, not the live setting, so a
    # change to the setting mid-run can't mix formats. The slot sits in the job-wide system prompt,
    # so stamps that disagree fall back to Default.
    character_ref_format, stamps_mixed = inherit_from_clips(clips)
    if stamps_mixed:
        logger.warning(
            f"[DIRECTION-ANALYSIS] {job_id} - storyboard scenes carry different characterRefFormat "
            f"stamps; using Default"
        )
    char_ref_job_meta = char_ref_meta(character_ref_format, common_rules)
    story_prompt = _build_story_prompt(
        clips, adapted_scenes_by_index or None, clip_narrative_lookup, common_rules=common_rules
    )

    max_retries = 3
    for attempt in range(max_retries):
        # CD-101: from the write phase on (every Gemini call of this attempt returned), a failure is never retried.
        saving = False
        written: list[str] = []
        try:
            refreshed = await job_queue_service.get_job(job_id)
            if refreshed and refreshed.cancellation_requested:
                await job_queue_service.cancel_job(job_id)
                return {"job_id": job_id, "status": "cancelled"}

            # 12-18: task direction_analysis is fixed on Gemini 4 Neon (DIRECTION_ANALYSIS_LLM_* no longer move it).
            da_route = route_for_call(
                "direction_analysis", settings.direction_analysis_llm_provider, settings.direction_analysis_llm_model,
                legacy=("direction_analysis_llm_provider", "direction_analysis_llm_model"))
            provider = with_effort(get_llm_provider(da_route.provider), da_route.reasoning_effort)
            da_model = da_route.model

            # --- LAYER 1: Story Master ---
            # max_retries=1: this handler owns the surrounding attempt loop.
            story_results, _u_story = await provider.generate_structured(
                da_model,
                story_prompt,
                STORY_ANALYSIS_SCHEMA,
                api_key=api_key,
                temperature=1.0,
                max_retries=1,
                meta={"stage": "direction_analysis_story", "prompt_version": ACTIVE_DIRECTION_ANALYSIS_STORY_PROMPT.version, "common_rules": common_rules},
            )
            try:  # CD-101: a ledger error never fails the job or calls Gemini again (the rule of every other handler)
                await get_credits_service().record_credit(
                    user_id=job.user_id, project_id=job.project_id, job_id=job_id,
                    job_type=job.type.value, provider_id=f"{da_route.provider}_text",
                    cost_usd=get_text_cost_from_usage(da_model, _u_story),
                    ledger=cost_ledger.job_text_record(job, provider=da_route.provider, model=da_model,
                                                       usage=_u_story, task="direction_analysis_story"),
                )
            except Exception:
                logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)
            try:
                await record_prompt_call(
                    job_queue_service, job_id, ACTIVE_DIRECTION_ANALYSIS_STORY_PROMPT, da_model
                )
            except Exception:
                logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)
            logger.info(f"[DIRECTION-ANALYSIS] Story Master parsed: {len(story_results)} items")
            _log_pattern_beat_constraints(clips, story_results)

            if await _cancel_requested(job_queue_service, job_id):
                return {"job_id": job_id, "status": "cancelled"}

            # --- LAYER 2: Video Master ---
            # Chunk clips so per-call output stays under the token cap (see
            # _VIDEO_MASTER_BATCH_SIZE note). story_results is passed whole each
            # batch; _build_video_prompt_input pulls only the matching keys.
            results: list[dict] = []
            batches = [
                clips[i : i + _VIDEO_MASTER_BATCH_SIZE]
                for i in range(0, len(clips), _VIDEO_MASTER_BATCH_SIZE)
            ]
            for batch_no, clip_batch in enumerate(batches, start=1):
                if await _cancel_requested(job_queue_service, job_id):
                    return {"job_id": job_id, "status": "cancelled"}

                video_prompt = _build_video_prompt_input(
                    story_results,
                    clip_batch,
                    adapted_scenes_by_index or None,
                    rag_context=rag_context,
                    clip_narrative_lookup=clip_narrative_lookup,
                    movement_speed_lookup=movement_speed_lookup,
                    shot_count_lookup=shot_count_lookup,
                    direction_type_lookup=direction_type_lookup,
                    roster_lookup=roster_lookup,
                    common_rules=common_rules,
                    character_ref_format=character_ref_format,
                )
                batch_results, _u_video = await provider.generate_structured(
                    da_model,
                    video_prompt,
                    VIDEO_DIRECTION_SCHEMA,
                    api_key=api_key,
                    temperature=1.0,
                    max_retries=1,
                    max_output_tokens=_VIDEO_MASTER_MAX_OUTPUT_TOKENS,
                    meta={"stage": "direction_analysis_video", "prompt_version": ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT.version, "common_rules": common_rules, **char_ref_job_meta},
                )
                results.extend(batch_results)
                try:
                    await get_credits_service().record_credit(
                        user_id=job.user_id, project_id=job.project_id, job_id=job_id,
                        job_type=job.type.value, provider_id=f"{da_route.provider}_text",
                        cost_usd=get_text_cost_from_usage(da_model, _u_video),
                        ledger=cost_ledger.job_text_record(job, provider=da_route.provider, model=da_model,
                                                           usage=_u_video, task="direction_analysis_video"),
                    )
                except Exception:
                    logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)
                try:
                    await record_prompt_call(
                        job_queue_service, job_id, ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT, da_model
                    )
                except Exception:
                    logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)
                logger.info(
                    f"[DIRECTION-ANALYSIS] Video Master batch {batch_no}/{len(batches)} "
                    f"parsed: {len(batch_results)} items ({len(clip_batch)} clips sent)"
                )
            logger.info(f"[DIRECTION-ANALYSIS] Video Master parsed: {len(results)} items")
            story_by_key = index_story_results(story_results)

            # Write back to Firestore
            saving = True
            completed = 0
            qa_clips: list[dict] = []
            qa_story_analyses: list[dict] = []
            qa_seed_archetypes: list[str | None] = []
            qa_built_docs: list[dict] = []
            for item in results:
                scene_index = item.get("scene_index", 0)
                clip_index = item.get("clip_index", 0)
                da = item.get("video_direction", {})
                qa_clips.append(da)
                qa_story_analyses.append(story_by_key.get((scene_index, clip_index), {}))
                qa_seed_archetypes.append(
                    (adapted_scenes_by_index.get(scene_index) or {}).get("directionArchetype")
                )

                # PS-2 (#544) QA: attention_action variant must carry moderate+/large
                # motion amplitude. Non-fatal — logs only, never blocks write-back.
                motion_warning = check_attention_action_motion(
                    story_by_key.get((scene_index, clip_index), {}), da
                )
                if motion_warning:
                    logger.warning(f"[DIRECTION-ANALYSIS] Clip {scene_index}-{clip_index} motion-amplitude QA: {motion_warning}")

                # #965 warn-only: a placeholder ID outside the clip's roster resolves to no image
                # and is stripped at submit, silently losing the binding.
                roster = roster_lookup.get((scene_index, clip_index))
                unknown_ids = unknown_placeholder_ids(
                    [str(b.get("action") or "") for b in da.get("beats") or [] if isinstance(b, dict)],
                    roster["characters"] if roster else [],
                )
                if unknown_ids:
                    logger.warning(
                        f"[DIRECTION-ANALYSIS] Clip {scene_index}-{clip_index} placeholder QA: "
                        f"IDs not in the roster: {unknown_ids}"
                    )
                misplaced = placeholders_outside_beats(da)
                if misplaced:
                    logger.warning(
                        f"[DIRECTION-ANALYSIS] Clip {scene_index}-{clip_index} placeholder QA: "
                        f"placeholders outside beats: {misplaced}"
                    )

                # #633 QA: clip has clip_narrative but model didn't emit narrative_action.
                # Non-fatal — logs only, never blocks write-back.
                narrative_warning = check_narrative_action_emitted(
                    clip_narrative_lookup.get((scene_index, clip_index)), da
                )
                if narrative_warning:
                    logger.warning(f"[DIRECTION-ANALYSIS] Clip {scene_index}-{clip_index} narrative-action QA: {narrative_warning}")
                logger.debug(
                    f"[DIRECTION-ANALYSIS] Clip {scene_index}-{clip_index} parsed fields: "
                    f"archetype={da.get('archetype_category')}/{da.get('scene_archetype')} | "
                    f"style_mood={da.get('style_mood')!r} | "
                    f"narrative_action={da.get('narrative_action')!r} | "
                    f"dynamic_description_a={da.get('dynamic_description_a')!r} | "
                    f"static_description={da.get('static_description')!r} | "
                    f"audio_notes={da.get('audio_notes')!r}"
                )

                type_entry = direction_type_lookup.get(scene_index) or {}
                built = build_direction_analysis_result(
                    da,
                    clip_seconds=clip_seconds(clip_by_key.get((scene_index, clip_index)) or {}),
                    direction_type=type_entry.get("direction_type"),
                    direction_type_borrowed=bool(type_entry.get("borrowed")),
                    beat_timestamps=settings.direction_beat_timestamps_enabled,
                )
                if settings.direction_final_shot_enabled:
                    attach_final_shot(built, clip_by_key.get((scene_index, clip_index)))
                # #987: the one assembler renders the doc; the trailer reads it back from the doc.
                prompts = stamp_video_prompts(
                    built["doc"], version=ACTIVE_DIRECTION_ANALYSIS_VIDEO_PROMPT.version, job_id=job_id
                )
                qa_built_docs.append({
                    **built["doc"],
                    "clipSeconds": clip_seconds(clip_by_key.get((scene_index, clip_index)) or {}),
                    # #924: core-tier clips are the peak (fast-move rule) and sit out the variety cap.
                    "sceneTier": (adapted_scenes_by_index.get(scene_index) or {}).get("sceneTier"),
                    # #969: for the shot variety / approach agreement checks.
                    "sceneIndex": scene_index,
                    "cinematicApproach": (adapted_scenes_by_index.get(scene_index) or {}).get("cinematicApproach"),
                })
                if built["doc"]["beats"] and type_entry:
                    avoid_warning = check_avoid_translated(
                        clip_avoid_rules(type_entry["direction_type"], type_entry["work_direction_type"]),
                        da.get("avoid"),
                    )
                    if avoid_warning:
                        logger.warning(f"[DIRECTION-ANALYSIS] Clip {scene_index}-{clip_index} {avoid_warning}")
                logger.info(
                    f"[DIRECTION-ANALYSIS] Clip {scene_index}-{clip_index} "
                    f"video_prompt_a={prompts['A']!r}"
                )

                try:
                    await storyboard_service.update_clip_direction_analysis(
                        job.project_id,
                        scene_index,
                        clip_index,
                        stamp_direction_analysis(built["doc"], character_ref_format, common_rules),
                        video_prompt_a=prompts["A"],
                        video_prompt_b=prompts["B"],
                        video_prompt_c=prompts["C"],
                        video_prompt_d=prompts["D"],
                        part_index=part_index,
                    )
                    completed += 1
                    written.append(f"{scene_index}-{clip_index}")
                    await job_queue_service.update_direction_analysis_progress(job_id, len(clips), completed)
                except Exception as write_exc:
                    logger.warning(f"[DIRECTION-ANALYSIS] Failed to write clip {scene_index}-{clip_index}: {write_exc}")

            # Deterministic rule-check QA harness (#659): non-blocking,
            # observability-only. Any exception here is caught, logged, and
            # results in qa_report=None — it must never fail or gate the job.
            qa_report = None
            try:
                qa_report = build_direction_analysis_qa_report(
                    job_id, qa_clips,
                    story_analyses=qa_story_analyses,
                    seed_archetypes=qa_seed_archetypes,
                    built_docs=qa_built_docs,
                )
                qa_items = qa_report.get("items", [])
                failed_items = [i["item"] for i in qa_items if i.get("status") == "fail"]
                logger.info(
                    "[DIRECTION-ANALYSIS] %s - QA harness: overall_pass=%s failed_items=%s",
                    job_id, qa_report.get("overall_pass"), failed_items,
                )

                # Targeted per-unit reroll (#664). No-op while REROLL_RULES is
                # empty (measure-first): select_reroll_targets returns [] so no
                # clip is re-called. When a rule is opted in, build the per-clip
                # reroll callbacks and drive run_targeted_reroll here, then
                # rebuild qa_report so any exhausted clip stays surfaced.
                reroll_targets = select_reroll_targets(qa_items, REROLL_RULES)
                if reroll_targets:
                    logger.info(
                        "[DIRECTION-ANALYSIS] %s - %d QA rule(s) opted into reroll: %s",
                        job_id, len(reroll_targets),
                        [t.rule_item for t in reroll_targets],
                    )
            except Exception:
                logger.warning(f"[DIRECTION-ANALYSIS] {job_id} - QA harness failed to build report", exc_info=True)
                qa_report = None

            # CD-101 / S-1: COMPLETED in memory only after the write lands (bounded retry); if it never lands, the
            # job is failed with the clips it saved below, and Gemini is not called again.
            await complete_job(
                job_id, state_machine,
                lambda: job_queue_service.update_job_status(job_id, JobStatus.COMPLETED, qa_report=qa_report),
                output=_saved_output(job, part_index, len(clips), written),
            )
            logger.info(f"[DIRECTION-ANALYSIS] Job {job_id} completed: {completed}/{len(clips)} clips updated")

            await _dispatch_hard_scene_tagging(job_id, completed)

            return {"job_id": job_id, "status": "completed", "clips_updated": completed}

        except Exception as exc:
            if saving or isinstance(exc, _PaidStepFailed):
                logger.warning(f"[DIRECTION-ANALYSIS] Attempt {attempt + 1}/{max_retries} failed after Gemini: {exc}")
                return await _fail_after_paid_output(
                    job_queue_service, job, exc, state_machine,
                    _saved_output(job, part_index, len(clips), written) if saving else None,
                )
            classified = classify_exception(exc)
            logger.warning(f"[DIRECTION-ANALYSIS] Attempt {attempt + 1}/{max_retries} failed: {exc}")

            if attempt < max_retries - 1 and classified.retryable:
                import asyncio
                await asyncio.sleep(2 ** attempt)
                continue

            await job_queue_service.fail_job(job_id, classified.code.value, str(exc), retryable=classified.retryable)
            return {"job_id": job_id, "status": "failed", "error": str(exc)}

    return {"job_id": job_id, "status": "failed", "error": "Max retries exceeded"}
