"""OpenAI text and vision LLM provider (Chat Completions).

Structured JSON goes through ``response_format`` = ``json_schema``; plain text through an ordinary chat completion.
The 12-17 live probe (API_PROBE.md) showed Chat Completions takes strict ``json_schema`` and ``image_url`` inputs on all
three owner text models, so no move to the Responses API is needed. Requires the ``openai`` package.

- **Prompts**: a string, or the Gemini-style contents list the RC3 code builds (google.genai ``Content``/``Part``
  objects or their dict form: text parts, inline picture bytes, file or URL parts), mapped part by part, in order, to
  Chat Completions content parts. A picture becomes an ``image_url`` part (a data URL, or its https address) right
  where it was, so every label stays next to its picture. Inline text is inlined; anything Chat Completions cannot
  take (video, audio, a Gemini file upload) fails before the call, saying what it was.
- **Strict schemas**: a schema that can be made strict without changing its meaning is sent with ``strict: true``:
  every optional field becomes nullable and required, and the nulls the model then returns for those fields are
  removed from the reply, so callers see "absent" exactly as before. A schema that cannot (a free-form object, a
  keyword strict mode refuses, an optional field that is already nullable) is sent non-strict and the reply is
  validated against it here.
- **Reasoning effort**: per call (``app.core.model_routing``), checked against what the model accepts before anything
  is sent. ``temperature`` is never sent to the reasoning families (gpt-5*, gpt-6*, o-series): they refuse it.
- **Attempts**: each attempt (retries included) is appended to ``meta["attempts"]`` (CONTRACTS §6), with the usage
  the provider returned, its request id, the HTTP status and the error kind.

Key resolution: OpenAI ignores the per-call ``api_key`` (which callers populate with the Gemini/project key) and uses
``settings.openai_api_key`` or the ``OPENAI_API_KEY`` environment variable — per #585, non-Gemini providers resolve
their key from settings, not from the job payload.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import time
from typing import Any

from app.core.model_routing import check_reasoning_effort
from app.providers.llm.base import (
    LLMProvider,
    Usage,
    attempts_list,
    describe_error,
    now_iso,
    record_attempt,
)
from app.providers.llm.gemini import log_ai_call

logger = logging.getLogger(__name__)


class OpenAIRequestError(ValueError):
    """A request this provider refuses to send (a part Chat Completions cannot take, a bad effort): nothing is billed."""


class OpenAIReplyError(ValueError):
    """The model answered (and was billed) but the reply is unusable: refused, cut off, not JSON or not the schema.

    ``usage`` (the billed tokens) and ``raw_text`` (the reply as sent) ride along, so a caller books and records the
    call whatever its reply (#1014: a call is billed whether or not its reply passes)."""

    def __init__(self, message: str, *, usage: Usage | None = None, raw_text: str | None = None) -> None:
        super().__init__(message)
        self.usage = usage
        self.raw_text = raw_text


# Keys whose value is a map of name -> schema (a property may be called anything, even "type" or "nullable").
_SCHEMA_MAPS = ("properties", "$defs", "definitions")
# Keys whose value is one schema or a list of schemas.
_SCHEMA_NODES = ("items", "anyOf", "oneOf", "allOf", "prefixItems", "not", "additionalProperties", "if", "then", "else")


def _map_schema(node: Any, fn: Any) -> dict[str, Any]:
    """``node`` with ``fn`` applied to every sub-schema (properties, defs, items, anyOf…), other keys kept."""
    out: dict[str, Any] = {}
    for key, value in node.items():
        if key in _SCHEMA_MAPS and isinstance(value, dict):
            out[key] = {name: fn(sub) for name, sub in value.items()}
        elif key in _SCHEMA_NODES and isinstance(value, list):
            out[key] = [fn(sub) for sub in value]
        elif key in _SCHEMA_NODES and isinstance(value, dict):
            out[key] = fn(value)
        else:
            out[key] = value
    return out


def _normalize_schema(node: Any) -> Any:
    """Convert a Gemini-style response schema to a JSON Schema OpenAI accepts.

    Gemini emits uppercase JSON type names (``OBJECT``/``ARRAY``/``STRING``…) and OpenAPI's ``nullable``; OpenAI wants
    lowercase types and ``null`` in the type. Gemini-only keys (``propertyOrdering``) and ``$schema`` are dropped.
    Everything else (``properties``/``items``/``required``/``enum``) is already standard.
    """
    if not isinstance(node, dict):
        return node
    out = _map_schema({k: v for k, v in node.items() if k not in ("propertyOrdering", "$schema", "nullable")},
                      _normalize_schema)
    kind = out.get("type")
    if isinstance(kind, str):
        out["type"] = kind.lower()
    elif isinstance(kind, list):
        out["type"] = [v.lower() if isinstance(v, str) else v for v in kind]
    if node.get("nullable") is True:
        out = _with_null(out)
    return out


def _with_null(node: dict[str, Any]) -> dict[str, Any]:
    """``node`` that also accepts null."""
    if _accepts_null(node):
        return node
    kind = node.get("type")
    if isinstance(kind, str | list):
        out = {**node, "type": [*(kind if isinstance(kind, list) else [kind]), "null"]}
        if isinstance(out.get("enum"), list) and None not in out["enum"]:
            out["enum"] = [*out["enum"], None]  # an enum without null would still refuse the null the type allows
        return out
    if "anyOf" in node:
        return {**node, "anyOf": [*node["anyOf"], {"type": "null"}]}
    return {"anyOf": [node, {"type": "null"}]}


def _accepts_null(node: Any) -> bool:
    if not isinstance(node, dict):
        return False
    kind = node.get("type")
    if kind == "null" or (isinstance(kind, list) and "null" in kind):
        return True
    return any(_accepts_null(branch) for branch in node.get("anyOf") or [])


# --- strict structured outputs --------------------------------------------------------------------------------------

# Keywords strict mode refuses (Structured Outputs guide, 12-17). A schema that uses one is sent non-strict.
_STRICT_UNSUPPORTED = frozenset({
    "allOf", "not", "if", "then", "else", "dependentRequired", "dependentSchemas", "patternProperties", "oneOf",
    "unevaluatedProperties", "propertyNames", "minProperties", "maxProperties", "uniqueItems", "contains",
})
_STRICT_FORMATS = frozenset({"date-time", "time", "date", "duration", "email", "hostname", "ipv4", "ipv6", "uuid"})
_ARRAY_WRAP_KEY = "result"


class _NotStrictError(Exception):
    """The schema cannot be made strict without changing its meaning."""


def _strictify(node: Any) -> Any:
    if not isinstance(node, dict):
        return node
    if _STRICT_UNSUPPORTED & node.keys():
        raise _NotStrictError(f"uses {sorted(_STRICT_UNSUPPORTED & node.keys())}")
    kind = node.get("type")
    is_object = kind == "object" or (isinstance(kind, list) and "object" in kind) or "properties" in node
    if is_object:
        if node.get("additionalProperties", False) not in (False, None):
            raise _NotStrictError("an object with additionalProperties")
        if "properties" not in node:
            raise _NotStrictError("a free-form object")
    out = _map_schema({k: v for k, v in node.items() if k != "format"}, _strictify)
    if node.get("format") in _STRICT_FORMATS:
        out["format"] = node["format"]
    if is_object:
        required = set(node.get("required") or [])
        for name, prop in node["properties"].items():
            if name not in required:
                if _accepts_null(prop):
                    # null and "absent" would read the same after the clean-up: that changes the meaning
                    raise _NotStrictError(f"optional field {name!r} is already nullable")
                out["properties"][name] = _with_null(out["properties"][name])
        out["required"] = list(node["properties"])
        out["additionalProperties"] = False
    return out


def strict_schema(schema: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    """``(strict schema, wrapped)``, or ``(None, wrapped)`` when ``schema`` cannot be made strict without changing its
    meaning. ``schema`` is normalized first; an array (or other non-object) root is wrapped in an object under
    ``result`` (``wrapped`` True), which the reply is unwrapped from."""
    normalized, wrapped = _rooted(schema)
    try:
        return _strictify(normalized), wrapped
    except _NotStrictError as reason:
        logger.info(f"[openai] schema sent non-strict: {reason}")
        return None, wrapped


# The API refuses these at a schema's root, strict or not (400 "schema must have type 'object' and not have
# 'oneOf'/'anyOf'/'allOf'/'enum'/'const'/'not' at the top level"; seen live 12-17 on the RC3 package schemas).
_ROOT_REFUSED = ("allOf", "anyOf", "oneOf", "enum", "const", "not", "if", "then", "else")


def sendable_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """``schema`` (an object root, from ``_rooted``) as the API takes it: without the root keywords it refuses. Only
    what is sent loses them; the reply is still checked against ``schema`` itself."""
    dropped = [key for key in _ROOT_REFUSED if key in schema]
    if not dropped:
        return schema
    logger.info(f"[openai] root {dropped} left out of the sent schema; the reply is still checked against them")
    return {k: v for k, v in schema.items() if k not in _ROOT_REFUSED}


def _rooted(schema: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    normalized = _normalize_schema(schema)
    if normalized.get("type") == "object" or ("properties" in normalized and "type" not in normalized):
        return normalized, False
    defs = {k: normalized.pop(k) for k in ("$defs", "definitions") if k in normalized}
    return {"type": "object", "properties": {_ARRAY_WRAP_KEY: normalized}, "required": [_ARRAY_WRAP_KEY], **defs}, True


def _resolve(schema: Any, root: dict[str, Any]) -> Any:
    ref = schema.get("$ref") if isinstance(schema, dict) else None
    if isinstance(ref, str) and ref.startswith("#/"):
        node: Any = root
        for part in ref[2:].split("/"):
            node = node.get(part, {}) if isinstance(node, dict) else {}
        return node
    return schema


def drop_optional_nulls(value: Any, schema: Any, root: dict[str, Any] | None = None) -> Any:
    """Remove, in place, the nulls a strict reply holds for fields the original ``schema`` made optional, so callers
    see them absent as before. ``schema`` is the original (normalized) schema, not the strict one."""
    root = root if root is not None else schema
    schema = _resolve(schema, root)
    if not isinstance(schema, dict):
        return value
    if isinstance(value, dict):
        branches = [b for b in (schema.get("anyOf") or []) if isinstance(_resolve(b, root), dict)]
        if branches and "properties" not in schema:
            for branch in branches:
                resolved = _resolve(branch, root)
                if "properties" in resolved and set(value) <= set(resolved["properties"]):
                    return drop_optional_nulls(value, resolved, root)
            return value
        properties = schema.get("properties") or {}
        required = set(schema.get("required") or [])
        for name in list(value):
            if name not in properties:
                continue
            if name not in required and value[name] is None:
                del value[name]
            else:
                drop_optional_nulls(value[name], properties[name], root)
    elif isinstance(value, list):
        items = schema.get("items")
        if items is not None:
            for item in value:
                drop_optional_nulls(item, items, root)
    return value


_FENCE = re.compile(r"^```[a-zA-Z]*\s*\n?(.*?)\n?\s*```$", re.DOTALL)


def _unfence(text: str) -> str:
    """``text`` without a Markdown code fence around the whole of it (a fence inside is kept)."""
    stripped = text.strip()
    match = _FENCE.match(stripped)
    return match.group(1).strip() if match else stripped


def _validate(reply: Any, schema: dict[str, Any]) -> list[str]:
    """Schema errors of a non-strict reply (empty when it matches)."""
    from jsonschema import Draft202012Validator

    validator = Draft202012Validator(schema)
    return [f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}"[:200] for e in validator.iter_errors(reply)][:10]


# --- multimodal prompts -----------------------------------------------------------------------------------------------


def _field(obj: Any, *names: str) -> Any:
    """``obj.name`` or ``obj[name]`` for the first name present (google.genai objects or their dict form)."""
    for name in names:
        if isinstance(obj, dict):
            if obj.get(name) is not None:
                return obj[name]
        else:
            value = getattr(obj, name, None)
            if value is not None:
                return value
    return None


def _image_part(url: str) -> dict[str, Any]:
    return {"type": "image_url", "image_url": {"url": url}}


def _inline_part(data: Any, mime: str) -> dict[str, Any]:
    mime = (mime or "").lower()
    raw = data if isinstance(data, bytes | bytearray) else None
    if mime.startswith("image/"):
        encoded = base64.b64encode(raw).decode("ascii") if raw is not None else str(data)
        return _image_part(f"data:{mime};base64,{encoded}")
    if mime.startswith("text/") or mime in ("application/json",):
        text = raw.decode("utf-8") if raw is not None else base64.b64decode(str(data)).decode("utf-8")
        return {"type": "text", "text": text}
    raise OpenAIRequestError(
        f"OpenAI chat takes text and pictures only; an attached {mime or 'unknown'} part cannot be sent "
        "(a video needs the Gemini provider)")


# Gemini Files API uploads: readable only with the Gemini key, so OpenAI would fetch nothing.
_GEMINI_FILE_HOSTS = ("generativelanguage.googleapis.com",)


def _file_part(file_data: Any) -> dict[str, Any]:
    uri = str(_field(file_data, "file_uri", "fileUri") or "")
    mime = str(_field(file_data, "mime_type", "mimeType") or "").lower()
    host = uri.split("://", 1)[-1].split("/", 1)[0].lower()
    gemini_file = any(host == h or host.endswith("." + h) for h in _GEMINI_FILE_HOSTS)
    if uri.startswith("https://") and not gemini_file and (mime.startswith("image/") or not mime):
        return _image_part(uri)
    raise OpenAIRequestError(
        f"OpenAI cannot read the file {uri[:80]!r} ({mime or 'unknown type'}): a Gemini file upload or a non-picture "
        "file must be sent as text in the prompt")


def _part(part: Any) -> dict[str, Any]:
    if isinstance(part, str):
        return {"type": "text", "text": part}
    text = _field(part, "text")
    if text is not None:
        return {"type": "text", "text": str(text)}
    inline = _field(part, "inline_data", "inlineData")
    if inline is not None:
        return _inline_part(_field(inline, "data"), str(_field(inline, "mime_type", "mimeType") or ""))
    file_data = _field(part, "file_data", "fileData")
    if file_data is not None:
        return _file_part(file_data)
    raise OpenAIRequestError(f"OpenAI cannot send a prompt part of this kind: {type(part).__name__}")


def to_messages(prompt: Any, system_instruction: str | None = None) -> list[dict[str, Any]]:
    """Chat Completions messages for ``prompt`` (a string or a Gemini-style contents list), parts kept in order."""
    messages: list[dict[str, Any]] = []
    if system_instruction is not None:
        messages.append({"role": "system", "content": system_instruction})
    if isinstance(prompt, str):
        messages.append({"role": "user", "content": prompt})
        return messages
    if not isinstance(prompt, list | tuple):
        prompt = [prompt]
    loose: list[dict[str, Any]] = []  # bare parts (no Content around them) form one user message
    for item in prompt:
        parts = _field(item, "parts") if not isinstance(item, str) else None
        if parts is None:
            loose.append(_part(item))
            continue
        if loose:
            messages.append({"role": "user", "content": loose})
            loose = []
        role = "assistant" if str(_field(item, "role") or "user") == "model" else "user"
        content = [_part(p) for p in parts]
        if role == "assistant":
            if any(c["type"] != "text" for c in content):
                raise OpenAIRequestError("OpenAI takes no picture in an assistant turn")
            messages.append({"role": role, "content": "".join(c["text"] for c in content)})
        else:
            messages.append({"role": role, "content": content})
    if loose:
        messages.append({"role": "user", "content": loose})
    return messages


# --- client and errors -------------------------------------------------------------------------------------------------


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
# against gpt-5.5, gpt-5.6-luna and gpt-6.2-sol (12-17 probe); the o-series behaves the same way.
_NO_TEMPERATURE_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4")


def _supports_temperature(model: str) -> bool:
    """Whether ``model`` accepts a caller-supplied temperature.

    ``gpt-5-chat-latest`` and friends are non-reasoning variants that do accept it,
    but they are not used as stage presets, so the prefix test stays conservative:
    when in doubt we omit the parameter and take the provider default.
    """
    return not model.startswith(_NO_TEMPERATURE_PREFIXES)


def _is_transient(exc: BaseException) -> bool:
    """Worth one more try: a timeout, a dropped connection, a rate limit (not an exhausted quota) or a server error."""
    described = describe_error(exc)
    if described["error_kind"] in ("timeout", "connection"):
        return True
    status = described["http_status"]
    if status == 429:
        return "insufficient_quota" not in str(exc)
    if status is not None:
        return status in (500, 502, 503, 504)
    normalized = str(exc).lower()
    return any(s in normalized for s in ("overloaded", "rate limit", "timeout", "temporarily"))


# Process-wide client: one httpx pool for every call (a client per call opened a pool that was never closed).
_CLIENT: Any = None


def _shared_client() -> Any:
    global _CLIENT
    if _CLIENT is None:
        from openai import AsyncOpenAI

        # Retries are ours (below), so each one is recorded as its own attempt.
        _CLIENT = AsyncOpenAI(api_key=_resolve_api_key(), max_retries=0)
    return _CLIENT


class OpenAILLMProvider(LLMProvider):
    """Structured-output text and vision provider backed by OpenAI Chat Completions."""

    @property
    def id(self) -> str:
        return "openai"

    def _client(self) -> Any:
        return _shared_client()

    async def _chat(
        self,
        model: str,
        prompt: Any,
        *,
        system_instruction: str | None,
        temperature: float | None,
        max_output_tokens: int | None,
        response_format: dict | None,
        reasoning_effort: str | None,
        max_retries: int,
        initial_delay_ms: int,
        meta: dict | None,
    ) -> tuple[str, Usage, list[dict[str, Any]] | None]:
        """One logical call: ``(reply text, usage, attempts list)``. Refuses an unsendable request before any call."""
        stage = (meta or {}).get("stage", "unknown")
        prompt_version = (meta or {}).get("prompt_version", "unknown")
        try:
            check_reasoning_effort(model, reasoning_effort)
        except ValueError as exc:
            raise OpenAIRequestError(str(exc)) from exc
        messages = to_messages(prompt, system_instruction)

        kwargs: dict[str, Any] = {"model": model, "messages": messages}
        if temperature is not None and _supports_temperature(model):
            kwargs["temperature"] = temperature
        elif temperature is not None:
            logger.debug(f"[openai] dropping temperature={temperature} — {model} only accepts the default")
        if max_output_tokens is not None:
            # `max_tokens` is deprecated in the OpenAI SDK and rejected by reasoning
            # models; `max_completion_tokens` is accepted by every current chat model.
            kwargs["max_completion_tokens"] = max_output_tokens
        if response_format is not None:
            kwargs["response_format"] = response_format
        if reasoning_effort is not None:
            kwargs["reasoning_effort"] = reasoning_effort

        attempts = attempts_list(meta)
        client = self._client()
        t_start = time.monotonic()
        delay_ms = initial_delay_ms
        total = max(1, max_retries)
        for attempt in range(total):
            started_at = now_iso()
            try:
                response = await client.chat.completions.create(**kwargs)
            except Exception as exc:  # noqa: BLE001
                record_attempt(attempts, provider="openai", model=model, started_at=started_at, error=exc)
                if _is_transient(exc) and attempt < total - 1:
                    logger.warning(f"[openai] transient error (stage={stage}), retrying in {delay_ms}ms: {exc}")
                    await asyncio.sleep(delay_ms / 1000)
                    delay_ms *= 2
                    continue
                log_ai_call(stage=stage, prompt_version=prompt_version, model=model,
                            latency_ms=(time.monotonic() - t_start) * 1000, status="error", error=str(exc))
                raise
            usage = Usage.from_openai(getattr(response, "usage", None))
            usage.model = getattr(response, "model", None) or model
            request_id = getattr(response, "_request_id", None)
            usage.request_id = request_id if isinstance(request_id, str) else None
            choice = (getattr(response, "choices", None) or [None])[0]
            message = getattr(choice, "message", None)
            refusal = getattr(message, "refusal", None)
            text = getattr(message, "content", None) or ""
            finish = getattr(choice, "finish_reason", None)
            problem = None
            if isinstance(refusal, str) and refusal:
                problem = f"the model refused: {refusal[:300]}"
            elif finish == "length":
                problem = "the reply was cut off at the output limit"
            elif choice is None:
                problem = "the reply had no choices"
            if problem:
                record_attempt(attempts, provider="openai", model=model, started_at=started_at, usage=usage,
                               error=problem, error_kind="invalid_reply", http_status=200)
                log_ai_call(stage=stage, prompt_version=prompt_version, model=model,
                            latency_ms=(time.monotonic() - t_start) * 1000, status="error", error=problem)
                raise OpenAIReplyError(f"OpenAI {model}: {problem}", usage=usage, raw_text=text or refusal or None)
            record_attempt(attempts, provider="openai", model=model, started_at=started_at, usage=usage,
                           http_status=200)
            log_ai_call(stage=stage, prompt_version=prompt_version, model=model,
                        latency_ms=(time.monotonic() - t_start) * 1000, status="success")
            return text, usage, attempts
        raise RuntimeError("OpenAI call failed.")  # unreachable: the last attempt returns or raises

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
        reasoning_effort: str | None = None,
        validate_reply: bool = True,
        **_ignored: Any,  # Gemini-only options (schema_format)
    ) -> tuple[Any, Usage]:
        """``validate_reply=False``: a non-strict reply is returned as parsed, unchecked, for a caller that checks it
        itself (RC3's validator, as on Gemini), so a reply that fails the schema still comes back with its usage.
        A refusal, a cut-off reply or one that is not JSON raises ``OpenAIReplyError`` carrying ``usage`` and
        ``raw_text`` either way."""
        if file_uri is not None:
            raise OpenAIRequestError(
                "OpenAI cannot read an uploaded file (file_uri); send the file's text in the prompt instead.")

        strict, wrapped = strict_schema(response_schema)
        original, _ = _rooted(response_schema)
        name = re.sub(r"[^a-zA-Z0-9_-]", "_", str((meta or {}).get("stage") or "response"))[:64] or "response"
        response_format = {
            "type": "json_schema",
            "json_schema": {"name": name, "schema": strict if strict is not None else sendable_schema(original),
                            "strict": strict is not None},
        }
        text, usage, attempts = await self._chat(
            model,
            prompt,
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            response_format=response_format,
            reasoning_effort=reasoning_effort,
            max_retries=max_retries,
            initial_delay_ms=initial_delay_ms,
            meta=meta,
        )
        # A strict reply is JSON as sent (a backtick inside a string is content); otherwise only a fence around the
        # whole reply is taken off.
        cleaned = text.strip() if strict is not None else _unfence(text)
        try:
            result = json.loads(cleaned)
            if strict is not None:
                drop_optional_nulls(result, original)
                errors: list[str] = []
            else:
                errors = _validate(result, original) if validate_reply else []
        except json.JSONDecodeError as exc:
            errors = [f"not JSON: {exc}"]
        if errors:
            # Billed: the last recorded attempt answered. Mark it unusable so the ledger counts it as a charged failure.
            if attempts:
                attempts[-1].update({"status": "failed", "error_kind": "invalid_reply",
                                     "error": "Reply does not match the schema: " + "; ".join(errors)})
            raise OpenAIReplyError(f"OpenAI {model} reply does not match the schema: " + "; ".join(errors),
                                   usage=usage, raw_text=text)
        if wrapped:
            result = result.get(_ARRAY_WRAP_KEY)
        return result, usage

    async def generate_text(
        self,
        model: str,
        prompt: Any,
        *,
        api_key: str,
        system_instruction: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        thinking_budget: int | None = None,  # unused: no Gemini-style thinking toggle here
        max_retries: int = 1,
        initial_delay_ms: int = 2000,
        meta: dict | None = None,
        reasoning_effort: str | None = None,
    ) -> tuple[str, Usage]:
        text, usage, _ = await self._chat(
            model,
            prompt,
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            response_format=None,
            reasoning_effort=reasoning_effort,
            max_retries=max_retries,
            initial_delay_ms=initial_delay_ms,
            meta=meta,
        )
        return text, usage


def reset_client_for_tests() -> None:
    """Forget the process-wide client (a test that changes the key builds a fresh one)."""
    global _CLIENT
    _CLIENT = None


__all__ = [
    "OpenAILLMProvider",
    "OpenAIReplyError",
    "OpenAIRequestError",
    "drop_optional_nulls",
    "strict_schema",
    "to_messages",
    "reset_client_for_tests",
]
