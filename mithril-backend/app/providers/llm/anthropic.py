"""Anthropic (Claude) text LLM provider.

Structured JSON via forced tool-use (a single tool whose ``input_schema`` is the
requested response schema — ``tool_choice`` forces it, so ``tool_use.input`` is
guaranteed schema-valid). Plain text via the ordinary message content. Uses the
official ``anthropic`` SDK (declared in requirements.txt).

Key resolution: Anthropic ignores the per-call ``api_key`` (which callers
populate with the Gemini/project key) and uses ``settings.anthropic_api_key`` or
the ``ANTHROPIC_API_KEY`` environment variable — per #585, non-Gemini providers
resolve their key from settings, not from the job payload.

Design notes:
- Requests always stream (``messages.stream(...).get_final_message()``) so large
  ``max_output_tokens`` don't trip the SDK's non-streaming timeout guard.
- ``temperature`` is intentionally NOT forwarded: it is rejected with a 400 on
  the current Claude tiers (Opus 4.8/4.7, Sonnet 5, Fable 5). Steer via prompt.
- No ``thinking`` config: adaptive thinking is incompatible with a forced
  ``tool_choice``, and omitting it keeps structured extraction deterministic.
"""

import logging
import os
import time
from typing import Any

from app.providers.llm.base import LLMProvider, Usage
from app.providers.llm.gemini import log_ai_call

logger = logging.getLogger(__name__)

# Name of the synthetic tool used to force structured JSON output.
_STRUCTURED_TOOL_NAME = "emit_structured_output"
# Root key used to wrap array-typed schemas (Anthropic tool inputs must be objects).
_ARRAY_WRAP_KEY = "result"
# Fallback max_tokens when a caller doesn't set one (Anthropic requires it).
_DEFAULT_MAX_TOKENS = 8192


def _normalize_schema(node: Any) -> Any:
    """Convert a Gemini-style response schema to standard JSON Schema.

    Gemini emits uppercase JSON type names (``OBJECT``/``ARRAY``/``STRING``…);
    Anthropic tool ``input_schema`` wants lowercase. Everything else
    (``properties``/``items``/``required``/``enum``) is already standard.
    """
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key == "type" and isinstance(value, str):
                out[key] = value.lower()
            else:
                out[key] = _normalize_schema(value)
        return out
    if isinstance(node, list):
        return [_normalize_schema(v) for v in node]
    return node


def _to_tool_input_schema(response_schema: dict) -> tuple[dict, bool]:
    """Return ``(input_schema, wrapped)``.

    Anthropic tool ``input_schema`` must have an object at the root. An
    array-typed response schema is wrapped in an object under ``_ARRAY_WRAP_KEY``
    and ``wrapped`` is ``True`` so the caller unwraps ``.result``.
    """
    normalized = _normalize_schema(response_schema)
    if normalized.get("type") == "array":
        return (
            {
                "type": "object",
                "properties": {_ARRAY_WRAP_KEY: normalized},
                "required": [_ARRAY_WRAP_KEY],
            },
            True,
        )
    return normalized, False


def _resolve_api_key() -> str:
    from app.config import get_settings

    key = get_settings().anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        raise ValueError(
            "Anthropic provider selected but no key configured "
            "(set anthropic_api_key / ANTHROPIC_API_KEY)."
        )
    return key


def _is_transient_anthropic_error(message: str) -> bool:
    normalized = message.lower()
    return any(
        indicator in normalized
        for indicator in ("429", "500", "502", "503", "529", "overloaded", "rate limit", "timeout")
    )


class AnthropicLLMProvider(LLMProvider):
    """Structured-output text provider backed by Anthropic Claude."""

    @property
    def id(self) -> str:
        return "anthropic"

    def _client(self) -> Any:
        from anthropic import AsyncAnthropic

        return AsyncAnthropic(api_key=_resolve_api_key())

    async def _stream_message(
        self,
        model: str,
        prompt: str,
        *,
        system_instruction: str | None,
        max_output_tokens: int | None,
        tools: list[dict] | None,
        tool_name: str | None,
        max_retries: int,
        meta: dict | None,
    ) -> Any:
        """Run one streamed message call with transient retry; return the final message."""
        stage = (meta or {}).get("stage", "unknown")
        prompt_version = (meta or {}).get("prompt_version", "unknown")

        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_output_tokens or _DEFAULT_MAX_TOKENS,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system_instruction is not None:
            kwargs["system"] = system_instruction
        if tools is not None:
            kwargs["tools"] = tools
        if tool_name is not None:
            kwargs["tool_choice"] = {"type": "tool", "name": tool_name}

        client = self._client()
        t_start = time.monotonic()
        last_error: Exception | None = None
        for attempt in range(max_retries):
            try:
                async with client.messages.stream(**kwargs) as stream:
                    message = await stream.get_final_message()
                log_ai_call(
                    stage=stage,
                    prompt_version=prompt_version,
                    model=model,
                    latency_ms=(time.monotonic() - t_start) * 1000,
                    status="success",
                )
                return message
            except Exception as e:  # noqa: BLE001
                last_error = e
                if _is_transient_anthropic_error(str(e)) and attempt < max_retries - 1:
                    logger.warning(f"[anthropic] transient error (stage={stage}), retrying: {e}")
                    continue
                log_ai_call(
                    stage=stage,
                    prompt_version=prompt_version,
                    model=model,
                    latency_ms=(time.monotonic() - t_start) * 1000,
                    status="error",
                    error=str(e),
                )
                raise
        raise last_error if last_error else RuntimeError("Anthropic call failed.")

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
        file_uri: str | None = None,
        file_mime_type: str = "text/plain",
        max_retries: int = 3,
        initial_delay_ms: int = 2000,
        meta: dict | None = None,
    ) -> tuple[Any, Usage]:
        if file_uri is not None:
            raise NotImplementedError(
                "Anthropic provider does not support file_uri attachments; "
                "inline the file text into the prompt instead."
            )
        if not isinstance(prompt, str):
            raise TypeError("Anthropic provider requires a string prompt.")

        input_schema, wrapped = _to_tool_input_schema(response_schema)
        tool = {
            "name": _STRUCTURED_TOOL_NAME,
            "description": "Emit the response as structured JSON matching the schema.",
            "input_schema": input_schema,
        }
        message = await self._stream_message(
            model,
            prompt,
            system_instruction=system_instruction,
            max_output_tokens=max_output_tokens,
            tools=[tool],
            tool_name=_STRUCTURED_TOOL_NAME,
            max_retries=max_retries,
            meta=meta,
        )

        tool_input = next(
            (b.input for b in message.content if getattr(b, "type", None) == "tool_use"),
            None,
        )
        if tool_input is None:
            raise ValueError("Anthropic response contained no tool_use block for structured output.")
        result = tool_input.get(_ARRAY_WRAP_KEY) if wrapped else tool_input
        return result, Usage.from_anthropic(message.usage)

    async def generate_text(
        self,
        model: str,
        prompt: str,
        *,
        api_key: str,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        max_retries: int = 1,
        initial_delay_ms: int = 2000,
        meta: dict | None = None,
    ) -> tuple[str, Usage]:
        message = await self._stream_message(
            model,
            prompt,
            system_instruction=system_instruction,
            max_output_tokens=max_output_tokens,
            tools=None,
            tool_name=None,
            max_retries=max_retries,
            meta=meta,
        )
        text = "".join(
            b.text for b in message.content if getattr(b, "type", None) == "text"
        )
        return text, Usage.from_anthropic(message.usage)
