"""Per-job LLM provider override for Story Adaptation and Storyboard, on top of model routing.

Lets a job's submit request pick openai/anthropic instead of the deploy-wide
``*_LLM_PROVIDER`` env default (see #585 / app.config.Settings). The model is
NOT user-choosable: the deploy-configured model string is provider-specific
(a Gemini model name isn't valid on openai/anthropic), so switching provider
also swaps in a fixed model for that stage, looked up here.

12-17 (OpenAI migration, ``app.core.model_routing``): each stage is a routed task. With no per-job choice, a stage
that would run on the Gemini default goes where its task routes (OpenAI under ``AI_DEFAULT_PROVIDER=auto`` with a
key); an explicit ``*_LLM_PROVIDER``/``*_LLM_MODEL`` still wins. A per-job "openai" gets the task's owner model
(``<TASK>_MODEL`` when set); a per-job "anthropic" its preset below; a per-job "gemini" the deploy's Gemini model.
"""

from typing import Any

from app.core.model_routing import Route, route_for_call, route_on

SUPPORTED_LLM_PROVIDERS: frozenset[str] = frozenset({"gemini", "openai", "anthropic"})

# stage -> (routed task, the legacy settings that pin it). Only stages with a per-job override need an entry.
STAGE_TASKS: dict[str, tuple[str, tuple[str, str]]] = {
    "story_adaptation": ("story_adaptation", ("story_adaptation_llm_provider", "story_adaptation_llm_model")),
    "story_adaptation_reasoning": (
        "narrative_analysis", ("story_adaptation_llm_provider", "story_adaptation_reasoning_llm_model")),
    "storyboard": ("storyboard_writing", ("storyboard_llm_provider", "storyboard_llm_model")),
    "storyboard_derive": ("storyboard_writing", ("storyboard_derive_llm_provider", "storyboard_derive_llm_model")),
}

# stage -> provider -> preset model for a per-job choice of a provider the stage's route does not use. OpenAI's
# column is the owner's mapping (gpt-6.2-sol for story and storyboard writing); it only applies when routing is off
# the table (a stage not in ``STAGE_TASKS``), since a routed stage takes its task's own OpenAI model.
_STAGE_PROVIDER_MODELS: dict[str, dict[str, str]] = {
    "story_adaptation": {
        "gemini": "gemini-3.8-flash",
        "openai": "gpt-6.2-sol",
        "anthropic": "claude-sonnet-5-5",
    },
    "story_adaptation_reasoning": {
        "gemini": "gemini-3.5-flash-lite",
        "openai": "gpt-6.2-sol",
        "anthropic": "claude-haiku-5-5",
    },
    "storyboard": {
        "gemini": "gemini-3.8-flash",
        "openai": "gpt-6.2-sol",
        "anthropic": "claude-sonnet-5-5",
    },
    "storyboard_derive": {
        "gemini": "gemini-3.5-flash-lite",
        "openai": "gpt-6.2-sol",
        "anthropic": "claude-haiku-5-5",
    },
}


def resolve_stage_route(
    stage: str,
    default_provider: str,
    default_model: str,
    override_provider: str | None,
) -> Route:
    """The route (provider, model, reasoning effort) of one LLM call in ``stage``.

    No override (or one naming the provider the stage resolves to): the routed default. A different override: that
    provider, with the stage's model for it.
    """
    entry = STAGE_TASKS.get(stage)
    if entry is None:
        base = Route(stage, default_provider, default_model, None, None)
    else:
        task, legacy = entry
        base = route_for_call(task, default_provider, default_model, legacy=legacy)
    if not override_provider or override_provider == base.provider:
        return base
    if override_provider not in SUPPORTED_LLM_PROVIDERS:
        raise ValueError(f"Unsupported llm_provider override: {override_provider!r}")
    if override_provider == default_provider:
        # e.g. "gemini" on a job while the stage routes to OpenAI: the deploy's own Gemini model, as before routing
        return Route(base.task, default_provider, default_model, None, None)
    if override_provider == "openai" and entry is not None:
        return route_on(entry[0], "openai", legacy=entry[1])  # the stage's own pins, never another stage's
    preset_model = _STAGE_PROVIDER_MODELS.get(stage, {}).get(override_provider)
    if not preset_model:
        raise ValueError(f"No preset model for stage={stage!r} provider={override_provider!r}")
    return Route(base.task, override_provider, preset_model, None, None)


def resolve_stage_llm(
    stage: str,
    default_provider: str,
    default_model: str,
    override_provider: str | None,
) -> tuple[str, str]:
    """Resolve ``(provider_id, model)`` for one LLM call in ``stage`` (``resolve_stage_route`` without the effort).

    No override, or an override matching the resolved provider: the routed default (with
    ``AI_DEFAULT_PROVIDER=gemini``, the env-configured provider/model unchanged). A different override: switch
    provider and swap in that provider's model for the stage.
    """
    route = resolve_stage_route(stage, default_provider, default_model, override_provider)
    return route.provider, route.model


class _WithEffort:
    """An LLM provider whose every call carries a fixed ``reasoning_effort`` (unless the call names its own)."""

    def __init__(self, inner: Any, reasoning_effort: str) -> None:
        self._inner = inner
        self._effort = reasoning_effort

    @property
    def id(self) -> str:
        return self._inner.id

    async def generate_structured(self, *args: Any, **kwargs: Any) -> Any:
        kwargs.setdefault("reasoning_effort", self._effort)
        return await self._inner.generate_structured(*args, **kwargs)

    async def generate_text(self, *args: Any, **kwargs: Any) -> Any:
        kwargs.setdefault("reasoning_effort", self._effort)
        return await self._inner.generate_text(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def with_effort(provider: Any, reasoning_effort: str | None) -> Any:
    """``provider`` whose calls carry ``reasoning_effort``; ``provider`` itself when there is none (Gemini, Anthropic,
    a model without the setting), so a call site's provider and a test's stand-in stay exactly as they were."""
    if reasoning_effort is None:
        return provider
    return _WithEffort(provider, reasoning_effort)


# Provider-enforced output-token ceilings for the preset models above. Gemini models
# are absent on purpose: the approved ones (gemini-3.8-flash, gemini-3.5-flash-lite)
# accept 65,536 output tokens, the most any of these stages requests, so they pass
# through untouched.
_MODEL_MAX_OUTPUT_TOKENS: dict[str, int] = {
    # The owner's models (OPENAI_MODELS.md: 1,050,000 context, 128,000 max output).
    "gpt-6.2-sol": 128000,
    "gpt-6.3-astra": 128000,
    "gpt-6.1-terra": 128000,
    "gpt-4.1": 32768,
    "gpt-4.1-mini": 32768,
    # Published ceilings (developers.openai.com model pages): both 5.6 tiers are
    # 1,050,000 context / 128,000 max output, so the 65536 request passes through.
    "gpt-5.6-terra": 128000,
    "gpt-5.6-luna": 128000,
    "claude-opus-5-5": 128000,
    "claude-sonnet-5-5": 128000,
    "claude-haiku-5-5": 128000,
}


def resolve_max_output_tokens(model: str, requested: int | None) -> int | None:
    """Clamp an output-token ceiling to what ``model`` actually accepts.

    The storyboard stages ask for 65536, which is fine on Gemini but a 400 on
    ``gpt-4.1`` (32768). When the caller asks for
    nothing, the model's own ceiling is returned instead of None so Anthropic —
    which requires ``max_tokens`` — doesn't fall back to its small internal
    default and truncate a long structured response mid-JSON. Models not listed
    (every Gemini model) pass ``requested`` through unchanged, None included.
    """
    cap = _MODEL_MAX_OUTPUT_TOKENS.get(model)
    if cap is None:
        return requested
    if requested is None:
        return cap
    return min(requested, cap)


def stage_effort(stage: str, provider: str, model: str) -> str | None:
    """The reasoning effort of one ``stage`` call that ``resolve_stage_llm`` resolved to ``(provider, model)``."""
    entry = STAGE_TASKS.get(stage)
    if entry is None:
        return None
    from app.core.model_routing import effort_for

    return effort_for(entry[0], provider, model)
