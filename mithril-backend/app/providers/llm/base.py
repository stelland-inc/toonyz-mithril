"""Abstract base class and shared types for text LLM providers.

Mirrors the video provider pattern in ``app/providers/base.py`` but for
structured-JSON text generation used by Story Adaptation, Storyboard,
StorySplitter, DirectionAnalysis and IdConverter.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class Usage:
    """Provider-agnostic token usage, fed to credits / cost calculation.

    ``thinking_tokens`` holds Gemini thoughts, which are billed at the output rate but are
    not part of ``output_tokens``. Anthropic and OpenAI already count thinking/reasoning in
    their output tokens, so it stays 0 for them.
    """

    input_tokens: int
    output_tokens: int
    total_tokens: int
    thinking_tokens: int = 0
    # 12-17 (cost ledger contract): the provider's own breakdown, when it reports one. ``cached_input_tokens`` and
    # ``input_image_tokens`` are parts of ``input_tokens``; ``reasoning_tokens`` is part of ``output_tokens`` (OpenAI,
    # Anthropic) — unlike Gemini's ``thinking_tokens``, which are billed on top. ``provider``/``model`` name what
    # actually answered; ``request_id`` is the provider's id for the call, for reconciliation with its bill.
    cached_input_tokens: int = 0
    reasoning_tokens: int = 0
    input_image_tokens: int = 0
    provider: str | None = None
    model: str | None = None
    request_id: str | None = None

    @classmethod
    def from_gemini(cls, usage_metadata: Any) -> "Usage":
        """Map a Gemini ``usage_metadata`` object into a Usage."""
        if usage_metadata is None:
            return cls(0, 0, 0)
        prompt = getattr(usage_metadata, "prompt_token_count", 0) or 0
        output = getattr(usage_metadata, "candidates_token_count", 0) or 0
        thinking = getattr(usage_metadata, "thoughts_token_count", 0) or 0
        # The SDK gives an int or None; anything else (a test double) counts as no thinking.
        if not isinstance(thinking, int):
            thinking = 0
        total = getattr(usage_metadata, "total_token_count", 0) or (prompt + output + thinking)
        return cls(
            input_tokens=prompt, output_tokens=output, total_tokens=total, thinking_tokens=thinking
        )

    @classmethod
    def from_anthropic(cls, usage: Any) -> "Usage":
        """Map an Anthropic ``usage`` object into a Usage (thinking is inside output_tokens)."""
        if usage is None:
            return cls(0, 0, 0)
        prompt = getattr(usage, "input_tokens", 0) or 0
        output = getattr(usage, "output_tokens", 0) or 0
        return cls(input_tokens=prompt, output_tokens=output, total_tokens=prompt + output)

    @classmethod
    def from_openai(cls, usage: Any) -> "Usage":
        """Map an OpenAI ``usage`` object into a Usage."""
        if usage is None:
            return cls(0, 0, 0)
        prompt = getattr(usage, "prompt_tokens", 0) or 0
        output = getattr(usage, "completion_tokens", 0) or 0
        total = getattr(usage, "total_tokens", 0) or (prompt + output)
        prompt_details = getattr(usage, "prompt_tokens_details", None)
        output_details = getattr(usage, "completion_tokens_details", None)

        def _int(obj: Any, name: str) -> int:
            value = getattr(obj, name, 0) if obj is not None else 0
            return value if isinstance(value, int) else 0

        return cls(
            input_tokens=prompt,
            output_tokens=output,
            total_tokens=total,
            cached_input_tokens=_int(prompt_details, "cached_tokens"),
            reasoning_tokens=_int(output_details, "reasoning_tokens"),
            input_image_tokens=_int(prompt_details, "image_tokens"),
            provider="openai",
        )


class LLMProvider(ABC):
    """Abstract base for structured-output text LLM providers.

    All providers (Gemini today; Anthropic/OpenAI later) must implement this
    interface. ``model`` is a required argument so callers pick the exact model
    per stage (e.g. IdConverter runs on a cheaper flash tier).
    """

    @property
    @abstractmethod
    def id(self) -> str:
        """Provider ID (e.g. 'gemini', 'anthropic', 'openai')."""
        ...

    @abstractmethod
    async def generate_structured(
        self,
        model: str,
        prompt: Any,
        response_schema: dict,
        *,
        api_key: str,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        thinking_budget: int | None = None,
        file_uri: str | None = None,
        file_mime_type: str = "text/plain",
        max_retries: int = 3,
        initial_delay_ms: int = 2000,
        meta: dict | None = None,
    ) -> tuple[Any, Usage]:
        """Generate a structured JSON response.

        Args:
            model: Model name/version for this call.
            prompt: Prompt contents — a string, or a provider-native contents
                list (e.g. Gemini ``Content``/``Part`` objects for multimodal).
            response_schema: JSON schema dict for structured output.
            api_key: Provider API key.
            system_instruction: Optional system instruction string.
            temperature: Optional sampling temperature.
            max_output_tokens: Optional max output token limit.
            thinking_budget: Gemini-only. Caps/disables "thinking" tokens so a
                well-specified extraction task spends its whole output budget on
                the actual JSON instead of truncating it (0 disables thinking).
                Ignored by other providers.
            file_uri: Optional uploaded-file URI to attach alongside the prompt
                (e.g. a large source document). ``prompt`` must be a string when
                this is set.
            file_mime_type: MIME type for ``file_uri``.
            max_retries: Number of attempts before raising.
            initial_delay_ms: Initial backoff delay in milliseconds.
            meta: Optional dict with 'stage'/'prompt_version' for logging.

        Returns:
            ``(parsed_json, Usage)`` tuple — usually a dict, but a list when the
            schema's top level is an array.
        """
        ...

    @abstractmethod
    async def generate_text(
        self,
        model: str,
        prompt: str,
        *,
        api_key: str,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        thinking_budget: int | None = None,
        max_retries: int = 1,
        initial_delay_ms: int = 2000,
        meta: dict | None = None,
    ) -> tuple[str, Usage]:
        """Generate a plain-text (non-JSON) response.

        Args:
            thinking_budget: Gemini-only. ``0`` disables extended thinking —
                for well-specified, non-reasoning tasks (e.g. translation
                against an explicit style guide) it otherwise silently eats
                into the output token budget, truncating the real answer.
                Ignored by providers without a thinking mode.

        Returns:
            ``(text, Usage)`` tuple.
        """
        ...
