"""Story Adaptation generation task handler."""

import asyncio
import logging

from app.config import get_settings
from app.core.clip_duration import apply_clip_durations
from app.core.scene_tier import derive_scene_tier
from app.core.action_lint import lint_structural_references
from app.core.story_adaptation_coverage import scene_excerpt as coverage_scene_excerpt
from app.core.adaptation_order import OrderReport, evaluate_hook, evaluate_order
from app.core.clip_callbacks import parse_callback, remap_callbacks, resolve_clip_callbacks
from app.core.clip_uids import backfill_scene_and_clip_uids
from app.core.clip_splitting import (
    _MAX_MULTI_SHOTS,
    _MAX_SPLIT_SHOTS,
    any_subjects_differ,
    build_shot_plan,
    cap_shots,
    expand_clip_shots,
    renumber_clip_indices,
    subjects_differ,
)
from app.core.direction_grammar_rules import validate_direction_sequence
from app.core.episode_video_script import build_episode_video_script
from app.core.errors import VideoJobError, classify_exception
from app.core.judge_sampling import should_sample
from app.core.original_dialogue import annotate_glossary_id_leaks, annotate_non_id_characters
from app.core.output_degeneration import find_degeneration, sanitize
from app.core.llm_stage_selection import (
    resolve_max_output_tokens,
    resolve_stage_llm,
    stage_effort,
    with_effort,
)
from app.providers.llm.gemini import LEAST_THINKING_LEVEL
from app.core.state_machine import JobStateMachine
from app.core.qa_reroll import select_reroll_targets
from app.core.story_adaptation_coverage import CoverageReport, evaluate_source_coverage
from app.core.story_adaptation_qa import build_story_adaptation_qa_report, repair_clip_durations
from app.core.story_reasoning import (
    _apply_action_script,
    _apply_direction,
    _apply_emotion_progression,
    _apply_reasoning_direction_prior,
    _apply_scene_reasoning,
    _seed_focus_character,
    _suppress_ignored_hints,
    select_direction_pattern,
)
from app.models.job import JobDocument, JobStatus
from app.prompts.story_adaptation import (
    TIME_FRAME_VALUES,
    ACTION_SCRIPT_SCHEMA,
    ACTIVE_STORY_ADAPTATION_PROMPT,
    ACTIVE_STORY_ADAPTATION_ACTION_SCRIPT_PROMPT,
    ACTIVE_STORY_ADAPTATION_DIRECTION_PROMPT,
    ACTIVE_STORY_ADAPTATION_DIRECTION_SHOT_PLAN_PROMPT,
    ACTIVE_STORY_ADAPTATION_EMOTION_PROGRESSION_PROMPT,
    ACTIVE_STORY_ADAPTATION_GLOBAL_CONTEXT_PROMPT,
    ACTIVE_STORY_ADAPTATION_REASONING_PROMPT,
    CLIP_EMOTION_PROGRESSION_SCHEMA,
    DIRECTION_PASS_SCHEMA,
    DIRECTION_SHOT_PLAN_SCHEMA,
    GLOBAL_CONTEXT_SCHEMA,
    SCENE_REASONING_SCHEMA,
    _build_action_script_prompt,
    _build_direction_prompt,
    _build_direction_shot_plan_prompt,
    _build_emotion_progression_prompt,
    _build_gate_feedback,
    build_gap_feedback,
    build_order_feedback,
    _build_global_constraints_line,
    _build_global_context_prompt,
    _build_prompt,
    _build_reasoning_prompt,
    _example_to_ref,
    _format_rag_context,
    build_story_adaptation_schema,
)
from app.prompts.character_canon import _build_canon_constraints_line
from app.prompts.series_video_guide import _build_series_guide_constraints_line
from app.workers.handlers.character_canon import select_canon_for_text
from app.core.place_continuity import build_place_context, classify_place
from app.workers.handlers.original_dialogue import load_id_converter_doc, load_original_dialogue_lines
from app.providers.llm import get_llm_provider
from app.services import cost_ledger
from app.services.credits import get_credits_service, get_text_cost_from_usage
from app.services.datasets.direction_type import resolve_scene_direction_type
from app.services.examples import query_examples
from app.services.firestore import get_job_queue_service
from app.services.prompt_provenance import record_prompt_call
from app.observability import bind_job_context

logger = logging.getLogger(__name__)
settings = get_settings()

# #759: mirrors frontend isImageToVideoType (config/projectTypes.ts). StoryAdaptation is
# currently a text-to-video-only stage, so job.project_type is normally absent/text-to-video
# here — this exists so sourceSegmentId picks the webtoon format if the stage is ever wired
# up for an image-to-video type.
_IMAGE_TO_VIDEO_PROJECT_TYPES = frozenset({
    "manga-to-video", "manga-to-video-nsfw",
    "webtoon-to-video", "webtoon-to-video-nsfw",
    "manga-to-webtoon", "manga-to-webtoon-nsfw",
    "image-to-video",
})

# Targeted-reroll opt-in for Gate 4 QA rules (#664). MEASURE-FIRST: stays empty
# until >=1 week of observe-only data shows a rule fires often enough to justify
# the reroll cost. Add a rule's `item` name (e.g. "clip_count") here — and
# supply the per-scene reroll callbacks to run_targeted_reroll — to enable it.
REROLL_RULES: frozenset[str] = frozenset()


def _thinking_budget_for(model: str) -> int | None:
    """thinking_budget to pass for this model's generate_structured call.

    All six story-adaptation calls were switched to thinking_budget=0 to cut
    latency and truncated output (see this file's module docstring / commit
    history). That's a valid setting on the "flash" models this stage
    normally uses, but Gemini's "pro" models reject budget=0 outright
    ("This model only works in thinking mode") — so if a deploy ever points
    story_adaptation_llm_model at a pro model (as this local .env does by
    default), the call fails 400 on every attempt. Returning None here lets
    generate_structured omit thinking_config entirely, so a pro model falls
    back to its own required default instead of erroring.

    D-5: the approved Gemini 3.x models are listed explicitly. They get 0, which
    the Gemini provider sends as the thinking level D-5 sets for each model
    (``LEAST_THINKING_LEVEL``: medium on gemini-3.8-flash, minimal on
    gemini-3.5-flash-lite), never as a thinking-off budget.
    """
    if model in LEAST_THINKING_LEVEL:
        return 0
    return None if "pro" in model.lower() else 0


async def _book_text_credit(job: JobDocument, job_id: str, provider_id: str, model: str, usage,
                            task: str = "story_adaptation") -> None:
    """Book one paid text call on the credits ledger. Never raises (CD-101).

    Called inside the main call's retry loop: a ledger error must never make that loop run the paid call again (or
    fail the job it is measuring), the rule every other handler already follows. 12-17: the cost-ledger record
    carries the routed provider and model, the call's tokens and its price (``task``: the stage that called).
    """
    try:
        await get_credits_service().record_credit(
            user_id=job.user_id, project_id=job.project_id, job_id=job_id,
            job_type=job.type.value, provider_id=f"{provider_id}_text",
            cost_usd=get_text_cost_from_usage(model, usage),
            ledger=cost_ledger.job_text_record(job, provider=provider_id, model=model, usage=usage, task=task),
        )
    except Exception:
        logger.warning(f"Failed to record credit for job {job_id}", exc_info=True)


async def _guarded_structured(
    call,
    *,
    job_id: str,
    job: JobDocument,
    provider_id: str,
    model: str,
    stage: str,
    degeneration: list | None,
):
    """Run `call()` (a `provider.generate_structured(...)` thunk) with the #940 runaway-field guard.

    A repetition loop inside one free-text field still closes the JSON and parses, so the
    callers' exception-driven retries never see it. Here a parsed result with a runaway
    string / oversized array is regenerated (the discarded attempt is still billed), and
    once the attempt budget is spent the offending fields are cut back to their clean
    prefix and recorded on `degeneration` for the part doc. Returns `(data, usage)` of the
    final attempt, like `generate_structured`; the caller records that attempt's credit.

    Takes a thunk rather than the call's arguments so every `.generate_structured(` call
    stays literal at its call site, where the #717 prompt-version guard can read its `meta`.
    """
    attempts = max(1, settings.story_adaptation_degeneration_max_attempts)
    for attempt in range(1, attempts + 1):
        raw_data, usage = await call()
        findings = find_degeneration(raw_data)
        if not findings:
            return raw_data, usage
        summary = ", ".join(f"{f.path} ({f.reason}, {f.length})" for f in findings[:5])
        if attempt < attempts:
            logger.warning(
                f"[STORY-ADAPTATION] Job {job_id} {stage} attempt {attempt}/{attempts} has runaway "
                f"output, regenerating: {summary}"
            )
            await _book_text_credit(job, job_id, provider_id, model, usage, task=stage)
            continue
        cleaned, findings = sanitize(raw_data)
        logger.warning(
            f"[STORY-ADAPTATION] Job {job_id} {stage} still has runaway output after {attempts} "
            f"attempt(s), trimmed {len(findings)} field(s): {summary}"
        )
        if degeneration is not None:
            degeneration.extend({"stage": stage, **f.to_dict(), "action": "trimmed"} for f in findings)
        return cleaned, usage
    raise RuntimeError("unreachable")  # the loop always returns on its last attempt


async def _generate_scene_reasoning(
    job_id: str, job: JobDocument, api_key: str, scenes: list[dict], degeneration: list | None = None,
    common_rules: bool = False,
) -> None:
    """Run Pass 1 (Reasoning) and merge onto `scenes` in place. Never raises — any failure
    (bad JSON, API error, validation failure) leaves reasoning/importance absent so the
    adaptation result is unaffected (fail open, per spec §5 acceptance)."""
    if not scenes:
        return
    try:
        resolved_provider_id, model = resolve_stage_llm(
            "story_adaptation_reasoning", settings.story_adaptation_llm_provider,
            settings.story_adaptation_reasoning_llm_model, getattr(job, "llm_provider", None),
        )
        provider = with_effort(get_llm_provider(resolved_provider_id),
                               stage_effort("story_adaptation_reasoning", resolved_provider_id, model))
        raw_data, _u = await _guarded_structured(
            lambda: provider.generate_structured(
                model,
                _build_reasoning_prompt(scenes, common_rules),
                SCENE_REASONING_SCHEMA,
                api_key=api_key,
                max_output_tokens=resolve_max_output_tokens(model, None),
                temperature=0.4,
                thinking_budget=_thinking_budget_for(model),
                max_retries=1,
                meta={"stage": "story_adaptation_reasoning", "prompt_version": ACTIVE_STORY_ADAPTATION_REASONING_PROMPT.version, "common_rules": common_rules},
            ),
            job_id=job_id, job=job, provider_id=resolved_provider_id, model=model,
            stage="story_adaptation_reasoning", degeneration=degeneration,
        )
        await get_credits_service().record_credit(
            user_id=job.user_id, project_id=job.project_id, job_id=job_id,
            job_type=job.type.value, provider_id=f"{resolved_provider_id}_text",
            cost_usd=get_text_cost_from_usage(model, _u),
            ledger=cost_ledger.job_text_record(job, provider=resolved_provider_id, model=model, usage=_u,
                                               task="story_adaptation_reasoning"),
        )
        try:
            await record_prompt_call(
                get_job_queue_service(), job_id, ACTIVE_STORY_ADAPTATION_REASONING_PROMPT, model
            )
        except Exception:
            logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)
        reasoning_items = raw_data.get("scenes", [])
        if isinstance(reasoning_items, list):
            _apply_scene_reasoning(scenes, reasoning_items)
    except Exception as exc:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} reasoning pass failed, proceeding without reasoning: {exc}")


async def _generate_clip_emotion_progression(
    job_id: str, job: JobDocument, api_key: str, scenes: list[dict], degeneration: list | None = None,
) -> None:
    """Fail-open: any failure leaves each clip's original emotionalBeat untouched."""
    qualifying = [(i, s) for i, s in enumerate(scenes) if s.get("reasoning") and s.get("clips")]
    if not qualifying:
        return
    try:
        resolved_provider_id, model = resolve_stage_llm(
            "story_adaptation_reasoning", settings.story_adaptation_llm_provider,
            settings.story_adaptation_reasoning_llm_model, getattr(job, "llm_provider", None),
        )
        provider = with_effort(get_llm_provider(resolved_provider_id),
                               stage_effort("story_adaptation_reasoning", resolved_provider_id, model))
        raw_data, _u = await _guarded_structured(
            lambda: provider.generate_structured(
                model,
                _build_emotion_progression_prompt(qualifying),
                CLIP_EMOTION_PROGRESSION_SCHEMA,
                api_key=api_key,
                max_output_tokens=resolve_max_output_tokens(model, None),
                temperature=0.4,
                thinking_budget=_thinking_budget_for(model),
                max_retries=1,
                meta={"stage": "story_adaptation_emotion_progression", "prompt_version": ACTIVE_STORY_ADAPTATION_EMOTION_PROGRESSION_PROMPT.version},
            ),
            job_id=job_id, job=job, provider_id=resolved_provider_id, model=model,
            stage="story_adaptation_emotion_progression", degeneration=degeneration,
        )
        await get_credits_service().record_credit(
            user_id=job.user_id, project_id=job.project_id, job_id=job_id,
            job_type=job.type.value, provider_id=f"{resolved_provider_id}_text",
            cost_usd=get_text_cost_from_usage(model, _u),
            ledger=cost_ledger.job_text_record(job, provider=resolved_provider_id, model=model, usage=_u,
                                               task="story_adaptation_emotion_progression"),
        )
        try:
            await record_prompt_call(
                get_job_queue_service(), job_id,
                ACTIVE_STORY_ADAPTATION_EMOTION_PROGRESSION_PROMPT, model,
            )
        except Exception:
            logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)
        revised_scenes = raw_data.get("scenes", [])
        if isinstance(revised_scenes, list):
            _apply_emotion_progression(scenes, revised_scenes)
    except Exception as exc:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} clip emotion-progression pass failed, keeping original emotionalBeat: {exc}")


async def _generate_action_script(
    job_id: str, job: JobDocument, api_key: str, scenes: list[dict], result: dict,
    degeneration: list | None = None, common_rules: bool = False,
) -> None:
    """Pass A — fail-open post-hoc pass that weaves each scene's ordered clips into a
    beat-array action script written onto the scene as `actionScript` (#704: array, not a
    single string), plus the episode-level `episodeGoal`/`emotionCurve` (#704 §5.1) written
    onto `result`. Any failure leaves scenes/result untouched."""
    if not any(s.get("clips") for s in scenes):
        return
    try:
        resolved_provider_id, model = resolve_stage_llm(
            "story_adaptation_reasoning", settings.story_adaptation_llm_provider,
            settings.story_adaptation_reasoning_llm_model, getattr(job, "llm_provider", None),
        )
        provider = with_effort(get_llm_provider(resolved_provider_id),
                               stage_effort("story_adaptation_reasoning", resolved_provider_id, model))
        cliffhanger_sentence = getattr(job, "cliffhanger_sentence", None)
        raw_data, _u = await _guarded_structured(
            lambda: provider.generate_structured(
                model,
                _build_action_script_prompt(scenes, cliffhanger_sentence, common_rules),
                ACTION_SCRIPT_SCHEMA,
                api_key=api_key,
                max_output_tokens=resolve_max_output_tokens(model, None),
                temperature=0.4,
                thinking_budget=_thinking_budget_for(model),
                max_retries=1,
                meta={"stage": "story_adaptation_action_script", "prompt_version": ACTIVE_STORY_ADAPTATION_ACTION_SCRIPT_PROMPT.version, "common_rules": common_rules},
            ),
            job_id=job_id, job=job, provider_id=resolved_provider_id, model=model,
            stage="story_adaptation_action_script", degeneration=degeneration,
        )
        await get_credits_service().record_credit(
            user_id=job.user_id, project_id=job.project_id, job_id=job_id,
            job_type=job.type.value, provider_id=f"{resolved_provider_id}_text",
            cost_usd=get_text_cost_from_usage(model, _u),
            ledger=cost_ledger.job_text_record(job, provider=resolved_provider_id, model=model, usage=_u,
                                               task="story_adaptation_action_script"),
        )
        try:
            await record_prompt_call(
                get_job_queue_service(), job_id, ACTIVE_STORY_ADAPTATION_ACTION_SCRIPT_PROMPT, model
            )
        except Exception:
            logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)
        items = raw_data.get("scenes", [])
        if isinstance(items, list):
            _apply_action_script(scenes, items)
        episode_goal = raw_data.get("episode_goal")
        if isinstance(episode_goal, str) and episode_goal.strip():
            result["episodeGoal"] = episode_goal.strip()
        emotion_curve = raw_data.get("emotion_curve")
        if isinstance(emotion_curve, str) and emotion_curve.strip():
            result["emotionCurve"] = emotion_curve.strip()
    except Exception as exc:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} action-script pass failed, proceeding without actionScript: {exc}")


async def _generate_direction(
    job_id: str, job: JobDocument, api_key: str, scenes: list[dict], degeneration: list | None = None,
) -> None:
    """Pass B (direction, issue #653/SAS-2) — fail-open post-hoc pass that decides
    directorial intent (directionArchetype/directionStyleMood/cinematicApproach) and
    clip-level visual/atmosphere/sound fields from the adapted scenes. It reads nothing
    Pass A writes, so the two run concurrently. Any failure leaves the SAS-1
    present-but-default values (None/'medium'/'static'/'cut'/[]/'') untouched — B is
    additive, never blocking.

    With STORY_ADAPTATION_SHOT_PLAN_ENABLED (#969) the sibling shot-plan template and schema are
    used instead, and each clip also gets a planned shot size and camera move. Off, the prompt,
    schema and merge are exactly as before."""
    if not any(s.get("clips") for s in scenes):
        return
    plan_shots = settings.story_adaptation_shot_plan_enabled
    if plan_shots:
        template = ACTIVE_STORY_ADAPTATION_DIRECTION_SHOT_PLAN_PROMPT
        build_prompt, schema = _build_direction_shot_plan_prompt, DIRECTION_SHOT_PLAN_SCHEMA
    else:
        template = ACTIVE_STORY_ADAPTATION_DIRECTION_PROMPT
        build_prompt, schema = _build_direction_prompt, DIRECTION_PASS_SCHEMA
    try:
        resolved_provider_id, model = resolve_stage_llm(
            "story_adaptation_reasoning", settings.story_adaptation_llm_provider,
            settings.story_adaptation_reasoning_llm_model, getattr(job, "llm_provider", None),
        )
        provider = with_effort(get_llm_provider(resolved_provider_id),
                               stage_effort("story_adaptation_reasoning", resolved_provider_id, model))
        raw_data, _u = await _guarded_structured(
            lambda: provider.generate_structured(
                model,
                build_prompt(scenes),
                schema,
                api_key=api_key,
                max_output_tokens=resolve_max_output_tokens(model, None),
                temperature=0.7,
                thinking_budget=_thinking_budget_for(model),
                max_retries=1,
                meta={"stage": "story_adaptation_direction", "prompt_version": template.version},
            ),
            job_id=job_id, job=job, provider_id=resolved_provider_id, model=model,
            stage="story_adaptation_direction", degeneration=degeneration,
        )
        await get_credits_service().record_credit(
            user_id=job.user_id, project_id=job.project_id, job_id=job_id,
            job_type=job.type.value, provider_id=f"{resolved_provider_id}_text",
            cost_usd=get_text_cost_from_usage(model, _u),
            ledger=cost_ledger.job_text_record(job, provider=resolved_provider_id, model=model, usage=_u,
                                               task="story_adaptation_direction"),
        )
        try:
            await record_prompt_call(
                get_job_queue_service(), job_id, template, model
            )
        except Exception:
            logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)
        items = raw_data.get("scenes", [])
        if isinstance(items, list):
            _apply_direction(scenes, items, plan_shots=plan_shots)
    except Exception as exc:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} direction pass failed, keeping default direction fields: {exc}")


async def _generate_action_script_and_direction(
    job_id: str, job: JobDocument, api_key: str, scenes: list[dict], result: dict,
    degeneration: list | None = None, common_rules: bool = False,
) -> None:
    """Run Pass A and Pass B concurrently. They are independent: B reads none of A's
    outputs (actionScript/clipNarrative/episodeGoal/emotionCurve) and the two write disjoint
    fields. A reads clip `transitionOut`, which B writes — but both prompts are built before
    either result is applied, so A sees the main call's value, exactly as it did when it ran
    first. Both passes are fail-open, so neither can cancel the other."""
    await asyncio.gather(
        _generate_action_script(job_id, job, api_key, scenes, result, degeneration, common_rules),
        _generate_direction(job_id, job, api_key, scenes, degeneration),
    )


# Fail-closed defaults for the global-context pass-0 call (issue #635). Unlike the other
# post-hoc passes (reasoning/emotion/action-script), this one's output is a hard constraint
# injected into the MAIN adaptation prompt, so "leave it absent on failure" isn't an option —
# the prompt needs *something* frozen to inject. Chosen defaults: genre falls back to the
# user-supplied genre_hint (or "general" if absent, matching the RAG query's existing
# fallback at query_examples(genre=job.genre_hint or "general", ...)); tech_level defaults to
# "modern" as the least assumption-laden setting; visual_theme defaults to "monochrome" as the
# most neutral/least stylistically opinionated of the four options.
_GLOBAL_CONTEXT_DEFAULT_TECH_LEVEL = "modern"
_GLOBAL_CONTEXT_DEFAULT_VISUAL_THEME = "monochrome"


async def _generate_global_context(
    job_id: str, job: JobDocument, api_key: str, source_text: str, degeneration: list | None = None,
) -> dict:
    """Pass 0 (Global tier foundation, issue #635) — cheap whole-story inference of
    {techLevel, visualTheme} (genre is the work's, from job.genre_hint, never inferred — #920), run once BEFORE the main per-scene adaptation prompt is
    built and then frozen for the rest of the job. Fail-closed with sensible defaults (not
    fail-open/absent like the other post-hoc passes) because the main prompt always needs a
    concrete value to inject as a hard constraint."""
    fallback = {
        "genre": job.genre_hint or "general",
        "techLevel": _GLOBAL_CONTEXT_DEFAULT_TECH_LEVEL,
        "visualTheme": _GLOBAL_CONTEXT_DEFAULT_VISUAL_THEME,
    }
    if not source_text:
        return fallback
    try:
        resolved_provider_id, model = resolve_stage_llm(
            "story_adaptation_reasoning", settings.story_adaptation_llm_provider,
            settings.story_adaptation_reasoning_llm_model, getattr(job, "llm_provider", None),
        )
        provider = with_effort(get_llm_provider(resolved_provider_id),
                               stage_effort("story_adaptation_reasoning", resolved_provider_id, model))
        raw_data, _u = await _guarded_structured(
            lambda: provider.generate_structured(
                model,
                _build_global_context_prompt(source_text),
                GLOBAL_CONTEXT_SCHEMA,
                api_key=api_key,
                max_output_tokens=resolve_max_output_tokens(model, None),
                temperature=0.2,
                thinking_budget=_thinking_budget_for(model),
                max_retries=1,
                meta={"stage": "story_adaptation_global_context", "prompt_version": ACTIVE_STORY_ADAPTATION_GLOBAL_CONTEXT_PROMPT.version},
            ),
            job_id=job_id, job=job, provider_id=resolved_provider_id, model=model,
            stage="story_adaptation_global_context", degeneration=degeneration,
        )
        await get_credits_service().record_credit(
            user_id=job.user_id, project_id=job.project_id, job_id=job_id,
            job_type=job.type.value, provider_id=f"{resolved_provider_id}_text",
            cost_usd=get_text_cost_from_usage(model, _u),
            ledger=cost_ledger.job_text_record(job, provider=resolved_provider_id, model=model, usage=_u,
                                               task="story_adaptation_global_context"),
        )
        try:
            await record_prompt_call(
                get_job_queue_service(), job_id, ACTIVE_STORY_ADAPTATION_GLOBAL_CONTEXT_PROMPT, model
            )
        except Exception:
            logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)
        tech_level = raw_data.get("tech_level")
        if tech_level not in ("low_tech", "modern", "sci_fi_advanced"):
            tech_level = fallback["techLevel"]
        visual_theme = raw_data.get("visual_theme")
        if visual_theme not in ("neon_dark", "pastel_bright", "monochrome", "vintage"):
            visual_theme = fallback["visualTheme"]
        return {"genre": fallback["genre"], "techLevel": tech_level, "visualTheme": visual_theme}
    except Exception as exc:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} global-context pass failed, using frozen defaults: {exc}")
        return fallback


async def _load_series_video_guide(job_id: str, job: JobDocument) -> dict | None:
    """Read the frozen Series Video Guide for this job's series (#702, A.6
    "Consumption"). Thin wrapper over the shared fail-open loader so the
    adaptation and storyboard sites cannot drift apart on when a guide applies.
    """
    from app.workers.handlers.series_video_guide import load_series_video_guide

    return await load_series_video_guide(job.series_id, f"[STORY-ADAPTATION] Job {job_id}")


async def _load_character_canon(job_id: str, job: JobDocument) -> dict | None:
    """Read this series' character canon (#829, Gap 3 Step 3 injection half).

    Same shape as `_load_series_video_guide` above and for the same reason
    (#828 Finding C): the canon is loaded **in the worker from `series_id`**, not
    passed in by the caller. Caller-supplied context silently degrades on every
    path that is not the original UI call -- `qa_review.py:203` already passes
    `location_entities=[]` on regeneration with the comment "not persisted on the
    job doc -- best-effort regen". Canon that vanishes on a retry is worse than no
    canon, because the failure is invisible.

    Fail-open: `None` when the gate is off, `series_id` is absent, no masters
    exist, or the read errors. `_build_canon_constraints_line` renders "" from an
    empty selection, so the prompt is byte-identical to today.
    """
    from app.workers.handlers.character_canon import load_character_canon

    return await load_character_canon(
        job.series_id, job.project_id, f"[STORY-ADAPTATION] Job {job_id}"
    )


def _get_api_key(job: JobDocument, custom_api_key: str | None = None) -> str:
    if custom_api_key:
        return custom_api_key
    if not settings.gemini_api_key:
        raise VideoJobError.invalid_request("No Gemini API key configured")
    return settings.gemini_api_key


def _emotions_to_dict(raw) -> dict:
    """Normalize character_emotions (array of {character, emotion} from Gemini,
    or already a dict) into a {character: emotion} map."""
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, list):
        result = {}
        for item in raw:
            if isinstance(item, dict):
                name = item.get("character")
                if name:
                    result[name] = item.get("emotion", "")
        return result
    return {}


_derive_scene_tier = derive_scene_tier  # call sites and tests import this name


def _to_camel_environment(env: dict | None) -> dict | None:
    """camelCase the scene-level environment (issue #643). Returns None when the model
    omitted it — the assembler then falls back to clip-level values (legacy #641 behavior)."""
    if not isinstance(env, dict):
        return None
    out = {
        "location": env.get("location") or None,
        "timeOfDay": env.get("time_of_day") or None,
        "weather": env.get("weather") or None,
    }
    if not any(out.values()):
        return None
    return out


def _normalize_clip_env_overrides(clips: list[dict], scene_env: dict | None) -> None:
    """Hard-enforce the #643 inherit guarantee in the STORED doc, in place. Drops any clip
    env axis whose value equals the scene's env for that axis — an explicit repeat of the
    scene value is redundant and collapses to inheritance, so the persisted clip holds a
    value ONLY when it genuinely overrides the scene. This makes intra-scene continuity
    structural regardless of whether the LLM over-fills (the prompt asks it not to, this
    guarantees it). No scene env (legacy #641) -> nothing to inherit, leave clips as-is."""
    if not scene_env:
        return
    for clip in clips:
        for clip_axis, env_axis in (("location", "location"), ("timeOfDay", "timeOfDay"), ("weather", "weather")):
            if clip.get(clip_axis) is not None and clip.get(clip_axis) == scene_env.get(env_axis):
                clip[clip_axis] = None
        if not any(clip.get(a) for a in ("location", "timeOfDay", "weather")):
            # No real override left -> a reason is meaningless.
            clip["envOverrideReason"] = None


def _log_shots_probe(raw_shots: object, shots: list[dict], outcome: str) -> None:
    """#692 probe instrumentation, generalized by #705 (C.7): one line per clip
    that carried any `shots`.

    Answers, from worker logs alone, which of the three no-split causes is in play:
    the model emitted nothing (no line at all), it emitted shots whose subjects
    matched/were empty (`differ_vector` all False), or the flag is off in this
    process (`split_flag=False`). Logs the full subject list and pairwise-differ
    vector rather than just the first two, so a differing third shot (the C.3
    failure) is visible even when it never changes the split decision. Cheap
    enough to leave on — only fires on 2+-shot clips.
    """
    raw_count = len(raw_shots) if isinstance(raw_shots, list) else 0
    if raw_count == 0:
        return
    subjects = [s.get("subject") for s in shots]
    differ_vector = [subjects_differ(a, b) for a, b in zip(shots, shots[1:])]
    logger.info(
        "[STORY-ADAPTATION] SHOTS_PROBE raw_shots=%d capped=%d subjects=%r "
        "differ_vector=%s split_flag=%s multi_shot_flag=%s outcome=%s",
        raw_count, len(shots), subjects, differ_vector,
        settings.clip_splitting_enabled, settings.multi_shot_clips_enabled, outcome,
    )


def _build_clips_for_shot_count(base_clip: dict, raw_shots: object) -> list[dict]:
    """#687 (epic #686), split/multi-shot caps and subject scan generalized by #705.

    - fewer than 2 usable shots -> single clip, shotCount 1 (today's behavior).
    - >= 2 shots, clip_splitting_enabled and any consecutive pair's subjects
      differ -> split into one clip per shot (`expand_clip_shots`), capped at
      `_MAX_SPLIT_SHOTS` — each needs its own starting image. All-or-nothing:
      one differing pair splits every shot in the clip, including runs sharing
      a subject (C.3 — grouping same-subject runs is deferred to #710).
    - >= 2 shots, otherwise, multi_shot_clips_enabled -> keep ONE clip,
      shotCount = len(shots), capped at `_MAX_MULTI_SHOTS` (#667/#668 multi-shot
      path: same-subject reframe when split is on, or the pre-#687 "framing
      switch" criterion when split is off).
    - >= 2 shots but neither gate applicable -> collapse to a single clip, shotCount 1
      (shots was unrequested noise — no instruction asked the model to emit it).

    Takes the model's raw `shots` value uncapped so the split-vs-multi-shot
    decision (and the probe log) sees every declared shot, not just the first
    `_MAX_MULTI_SHOTS` of them — capping happens per-branch, after the decision.
    """
    filtered = cap_shots(raw_shots, _MAX_SPLIT_SHOTS)
    outcome = "single"
    result: list[dict]
    shots: list[dict]

    if len(filtered) >= 2 and settings.clip_splitting_enabled and any_subjects_differ(filtered):
        outcome = "split"
        shots = filtered
        result = expand_clip_shots(base_clip, shots)
    elif len(filtered) >= 2 and settings.multi_shot_clips_enabled:
        outcome = "multi_shot"
        shots = filtered[:_MAX_MULTI_SHOTS]
        base_clip["shotCount"] = len(shots)
        result = [base_clip]
    else:
        shots = filtered
        base_clip["shotCount"] = 1
        result = [base_clip]

    _log_shots_probe(raw_shots, shots, outcome)
    return result


def _parse_open_question_count(raw: object) -> int | None:
    """Clamp the model's open_question_count to a non-negative int, or None when absent
    (B5a #677 — the field is unrequested unless the flag is on, and never required)."""
    if raw is None:
        return None
    try:
        return max(0, int(raw))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _parse_spoiler_score(raw: object) -> float | None:
    """Clamp the model's spoiler_score into [0.0, 1.0], or None when absent/unparseable."""
    if raw is None:
        return None
    try:
        return max(0.0, min(1.0, float(raw)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _parse_time_frame(raw: object) -> str | None:
    """The model's `time_frame` when it is a known value, else None (#942).

    Never defaulted to "present": an unmarked scene and one the model explicitly called
    present must stay distinguishable for the order audit.
    """
    return raw if isinstance(raw, str) and raw in TIME_FRAME_VALUES else None


def _parse_time_label(raw: object) -> str | None:
    """The model's viewer-facing `time_label`, trimmed, or None when absent/blank (#942)."""
    if not isinstance(raw, str):
        return None
    return raw.strip() or None


def _derive_character_summary(scenes: list[dict]) -> list[str]:
    """The part's cast: every scene- and clip-level `charactersFeatured` value, deduped,
    in first-appearance order.

    Derived rather than taken from the model's `character_summary`, which is unchecked
    free text — it listed characters that never appear in this part's adaptation, and
    the guided flow designs characters from this list.
    """
    seen: set[str] = set()
    cast: list[str] = []

    def _add(names: object) -> None:
        for name in names if isinstance(names, list) else []:
            clean = str(name or "").strip()
            if clean and clean not in seen:
                seen.add(clean)
                cast.append(clean)

    for scene in scenes:
        _add(scene.get("charactersFeatured"))
        for clip in scene.get("clips") or []:
            _add(clip.get("charactersFeatured"))
    return cast


def _to_camel_case_result(raw: dict, num_references: int = 0) -> dict:
    scenes = []
    # #926: model clip coordinates -> expanded positions, for `callback` remapping.
    first_expanded: dict[tuple[int, int], int] = {}
    pending_callbacks: list[tuple[int, int, dict]] = []
    for s in raw.get("adapted_scenes", []):
        clips = []
        for model_clip_pos, c in enumerate(s.get("clips", [])):
            base_clip = {
                "clipIndex": c.get("clip_index", 0),
                "action": c.get("action", ""),
                "dialogue": c.get("dialogue"),
                "speaker": c.get("speaker") or None,
                "internalThought": c.get("internal_thought"),
                "emotionalBeat": c.get("emotional_beat", ""),
                "charactersFeatured": c.get("characters_featured", []),
                "characterEmotions": _emotions_to_dict(c.get("character_emotions")),
                "focusCharacter": c.get("focus_character"),
                # B/shot fields (SAS-1): not produced by Pass A. Present-but-default until
                # SAS-2's Pass B merge fills them in — do not read from raw here.
                "shotType": "medium",
                "cameraMovement": "static",
                "transitionOut": "cut",
                "movementSpeed": c.get("movement_speed", "static"),
                "colorPalette": [],
                "lightingMood": "",
                "lightingStyle": c.get("lighting_style") or None,
                "atmosphere": "",
                "estimatedDurationSeconds": c.get("estimated_duration_seconds", 5),
                "backgroundContext": c.get("background_context"),
                "location": c.get("location") or None,
                "timeOfDay": c.get("time_of_day") or None,
                "weather": c.get("weather") or None,
                "envOverrideReason": c.get("env_override_reason") or None,
                "propNotes": c.get("prop_notes"),
                "soundDesignHint": None,
                # Populated later by the action-script pass (_apply_action_script);
                # defaults to None here so the key is always present on the persisted clip.
                "clipNarrative": None,
            }
            first_expanded[(len(scenes), model_clip_pos)] = len(clips)
            callback = parse_callback(c.get("callback"))
            if callback:
                pending_callbacks.append((len(scenes), len(clips), callback))
            clips.extend(_build_clips_for_shot_count(base_clip, c.get("shots")))
        follows_ref_index = None
        raw_ref_idx = s.get("follows_reference_index")
        try:
            idx = int(raw_ref_idx)
            if 1 <= idx <= num_references:
                follows_ref_index = idx
        except (TypeError, ValueError):
            follows_ref_index = None

        # Scene env + hard-enforce inheritance in the stored doc (#643): strip clip axes
        # that merely repeat the scene value, so a persisted clip holds env only on a true
        # override. Must run after clips are built and before they're attached to the scene.
        scene_env = _to_camel_environment(s.get("environment"))
        _normalize_clip_env_overrides(clips, scene_env)

        # Validate goal/pattern against the library, fall back to scenePurpose and the
        # family default, and keep a trace of the model's raw answer + each correction.
        direction_goal, direction_pattern_id, direction_trace = select_direction_pattern(
            s.get("direction_goal"),
            s.get("direction_pattern_id"),
            s.get("scene_purpose"),
            confidence=s.get("direction_pattern_confidence"),
            triggers=s.get("direction_matched_triggers"),
            hook_type=s.get("hook_type"),
            goal_from_hook=settings.direction_goal_hook_fallback_enabled,
        )

        scenes.append({
            "sceneTitle": s.get("scene_title", ""),
            "narrativeBeat": s.get("narrative_beat", ""),
            "hookType": s.get("hook_type", ""),
            "adaptationAction": s.get("adaptation_action") or "keep",
            "conversionReason": s.get("conversion_reason") or None,
            "timeFrame": _parse_time_frame(s.get("time_frame")),
            "timeLabel": _parse_time_label(s.get("time_label")),
            "charactersFeatured": s.get("characters_featured", []),
            # B fields (SAS-1): not produced by Pass A. Present-but-default until SAS-2's
            # Pass B merge fills them in — do not read from raw here.
            "directionArchetype": None,
            "directionStyleMood": None,
            "cinematicApproach": None,
            "followsReferenceIndex": follows_ref_index,
            "scenePurpose": s.get("scene_purpose"),
            "sceneTier": _derive_scene_tier(s.get("hook_type"), s.get("scene_purpose"), s.get("scene_tier")),
            "directionGoal": direction_goal,
            "directionPatternId": direction_pattern_id,
            "directionPatternConfidence": s.get("direction_pattern_confidence"),
            "directionMatchedTriggers": s.get("direction_matched_triggers"),
            "directionSelectionTrace": direction_trace,
            # B5a (#677) telemetry — None whenever the flag is off (field never requested)
            # or the model omitted it. Never derived, never defaulted to 0: an absent value
            # and a genuine 0 must stay distinguishable for the Gate 4 judge and the A/B.
            "openQuestionCount": _parse_open_question_count(s.get("open_question_count")),
            "spoilerScore": _parse_spoiler_score(s.get("spoiler_score")),
            # Source-provenance fields (#759, A4 sheet) — None when the model omits them.
            "sourceExcerpt": s.get("source_excerpt") or None,
            "compressionNote": s.get("compression_note") or None,
            "sourceSegmentId": s.get("source_segment_id") or None,
            "environment": scene_env,
            "clips": clips,
        })
        # #970: only present when the place schema property was requested; the source is
        # stamped by `_stamp_place_sources` once the part's place context is known.
        if "place_id" in s:
            scenes[-1]["placeId"] = str(s.get("place_id") or "").strip() or None
    remap_callbacks(scenes, first_expanded, pending_callbacks)
    # #687: renumber clipIndex globally, exactly once, now that splits (if any)
    # have changed each scene's clip count — must happen before apply_clip_durations.
    renumber_clip_indices(scenes)
    total_clip_count = sum(len(s["clips"]) for s in scenes)
    return {
        "adaptedScenes": scenes,
        "genre": raw.get("genre", ""),
        "adaptationNotes": raw.get("adaptation_notes", ""),
        # Not asked of the model: filled from the clip durations once they are final.
        "estimatedTotalDuration": "",
        "characterSummary": _derive_character_summary(scenes),
        "totalClipCount": total_clip_count,
    }


def _stamp_direction_types(scenes: list[dict], work_genre: str | None) -> None:
    """#921: set each scene's rule set in code (never the model) so later stages read it."""
    for scene in scenes:
        scene["directionType"], scene["directionTypeBorrowed"] = resolve_scene_direction_type(
            work_genre, scene.get("scenePurpose"), scene.get("hookType")
        )


def _action_counts(scenes: list[dict]) -> dict[str, int]:
    """Count adaptationAction values across scenes (normalizing unknowns to 'keep').

    'merge' is a content-reduction operation like 'compress' (combines multiple source
    scenes/beats into one, vs. compress shortening a single scene) — not an expansion/reorder
    operation, so it's tracked here but deliberately excluded from the reorder+visualize share
    the regen gate optimizes for (see _reorder_visualize_share)."""
    actions = ["keep", "reorder", "visualize", "compress", "omit", "merge"]
    counts = {action: 0 for action in actions}
    for s in scenes:
        action = s.get("adaptationAction") or "keep"
        if action not in counts:
            action = "keep"
        counts[action] += 1
    return counts


def _reorder_visualize_share(scenes: list[dict]) -> float:
    """Return the (reorder+visualize)/total share as a fraction 0.0-1.0.

    Shared by the monitoring logger and the regen gate so the math lives in one place.
    """
    counts = _action_counts(scenes)
    total = len(scenes)
    if not total:
        return 0.0
    return (counts["reorder"] + counts["visualize"]) / total


def _gate_attempt_is_maxed_out(scenes: list[dict]) -> bool:
    """True when at least one 'keep' scene remains and every remaining one carries a
    conversionReason — i.e. the model held some scenes back and explicitly attested it reviewed
    each one and conversion would break narrative validity. Only meaningful on regen-feedback
    attempts (the gate feedback prompt is what asks for the reason); a first-pass result with no
    reasons requested is never considered maxed out.

    A zero-keep result (full conversion) is deliberately NOT treated as maxed out: an empty set
    vacuously satisfies "every remaining keep has a reason," which would let a fully-compliant
    (quota-chasing) attempt short-circuit acceptance without any real validity check — the exact
    failure mode this gate exists to prevent. Full-conversion attempts fall through to the
    existing best-by-share/exhaustion path instead, same as before this safeguard existed."""
    keeps = [s for s in scenes if (s.get("adaptationAction") or "keep") == "keep"]
    if not keeps:
        return False
    return all(bool(s.get("conversionReason")) for s in keeps)


def _log_adaptation_action_distribution(job_id: str, scenes: list[dict]) -> None:
    """Log the per-job distribution of adaptationAction values (monitoring only,
    no enforcement)."""
    counts = _action_counts(scenes)
    reorder_visualize_share = _reorder_visualize_share(scenes) * 100
    logger.info(
        f"[STORY-ADAPTATION] Job {job_id} adaptation_action distribution: "
        f"keep={counts['keep']} reorder={counts['reorder']} visualize={counts['visualize']} "
        f"compress={counts['compress']} omit={counts['omit']} "
        f"(reorder+visualize share: {reorder_visualize_share:.1f}%)"
    )


async def _persist_adaptation_result(job_id: str, job: JobDocument, result: dict) -> None:
    """Write `result` onto the job document and the authoritative per-part Firestore
    doc. Shared by both the main-adaptation phase and the enrichment phase (#XXX
    perceived-latency split) — the enrichment phase calls this a second time with
    the same result dict now carrying reasoning/emotion/actionScript/direction/
    qaReport, and the `merge=True` write below folds those fields in without
    disturbing anything else a director may have edited on the doc since."""
    job_queue_service = get_job_queue_service()

    # Save result to job document
    await job_queue_service.update_story_adaptation_result(job_id, result)

    # Save to storyAdaptation Firestore collection.
    # Writes the AUTHORITATIVE per-part doc
    # (projects/{projectId}/storyAdaptation/data/parts/part_{partIndex}) — the same
    # location the frontend reads/writes as the source of truth (see
    # src/components/Mithril/services/firestore/storyAdaptation.ts getPartRef). This
    # avoids drift with the legacy root data doc.
    # When persist_result is False (comparison "without RAG context" run), skip
    # writing the per-part doc so it never clobbers the saved adaptation. The job
    # result above is written either way. Missing field on older in-flight job docs
    # is treated as True (default behavior).
    if not getattr(job, "persist_result", True):
        logger.info(f"[STORY-ADAPTATION] persist_result=False — skipping authoritative storyAdaptation/data/parts/part_<partIndex> write for comparison job {job_id}")
        return

    from google.cloud.firestore_v1 import SERVER_TIMESTAMP
    from app.services.firestore import get_db
    db = get_db()
    part_index = job.part_index if job.part_index is not None else 0
    adaptation_ref = (
        db.collection("projects")
        .document(job.project_id)
        .collection("storyAdaptation")
        .document("data")
        .collection("parts")
        .document(f"part_{part_index}")
    )
    adaptation_doc = {
        "projectId": job.project_id,
        "partIndex": part_index,
        "adaptedScenes": result["adaptedScenes"],
        "episodeGoal": result.get("episodeGoal"),
        "emotionCurve": result.get("emotionCurve"),
        # #909: advisory source-coverage report; None when the check itself failed.
        "coverage": result.get("coverage"),
        # #927: warn-only structural-reference lint on clip `action`; None when it failed.
        "actionLint": result.get("actionLint"),
        # #943: warn-only one-clip-hook / payoff check; None for trailer mode or on failure.
        "hookCheck": result.get("hookCheck"),
        "orderLint": result.get("orderLint"),
        # #970: the place this part starts in, from the split text; None when it could not be built.
        "placeContext": result.get("placeContext"),
        # #704 (spec Part B) — projection over the fields above, not a stored
        # generation output. Rebuilt on every write so it never drifts from scenes.
        "episodeVideoScript": build_episode_video_script(
            result["adaptedScenes"],
            part_index=part_index,
            # episode_number: not yet sourced onto JobDocument — falls back to
            # part_index keying (D0), which is always sufficient per spec.
            episode_goal=result.get("episodeGoal"),
            emotion_curve=result.get("emotionCurve"),
        ),
        "shotPlan": result.get("shotPlan", []),
        "targetDurationSeconds": result.get("targetDurationSeconds"),
        "totalDurationSeconds": result.get("totalDurationSeconds"),
        "budgetOvershoot": result.get("budgetOvershoot"),
        "genre": result["genre"],
        "techLevel": result.get("techLevel"),
        "visualTheme": result.get("visualTheme"),
        "adaptationNotes": result["adaptationNotes"],
        "estimatedTotalDuration": result["estimatedTotalDuration"],
        "characterSummary": result["characterSummary"],
        "totalClipCount": result["totalClipCount"],
        "ragReferences": result["ragReferences"],
        "ragSkipped": result["ragSkipped"],
        "directionValidation": result.get("directionValidation", []),
        # #940: runaway free-text fields cut back after regeneration failed to clear them.
        "outputDegeneration": result.get("outputDegeneration", []),
        "jobId": job_id,
        "llmProvider": result.get("llmProvider"),
        "llmModel": result.get("llmModel"),
        "updatedAt": SERVER_TIMESTAMP,
    }
    # createdAt is write-once: only stamp it when the doc doesn't exist yet,
    # so re-adaptation doesn't clobber the original creation time.
    existing = await adaptation_ref.get()
    if not existing.exists:
        adaptation_doc["createdAt"] = SERVER_TIMESTAMP
    await adaptation_ref.set(adaptation_doc, merge=True)


async def _chain_story_adaptation_enrichment(job_id: str) -> None:
    """Enqueue the enrichment follow-up job right after the main adaptation
    completes. Mirrors the id-converter glossary->batch chaining pattern
    (id_converter_generation.py's _maybe_chain_batch_conversion): best-effort,
    never fails the main job if enqueueing itself breaks."""
    try:
        from app.workers.tasks import process_story_adaptation_enrichment_job
        await process_story_adaptation_enrichment_job.kiq(job_id)
        logger.info(f"[STORY-ADAPTATION] {job_id} - Enqueued enrichment follow-up job")
    except Exception:
        logger.exception(
            f"[STORY-ADAPTATION] {job_id} - Failed to chain enrichment job; "
            f"main result is still complete and usable, just without reasoning/"
            f"emotion/action-script/direction enrichment"
        )


# Minimum gap between Firestore reads of `cancellation_requested` while a generation
# call is in flight.
_CANCEL_POLL_INTERVAL_SECONDS = 2.0


async def _run_cancellable(coro, job_queue_service, job_id: str, poll_interval: float = _CANCEL_POLL_INTERVAL_SECONDS):
    """Await `coro` while polling the job's cancellation flag every `poll_interval` seconds.

    Returns `(cancelled, result)`. When the flag flips true the in-flight task is cancelled
    (CancelledError suppressed) and `(True, None)` is returned. Exceptions raised by the
    coroutine propagate unchanged; polling errors are logged and ignored.
    """
    task = asyncio.ensure_future(coro)
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=poll_interval)
            if done:
                return False, task.result()
            try:
                refreshed = await job_queue_service.get_job(job_id)
            except Exception:
                logger.warning(f"Cancellation poll failed for job {job_id}", exc_info=True)
                continue
            if refreshed and refreshed.cancellation_requested:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    logger.debug(f"Job {job_id} generation errored while cancelling", exc_info=True)
                return True, None
    finally:
        if not task.done():
            task.cancel()


class _AdaptationCancelled(Exception):
    """Raised out of a generation attempt when the stop button lands mid-call."""


def _coverage_retry_enabled(retry_flag: bool, adaptation_mode: str | None) -> bool:
    """The coverage retry runs for animation-mode jobs only. Trailer mode picks highlights
    and hides the ending by design, so it gets the report but never the retry (#906).
    A missing mode is animation, matching the prompt builder's default."""
    return retry_flag and (adaptation_mode or "animation") == "animation"


def _evaluate_coverage(job_id: str, source_text: str, scenes: list[dict]) -> CoverageReport | None:
    """Coverage report for `scenes`, or None if the check itself failed. Fail-open: the
    report is advisory (#906) and must never fail the adaptation."""
    try:
        return evaluate_source_coverage(source_text, scenes)
    except Exception:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} coverage check failed", exc_info=True)
        return None


def _log_coverage(job_id: str, report: CoverageReport | None) -> None:
    if report is None:
        return
    gaps = ", ".join(
        f"{g.start_ratio * 100:.0f}%-{g.end_ratio * 100:.0f}%" for g in report.gaps
    ) or "none"
    logger.info(
        f"[STORY-ADAPTATION] Job {job_id} coverage: status={report.status} "
        f"covered={report.covered_ratio * 100:.1f}% located={report.located_scene_count} "
        f"unlocated={report.unlocated_scene_count} gaps=[{gaps}]"
    )


def _order_retry_enabled(retry_flag: bool, adaptation_mode: str | None) -> bool:
    """Animation only: a trailer orders scenes by emotional impact on purpose (#944)."""
    return retry_flag and (adaptation_mode or "animation") == "animation"


async def _load_split_texts(job_id: str, job) -> dict[int, str] | None:
    """{part index: text} of every part in the project's split, or None when the split cannot be
    loaded. Fail-open: the callers are advisory checks (#684) that are skipped, never fail the
    adaptation. Reads Firestore `parts[].text`, else the S3 `resultKey` for a large split, as
    `_load_story_split_parts` does."""
    try:
        from app.services.firestore import get_story_splits_service
        splits = await get_story_splits_service().get_story_splits(job.project_id)
        parts = (splits or {}).get("parts")
        if not parts and (splits or {}).get("resultKey"):
            from app.services.s3 import download_json_object
            parts = await download_json_object(splits["resultKey"])
        if not isinstance(parts, list):
            return None
        return {i: p["text"] for i, p in enumerate(parts) if isinstance(p, dict) and isinstance(p.get("text"), str)}
    except Exception:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} could not load the split parts", exc_info=True)
        return None


async def _load_other_parts(job_id: str, job) -> dict[int, str] | None:
    """#951: {part index: text} of the split's OTHER parts, or None when the split cannot be
    loaded (the out-of-part check is skipped)."""
    texts = await _load_split_texts(job_id, job)
    if texts is None:
        return None
    own = job.part_index if job.part_index is not None else 0
    return {i: t for i, t in texts.items() if i != own}


def _stamp_place_sources(job_id: str, scenes: list[dict], place_context: dict | None) -> None:
    """#970: set each scene's `placeSource` from its `placeId` and the part's place context.

    Warn-only (NFR6): nothing is retried or rewritten, and an ID the source does not support is
    kept as written with `outside` so the PD sees it. Skipped when there is no context, because
    the carried place is then unknown and every carried scene would read as `outside`.
    Logs counts only (NFR8).
    """
    if place_context is None:
        return
    part_ids = place_context.get("partPlaceIds") or []
    carried = place_context.get("carriedPlaceId")
    counts: dict[str, int] = {}
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        place_id = scene.get("placeId") or None
        scene["placeId"] = place_id
        source = classify_place(place_id, part_ids, carried)
        scene["placeSource"] = source
        counts[source] = counts.get(source, 0) + 1
    logger.info(f"[STORY-ADAPTATION] Job {job_id} place sources: {counts}")


async def _build_place_context(job_id: str, job, source_text: str, id_converter_doc: dict | None) -> dict | None:
    """#970: the place this part starts in (`placeContext`), or None when it cannot be built.

    Advisory and always on: nothing in the prompt reads it. Fail-open to None when the split or
    the glossary cannot be read, and skipped for image-to-video types (text-to-video only).
    Logs counts only, never place names or text (NFR8).
    """
    if job.project_type in _IMAGE_TO_VIDEO_PROJECT_TYPES or id_converter_doc is None:
        return None
    try:
        texts = await _load_split_texts(job_id, job)
        if texts is None:
            return None
        own = job.part_index if job.part_index is not None else 0
        previous = texts.get(own - 1) if own > 0 else None
        context = build_place_context(
            source_text, previous, own - 1 if previous is not None else None,
            id_converter_doc.get("glossary"),
        )
    except Exception:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} place context failed", exc_info=True)
        return None
    logger.info(
        f"[STORY-ADAPTATION] Job {job_id} place context: carried={'yes' if context['carriedPlaceId'] else 'no'} "
        f"part_places={len(context['partPlaceIds'])}"
    )
    return context


def _evaluate_order(job_id: str, source_text: str, scenes: list[dict]) -> OrderReport | None:
    """Source-order report for `scenes`, or None if the check itself failed. Fail-open:
    the report is advisory (#684) and must never fail the adaptation."""
    try:
        report = evaluate_order(source_text, scenes)
    except Exception:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} order check failed", exc_info=True)
        return None
    if report.displaced_indexes:
        logger.warning(
            f"[STORY-ADAPTATION] Job {job_id} order check: {len(report.displaced_indexes)} scene(s) "
            f"out of source order (inversions={report.inversions}, "
            f"backward jumps={len(report.backward_jumps)})"
        )
    return report


async def _add_out_of_part(job_id: str, job, scenes: list[dict], report: OrderReport | None) -> None:
    """#951: trace scenes unlocated in their own part to the split's other parts. The split is
    loaded only when some scene is unlocated. Fail-open, like the rest of the order check."""
    if report is None or not report.unlocated_indexes:
        return
    other_parts = await _load_other_parts(job_id, job)
    if not other_parts:
        return
    try:
        report.add_out_of_part(scenes, other_parts)
    except Exception:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} out-of-part check failed", exc_info=True)
        return
    if report.out_of_part_scene_uids:
        logger.warning(
            f"[STORY-ADAPTATION] Job {job_id} order check: {len(report.out_of_part_scene_uids)} scene(s) "
            f"quote an event from another part"
        )


def _displaced_feedback_items(scenes: list[dict], report: OrderReport) -> list[dict]:
    scenes = [s for s in scenes if isinstance(s, dict)]
    items = []
    for i in report.displaced_indexes:
        scene = scenes[i]
        excerpt = coverage_scene_excerpt(scene)
        items.append({"index": i, "title": scene.get("sceneTitle") or "", "preview": excerpt.strip()[:40]})
    return items


def _lint_actions(job_id: str, scenes: list[dict]) -> dict | None:
    """#927: structural-reference lint over clip `action`, as a persisted dict, or None if
    the lint itself failed. Warn-only (#684): logged and stored, never retried or blocked."""
    try:
        report = lint_structural_references(scenes)
    except Exception:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} action lint failed", exc_info=True)
        return None
    if report.flagged_count:
        logger.warning(
            f"[STORY-ADAPTATION] Job {job_id} action lint: {report.flagged_count}/{report.clip_count} "
            f"clip action(s) reference video structure: "
            + "; ".join(f"s{s.scene_index}c{s.clip_index} '{s.match}'" for s in report.samples)
        )
    return report.to_dict()


def _check_hook(job_id: str, source_text: str, scenes: list[dict], mode: str | None = None) -> dict | None:
    """#943: one-clip hook + payoff check, as a persisted dict, or None if the check itself
    failed or the job is not animation mode (a trailer orders scenes by impact on purpose).
    Warn-only (#684): logged and stored, never retried or blocked."""
    if (mode or "animation") != "animation":
        return None
    try:
        report = evaluate_hook(source_text, scenes)
    except Exception:
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} hook check failed", exc_info=True)
        return None
    if report.hook_moved and (
        report.one_clip is False or report.hook_payoff is False or report.hook_callback is False
    ):
        logger.warning(
            f"[STORY-ADAPTATION] Job {job_id} hook check: hook clips={report.hook_clip_count} "
            f"(expected 1), story reaches the hooked moment again={report.hook_payoff}, "
            f"callback to the hook with a change={report.hook_callback}"
        )
    if not report.single_opening_hook or report.opening_hook_misplaced:
        logger.warning(
            f"[STORY-ADAPTATION] Job {job_id} hook check: opening_hook scenes="
            f"{report.opening_hook_count} (max 1), not scene 1={report.opening_hook_misplaced}"
        )
    return report.to_dict()


async def _run_generation_attempts(
    *,
    generate,
    base_prompt: str,
    source_text: str,
    job_id: str,
    share_threshold: float,
    gate_max_attempts: int,
    coverage_retry: bool,
    is_cancelled,
    order_retry: bool = False,
) -> tuple[dict, CoverageReport | None] | None:
    """Generate, regenerating a valid-but-weak result within ONE combined attempt budget.

    Two reasons to regenerate: the reorder/visualize share is under `share_threshold`
    (soft gate; off when <= 0), or, when `coverage_retry`, the scenes leave a stretch of
    the source with no scene at all (#909). The budget is `max(gate_max_attempts, 2)` when
    coverage retry is on and `gate_max_attempts` otherwise, never the sum of both.
    Coverage wins when they conflict: a partial result is regenerated with the gap
    feedback instead of the share feedback, and attempts rank by `coveredRatio` first,
    reorder/visualize share second (a tie on coverage keeps the earlier attempt unless the
    later one has the higher share). With coverage retry off, ranking is by share alone.

    When `order_retry` (#944), scenes after the hook that play out of source order also
    trigger a regeneration, with those scenes named in the feedback. Same budget rule as
    coverage; coverage feedback wins when both fire; ranking becomes coverage, then a
    measurable order (enough scenes placed in the source), then fewer displaced scenes,
    then share.

    Returns (best result, its coverage report), or None if cancelled between attempts.
    """
    budget = max(1, gate_max_attempts)
    if coverage_retry or order_retry:
        budget = max(budget, 2)

    best_result: dict | None = None
    best_share = -1.0
    best_report: CoverageReport | None = None
    best_order: OrderReport | None = None
    best_key: tuple | None = None
    result: dict | None = None

    for attempt in range(1, budget + 1):
        if await is_cancelled():
            return None

        prompt = base_prompt
        if attempt > 1 and best_result is not None:
            if best_report is not None and best_report.status == "partial":
                prompt = base_prompt + build_gap_feedback(best_report)
            elif best_order is not None and best_order.displaced_indexes:
                prompt = base_prompt + build_order_feedback(
                    _displaced_feedback_items(best_result["adaptedScenes"], best_order)
                )
            else:
                prompt = base_prompt + _build_gate_feedback(best_share, share_threshold)

        result = await generate(prompt)
        share = _reorder_visualize_share(result["adaptedScenes"])
        report = None
        if coverage_retry:
            report = _evaluate_coverage(job_id, source_text, result["adaptedScenes"])
            _log_coverage(job_id, report)

        order = _evaluate_order(job_id, source_text, result["adaptedScenes"]) if order_retry else None

        # An attempt whose scenes can't be placed shows no displaced scenes because nothing
        # was measured, not because the order is right; it must not beat a measured one.
        key = (
            report.covered_ratio if report is not None else 0.0,
            order.measurable if order is not None else False,
            -len(order.displaced_indexes) if order is not None else 0,
            share,
        )
        if best_key is None or key > best_key:
            best_share, best_result, best_report, best_order, best_key = share, result, report, order, key

        coverage_partial = report is not None and report.status == "partial"
        order_displaced = order is not None and bool(order.displaced_indexes)
        if not coverage_partial and not order_displaced:
            if share_threshold <= 0:
                break
            if share >= share_threshold:
                logger.info(
                    f"[STORY-ADAPTATION] Job {job_id} gate: share {share * 100:.1f}% "
                    f">= threshold {share_threshold * 100:.1f}%"
                )
                break
            if _gate_attempt_is_maxed_out(result["adaptedScenes"]):
                # Every remaining keep scene has a stated conversionReason — the model has
                # already reviewed narrative validity and won't force further conversions.
                # Accept this attempt as final even though it's below threshold, rather than
                # regenerating again and letting a later, less-justified (higher-share) attempt
                # win purely on the argmax-by-share fallback.
                best_share, best_result, best_report, best_order = share, result, report, order
                logger.info(
                    f"[STORY-ADAPTATION] Job {job_id} gate: share {share * 100:.1f}% "
                    f"< threshold {share_threshold * 100:.1f}%, but all remaining keep scenes are "
                    f"self-certified non-convertible, accepting without further regen"
                )
                break
        if attempt >= budget:
            best = f"best share {best_share * 100:.1f}%"
            if best_report is not None:
                best = (
                    f"best coverage {best_report.covered_ratio * 100:.1f}% "
                    f"({best_report.status}), {best}"
                )
            logger.info(
                f"[STORY-ADAPTATION] Job {job_id} gate: exhausted {budget} attempts, accepting {best}"
            )
            break
        why = "coverage partial" if coverage_partial else (
            f"{len(order.displaced_indexes)} scene(s) out of source order" if order_displaced else
            f"share {share * 100:.1f}% < threshold {share_threshold * 100:.1f}%"
        )
        logger.info(
            f"[STORY-ADAPTATION] Job {job_id} gate: {why}, regenerating (attempt {attempt + 1}/{budget})"
        )

    final = best_result if best_result is not None else result
    if best_report is None:
        # Retry off (or the in-loop check failed): the report is still persisted.
        best_report = _evaluate_coverage(job_id, source_text, final["adaptedScenes"])
        if not coverage_retry:
            _log_coverage(job_id, best_report)
    return final, best_report


async def _continue_part_chain(job_id: str, custom_api_key: str | None) -> None:
    """"Generate all parts": queue the next part once this one has completed.

    Only a completed job continues the run — a failed or cancelled part stops it,
    leaving the remaining parts for the user to start again. A cancel that lands
    while the job is finishing also stops it. Never raises: this part's result is
    already saved, and a chaining failure must not turn it into a failed job.
    """
    try:
        job_queue_service = get_job_queue_service()
        job = await job_queue_service.get_job(job_id)
        if not job or not job.story_adaptation_chain:
            return
        if job.cancellation_requested:
            logger.info(f"[STORY-ADAPTATION] Job {job_id} cancelled at completion — stopping part chain")
            return

        next_job = await job_queue_service.create_chained_story_adaptation_job(job)
        if not next_job:
            return

        from app.workers.tasks import process_story_adaptation_job
        await process_story_adaptation_job.kiq(next_job.id, custom_api_key)
        logger.info(f"[STORY-ADAPTATION] Chained part {next_job.part_index} as job {next_job.id} after {job_id}")
    except Exception as exc:
        logger.warning(f"[STORY-ADAPTATION] Failed to chain next part after job {job_id}: {exc}")


async def process_story_adaptation(
    job_id: str,
    custom_api_key: str | None = None,
    worker_id: str = "worker-1",
) -> dict:
    """
    Adapt a story for short-form animation — the main-adaptation phase only.

    This job covers the part of the pipeline the frontend is actually waiting on
    (RAG/global-context, the main scene/clip generation, deterministic durations
    and shot plan) and completes as soon as that is ready, so the worker sees
    scenes without also waiting on the four post-hoc enrichment passes
    (reasoning, emotion progression, action script, direction). Those run in a
    separately chained `process_story_adaptation_enrichment` job that merges its
    fields onto the same job/Firestore doc once done — see that function's
    docstring. Splitting perceived latency this way changes nothing about what
    gets computed or in what order; it only changes when the UI is unblocked.

    Pipeline:
    1. PENDING -> GENERATING: Call Gemini to restructure story
    2. GENERATING -> COMPLETED: Save result to Firestore, chain enrichment job

    Args:
        job_id: The job ID to process
        custom_api_key: Optional custom API key
        worker_id: ID of the worker processing this job

    Returns:
        dict with status and result information
    """
    job_queue_service = get_job_queue_service()

    logger.info(f"[{worker_id}] ========== Starting story adaptation job {job_id} ==========")
    # #692 probe: proves which gate values THIS worker process actually loaded, so an
    # absent SHOTS_PROBE line means "model emitted no shots", not "flag never applied".
    logger.info(
        "[STORY-ADAPTATION] SHOTS_PROBE gates job=%s clip_splitting_enabled=%s multi_shot_clips_enabled=%s",
        job_id, settings.clip_splitting_enabled, settings.multi_shot_clips_enabled,
    )

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[STORY-ADAPTATION] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)
    # Load source text from S3
    source_text = ""
    s3_download_error: Exception | None = None
    if job.story_adaptation_text_s3_key:
        try:
            from app.services.s3 import download_text_object
            source_text = await download_text_object(job.story_adaptation_text_s3_key)
        except Exception as exc:
            s3_download_error = exc
            logger.error(
                f"[STORY-ADAPTATION] Failed to download source text from S3 "
                f"key={job.story_adaptation_text_s3_key}: {type(exc).__name__}: {exc}"
            )
    if not source_text:
        source_text = job.story_adaptation_text or ""

    if not source_text and s3_download_error is not None:
        # The text exists in S3 but could not be read (e.g. network down) — surface the real
        # cause as retryable instead of masquerading as a bad request.
        message = f"Failed to read source text from S3: {type(s3_download_error).__name__}: {s3_download_error}"
        await job_queue_service.fail_job(job_id, "source_text_unavailable", message, retryable=True)
        return {"job_id": job_id, "status": "failed", "error": message}

    if not source_text:
        await job_queue_service.fail_job(job_id, "invalid_request", "No source text provided", retryable=False)
        return {"job_id": job_id, "status": "failed", "error": "No source text provided"}

    state_machine = JobStateMachine(job_id, job.status)
    state_machine.transition_to(JobStatus.GENERATING)
    await job_queue_service.update_job_status(job_id, JobStatus.GENERATING)

    api_key = _get_api_key(job, custom_api_key)

    async def _run_rag() -> tuple[list[dict], str, bool]:
        """Independent of global-context (genre/tech/theme inference) — both only need
        source_text, so they run concurrently below instead of back-to-back."""
        if job.skip_rag:
            logger.info(f"[STORY-ADAPTATION] RAG skipped (skip_rag=True) for job {job_id}")
            return [], "", True
        try:
            found = await asyncio.to_thread(
                query_examples,
                genre=job.genre_hint or "general",
                source_text=source_text[:600],
                api_key=api_key,
                n_results=5,
                heldout_project_ids=settings.heldout_project_ids,
            )
            logger.info(f"[STORY-ADAPTATION] Retrieved {len(found)} RAG examples for genre={job.genre_hint}")
            return found, _format_rag_context(found), False
        except Exception as exc:
            logger.warning(f"[STORY-ADAPTATION] RAG query failed, proceeding without context: {exc}")
            return [], "", True

    # Global tier foundation (issue #635) — infer + freeze {genre, techLevel, visualTheme}
    # once over the whole story, BEFORE the main per-scene prompt is built, so it can be
    # injected as a hard constraint. Runs alongside the RAG lookup (both read-only over
    # source_text, neither depends on the other's result).
    # #940: runaway-field trims from every LLM call of this job, persisted on the part doc.
    degeneration_records: list[dict] = []
    (examples, rag_context, rag_skipped), global_context = await asyncio.gather(
        _run_rag(),
        _generate_global_context(job_id, job, api_key, source_text, degeneration_records),
    )
    global_constraints_line = _build_global_constraints_line(global_context)

    # Series Video Guide (#702) — the series' frozen directing identity, injected
    # alongside the pass-0 constraints line rather than as a separate prompt slot,
    # so every existing per-scene builder picks it up unchanged. Fail-open: absent
    # guide renders "" and the prompt is byte-identical to today's.
    series_guide = await _load_series_video_guide(job_id, job)
    global_constraints_line += _build_series_guide_constraints_line(series_guide)

    # Character canon (#829) — the frozen per-character facts this series has
    # established, capped to the cast this part's text actually names. Appended
    # immediately after the series guide so all three frozen constraints arrive as
    # one block. Fail-open twice over: an absent canon and an empty selection both
    # render "", leaving the prompt byte-identical to today.
    canon = await _load_character_canon(job_id, job)
    canon_entries = select_canon_for_text(
        canon, source_text, f"[STORY-ADAPTATION] Job {job_id}"
    )
    global_constraints_line += _build_canon_constraints_line(canon_entries)

    # Original quoted lines (#937): the tagged text has lost each speaker's own
    # names and particles, so the model copies dialogue from these. Fail-open.
    # The IdConverter doc is read once: it holds the original text and the glossary the
    # place context (#970) names its locations from.
    id_converter_doc = await load_id_converter_doc(job.project_id, f"[STORY-ADAPTATION] Job {job_id}")
    original_dialogue_lines = await load_original_dialogue_lines(
        job.project_id, source_text, f"[STORY-ADAPTATION] Job {job_id}", id_converter_doc
    )
    place_context = await _build_place_context(job_id, job, source_text, id_converter_doc)
    # #970: text-to-video only, like the context it reads. Gate OFF leaves the prompt and schema
    # untouched.
    place_continuity = (
        settings.story_adaptation_place_continuity_enabled
        and job.project_type not in _IMAGE_TO_VIDEO_PROJECT_TYPES
    )
    common_rules = settings.common_prompt_rules_enabled  # #977: read once; gate-feedback reruns reuse base_prompt
    carried_place_id = (place_context or {}).get("carriedPlaceId")
    carried_place_name = ((place_context or {}).get("placeNames") or {}).get(carried_place_id or "")

    base_prompt = _build_prompt(
        source_text=source_text,
        genre_hint=job.genre_hint or "",
        target_duration=job.target_duration or "5분",
        custom_instruction=job.custom_instruction or "",
        adaptation_mode=job.story_adaptation_mode or "animation",
        rag_context=rag_context,
        global_constraints=global_constraints_line,
        multi_shot_enabled=settings.multi_shot_clips_enabled,
        open_question_fields_enabled=settings.story_adaptation_open_question_fields_enabled,
        clip_split_enabled=settings.clip_splitting_enabled,
        image_to_video=job.project_type in _IMAGE_TO_VIDEO_PROJECT_TYPES,
        original_dialogue_lines=original_dialogue_lines,
        place_continuity_enabled=place_continuity,
        carried_place_id=carried_place_id,
        carried_place_name=carried_place_name,
        common_rules=common_rules,
    )
    adaptation_schema = build_story_adaptation_schema(
        settings.story_adaptation_open_question_fields_enabled,
        place_continuity,
    )

    resolved_provider_id, model = resolve_stage_llm(
        "story_adaptation", settings.story_adaptation_llm_provider,
        settings.story_adaptation_llm_model, getattr(job, "llm_provider", None),
    )

    async def _generate_adaptation(prompt: str) -> dict:
        """Single generate+parse with the existing exception-retry behavior for transient
        errors. Returns the camelCase result dict, or raises on non-retryable / exhausted retries."""
        max_retries = 3
        last_exc: Exception | None = None
        for attempt in range(max_retries):
            attempt_degeneration: list[dict] = []
            try:
                provider = with_effort(get_llm_provider(resolved_provider_id),
                                       stage_effort("story_adaptation", resolved_provider_id, model))
                # max_retries=1: this handler owns the surrounding retry loop.
                raw_data, _u = await _guarded_structured(
                    lambda: provider.generate_structured(
                        model,
                        prompt,
                        adaptation_schema,
                        api_key=api_key,
                        max_output_tokens=resolve_max_output_tokens(model, None),
                        temperature=1.0,
                        thinking_budget=_thinking_budget_for(model),
                        max_retries=1,
                        meta={"stage": "story_adaptation", "prompt_version": ACTIVE_STORY_ADAPTATION_PROMPT.version, "common_rules": common_rules},
                    ),
                    job_id=job_id, job=job, provider_id=resolved_provider_id, model=model,
                    stage="story_adaptation", degeneration=attempt_degeneration,
                )
                await _book_text_credit(job, job_id, resolved_provider_id, model, _u)
                try:
                    await record_prompt_call(
                        job_queue_service, job_id, ACTIVE_STORY_ADAPTATION_PROMPT, model
                    )
                except Exception:
                    logger.warning(f"Failed to record prompt provenance for job {job_id}", exc_info=True)
                result = _to_camel_case_result(raw_data, num_references=len(examples))
                result["outputDegeneration"] = degeneration_records + attempt_degeneration
                result["ragReferences"] = [_example_to_ref(ex) for ex in examples]
                result["ragSkipped"] = rag_skipped
                # Global tier foundation (#635) — frozen pass-0 values, not the main call's
                # own `genre` output. Attached here (not in _to_camel_case_result, which only
                # sees the main call's raw JSON) since global_context is computed upstream.
                # #920: the work's genre, never the main call's per-part guess — an empty
                # genre stays empty (resolves to the `default` direction type) instead of drifting.
                result["genre"] = job.genre_hint or ""
                _stamp_direction_types(result["adaptedScenes"], result["genre"])
                result["techLevel"] = global_context["techLevel"]
                result["visualTheme"] = global_context["visualTheme"]
                return result
            except Exception as exc:
                last_exc = exc
                retryable = classify_exception(exc).retryable
                logger.warning(f"[STORY-ADAPTATION] Attempt {attempt + 1}/{max_retries} failed: {exc}")
                if attempt < max_retries - 1 and retryable:
                    await asyncio.sleep(2 ** attempt)
                    continue
                raise
        # Defensive: loop always returns or raises above.
        raise last_exc if last_exc else RuntimeError("Max retries exceeded")

    async def _cancelled() -> bool:
        refreshed = await job_queue_service.get_job(job_id)
        return bool(refreshed and refreshed.cancellation_requested)

    try:
        async def _generate_or_cancel(prompt: str) -> dict:
            # Stop button: poll the cancel flag while the main call is in flight.
            cancelled, generated = await _run_cancellable(
                _generate_adaptation(prompt), job_queue_service, job_id
            )
            if cancelled:
                raise _AdaptationCancelled()
            return generated

        try:
            outcome = await _run_generation_attempts(
                generate=_generate_or_cancel,
                base_prompt=base_prompt,
                source_text=source_text,
                job_id=job_id,
                share_threshold=settings.story_adaptation_min_reorder_visualize_ratio,
                gate_max_attempts=settings.story_adaptation_gate_max_attempts,
                coverage_retry=_coverage_retry_enabled(
                    settings.story_adaptation_coverage_retry_enabled, job.story_adaptation_mode
                ),
                order_retry=_order_retry_enabled(
                    settings.story_adaptation_order_retry_enabled, job.story_adaptation_mode
                ),
                is_cancelled=_cancelled,
            )
        except _AdaptationCancelled:
            outcome = None
        if outcome is None:
            await job_queue_service.cancel_job(job_id)
            return {"job_id": job_id, "status": "cancelled"}
        result, coverage_report = outcome
        result["coverage"] = coverage_report.to_dict() if coverage_report else None
        result["actionLint"] = _lint_actions(job_id, result["adaptedScenes"])
        # #943: animation only; a trailer orders scenes by impact on purpose.
        result["hookCheck"] = _check_hook(job_id, source_text, result["adaptedScenes"], job.story_adaptation_mode)
        # #970: advisory record of the place this part starts in; None when it could not be built.
        result["placeContext"] = place_context
        if place_continuity:
            _stamp_place_sources(job_id, result["adaptedScenes"], place_context)

        # #937: warn-only check for glossary IDs left in dialogue / internalThought.
        leaking = annotate_glossary_id_leaks(result["adaptedScenes"])
        logger.info(
            "[STORY-ADAPTATION] %s - glossary-ID leaks in dialogue/internalThought: "
            "%d of %d clips",
            job_id, leaking, result.get("totalClipCount", 0),
        )
        # #954: warn-only check for plain names left in the character fields.
        non_id = annotate_non_id_characters(result["adaptedScenes"], source_text)
        logger.info(
            "[STORY-ADAPTATION] %s - non-ID character fields: %d of %d clips",
            job_id, non_id, result.get("totalClipCount", 0),
        )

        # #865: stamp the provider/model that actually produced this result — frozen
        # provenance, not user-editable, not backfilled.
        result["llmProvider"] = resolved_provider_id
        result["llmModel"] = model

        # Deterministic clip-duration assignment (Seedance 5/8/10 grid) + budget
        # rebalancing. Runs after sceneTier is final and before persistence so
        # estimatedDurationSeconds is authoritative downstream. Pure, fail-soft.
        # Moved ahead of the reasoning/emotion/action/direction passes (now in the
        # enrichment job) since it has no dependency on any of them — scenes/durations
        # are already final right out of the main generation call.
        budget_info = apply_clip_durations(result["adaptedScenes"], job.target_duration)

        # #708 (C.6): target_duration is advisory — split clips are pinned and
        # excluded from rebalancing, so a split-heavy episode can finish over
        # budget with no lever left. Record it honestly instead of completing
        # silently; #710 has no runtime data without this.
        result["targetDurationSeconds"] = budget_info["targetDurationSeconds"]
        result["totalDurationSeconds"] = budget_info["totalDurationSeconds"]
        result["budgetOvershoot"] = budget_info["budgetOvershoot"]
        # The frontend parses this as MM:SS (target time for Storyboard), so it is the real
        # clip total, not a model guess.
        total_seconds = budget_info["totalDurationSeconds"]
        result["estimatedTotalDuration"] = f"{total_seconds // 60:02d}:{total_seconds % 60:02d}"
        if not budget_info["converged"]:
            logger.warning(
                "[STORY-ADAPTATION] %s - target_duration budget not converged: "
                "target=%ss total=%ss overshoot=%ss pinned(split/hook)=%ss",
                job_id, budget_info["targetDurationSeconds"], budget_info["totalDurationSeconds"],
                budget_info["budgetOvershoot"], budget_info["pinnedDurationSeconds"],
            )

        # #705 (C.1): persist the shot structure expand_clip_shots would otherwise
        # discard. Built after durations are final and clipIndex is renumbered
        # (both already done above) so shotId/durationSec are authoritative.
        # #808: covers every clip, not only split ones — shotPlan is dense (one
        # entry per scene with clips) regardless of CLIP_SPLITTING_ENABLED.
        result["shotPlan"] = build_shot_plan(result["adaptedScenes"])

        # Safe deterministic repair (#660): snap numeric off-grid clip durations
        # onto the Seedance grid (7->8, 11->10). Moved up alongside the rest of the
        # deterministic duration work — no dependency on the enrichment passes.
        try:
            repaired_records = repair_clip_durations(result["adaptedScenes"])
            if repaired_records:
                logger.info(
                    "[STORY-ADAPTATION] %s - repaired %d off-grid clip duration(s)",
                    job_id, len(repaired_records),
                )
        except Exception:
            logger.warning(f"[STORY-ADAPTATION] {job_id} - clip-duration repair failed", exc_info=True)

        # #806: mint stable scene/clip identities before either write, so the
        # enrichment job (which re-reads this same persisted result) merges its
        # reasoning/emotion/action/direction fields onto the SAME scene/clip
        # identities rather than re-minting a second, divergent set.
        result["adaptedScenes"] = backfill_scene_and_clip_uids(result["adaptedScenes"])
        # #926: callbacks resolve to uids only once uids exist.
        resolve_clip_callbacks(result["adaptedScenes"])
        # #944: computed after uids exist so the report keys scenes by sceneUid (the UI
        # recomputes the flag after a manual move from these positions). Animation only.
        animation = (job.story_adaptation_mode or "animation") == "animation"
        order_report = _evaluate_order(job_id, source_text, result["adaptedScenes"]) if animation else None
        # #951: scenes unlocated in their own part, traced to the split's other parts.
        await _add_out_of_part(job_id, job, result["adaptedScenes"], order_report)
        result["orderLint"] = (
            order_report.to_dict() if order_report is not None and order_report.worth_persisting else None
        )

        # Persist the main-adaptation result now — this is what the frontend is
        # waiting on. qaReport/directionValidation/episodeGoal/emotionCurve are
        # absent at this point (`result.get(...)` below falls back to None/[]),
        # exactly the same present-but-default shape as if the enrichment passes
        # had failed outright, which every consumer already tolerates.
        await _persist_adaptation_result(job_id, job, result)

        state_machine.transition_to(JobStatus.COMPLETED)
        await job_queue_service.update_job_status(job_id, JobStatus.COMPLETED, qa_report=None)
        logger.info(f"[STORY-ADAPTATION] Job {job_id} completed with {len(result['adaptedScenes'])} scenes, {result['totalClipCount']} clips — chaining enrichment")

        # Reasoning/emotion-progression/action-script/direction + QA report/live-eval/
        # Gate 4 continue in the background from here (process_story_adaptation_enrichment)
        # so the worker isn't blocked on four more sequential Gemini calls to see scenes.
        await _chain_story_adaptation_enrichment(job_id)

        # "Generate all parts": the next part starts once this one's script is ready.
        # Chained from here, not the enrichment job, which runs without custom_api_key.
        await _continue_part_chain(job_id, custom_api_key)

        return {"job_id": job_id, "status": "completed", "result": result}

    except Exception as exc:
        classified = classify_exception(exc)
        logger.warning(f"[STORY-ADAPTATION] Job {job_id} failed: {exc}")
        await job_queue_service.fail_job(job_id, classified.code.value, str(exc), retryable=classified.retryable)
        return {"job_id": job_id, "status": "failed", "error": str(exc)}


async def process_story_adaptation_enrichment(job_id: str, custom_api_key: str | None = None) -> dict:
    """Post-hoc enrichment phase — runs after `process_story_adaptation` has already
    completed and persisted a usable result. Adds the four passes that were split
    out to unblock the frontend sooner (see that function's docstring): scene
    reasoning, clip emotion progression, the action-script pass, and direction —
    then the QA report, live eval, and Gate 4 judge that read the finished result.

    Every pass here was already fail-open by design (a failure leaves present-but-
    default fields untouched, never fails the job) — this function extends that
    same guarantee to the whole enrichment phase: the main job is already
    COMPLETED with a usable result by the time this runs, so nothing here is
    allowed to regress it. Any exception is logged and swallowed, not raised.
    """
    job_queue_service = get_job_queue_service()

    job = await job_queue_service.get_job(job_id)
    if not job:
        logger.error(f"[STORY-ADAPTATION-ENRICH] Job {job_id} not found in Firestore")
        return {"job_id": job_id, "status": "error", "error": "Job not found"}

    bind_job_context(job)

    result = dict(job.story_adaptation_result or {})
    scenes = result.get("adaptedScenes")
    if not scenes:
        logger.warning(
            f"[STORY-ADAPTATION-ENRICH] {job_id} - No adaptedScenes on job.story_adaptation_result; "
            f"nothing to enrich (main job may have used persist_result=False)"
        )
        return {"job_id": job_id, "status": "skipped"}

    common_rules = settings.common_prompt_rules_enabled  # #977: read once for the whole phase

    # #940: continues the list the main phase persisted so one field holds the whole job.
    degeneration_records: list[dict] = list(result.get("outputDegeneration") or [])
    result["outputDegeneration"] = degeneration_records

    try:
        api_key = _get_api_key(job, custom_api_key)

        # Pass 1 (Reasoning) — spec docs/story-reasoning-schema-spec.md §5. Runs against the
        # final scenes so reasoning stays index-aligned with what's persisted. Fail-open:
        # never blocks or fails the adaptation.
        await _generate_scene_reasoning(job_id, job, api_key, scenes, degeneration_records, common_rules)

        # RS-3 (spec §4) — feed the reasoning into directionGoal selection as a stronger prior
        # than the cold classification. No-op on scenes without reasoning (fail open, no
        # regression for old docs / failed reasoning passes).
        _apply_reasoning_direction_prior(scenes)

        # RS-4 (spec §5 Pass 2) — clip authoring honors importance/emotionalArc. Deterministic
        # seeding/suppression first, then the fail-open emotional-progression revision pass.
        for scene in scenes:
            _seed_focus_character(scene)
            _suppress_ignored_hints(scene)
        await _generate_clip_emotion_progression(job_id, job, api_key, scenes, degeneration_records)

        # Pass A (issue #584) — weave each scene's ordered clips into a continuous action-line
        # prose script written onto the scene as `actionScript` — and Pass B (direction,
        # issue #653/SAS-2) — directorial intent + clip visual/atmosphere/sound — run
        # concurrently; they are independent. Both fail-open; B leaves SAS-1's
        # present-but-default values untouched on failure.
        await _generate_action_script_and_direction(
            job_id, job, api_key, result["adaptedScenes"], result, degeneration_records, common_rules
        )

        # Run direction-grammar validation on the final coerced scenes.
        # DG_UNKNOWN_PATTERN and DG_GOAL_PATTERN_MISMATCH won't fire here because
        # _parse_adapted_story already coerces those fields — no double-correction.
        # HARD messages (e.g. DG_TRIPLE_SAME_GOAL) are advisory; they do not fail the job.
        dg_result = validate_direction_sequence(scenes)
        result["directionValidation"] = [
            {
                "ruleId": m.rule_id,
                "severity": m.severity.value,
                "message": m.message,
                "sceneIndex": m.scene_index,
            }
            for m in dg_result.messages
        ]
        severity_counts = {
            s.value: len(msgs)
            for s, msgs in dg_result.by_severity().items()
            if msgs
        }
        if severity_counts:
            log_fn = logger.warning if not dg_result.is_valid else logger.info
            log_fn(
                f"[STORY-ADAPTATION-ENRICH] Job {job_id} direction-grammar validation: {severity_counts}"
            )
        else:
            logger.info(
                f"[STORY-ADAPTATION-ENRICH] Job {job_id} direction-grammar validation: clean"
            )

        _log_adaptation_action_distribution(job_id, scenes)

        # Deterministic rule-check QA harness (#660): non-blocking,
        # observability-only. Any exception here is caught, logged, and
        # results in qa_report=None — it must never fail or gate the job.
        # `repaired=[]` — the duration repair itself already ran in the main
        # adaptation phase, before this job ever saw the scenes.
        qa_report = None
        try:
            qa_report = build_story_adaptation_qa_report(job_id, scenes, repaired=[])
            qa_items = qa_report.get("items", [])
            failed_items = [i["item"] for i in qa_items if i.get("status") == "fail"]
            # Warns are logged separately because they do not move `overall_pass`
            # (#830): a warn-only evaluator that nothing surfaces is dead weight, and
            # this line is the only place a Stage 05 rubric result is observable.
            warned_items = [i["item"] for i in qa_items if i.get("status") == "warn"]
            logger.info(
                "[STORY-ADAPTATION-ENRICH] %s - QA harness: overall_pass=%s failed_items=%s warned_items=%s",
                job_id, qa_report.get("overall_pass"), failed_items, warned_items,
            )

            # Targeted per-unit reroll (#664). No-op while REROLL_RULES is empty
            # (measure-first): select_reroll_targets returns [] so nothing is
            # re-called. When a rule is opted in, build the per-scene reroll
            # callbacks and drive run_targeted_reroll here, then rebuild
            # qa_report so any exhausted unit stays surfaced.
            reroll_targets = select_reroll_targets(qa_items, REROLL_RULES)
            if reroll_targets:
                logger.info(
                    "[STORY-ADAPTATION-ENRICH] %s - %d QA rule(s) opted into reroll: %s",
                    job_id, len(reroll_targets),
                    [t.rule_item for t in reroll_targets],
                )
        except Exception:
            logger.warning(f"[STORY-ADAPTATION-ENRICH] {job_id} - QA harness failed to build report", exc_info=True)
            qa_report = None
        result["qaReport"] = qa_report
        result["adaptedScenes"] = scenes

        await _persist_adaptation_result(job_id, job, result)
        await job_queue_service.update_job(job_id, qa_report=qa_report)
        logger.info(f"[STORY-ADAPTATION-ENRICH] Job {job_id} enrichment complete")

        try:
            from app.config import get_settings as _get_settings
            if _get_settings().live_eval_enabled:
                from app.workers.tasks import run_live_eval_job
                await run_live_eval_job.kiq(job_id, job.type.value, result)
                logger.info(f"[STORY-ADAPTATION-ENRICH] Dispatched live eval task for job {job_id}")
        except Exception as _eval_exc:
            logger.warning(f"[STORY-ADAPTATION-ENRICH] Failed to dispatch live eval task for job {job_id}: {_eval_exc}")

        # Gate 4 (#677 B5b) — warn-only dual-model story-break judge. Dispatched only
        # for jobs that actually persisted an adaptation: the judge reads the per-part
        # doc, so a persist_result=False comparison run has nothing of its own to judge.
        try:
            if (
                settings.judge_gate4_enabled
                and getattr(job, "persist_result", True)
                and should_sample(job_id, settings.judge_gate4_sample_rate)
            ):
                from app.workers.tasks import run_gate4_judge_job
                await run_gate4_judge_job.kiq(job_id)
                logger.info(f"[STORY-ADAPTATION-ENRICH] Dispatched Gate 4 judge for job {job_id}")
        except Exception as _judge_exc:
            logger.warning(f"[STORY-ADAPTATION-ENRICH] Failed to dispatch Gate 4 judge for job {job_id}: {_judge_exc}")

        return {"job_id": job_id, "status": "enriched", "result": result}

    except Exception as exc:
        # Fail-open at the phase level too: the main job is already COMPLETED and
        # usable, so an enrichment-phase exception is logged, never surfaced as a
        # job failure.
        logger.exception(f"[STORY-ADAPTATION-ENRICH] Job {job_id} enrichment failed, main result stands as-is: {exc}")
        return {"job_id": job_id, "status": "error", "error": str(exc)}
