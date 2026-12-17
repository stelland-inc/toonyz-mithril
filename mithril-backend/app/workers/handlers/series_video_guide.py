"""Series Video Guide generation (issue #702, spec Part A).

Deliberately NOT `series_video_guide_generation.py` and NOT a Taskiq task —
spec A.6 is explicit this is "a function, not a job type": one Gemini call
over a sample, run inline the same way pass-0
(`story_adaptation_generation._generate_global_context`) runs inline.

Two call sites share `generate_series_video_guide`:
- the StorySplitter handler chains it in-process right after the parts are
  built (`app.workers.handlers.story_splitter_generation`)
- the synchronous regeneration route (`app.api.routes.series_video_guide`)
"""

import logging
from types import SimpleNamespace
from typing import Any

from app.config import get_settings
from app.core.series_video_guide import normalize_guide_output
from app.core.series_video_guide import build_glossary_summary, sample_episode_slices
from app.prompts.series_video_guide import (
    ACTIVE_SERIES_VIDEO_GUIDE_PROMPT,
    SERIES_VIDEO_GUIDE_SCHEMA,
)
from app.core.llm_stage_selection import with_effort
from app.core.model_routing import route_for_call
from app.providers.llm import get_llm_provider
from app.services import cost_ledger
from app.services.credits import get_credits_service, get_text_cost_from_usage

logger = logging.getLogger(__name__)
settings = get_settings()


def _llm(task: str, provider_attr: str, model_attr: str) -> tuple[Any, str]:
    """12-17: ``(provider, model)`` of a ``task`` call (``app.core.model_routing``). An explicit legacy setting
    (``provider_attr``/``model_attr`` set to a non-default value) still wins, and ``AI_DEFAULT_PROVIDER=gemini`` keeps
    today's call exactly; on OpenAI the provider carries the task's reasoning effort."""
    route = _route(task, provider_attr, model_attr)
    return with_effort(get_llm_provider(route.provider), route.reasoning_effort), route.model


def _route(task: str, provider_attr: str, model_attr: str) -> Any:
    """12-17: the route ``_llm`` calls on, for what is booked and recorded: the provider and model that answered."""
    return route_for_call(task, getattr(settings, provider_attr), getattr(settings, model_attr),
                          legacy=(provider_attr, model_attr))


async def load_series_video_guide(series_id: str | None, log_prefix: str) -> dict | None:
    """The frozen guide for `series_id`, or None (#703 Part 1 consumption).

    **Fail-open**, and the single place that decides so: returns None when the
    gate is off, the job carries no `series_id`, no guide has been generated
    yet, or the read errors. Every injection site renders "" from a None guide,
    so the prompt is byte-identical to what it is today.

    One Firestore read of an already-frozen document — no model call.
    """
    if not settings.series_video_guide_enabled or not series_id:
        return None
    try:
        from app.services.firestore import get_series_video_guide_service

        guide = await get_series_video_guide_service().get(series_id)
    except Exception:
        logger.warning(
            "%s failed to load series video guide for series %s; proceeding without it",
            log_prefix, series_id, exc_info=True,
        )
        return None
    if guide:
        logger.info(
            "%s applying series video guide (series=%s, version=%s)",
            log_prefix, series_id, guide.get("version"),
        )
    return guide


async def generate_series_video_guide(
    *,
    user_id: str,
    project_id: str,
    series_id: str,
    parts: list,
    glossary: list[dict],
    genre_hint: str | None,
    api_key: str | None = None,
    job_id: str | None = None,
) -> dict:
    """One Gemini call -> normalized Series Video Guide dict (no `seriesId`/
    `version` — the caller stamps those on save, since the route bumps
    `version` and the chain call always writes `version=1`).

    Provider/model follow the pass-0 convention (A.6): reuses
    `story_adaptation_llm_provider` / `story_adaptation_reasoning_llm_model`
    rather than adding a new `SERIES_VIDEO_GUIDE_LLM_PROVIDER/_MODEL` pair.

    Raises on failure — callers are responsible for the fail-open try/except
    (the chain call must never fail the StorySplitter job; the regeneration
    route surfaces the error to the caller instead).
    """
    resolved_api_key = api_key or settings.gemini_api_key
    if not resolved_api_key:
        raise ValueError("No Gemini API key configured for series video guide generation")

    glossary_summary = build_glossary_summary(glossary)
    episode_samples = sample_episode_slices(parts)

    provider, model = _llm("series_guide", "story_adaptation_llm_provider", "story_adaptation_reasoning_llm_model")
    prompt = ACTIVE_SERIES_VIDEO_GUIDE_PROMPT.render(
        glossary_summary=glossary_summary, episode_samples=episode_samples, genre_hint=genre_hint,
    )

    raw_data, usage = await provider.generate_structured(
        model,
        prompt,
        SERIES_VIDEO_GUIDE_SCHEMA,
        api_key=resolved_api_key,
        temperature=0.3,
        max_retries=1,
        meta={"stage": "series_video_guide", "prompt_version": ACTIVE_SERIES_VIDEO_GUIDE_PROMPT.version},
    )

    try:
        route = _route("series_guide", "story_adaptation_llm_provider", "story_adaptation_reasoning_llm_model")
        # No job document here: a stand-in with the booking's own ids (CostContext.from_job reads attributes).
        job_ref = SimpleNamespace(id=job_id or "", user_id=user_id, project_id=project_id, type="series_video_guide")
        await get_credits_service().record_credit(
            user_id=user_id, project_id=project_id, job_id=job_id or "",
            job_type="series_video_guide", provider_id=f"{route.provider}_text",
            cost_usd=get_text_cost_from_usage(model, usage),
            ledger=cost_ledger.job_text_record(job_ref, provider=route.provider, model=model, usage=usage,
                                               task="series_video_guide"),
        )
    except Exception:
        logger.warning(
            "[SERIES-VIDEO-GUIDE] Failed to record credit for series %s", series_id,
            exc_info=True,
        )

    return normalize_guide_output(raw_data, fallback_genre=genre_hint or "general")
