"""Per-job LLM provider override for Story Adaptation and Storyboard.

Lets a job's submit request pick openai/anthropic instead of the deploy-wide
``*_LLM_PROVIDER`` env default (see #585 / app.config.Settings). The model is
NOT user-choosable: the deploy-configured model string is provider-specific
(a Gemini model name isn't valid on openai/anthropic), so switching provider
also swaps in a fixed preset model for that stage, looked up here.
"""

SUPPORTED_LLM_PROVIDERS: frozenset[str] = frozenset({"gemini", "openai", "anthropic"})

# stage -> provider -> preset model. Only stages with a per-job override need an entry.
_STAGE_PROVIDER_MODELS: dict[str, dict[str, str]] = {
    "story_adaptation": {
        "gemini": "gemini-3.8-flash",
        "openai": "gpt-5.6-terra",
        "anthropic": "claude-sonnet-5-5",
    },
    "story_adaptation_reasoning": {
        "gemini": "gemini-3.5-flash-lite",
        "openai": "gpt-5.6-luna",
        "anthropic": "claude-haiku-5-5",
    },
    "storyboard": {
        "gemini": "gemini-3.8-flash",
        "openai": "gpt-5.6-terra",
        "anthropic": "claude-sonnet-5-5",
    },
    "storyboard_derive": {
        "gemini": "gemini-3.5-flash-lite",
        "openai": "gpt-5.6-luna",
        "anthropic": "claude-haiku-5-5",
    },
}


def resolve_stage_llm(
    stage: str,
    default_provider: str,
    default_model: str,
    override_provider: str | None,
) -> tuple[str, str]:
    """Resolve ``(provider_id, model)`` for one LLM call in ``stage``.

    No override, or an override matching the deploy default: the env-configured
    provider/model pass through unchanged. A different override: switch provider
    and swap in that provider's preset model for the stage.
    """
    if not override_provider or override_provider == default_provider:
        return default_provider, default_model
    if override_provider not in SUPPORTED_LLM_PROVIDERS:
        raise ValueError(f"Unsupported llm_provider override: {override_provider!r}")
    preset_model = _STAGE_PROVIDER_MODELS.get(stage, {}).get(override_provider)
    if not preset_model:
        raise ValueError(f"No preset model for stage={stage!r} provider={override_provider!r}")
    return override_provider, preset_model


# Provider-enforced output-token ceilings for the preset models above. Gemini models
# are absent on purpose: the approved ones (gemini-3.8-flash, gemini-3.5-flash-lite)
# accept 65,536 output tokens, the most any of these stages requests, so they pass
# through untouched.
_MODEL_MAX_OUTPUT_TOKENS: dict[str, int] = {
    "gpt-4.1": 32768,
    "gpt-4.1-mini": 32768,
    # Published ceilings (developers.openai.com model pages): both 5.6 tiers are
    # 1,050,000 context / 128,000 max output, so the 65536 request passes through.
    "gpt-5.6-terra": 128000,
    "gpt-5.6-luna": 128000,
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
