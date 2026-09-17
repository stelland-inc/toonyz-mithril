"""OpenAI text LLM provider.

Structured JSON via ``response_format`` (json_schema), plain text via chat
completions. Requires the ``openai`` package (declared in requirements.txt).

Key resolution: OpenAI ignores the per-call ``api_key`` (which callers populate
with the Gemini/project key) and uses ``settings.openai_api_key`` or the
``OPENAI_API_KEY`` environment variable — per #585, non-Gemini providers resolve
their key from settings, not from the job payload.
"""

import json
import logging
import os
import time
from typing import Any

from app.providers.llm.base import LLMProvider, Usage
from app.providers.llm.gemini import log_ai_call

logger = logging.getLogger(__name__)


def _normalize_schema(node: Any) -> Any:
    """Convert a Gemini-style response schema to a JSON Schema OpenAI accepts.

    Gemini emits uppercase JSON type names (``OBJECT``/``ARRAY``/``STRING``…);
    OpenAI wants lowercase. Everything else (``properties``/``items``/
    ``required``/``enum``) is already standard.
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


def _resolve_api_key() -> str:
    from app.config import get_settings

    key = get_settings().openai_api_key or os.environ.get("OPENAI_API_KEY", "")
    if not key:
        raise ValueError(
            "OpenAI provider selected but no key configured "
            "(set openai_api_key / OPENAI_API_KEY)."
        )
    return key


# Model families that reject a non-default ``temperature`` with a 400
# ("Only the default (1) value is supported") — the reasoning tiers. Verified
# against gpt-5.5 and gpt-5.6-luna; the o-series behaves the same way.
_NO_TEMPERATURE_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4")


def _supports_temperature(model: str) -> bool:
    """Whether ``model`` accepts a caller-supplied temperature.

    ``gpt-5-chat-latest`` and friends are non-reasoning variants that do accept it,
    but they are not used as stage presets, so the prefix test stays conservative:
    when in doubt we omit the parameter and take the provider default.
    """
    return not model.startswith(_NO_TEMPERATURE_PREFIXES)


def _is_transient_openai_error(message: str) -> bool:
    normalized = message.lower()
    return any(
        indicator in normalized
        for indicator in ("429", "500", "502", "503", "overloaded", "rate limit", "timeout")
    )


class OpenAILLMProvider(LLMProvider):
    """Structured-output text provider backed by OpenAI."""

    @property
    def id(self) -> str:
        return "openai"

    def _client(self) -> Any:
        from openai import AsyncOpenAI

        return AsyncOpenAI(api_key=_resolve_api_key())

    async def _chat(
        self,
        model: str,
        prompt: str,
        *,
        system_instruction: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        response_format: dict | None,
        max_retries: int,
        meta: dict | None,
    ) -> tuple[Any, Any]:
        stage = (meta or {}).get("stage", "unknown")
        prompt_version = (meta or {}).get("prompt_version", "unknown")

        messages: list[dict[str, Any]] = []
        if system_instruction is not None:
            messages.append({"role": "system", "content": system_instruction})
        messages.append({"role": "user", "content": prompt})

        kwargs: dict[str, Any] = {"model": model, "messages": messages}
        if temperature is not None and _supports_temperature(model):
            kwargs["temperature"] = temperature
        elif temperature is not None:
            logger.debug(
                f"[openai] dropping temperature={temperature} — {model} only accepts the default"
            )
        if max_output_tokens is not None:
            # `max_tokens` is deprecated in the OpenAI SDK and rejected by reasoning
            # models; `max_completion_tokens` is accepted by every current chat model.
            kwargs["max_completion_tokens"] = max_output_tokens
        if response_format is not None:
            kwargs["response_format"] = response_format

        client = self._client()
        t_start = time.monotonic()
        last_error: Exception | None = None
        for attempt in range(max_retries):
            try:
                response = await client.chat.completions.create(**kwargs)
                log_ai_call(
                    stage=stage,
                    prompt_version=prompt_version,
                    model=model,
                    latency_ms=(time.monotonic() - t_start) * 1000,
                    status="success",
                )
                return response.choices[0].message.content or "", response.usage
            except Exception as e:  # noqa: BLE001
                last_error = e
                if _is_transient_openai_error(str(e)) and attempt < max_retries - 1:
                    logger.warning(f"[openai] transient error (stage={stage}), retrying: {e}")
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
        raise last_error if last_error else RuntimeError("OpenAI call failed.")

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
                "OpenAI provider does not support file_uri attachments; "
                "inline the file text into the prompt instead."
            )
        if not isinstance(prompt, str):
            raise TypeError("OpenAI provider requires a string prompt.")

        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": "response",
                "schema": _normalize_schema(response_schema),
                "strict": False,
            },
        }
        text, usage = await self._chat(
            model,
            prompt,
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            response_format=response_format,
            max_retries=max_retries,
            meta=meta,
        )
        cleaned = text.replace("```json", "").replace("```", "").strip()
        result = json.loads(cleaned)
        return result, Usage.from_openai(usage)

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
        text, usage = await self._chat(
            model,
            prompt,
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            response_format=None,
            max_retries=max_retries,
            meta=meta,
        )
        return text, Usage.from_openai(usage)
