"""Backward-compat shim for the Gemini structured caller.

The canonical implementation now lives in ``app/providers/llm/gemini.py``.
This module re-exports the helpers and keeps ``call_gemini`` (client-provided,
fixed ``MODEL_NAME``) working for callers not yet migrated to the LLM provider
abstraction. See issue #585.
"""

from typing import Any

from app.providers.llm.gemini import (
    MODEL_NAME,
    _is_transient_gemini_error,
    _repair_json,
    generate_structured_with_client,
    log_ai_call,
)

__all__ = [
    "MODEL_NAME",
    "call_gemini",
    "log_ai_call",
    "_is_transient_gemini_error",
    "_repair_json",
]


async def call_gemini(
    client: Any,
    prompt: str,
    response_schema: dict,
    *,
    system_instruction: str | None = None,
    max_output_tokens: int | None = None,
    max_retries: int = 3,
    initial_delay_ms: int = 2000,
    meta: dict | None = None,
) -> tuple[Any, Any]:
    """Legacy Gemini caller: explicit ``client``, fixed ``MODEL_NAME``.

    Returns ``(parsed_dict, usage_metadata)`` — the raw Gemini usage object —
    matching the historical contract. New code should use
    ``app.providers.llm.get_llm_provider('gemini').generate_structured(...)``.
    """
    return await generate_structured_with_client(
        client,
        MODEL_NAME,
        prompt,
        response_schema,
        system_instruction=system_instruction,
        max_output_tokens=max_output_tokens,
        max_retries=max_retries,
        initial_delay_ms=initial_delay_ms,
        meta=meta,
    )
