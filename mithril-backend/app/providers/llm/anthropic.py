"""Anthropic (Claude) text LLM provider.

Structured JSON via forced tool-use (a single tool whose ``input_schema`` is the
requested response schema — ``tool_choice`` forces the call, so the response
always carries a ``tool_use`` block). Plain text via the ordinary message
content. Uses the official ``anthropic`` SDK (declared in requirements.txt).

Note the forced call guarantees a tool *call*, not that ``tool_use.input``
validates against the schema — ``strict: true`` on the tool definition is what
guarantees that, and it needs ``additionalProperties: false`` plus ``required``
on every object, which the ``app/prompts`` schemas do not currently carry.

Key resolution: Anthropic ignores the per-call ``api_key`` (which callers
populate with the Gemini/project key) and uses ``settings.anthropic_api_key`` or
the ``ANTHROPIC_API_KEY`` environment variable — per #585, non-Gemini providers
resolve their key from settings, not from the job payload.

Design notes:
- Requests always stream (``messages.stream(...).get_final_message()``) so large
  ``max_output_tokens`` don't trip the SDK's non-streaming timeout guard.
- ``temperature`` is intentionally NOT forwarded: it is rejected with a 400 on
  the current Claude tiers (Opus 4.8/4.7, Sonnet 5, Fable 5). Steer via prompt.
- Retries are the SDK's, not ours: ``AsyncAnthropic(max_retries=...)`` already
  retries connection errors, 408, 409, 429 and 5xx with exponential backoff. A
  hand-rolled loop on top re-sends with no delay and multiplies against it.
- No ``thinking`` config is sent, and the two preset models diverge because of
  it. Omitting the parameter is not "no thinking": ``claude-sonnet-5`` runs
  adaptive thinking either way, while ``claude-haiku-4-5`` is
  extended-thinking-only and so genuinely thinks not at all. (Forced
  ``tool_choice`` is fine under adaptive thinking — the documented restriction
  to ``auto``/``none`` applies only to manual ``thinking: {type: "enabled"}``,
  which is a 400 on Sonnet 5 anyway.) Sending
  ``output_config={"effort": ...}`` is the lever for Sonnet 5's thinking depth.
"""

import os
import time
from typing import Any

from app.providers.llm.base import LLMProvider, Usage
from app.providers.llm.gemini import log_ai_call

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


# Process-wide client. Built once so every call shares one httpx connection pool:
# constructing an ``AsyncAnthropic`` per request opens a pool that is never closed.
# The key is read at construction, so a rotated key needs a worker restart — the
# same as every other setting, which pydantic-settings loads at process start.
_CLIENT: Any = None


def _shared_client() -> Any:
    """The process-wide ``AsyncAnthropic``.

    Safe to build lazily without a lock: there is no ``await`` between the check
    and the assignment, so an asyncio worker cannot interleave here.
    """
    global _CLIENT
    if _CLIENT is None:
        from anthropic import AsyncAnthropic

        _CLIENT = AsyncAnthropic(api_key=_resolve_api_key())
    return _CLIENT


class AnthropicLLMProvider(LLMProvider):
    """Structured-output text provider backed by Anthropic Claude."""

    @property
    def id(self) -> str:
        return "anthropic"

    def _client(self, max_retries: int) -> Any:
        """The shared client, with this call's retry budget applied.

        ``with_options`` returns a shallow copy that keeps the same underlying
        HTTP client, so the per-call override costs no new connection pool.
        Callers count total attempts; the SDK counts retries *after* the first.
        """
        return _shared_client().with_options(max_retries=max(0, max_retries - 1))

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
        """Run one streamed message call; return the final message.

        Transient failures (connection errors, 408, 409, 429, 5xx) are retried
        inside the SDK with exponential backoff; this method makes a single
        logical call and lets anything that survives that propagate.
        """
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

        client = self._client(max_retries)
        t_start = time.monotonic()
        try:
            async with client.messages.stream(**kwargs) as stream:
                message = await stream.get_final_message()
        except Exception as e:  # noqa: BLE001
            log_ai_call(
                stage=stage,
                prompt_version=prompt_version,
                model=model,
                latency_ms=(time.monotonic() - t_start) * 1000,
                status="error",
                error=str(e),
            )
            raise
        log_ai_call(
            stage=stage,
            prompt_version=prompt_version,
            model=model,
            latency_ms=(time.monotonic() - t_start) * 1000,
            status="success",
        )
        return message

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
        thinking_budget: int | None = None,  # unused: no Gemini-style thinking toggle here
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
        thinking_budget: int | None = None,  # unused: no Gemini-style thinking toggle here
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
