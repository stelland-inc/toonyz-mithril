"""Anthropic (Claude) text LLM provider.

Structured JSON via tool-use (a single tool whose ``input_schema`` is the
requested response schema). ``tool_choice`` is ``auto`` and the system prompt
names the tool: Claude Sonnet 5.5 returns a 400 on forced ``tool_choice``
(``any``/``tool``), so the call is steered by instruction, not forced, and a
reply without a ``tool_use`` block is possible — ``generate_structured`` raises
on it. Plain text via the ordinary message content. Uses the official
``anthropic`` SDK (declared in requirements.txt).

Neither form guarantees that ``tool_use.input`` validates against the schema —
``strict: true`` on the tool definition is what guarantees that, and it needs
``additionalProperties: false`` plus ``required`` on every object, which the
``app/prompts`` schemas do not currently carry.

Key resolution: Anthropic ignores the per-call ``api_key`` (which callers
populate with the Gemini/project key) and uses ``settings.anthropic_api_key`` or
the ``ANTHROPIC_API_KEY`` environment variable — per #585, non-Gemini providers
resolve their key from settings, not from the job payload.

Design notes:
- Requests always stream (``messages.stream(...).get_final_message()``) so large
  ``max_output_tokens`` don't trip the SDK's non-streaming timeout guard.
- ``temperature`` is intentionally NOT forwarded: it is rejected with a 400 on
  the current Claude tiers (Opus 4.8/4.7, Sonnet 5.5, Fable 5). Steer via prompt.
- Retries (12-17, CONTRACTS §6): ours, with exponential backoff, on the errors the
  SDK would retry (connection errors, timeouts, 408, 409, 429 and 5xx); the SDK's
  own retries are off, so each attempt is recorded in ``meta["attempts"]`` with its
  usage or its error and nothing multiplies.
- No ``thinking`` config is sent. Omitting the parameter is not "no thinking":
  both preset models (``claude-sonnet-5-5``, ``claude-haiku-5-5``) run adaptive
  thinking by default, and ``thinking: {type: "disabled"}`` is a 400 on Sonnet
  5.5. Sending ``output_config={"effort": ...}`` is the lever for thinking depth;
  Haiku 5.5 defaults to ``medium``.
"""

import asyncio
import os
import time
from typing import Any

from app.providers.llm.base import (
    LLMProvider,
    Usage,
    attempts_list,
    describe_error,
    now_iso,
    record_attempt,
)
from app.providers.llm.gemini import log_ai_call

# Name of the synthetic tool used to carry structured JSON output.
_STRUCTURED_TOOL_NAME = "emit_structured_output"
# Appended to the system prompt on structured calls, since tool_choice is not forced.
_STRUCTURED_TOOL_INSTRUCTION = (
    f"Respond only by calling the {_STRUCTURED_TOOL_NAME} tool with the complete result. "
    "Do not answer in plain text."
)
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
    return _without_refused_root(normalized), False


# 12-18: a tool's ``input_schema`` may not hold these at its root (400 "input_schema does not support oneOf, allOf,
# or anyOf at the top level"; seen in a free count_tokens check on the RC3 direction schema). Only what is sent loses
# them: the caller still checks the reply against the full schema, conditions included.
_ROOT_REFUSED = ("oneOf", "allOf", "anyOf")


def _without_refused_root(schema: dict) -> dict:
    """``schema`` without the root keywords a tool ``input_schema`` refuses."""
    if not any(key in schema for key in _ROOT_REFUSED):
        return schema
    return {k: v for k, v in schema.items() if k not in _ROOT_REFUSED}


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


def _is_retryable(exc: BaseException) -> bool:
    """The errors the SDK itself retries: connection errors, timeouts, 408, 409, 429 and 5xx."""
    described = describe_error(exc)
    if described["error_kind"] in ("timeout", "connection"):
        return True
    status = described["http_status"]
    return status in (408, 409, 429) or (status is not None and status >= 500)


def _usage(message: Any, model: str) -> Usage:
    usage = Usage.from_anthropic(getattr(message, "usage", None))
    usage.provider = "anthropic"
    usage.model = getattr(message, "model", None) if isinstance(getattr(message, "model", None), str) else model
    message_id = getattr(message, "id", None)
    usage.request_id = message_id if isinstance(message_id, str) else None
    return usage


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
        initial_delay_ms: int = 2000,
    ) -> Any:
        """Run one streamed message call (with our retries); return the final message."""
        stage = (meta or {}).get("stage", "unknown")
        prompt_version = (meta or {}).get("prompt_version", "unknown")

        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": max_output_tokens or _DEFAULT_MAX_TOKENS,
            "messages": [{"role": "user", "content": prompt}],
        }
        system = system_instruction
        if tool_name is not None:
            instruction = _STRUCTURED_TOOL_INSTRUCTION.replace(_STRUCTURED_TOOL_NAME, tool_name)
            system = f"{system}\n\n{instruction}" if system else instruction
        if system is not None:
            kwargs["system"] = system
        if tools is not None:
            kwargs["tools"] = tools
        if tool_name is not None:
            kwargs["tool_choice"] = {"type": "auto"}

        # One SDK attempt per call (``_client`` counts total attempts): the retries are ours, below.
        client = self._client(1)
        attempts = attempts_list(meta)
        t_start = time.monotonic()
        delay_ms = initial_delay_ms
        total = max(1, max_retries)
        for attempt in range(total):
            started_at = now_iso()
            try:
                async with client.messages.stream(**kwargs) as stream:
                    message = await stream.get_final_message()
            except Exception as e:  # noqa: BLE001
                record_attempt(attempts, provider="anthropic", model=model, started_at=started_at, error=e)
                if _is_retryable(e) and attempt < total - 1:
                    await asyncio.sleep(delay_ms / 1000)
                    delay_ms *= 2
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
            usage = _usage(message, model)
            record_attempt(attempts, provider="anthropic", model=model, started_at=started_at, usage=usage,
                           http_status=200)
            log_ai_call(
                stage=stage,
                prompt_version=prompt_version,
                model=model,
                latency_ms=(time.monotonic() - t_start) * 1000,
                status="success",
            )
            return message
        raise RuntimeError("Anthropic call failed.")  # unreachable: the last attempt returns or raises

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
        reasoning_effort: str | None = None,  # OpenAI only
        **_ignored: Any,  # Gemini-only options (schema_format)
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
            initial_delay_ms=initial_delay_ms,
        )

        tool_input = next(
            (b.input for b in message.content if getattr(b, "type", None) == "tool_use"),
            None,
        )
        if tool_input is None:
            raise ValueError("Anthropic response contained no tool_use block for structured output.")
        result = tool_input.get(_ARRAY_WRAP_KEY) if wrapped else tool_input
        return result, _usage(message, model)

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
        reasoning_effort: str | None = None,  # OpenAI only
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
            initial_delay_ms=initial_delay_ms,
        )
        text = "".join(
            b.text for b in message.content if getattr(b, "type", None) == "text"
        )
        return text, _usage(message, model)
