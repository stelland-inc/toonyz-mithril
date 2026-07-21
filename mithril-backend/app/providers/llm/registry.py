"""Registry for text LLM providers.

Mirrors ``app/providers/registry.py``. Gemini is registered at import time;
non-Gemini providers register here as they are added.
"""

from app.providers.llm.anthropic import AnthropicLLMProvider
from app.providers.llm.base import LLMProvider
from app.providers.llm.gemini import GeminiLLMProvider
from app.providers.llm.openai import OpenAILLMProvider

_llm_providers: dict[str, LLMProvider] = {}


def register_llm_provider(provider: LLMProvider) -> None:
    """Register an LLM provider in the registry."""
    _llm_providers[provider.id] = provider


def get_llm_provider(provider_id: str) -> LLMProvider:
    """Get an LLM provider by ID, raising if unknown."""
    provider = _llm_providers.get(provider_id)
    if provider is None:
        raise ValueError(
            f"Unknown LLM provider: {provider_id!r}. "
            f"Registered: {sorted(_llm_providers)}"
        )
    return provider


def list_llm_provider_ids() -> list[str]:
    """Get list of all registered LLM provider IDs."""
    return list(_llm_providers.keys())


# Register built-in providers at import time.
register_llm_provider(GeminiLLMProvider())
register_llm_provider(OpenAILLMProvider())
register_llm_provider(AnthropicLLMProvider())
