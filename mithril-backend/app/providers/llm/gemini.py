"""Gemini text LLM provider.

Canonical home for the structured-output Gemini caller (retry/backoff, JSON
repair, structured logging). ``app/services/gemini.py`` re-exports from here for
backward compatibility.
"""

import asyncio
import json
import logging
import re
import time
from typing import Any

from app.providers.llm.base import LLMProvider, Usage, attempts_list, now_iso, record_attempt

logger = logging.getLogger(__name__)

# Default model kept for the legacy ``call_gemini`` shim (D-1: Pro-class text).
MODEL_NAME = "gemini-3.8-flash"

# D-5: the explicit thinking configuration of the approved Gemini 3.x text models.
# Callers ask for the least thinking with ``thinking_budget=0`` (the Gemini 2.5 setting).
# These models are steered with ``thinking_level`` instead, so a budget of 0 is sent as
# the level listed here. gemini-3.5-flash-lite gets its lowest level, "minimal".
# gemini-3.8-flash gets "medium" (owner decision 2026-11-18, after the thinking-level
# benchmark; it was "low"); it never gets "minimal" (Google: it "is not supported and
# returns an error"). Any other budget, and any model not listed here, is sent as
# ``thinking_budget`` exactly as before.
LEAST_THINKING_LEVEL: dict[str, str] = {
    "gemini-3.8-flash": "MEDIUM",
    "gemini-3.5-flash-lite": "MINIMAL",
    # 12-18 (owner's Direction trial run card): the Gemini 4 text models think at the level 3.8 Flash uses, so the
    # comparison asks each model for the same depth.
    "gemini-4-hydrogen": "MEDIUM",
    "gemini-4-neon": "MEDIUM",
}


# 12-18 (owner: one reasoning model, Gemini 4 Neon, for Direction, Story Reasoning and Critical Visual QA): these
# models always think at their listed level, even when the caller sends no budget (the M-7 trial ran Neon at
# MEDIUM on every Direction call). A caller's explicit budget other than 0 is still sent as given.
ALWAYS_THINKING_LEVEL = frozenset({"gemini-4-neon"})


def effective_thinking_budget(model: str, thinking_budget: int | None) -> int | None:
    """``thinking_budget``, or 0 (= the model's listed level) for a model in ``ALWAYS_THINKING_LEVEL`` sent none."""
    if thinking_budget is None and model in ALWAYS_THINKING_LEVEL:
        return 0
    return thinking_budget


def thinking_config(model: str, thinking_budget: int | None) -> Any | None:
    """The ``ThinkingConfig`` to send for ``thinking_budget`` on ``model``; None sends none."""
    if thinking_budget is None:
        return None
    from google.genai import types

    level = LEAST_THINKING_LEVEL.get(model)
    if level is not None and thinking_budget == 0:
        return types.ThinkingConfig(thinking_level=level)
    return types.ThinkingConfig(thinking_budget=thinking_budget)


def log_ai_call(
    *,
    stage: str,
    prompt_version: str,
    model: str,
    latency_ms: float,
    status: str,
    error: str | None = None,
    usage_metadata: Any = None,
) -> None:
    """Print one JSON line for structured AI call logging.

    ``job_id`` comes from the bound job context so concurrent jobs' lines can be
    told apart. Token counts come from Gemini ``usage_metadata`` when given;
    ``thinking_tokens`` is ``thoughts_token_count`` (billed, not in output).
    """
    from app.observability import current_job_context

    record: dict[str, Any] = {
        "type": "ai_call",
        "job_id": (current_job_context() or {}).get("job_id"),
        "stage": stage,
        "prompt_version": prompt_version,
        "model": model,
        "latency_ms": round(latency_ms, 1),
        "status": status,
    }
    if usage_metadata is not None:
        record["prompt_tokens"] = getattr(usage_metadata, "prompt_token_count", None)
        record["output_tokens"] = getattr(usage_metadata, "candidates_token_count", None)
        record["thinking_tokens"] = getattr(usage_metadata, "thoughts_token_count", None)
    if error is not None:
        record["error"] = error
    print(json.dumps(record, ensure_ascii=False), flush=True)


def _response_text(response: Any) -> str:
    """The reply text, or "" when there is none (``response.text`` can raise without parts)."""
    try:
        text = response.text
    except Exception:
        return ""
    return text.strip() if text else ""


def _enum_name(value: Any) -> str:
    return str(getattr(value, "name", None) or value)


def empty_response_reason(response: Any) -> tuple[str, bool]:
    """Why Gemini returned no text, and whether asking again can help.

    Reads the prompt block reason, the first candidate's finish reason and any safety rating
    above NEGLIGIBLE. A blocked prompt is not retried (the same input is blocked again); any
    other empty reply (an output safety stop, no candidates, an odd finish) is worth one more
    try. The text goes into the error and the ai_call log, which before carried no cause.
    """
    parts: list[str] = []
    feedback = getattr(response, "prompt_feedback", None)
    block = getattr(feedback, "block_reason", None) if feedback is not None else None
    if block:
        parts.append(f"block_reason={_enum_name(block)}")
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        parts.append("no_candidates")
    else:
        candidate = candidates[0]
        finish = getattr(candidate, "finish_reason", None)
        if finish is not None:
            parts.append(f"finish_reason={_enum_name(finish)}")
        flagged = [
            f"{_enum_name(getattr(r, 'category', '?'))}:{_enum_name(getattr(r, 'probability', '?'))}"
            for r in (getattr(candidate, "safety_ratings", None) or [])
            if _enum_name(getattr(r, "probability", "")) not in ("NEGLIGIBLE", "None", "")
        ]
        if flagged:
            parts.append("safety=" + ",".join(flagged))
    return (", ".join(parts) or "no detail"), not block


def _is_transient_gemini_error(message: str) -> bool:
    """Return True when the provider error looks temporary and worth retrying."""
    normalized = message.lower()
    transient_indicators = (
        "429",
        "502",
        "503",
        "bad gateway",
        "overloaded",
        "unavailable",
        "resource_exhausted",
        "temporary error",
        "server error",
    )
    return any(indicator in normalized for indicator in transient_indicators)


def _repair_json(text: str) -> str:
    """Attempt to repair common JSON issues from LLM output."""
    # Remove trailing commas before } or ]
    text = re.sub(r',\s*([}\]])', r'\1', text)
    # Fix escaped line continuations inside string values
    text = text.replace('\\\n', '\\n')
    # If extra text trails after a valid object, trim it
    last_brace = text.rfind('}')
    if last_brace != -1 and last_brace < len(text) - 1:
        trailing = text[last_brace + 1:].strip()
        if trailing and not trailing.startswith(']') and not trailing.startswith(','):
            text = text[:last_brace + 1]
    # Balance unterminated strings/brackets that commonly happen on truncation.
    in_string = False
    escape = False
    stack: list[str] = []
    for ch in text:
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            stack.append(ch)
        elif ch == "}" and stack and stack[-1] == "{":
            stack.pop()
        elif ch == "]" and stack and stack[-1] == "[":
            stack.pop()

    if in_string and escape:
        text += "\\"
    if in_string:
        text += '"'
    while stack:
        opener = stack.pop()
        text += "}" if opener == "{" else "]"
    return text


def _usage(response: Any, model: str) -> Usage:
    """The response's usage, named (provider, model, Gemini's response id) for the ledger."""
    usage = Usage.from_gemini(getattr(response, "usage_metadata", None))
    usage.provider = "gemini"
    usage.model = model
    response_id = getattr(response, "response_id", None)
    usage.request_id = response_id if isinstance(response_id, str) else None
    return usage


_SCHEMA_CONFIG_KEYS = {
    "response_schema": "response_schema",
    "json_schema": "response_json_schema",
}


def _build_contents(prompt: Any, file_uri: str | None, file_mime_type: str) -> Any:
    """Return Gemini ``contents``: raw prompt, or a text+file Content when a
    ``file_uri`` is attached."""
    if not file_uri:
        return prompt
    from google.genai import types

    return [
        types.Content(
            role="user",
            parts=[
                types.Part.from_text(text=prompt),
                types.Part.from_uri(file_uri=file_uri, mime_type=file_mime_type),
            ],
        )
    ]


async def generate_structured_with_client(
    client: Any,
    model: str,
    prompt: Any,
    response_schema: dict,
    *,
    system_instruction: str | None = None,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    thinking_budget: int | None = None,
    file_uri: str | None = None,
    file_mime_type: str = "text/plain",
    max_retries: int = 3,
    initial_delay_ms: int = 2000,
    meta: dict | None = None,
    schema_format: str = "response_schema",
    once: bool = False,
) -> tuple[Any, Any]:
    """Core structured Gemini caller with retry, JSON repair, and logging.

    Takes an explicit ``client`` and ``model``. Returns ``(parsed_dict,
    usage_metadata)`` — the raw Gemini usage object — so the legacy shim keeps
    its exact contract. The provider wrapper converts usage into ``Usage``.

    ``schema_format`` picks the config field the schema is sent in:
    ``"response_schema"`` (default, Gemini's OpenAPI-subset dict) or
    ``"json_schema"`` (``response_json_schema``, plain JSON Schema such as the
    RC3 package's, #980).

    ``once``: a reply that is no JSON even after the free repair is an error, and no second call is made for it. With
    ``max_retries=1`` this makes one request at most (stage 4B: a person agreed to the price of one).
    """
    from google.genai import types

    schema_key = _SCHEMA_CONFIG_KEYS[schema_format]

    stage = (meta or {}).get("stage", "unknown")
    prompt_version = (meta or {}).get("prompt_version", "unknown")
    thinking_budget = effective_thinking_budget(model, thinking_budget)

    delay_ms = initial_delay_ms
    response = None
    last_error: Exception | None = None
    empty_retried = False
    t_start = time.monotonic()
    # CONTRACTS §6: one record per call actually made (the empty-reply retry and the JSON-repair call included).
    attempts = attempts_list(meta)

    for attempt in range(max_retries):
        started_at = now_iso()
        try:
            config_kwargs: dict[str, Any] = {
                "response_mime_type": "application/json",
                schema_key: response_schema,
            }
            if system_instruction is not None:
                config_kwargs["system_instruction"] = system_instruction
            if temperature is not None:
                config_kwargs["temperature"] = temperature
            if max_output_tokens is not None:
                config_kwargs["max_output_tokens"] = max_output_tokens
            if thinking_budget is not None:
                config_kwargs["thinking_config"] = thinking_config(model, thinking_budget)

            response = await client.aio.models.generate_content(
                model=model,
                contents=_build_contents(prompt, file_uri, file_mime_type),
                config=types.GenerateContentConfig(**config_kwargs),
            )
            if _response_text(response):
                record_attempt(attempts, provider="gemini", model=model, started_at=started_at,
                               usage=_usage(response, model))
            else:
                record_attempt(attempts, provider="gemini", model=model, started_at=started_at,
                               usage=_usage(response, model), error_kind="invalid_reply",
                               error=f"Empty response ({empty_response_reason(response)[0]})")
            if not _response_text(response) and not empty_retried and attempt < max_retries - 1:
                reason, retryable = empty_response_reason(response)
                if retryable:
                    # One more try for an empty reply: it is not a fixed property of the input.
                    empty_retried = True
                    logger.warning(
                        f"[call_gemini] Attempt {attempt + 1} empty response "
                        f"(stage={stage}, {reason}), retrying in {delay_ms}ms"
                    )
                    await asyncio.sleep(delay_ms / 1000)
                    delay_ms *= 2
                    continue
            break
        except Exception as e:
            last_error = e
            error_msg = str(e)
            record_attempt(attempts, provider="gemini", model=model, started_at=started_at, error=e)
            if _is_transient_gemini_error(error_msg) and attempt < max_retries - 1:
                logger.warning(
                    f"[call_gemini] Attempt {attempt + 1} transient error "
                    f"(stage={stage}), retrying in {delay_ms}ms: {error_msg}"
                )
                await asyncio.sleep(delay_ms / 1000)
                delay_ms *= 2
            else:
                latency_ms = (time.monotonic() - t_start) * 1000
                log_ai_call(
                    stage=stage,
                    prompt_version=prompt_version,
                    model=model,
                    latency_ms=latency_ms,
                    status="error",
                    error=error_msg,
                )
                raise

    if response is None:
        latency_ms = (time.monotonic() - t_start) * 1000
        err_msg = str(last_error) if last_error else "No response received"
        log_ai_call(
            stage=stage,
            prompt_version=prompt_version,
            model=model,
            latency_ms=latency_ms,
            status="error",
            error=err_msg,
        )
        if last_error is not None:
            raise last_error
        raise RuntimeError("Gemini call failed before receiving a response.")

    response_text = _response_text(response)
    if not response_text:
        latency_ms = (time.monotonic() - t_start) * 1000
        reason, _ = empty_response_reason(response)
        message = f"Empty response from Gemini API ({reason})"
        log_ai_call(
            stage=stage,
            prompt_version=prompt_version,
            model=model,
            latency_ms=latency_ms,
            status="error",
            error=message,
        )
        raise ValueError(message)

    # JSON parsing with repair logic (verbatim from storyboard handler)
    parsed_payload = getattr(response, "parsed", None)
    if isinstance(parsed_payload, dict):
        result = parsed_payload
    else:
        json_text = response_text.replace("```json", "").replace("```", "").strip()
        try:
            result = json.loads(json_text)
        except json.JSONDecodeError as parse_err:
            logger.warning(f"[call_gemini] JSON parse failed: {parse_err}. Attempting repair...")
            repaired = _repair_json(json_text)
            try:
                result = json.loads(repaired)
                logger.info("[call_gemini] JSON repair succeeded")
            except json.JSONDecodeError as unreadable:
                if once:
                    error = ValueError(f"Gemini's reply is not JSON: {unreadable}")
                    error.usage, error.raw_text = Usage.from_gemini(response.usage_metadata), json_text  # it was billed
                    raise error from unreadable
                logger.warning("[call_gemini] JSON repair failed, retrying Gemini call once...")
                retry_config_kwargs: dict[str, Any] = {
                    "response_mime_type": "application/json",
                    schema_key: response_schema,
                }
                if system_instruction is not None:
                    retry_config_kwargs["system_instruction"] = system_instruction
                if temperature is not None:
                    retry_config_kwargs["temperature"] = temperature
                if max_output_tokens is not None:
                    retry_config_kwargs["max_output_tokens"] = max_output_tokens
                if thinking_budget is not None:
                    retry_config_kwargs["thinking_config"] = thinking_config(model, thinking_budget)

                repair_started = now_iso()
                try:
                    retry_response = await client.aio.models.generate_content(
                        model=model,
                        contents=_build_contents(prompt, file_uri, file_mime_type),
                        config=types.GenerateContentConfig(**retry_config_kwargs),
                    )
                except Exception as repair_error:
                    record_attempt(attempts, provider="gemini", model=model, started_at=repair_started,
                                   error=repair_error)
                    raise
                # The repair call is billed on its own: the ledger books it from this attempt (it was never booked).
                record_attempt(attempts, provider="gemini", model=model, started_at=repair_started,
                               usage=_usage(retry_response, model))
                retry_parsed = getattr(retry_response, "parsed", None)
                if isinstance(retry_parsed, dict):
                    result = retry_parsed
                    logger.info("[call_gemini] Retry succeeded (structured payload)")
                else:
                    retry_text = retry_response.text.strip() if retry_response.text else ""
                    retry_json = retry_text.replace("```json", "").replace("```", "").strip()
                    retry_repaired = _repair_json(retry_json)
                    result = json.loads(retry_repaired)
                    logger.info("[call_gemini] Retry succeeded")

    latency_ms = (time.monotonic() - t_start) * 1000
    log_ai_call(
        stage=stage,
        prompt_version=prompt_version,
        model=model,
        latency_ms=latency_ms,
        status="success",
        usage_metadata=response.usage_metadata,
    )

    return result, response.usage_metadata


async def generate_text_with_client(
    client: Any,
    model: str,
    prompt: str,
    *,
    system_instruction: str | None = None,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    thinking_budget: int | None = None,
    max_retries: int = 1,
    initial_delay_ms: int = 2000,
    meta: dict | None = None,
) -> tuple[str, Any]:
    """Plain-text Gemini caller with transient retry and structured logging.

    No ``response_schema``/JSON parsing. A ``GenerateContentConfig`` is only
    attached when one of the optional generation params is set, matching the
    historical no-config call shape. ``thinking_budget`` (None = provider
    default) maps to ``ThinkingConfig`` through ``thinking_config``: 0 asks for the least
    thinking (``LEAST_THINKING_LEVEL`` for the approved 3.x models). Returns ``(text, usage_metadata)``.
    """
    from google.genai import types

    stage = (meta or {}).get("stage", "unknown")
    prompt_version = (meta or {}).get("prompt_version", "unknown")
    thinking_budget = effective_thinking_budget(model, thinking_budget)

    config = None
    if (
        system_instruction is not None
        or temperature is not None
        or max_output_tokens is not None
        or thinking_budget is not None
    ):
        config_kwargs: dict[str, Any] = {}
        if system_instruction is not None:
            config_kwargs["system_instruction"] = system_instruction
        if temperature is not None:
            config_kwargs["temperature"] = temperature
        if max_output_tokens is not None:
            config_kwargs["max_output_tokens"] = max_output_tokens
        if thinking_budget is not None:
            config_kwargs["thinking_config"] = thinking_config(model, thinking_budget)
        config = types.GenerateContentConfig(**config_kwargs)

    delay_ms = initial_delay_ms
    last_error: Exception | None = None
    t_start = time.monotonic()
    attempts = attempts_list(meta)

    for attempt in range(max_retries):
        started_at = now_iso()
        try:
            response = await client.aio.models.generate_content(
                model=model,
                contents=prompt,
                config=config,
            )
            record_attempt(attempts, provider="gemini", model=model, started_at=started_at,
                           usage=_usage(response, model))
            latency_ms = (time.monotonic() - t_start) * 1000
            log_ai_call(
                stage=stage,
                prompt_version=prompt_version,
                model=model,
                latency_ms=latency_ms,
                status="success",
                usage_metadata=response.usage_metadata,
            )
            return response.text or "", response.usage_metadata
        except Exception as e:
            last_error = e
            error_msg = str(e)
            record_attempt(attempts, provider="gemini", model=model, started_at=started_at, error=e)
            if _is_transient_gemini_error(error_msg) and attempt < max_retries - 1:
                logger.warning(
                    f"[generate_text] Attempt {attempt + 1} transient error "
                    f"(stage={stage}), retrying in {delay_ms}ms: {error_msg}"
                )
                await asyncio.sleep(delay_ms / 1000)
                delay_ms *= 2
            else:
                latency_ms = (time.monotonic() - t_start) * 1000
                log_ai_call(
                    stage=stage,
                    prompt_version=prompt_version,
                    model=model,
                    latency_ms=latency_ms,
                    status="error",
                    error=error_msg,
                )
                raise

    raise last_error if last_error else RuntimeError("Gemini text call failed.")


def _named(usage: Usage, model: str) -> Usage:
    usage.provider = "gemini"
    usage.model = model
    return usage


class GeminiLLMProvider(LLMProvider):
    """Structured-output text provider backed by Google Gemini."""

    @property
    def id(self) -> str:
        return "gemini"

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
        schema_format: str = "response_schema",
        reasoning_effort: str | None = None,  # OpenAI only; Gemini is steered by thinking_budget
        once: bool = False,
    ) -> tuple[Any, Usage]:
        from google import genai
        from google.genai import types

        # Google's own library sends a request again when the connection drops, unless it is told how often it may: one that was
        # already at work would be paid twice.
        only = {"http_options": types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1))} if once else {}
        client = genai.Client(api_key=api_key, **only)
        result, usage_metadata = await generate_structured_with_client(
            client,
            model,
            prompt,
            response_schema,
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            thinking_budget=thinking_budget,
            file_uri=file_uri,
            file_mime_type=file_mime_type,
            max_retries=max_retries,
            initial_delay_ms=initial_delay_ms,
            meta=meta,
            schema_format=schema_format,
            **({"once": True} if once else {}),
        )
        return result, _named(Usage.from_gemini(usage_metadata), model)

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
        reasoning_effort: str | None = None,  # OpenAI only
    ) -> tuple[str, Usage]:
        from google import genai

        client = genai.Client(api_key=api_key)
        text, usage_metadata = await generate_text_with_client(
            client,
            model,
            prompt,
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            thinking_budget=thinking_budget,
            max_retries=max_retries,
            initial_delay_ms=initial_delay_ms,
            meta=meta,
        )
        return text, _named(Usage.from_gemini(usage_metadata), model)
