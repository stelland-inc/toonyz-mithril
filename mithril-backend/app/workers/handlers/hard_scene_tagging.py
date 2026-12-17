"""Hard-scene tagging (#971): warn-only risk codes on each clip's post-DA video prompt.

Runs as its own task after a Direction Analysis job completes (see `run_hard_scene_tagging_job`).
Orchestration only: the text assembly, validation and grading live in `app/core/hard_scene.py`, the
prompt in `app/prompts/hard_scene.py`. Nothing here can change a prompt, block a submit or move the
parent job's status; every failure becomes a withheld text, never a lower level.

Logs carry codes and counts only, never prompt text or quotes (N8).
"""
from __future__ import annotations

import logging
import time
from collections import Counter
from datetime import datetime, timezone

from app.config import get_settings
from app.core.errors import ContentPolicyBlockedError
from app.core.hard_scene import (
    BLOCKED,
    CALL_FAILED,
    INVALID_RESPONSE,
    TextAssessment,
    HardSceneAssessment,
    Validated,
    effective_texts,
    grade,
    parse_response,
    validate,
)
from app.prompts.hard_scene import ACTIVE_HARD_SCENE_TAGGING_PROMPT, RESPONSE_SCHEMA, build_prompt

logger = logging.getLogger(__name__)

GATE = "hard_scene_tagging"
BLOCK_HINTS = ("safety", "blocked", "prohibited", "content policy")


def _withheld_reason_for(exc: Exception) -> str:
    """A refusal is `blocked`; every other failure is `call_failed` (R4)."""
    if isinstance(exc, ContentPolicyBlockedError) or any(h in str(exc).lower() for h in BLOCK_HINTS):
        return BLOCKED
    return CALL_FAILED


def _disabled_codes(csv: str) -> set[str]:
    return {c.strip() for c in csv.split(",") if c.strip()}


def _drop_disabled(validated: Validated, disabled: set[str]) -> Validated:
    if not validated.ok or not disabled:
        return validated
    return Validated(
        ok=True,
        codes=[c for c in validated.codes if c not in disabled],
        evidence=[e for e in validated.evidence if e.code not in disabled],
    )


async def _tag_batch(
    batch: list[tuple[str, str]], api_key: str, disabled: set[str],
) -> dict[str, TextAssessment]:
    """Tag `(clip_key, text)` pairs in one call. A failed call withholds every text in it."""
    from app.core.llm_stage_selection import with_effort
    from app.core.model_routing import route_for_call
    from app.providers.llm.registry import get_llm_provider

    settings = get_settings()
    prompt = build_prompt([{"clip_key": key, "prompt": text} for key, text in batch])
    started = time.monotonic()
    try:
        # 12-17: task scene_tagging (an explicit HARD_SCENE_LLM_* still wins).
        route = route_for_call("scene_tagging", settings.hard_scene_llm_provider, settings.hard_scene_llm_model,
                               legacy=("hard_scene_llm_provider", "hard_scene_llm_model"))
        raw, _usage = await with_effort(get_llm_provider(route.provider), route.reasoning_effort).generate_structured(
            route.model, prompt, RESPONSE_SCHEMA, api_key=api_key, temperature=0.0,
            meta={"stage": "hard_scene_tagging", "prompt_version": ACTIVE_HARD_SCENE_TAGGING_PROMPT.version},
        )
    except Exception as exc:  # noqa: BLE001 - every failure is a withheld reason, never a crash
        reason = _withheld_reason_for(exc)
        logger.warning("[HARD-SCENE] batch of %d withheld: %s (%s)", len(batch), reason, type(exc).__name__)
        return {key: TextAssessment.withheld(reason) for key, _ in batch}
    logger.info("[HARD-SCENE] batch of %d tagged in %.1fs", len(batch), time.monotonic() - started)

    parsed = parse_response(raw, [key for key, _ in batch])
    out: dict[str, TextAssessment] = {}
    for key, text in batch:
        entry = parsed.get(key)
        if entry is None:
            out[key] = TextAssessment.withheld(INVALID_RESPONSE)
            continue
        validated = _drop_disabled(validate(entry, text), disabled)
        graded = grade(validated.codes, get_settings().hard_scene_policy_version) if validated.ok else grade([])
        out[key] = TextAssessment.from_result(validated, graded)
    return out


def _assessment_doc(by_text: dict[str, TextAssessment], assessed_at: str, job_id: str) -> dict:
    """The stored `directionAnalysis.hardScene` value. Raises ValueError over the N7 size cap."""
    settings = get_settings()
    return HardSceneAssessment(
        policy_version=settings.hard_scene_policy_version,
        prompt_version=ACTIVE_HARD_SCENE_TAGGING_PROMPT.version,
        model=_tagging_model(settings),
        assessed_at=assessed_at,
        da_job_id=job_id,
        by_text=by_text,
    ).to_doc()


async def run_hard_scene_tagging(job_id: str) -> dict:
    """Tag every clip of a completed Direction Analysis job and store `directionAnalysis.hardScene`.

    Returns counts. Raises only on setup failures (unknown job); the task wrapper swallows those.
    """
    from app.services.firestore import get_job_queue_service, get_storyboard_service

    settings = get_settings()
    if not settings.hard_scene_tagging_enabled:
        return {"job_id": job_id, "status": "disabled"}

    job_queue_service = get_job_queue_service()
    job = await job_queue_service.get_job(job_id)
    if job is None:
        return {"job_id": job_id, "status": "job_not_found"}

    storyboard = get_storyboard_service()
    part_index = job.part_index
    clips = await storyboard.get_all_clips(job.project_id, part_index)
    if not clips and part_index is not None:
        clips = await storyboard.get_all_clips(job.project_id)

    # One item per distinct effective text across the whole job: identical texts share a call slot.
    text_by_hash: dict[str, str] = {}
    clip_hashes: list[tuple[dict, list[str]]] = []
    for clip in clips:
        da = clip.get("directionAnalysis")
        if not isinstance(da, dict) or not da:
            continue
        texts = effective_texts(da)
        if not texts:
            continue
        text_by_hash.update(texts)
        clip_hashes.append((clip, list(texts)))

    keys = {digest: f"t{i}" for i, digest in enumerate(text_by_hash)}
    pending = [(keys[digest], text_by_hash[digest]) for digest in text_by_hash]
    api_key = settings.gemini_api_key or ""
    disabled = _disabled_codes(settings.hard_scene_disabled_codes_csv)
    size = max(1, settings.hard_scene_max_clips_per_call)

    assessed_by_key: dict[str, TextAssessment] = {}
    for start in range(0, len(pending), size):
        assessed_by_key.update(await _tag_batch(pending[start:start + size], api_key, disabled))

    assessed_at = datetime.now(tz=timezone.utc).isoformat()
    outcomes: Counter = Counter()
    states: Counter = Counter()
    for clip, hashes in clip_hashes:
        by_text = {h: assessed_by_key[keys[h]] for h in hashes}
        try:
            doc = _assessment_doc(by_text, assessed_at, job_id)
        except ValueError:
            # Over the N7 size cap (long quotes or review reasons): the clip still gets a state,
            # withheld, rather than none, and the other clips are written as usual.
            logger.warning("[HARD-SCENE] %s clip %s-%s over the size cap; withheld",
                           job_id, clip["__scene_index"], clip["__clip_index"])
            by_text = {h: TextAssessment.withheld(INVALID_RESPONSE) for h in hashes}
            doc = _assessment_doc(by_text, assessed_at, job_id)
        try:
            outcome = await storyboard.update_clip_hard_scene(
                job.project_id, clip["__scene_index"], clip["__clip_index"], doc, part_index=part_index,
            )
        except Exception as exc:  # noqa: BLE001 - one clip's write must not stop the rest
            logger.warning("[HARD-SCENE] %s write failed for clip %s-%s: %s",
                           job_id, clip["__scene_index"], clip["__clip_index"], type(exc).__name__)
            outcome = "error"
        outcomes[outcome] += 1
        if outcome == "written":
            for assessment in by_text.values():
                states[assessment.withheld_reason or f"level{assessment.level}"] += 1

    summary = {
        "gate": GATE,
        "sampled": True,
        "verdict": None,
        "reason": None,
        "model": _tagging_model(settings),
        "details": {
            "clips": len(clip_hashes),
            "texts": len(pending),
            "writes": dict(outcomes),
            "states": dict(states),
            "policyVersion": settings.hard_scene_policy_version,
            "promptVersion": ACTIVE_HARD_SCENE_TAGGING_PROMPT.version,
        },
        "evaluated_at": assessed_at,
    }
    try:
        await job_queue_service.write_judge_verdict(job_id, GATE, summary)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[HARD-SCENE] %s summary write failed: %s", job_id, type(exc).__name__)
    logger.info("[HARD-SCENE] %s clips=%d texts=%d writes=%s states=%s",
                job_id, len(clip_hashes), len(pending), dict(outcomes), dict(states))
    return {"job_id": job_id, "status": "tagged", "clips": len(clip_hashes), "writes": dict(outcomes)}


def _tagging_model(settings) -> str:
    """12-17: the model the tagging calls run on (task scene_tagging), recorded with the assessment."""
    from app.core.model_routing import route_for_call

    return route_for_call("scene_tagging", settings.hard_scene_llm_provider, settings.hard_scene_llm_model,
                          legacy=("hard_scene_llm_provider", "hard_scene_llm_model")).model
