"""12-17 (OpenAI migration): the OpenAI text and vision provider. No network: the SDK client is a stand-in that
records each request and answers from a script (a reply object or an exception per call)."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import pytest
from google.genai import types

from app.providers.llm import openai as mod
from app.providers.llm.openai import (
    OpenAILLMProvider,
    OpenAIReplyError,
    OpenAIRequestError,
    drop_optional_nulls,
    strict_schema,
    to_messages,
)

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "verdict": {"type": "STRING", "enum": ["pass", "fail"]},
        "note": {"type": "STRING"},
        "items": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {"name": {"type": "STRING"},
                                                                              "hint": {"type": "STRING"}},
                                             "required": ["name"]}},
    },
    "required": ["verdict", "items"],
    "propertyOrdering": ["verdict", "note", "items"],
}


def _reply(content: str, *, finish="stop", refusal=None, request_id="req_abc", prompt=1000, completion=500,
           cached=200, reasoning=300, image=64):
    usage = SimpleNamespace(
        prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion,
        prompt_tokens_details=SimpleNamespace(cached_tokens=cached, image_tokens=image),
        completion_tokens_details=SimpleNamespace(reasoning_tokens=reasoning),
    )
    message = SimpleNamespace(content=content, refusal=refusal)
    reply = SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish)], usage=usage,
                            model="gpt-6.2-sol")
    reply._request_id = request_id
    return reply


class _StatusError(Exception):
    """Shaped like openai.APIStatusError: the provider reads ``status_code`` and ``request_id``."""

    def __init__(self, status: int, message: str = "error"):
        super().__init__(message)
        self.status_code = status
        self.request_id = "req_err"


class _Client:
    def __init__(self, script):
        self.script = list(script)
        self.sent: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.sent.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def client(monkeypatch):
    holder = {}

    def _make(*script):
        holder["client"] = _Client(script)
        monkeypatch.setattr(mod, "_shared_client", lambda: holder["client"])
        return holder["client"]

    async def _no_sleep(_seconds):
        return None

    monkeypatch.setattr(mod.asyncio, "sleep", _no_sleep)
    monkeypatch.setattr(mod, "log_ai_call", lambda **k: None)
    return _make


async def _structured(prompt="Judge this invented scene.", schema=SCHEMA, **kwargs):
    return await OpenAILLMProvider().generate_structured("gpt-6.2-sol", prompt, schema, api_key="", **kwargs)


# --- multimodal prompts -----------------------------------------------------------------------------------------------


def test_gemini_contents_become_image_url_parts_in_order_with_labels():
    prompt = [types.Content(role="user", parts=[
        types.Part.from_text(text="Reference A: the hero's face"),
        types.Part.from_bytes(data=PNG, mime_type="image/png"),
        types.Part.from_text(text="Reference B: the invented room"),
        types.Part.from_bytes(data=PNG, mime_type="image/jpeg"),
        types.Part.from_text(text="Does the frame match?"),
    ])]
    messages = to_messages(prompt, "Be strict.")
    assert messages[0] == {"role": "system", "content": "Be strict."}
    content = messages[1]["content"]
    assert [c["type"] for c in content] == ["text", "image_url", "text", "image_url", "text"]
    assert content[0]["text"] == "Reference A: the hero's face"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert content[3]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert content[4]["text"] == "Does the frame match?"


def test_dict_parts_and_bare_parts_are_mapped():
    prompt = ["Label one", {"inline_data": {"data": PNG, "mime_type": "image/webp"}}, {"text": "after"}]
    content = to_messages(prompt)[0]["content"]
    assert [c["type"] for c in content] == ["text", "image_url", "text"]


def test_text_file_parts_are_inlined_and_video_is_refused():
    content = to_messages([types.Part.from_bytes(data="이야기 본문".encode(), mime_type="text/plain")])[0]["content"]
    assert content == [{"type": "text", "text": "이야기 본문"}]
    with pytest.raises(OpenAIRequestError, match="video"):
        to_messages([types.Part.from_bytes(data=b"\x00", mime_type="video/mp4")])
    with pytest.raises(OpenAIRequestError):
        to_messages([types.Part.from_uri(file_uri="https://generativelanguage.googleapis.com/v1/files/x",
                                         mime_type="text/plain")])


def test_a_model_turn_becomes_an_assistant_message():
    prompt = [types.Content(role="user", parts=[types.Part.from_text(text="q")]),
              types.Content(role="model", parts=[types.Part.from_text(text="a")])]
    assert [m["role"] for m in to_messages(prompt)] == ["user", "assistant"]


# --- schemas ------------------------------------------------------------------------------------------------------------


def test_strict_schema_requires_every_field_and_makes_optional_ones_nullable():
    strict, wrapped = strict_schema(SCHEMA)
    assert not wrapped
    assert strict["additionalProperties"] is False
    assert strict["required"] == ["verdict", "note", "items"]
    assert strict["properties"]["note"]["type"] == ["string", "null"]
    assert strict["properties"]["verdict"]["type"] == "string"
    item = strict["properties"]["items"]["items"]
    assert item["required"] == ["name", "hint"] and item["additionalProperties"] is False
    assert "propertyOrdering" not in json.dumps(strict)


def test_a_property_named_like_a_keyword_is_kept():
    strict, _ = strict_schema({"type": "object", "properties": {"type": {"type": "string"},
                                                                "format": {"type": "string"}},
                               "required": ["type", "format"]})
    assert set(strict["properties"]) == {"type", "format"}


def test_a_schema_that_cannot_be_strict_is_sent_non_strict():
    assert strict_schema({"type": "object", "properties": {"a": {"type": "object"}}})[0] is None
    assert strict_schema({"type": "object", "properties": {"a": {"type": "string"}},
                          "additionalProperties": True})[0] is None


def test_an_array_root_is_wrapped():
    strict, wrapped = strict_schema({"type": "array", "items": {"type": "string"}})
    assert wrapped and strict["required"] == ["result"]


def test_drop_optional_nulls_removes_only_optional_nulls():
    normalized, _ = mod._rooted(SCHEMA)
    reply = {"verdict": "pass", "note": None, "items": [{"name": "x", "hint": None}]}
    assert drop_optional_nulls(reply, normalized) == {"verdict": "pass", "items": [{"name": "x"}]}


# --- calls ------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_strict_call_shape_effort_and_no_temperature(client):
    c = client(_reply(json.dumps({"verdict": "pass", "note": None, "items": [{"name": "a", "hint": None}]})))
    result, usage = await _structured(temperature=0.2, reasoning_effort="medium", max_output_tokens=4000,
                                      meta={"stage": "rc3_visual_qa", "prompt_version": "v1"})
    assert result == {"verdict": "pass", "items": [{"name": "a"}]}
    sent = c.sent[0]
    assert "temperature" not in sent  # gpt-6* rejects it
    assert sent["reasoning_effort"] == "medium"
    assert sent["max_completion_tokens"] == 4000
    assert sent["response_format"]["json_schema"]["strict"] is True
    assert sent["response_format"]["json_schema"]["name"] == "rc3_visual_qa"


@pytest.mark.asyncio
async def test_a_bad_effort_raises_before_any_call(client):
    c = client()
    with pytest.raises(OpenAIRequestError):
        await _structured(reasoning_effort="none")  # Sol has no "none"
    assert c.sent == []


@pytest.mark.asyncio
async def test_file_uri_is_refused_before_any_call(client):
    c = client()
    with pytest.raises(OpenAIRequestError):
        await _structured(file_uri="files/abc")
    assert c.sent == []


@pytest.mark.asyncio
async def test_usage_has_the_breakdown_and_the_request_id(client):
    client(_reply(json.dumps({"verdict": "pass", "note": "ok", "items": []})))
    _, usage = await _structured()
    assert (usage.input_tokens, usage.output_tokens, usage.total_tokens) == (1000, 500, 1500)
    assert (usage.cached_input_tokens, usage.reasoning_tokens, usage.input_image_tokens) == (200, 300, 64)
    assert (usage.provider, usage.model, usage.request_id) == ("openai", "gpt-6.2-sol", "req_abc")
    assert usage.thinking_tokens == 0  # reasoning is inside output_tokens


@pytest.mark.asyncio
async def test_non_strict_reply_is_validated(client):
    loose = {"type": "object", "properties": {"a": {"type": "object"}}, "required": ["a"]}
    client(_reply(json.dumps({"b": 1})))
    attempts: list = []
    with pytest.raises(OpenAIReplyError):
        await _structured(schema=loose, meta={"stage": "s", "attempts": attempts})
    assert attempts[-1]["status"] == "failed" and attempts[-1]["error_kind"] == "invalid_reply"
    assert attempts[-1]["usage"] is not None  # billed: the ledger books it as a charged failure


@pytest.mark.asyncio
async def test_attempts_on_success(client):
    client(_reply(json.dumps({"verdict": "pass", "note": "ok", "items": []})))
    attempts: list = []
    await _structured(meta={"stage": "s", "attempts": attempts})
    assert len(attempts) == 1
    a = attempts[0]
    assert (a["attempt"], a["provider"], a["model"], a["status"], a["request_id"]) == (
        1, "openai", "gpt-6.2-sol", "completed", "req_abc")
    assert a["error"] is None and a["started_at"] and a["ended_at"]


@pytest.mark.asyncio
async def test_attempts_on_retry_then_success(client):
    c = client(_StatusError(503, "overloaded"), _reply(json.dumps({"verdict": "fail", "note": "x", "items": []})))
    attempts: list = []
    result, _ = await _structured(meta={"stage": "s", "attempts": attempts})
    assert result["verdict"] == "fail" and len(c.sent) == 2
    assert [a["status"] for a in attempts] == ["failed", "completed"]
    assert attempts[0]["http_status"] == 503 and attempts[0]["error_kind"] == "http"
    assert attempts[0]["usage"] is None


@pytest.mark.asyncio
async def test_attempts_on_failure_without_retry(client):
    c = client(_StatusError(400, "bad request"))
    attempts: list = []
    with pytest.raises(_StatusError):
        await _structured(meta={"stage": "s", "attempts": attempts})
    assert len(c.sent) == 1
    assert [a["status"] for a in attempts] == ["failed"]


@pytest.mark.asyncio
async def test_an_exhausted_quota_is_not_retried(client):
    c = client(_StatusError(429, "insufficient_quota"))
    with pytest.raises(_StatusError):
        await _structured()
    assert len(c.sent) == 1


@pytest.mark.asyncio
async def test_a_refusal_or_cut_reply_fails_with_usage_recorded(client):
    client(_reply("", refusal="I can't help with that"))
    attempts: list = []
    with pytest.raises(OpenAIReplyError, match="refused"):
        await _structured(meta={"stage": "s", "attempts": attempts})
    assert attempts[0]["error_kind"] == "invalid_reply" and attempts[0]["usage"]
    client(_reply('{"verdict": "pa', finish="length"))
    with pytest.raises(OpenAIReplyError, match="output limit"):
        await _structured()


@pytest.mark.asyncio
async def test_no_attempts_list_is_created_when_the_caller_gives_none(client):
    client(_reply(json.dumps({"verdict": "pass", "note": "ok", "items": []})))
    meta = {"stage": "s"}
    await _structured(meta=meta)
    assert "attempts" not in meta


@pytest.mark.asyncio
async def test_generate_text(client):
    c = client(_reply("plain answer"))
    text, usage = await OpenAILLMProvider().generate_text("gpt-6.1-terra", "Say hi", api_key="",
                                                          reasoning_effort="none")
    assert text == "plain answer" and usage.request_id == "req_abc"
    assert "response_format" not in c.sent[0] and c.sent[0]["reasoning_effort"] == "none"


# --- round 2 (review of 1562fb8b5..9ccded175) ----------------------------------------------------------------------

ALL_OF = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"],
          "allOf": [{"required": ["a"]}]}


def test_a_nullable_enum_accepts_null_in_its_enum_too():
    strict, _ = strict_schema({"type": "object", "properties": {"mood": {"type": "string", "enum": ["calm", "dark"]},
                                                                "kind": {"type": ["string"], "enum": ["x"]}}})
    assert strict["properties"]["mood"]["enum"] == ["calm", "dark", None]
    assert strict["properties"]["kind"] == {"type": ["string", "null"], "enum": ["x", None]}


def test_a_gemini_files_api_uri_is_refused():
    with pytest.raises(OpenAIRequestError):
        to_messages([types.Part.from_uri(
            file_uri="https://generativelanguage.googleapis.com/v1beta/files/abc123", mime_type="image/png")])
    content = to_messages([types.Part.from_uri(file_uri="https://cdn.example.com/a.png", mime_type="image/png")])
    assert content[0]["content"][0]["type"] == "image_url"


@pytest.mark.asyncio
async def test_backticks_inside_a_strict_reply_are_kept(client):
    client(_reply(json.dumps({"verdict": "pass", "note": "say ```hi``` twice", "items": []})))
    result, _ = await _structured()
    assert result["note"] == "say ```hi``` twice"


@pytest.mark.asyncio
async def test_a_fenced_non_strict_reply_is_unfenced(client):
    client(_reply("```json\n" + json.dumps({"a": "x"}) + "\n```"))
    result, _ = await _structured(schema=ALL_OF)
    assert result == {"a": "x"}


@pytest.mark.asyncio
async def test_validate_reply_false_returns_a_reply_that_fails_the_schema(client):
    client(_reply(json.dumps({"b": 1})))
    result, usage = await _structured(schema=ALL_OF, validate_reply=False)
    assert result == {"b": 1} and usage.input_tokens == 1000
    client(_reply(json.dumps({"b": 1})))
    with pytest.raises(OpenAIReplyError):
        await _structured(schema=ALL_OF)  # validated by default


@pytest.mark.asyncio
async def test_unusable_replies_carry_their_usage_and_text(client):
    client(_reply("not json at all"))
    with pytest.raises(OpenAIReplyError) as caught:
        await _structured(schema=ALL_OF, validate_reply=False)
    assert caught.value.usage.input_tokens == 1000 and caught.value.raw_text == "not json at all"
    client(_reply('{"a": "cut', finish="length"))
    with pytest.raises(OpenAIReplyError) as caught:
        await _structured(schema=ALL_OF, validate_reply=False)
    assert caught.value.usage.output_tokens == 500 and caught.value.raw_text == '{"a": "cut'
    client(_reply("", refusal="I can't help with that"))
    with pytest.raises(OpenAIReplyError) as caught:
        await _structured()
    assert caught.value.usage is not None and "can't help" in caught.value.raw_text
