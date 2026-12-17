"""12-17 (CONTRACTS §6): the Gemini and Anthropic text providers and the OpenAI image provider record one attempt per
call actually made (success, retry then success, failure). No network: every client is a stand-in."""

from __future__ import annotations

import base64
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.providers.image import openai as image_mod
from app.providers.image.base import ImageGenerateRequest
from app.providers.image.gemini import IMAGE_MODEL_USED, IMAGE_USAGE
from app.providers.llm import anthropic as anthropic_mod
from app.providers.llm import gemini as gemini_mod

KEYS = {"attempt", "provider", "model", "status", "usage", "error", "error_kind", "http_status", "request_id",
        "started_at", "ended_at"}
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


async def _no_sleep(_seconds):
    return None


# --- Gemini -----------------------------------------------------------------------------------------------------------


def _gemini_reply(text='{"ok": true}', response_id="gem_1"):
    usage = SimpleNamespace(prompt_token_count=100, candidates_token_count=20, thoughts_token_count=5,
                            total_token_count=125)
    return SimpleNamespace(text=text, parsed=None, usage_metadata=usage, response_id=response_id, candidates=[])


class _GeminiClient:
    def __init__(self, *script):
        self.script = list(script)
        self.calls = 0
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._generate))

    async def _generate(self, **kwargs):
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def gemini_quiet(monkeypatch):
    monkeypatch.setattr(gemini_mod.asyncio, "sleep", _no_sleep)
    monkeypatch.setattr(gemini_mod, "log_ai_call", lambda **k: None)


async def _gemini(client, attempts):
    return await gemini_mod.generate_structured_with_client(
        client, "gemini-3.8-flash", "An invented prompt.", {"type": "OBJECT", "properties": {}},
        max_retries=3, initial_delay_ms=1, meta={"stage": "s", "attempts": attempts})


@pytest.mark.asyncio
async def test_gemini_success(gemini_quiet):
    attempts: list = []
    result, _ = await _gemini(_GeminiClient(_gemini_reply()), attempts)
    assert result == {"ok": True}
    assert len(attempts) == 1 and set(attempts[0]) == KEYS
    a = attempts[0]
    assert (a["provider"], a["model"], a["status"], a["request_id"]) == ("gemini", "gemini-3.8-flash", "completed",
                                                                         "gem_1")
    assert (a["usage"].input_tokens, a["usage"].thinking_tokens, a["usage"].provider) == (100, 5, "gemini")


@pytest.mark.asyncio
async def test_gemini_retry_then_success(gemini_quiet):
    attempts: list = []
    client = _GeminiClient(RuntimeError("503 UNAVAILABLE"), _gemini_reply())
    await _gemini(client, attempts)
    assert client.calls == 2
    assert [a["status"] for a in attempts] == ["failed", "completed"]
    assert [a["attempt"] for a in attempts] == [1, 2]


@pytest.mark.asyncio
async def test_gemini_failure(gemini_quiet):
    attempts: list = []
    with pytest.raises(RuntimeError):
        await _gemini(_GeminiClient(RuntimeError("400 INVALID_ARGUMENT")), attempts)
    assert [a["status"] for a in attempts] == ["failed"]
    assert attempts[0]["usage"] is None and "INVALID_ARGUMENT" in attempts[0]["error"]


@pytest.mark.asyncio
async def test_gemini_json_repair_call_is_its_own_attempt(gemini_quiet):
    attempts: list = []
    client = _GeminiClient(_gemini_reply("{not json at all"), _gemini_reply('{"ok": 1}', response_id="gem_2"))
    result, _ = await _gemini(client, attempts)
    assert result == {"ok": 1} and client.calls == 2
    assert [a["status"] for a in attempts] == ["completed", "completed"]
    assert attempts[1]["request_id"] == "gem_2"


# --- Anthropic --------------------------------------------------------------------------------------------------------


class _Stream:
    def __init__(self, item):
        self._item = item

    async def __aenter__(self):
        if isinstance(self._item, Exception):
            raise self._item
        return self

    async def __aexit__(self, *exc):
        return False

    async def get_final_message(self):
        return self._item


class _OverloadedError(Exception):
    def __init__(self):
        super().__init__("overloaded")
        self.status_code = 529


def _anthropic_message():
    return SimpleNamespace(
        id="msg_1", content=[SimpleNamespace(type="tool_use", input={"ok": True})],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_creation_input_tokens=0,
                              cache_read_input_tokens=0),
    )


async def _anthropic(monkeypatch, *script):
    monkeypatch.setattr(anthropic_mod.asyncio, "sleep", _no_sleep)
    monkeypatch.setattr(anthropic_mod, "log_ai_call", lambda **k: None)
    client = MagicMock()
    client.messages.stream = MagicMock(side_effect=[_Stream(i) for i in script])
    provider = anthropic_mod.AnthropicLLMProvider()
    provider._client = lambda max_retries: client
    attempts: list = []
    try:
        await provider.generate_structured("claude-sonnet-5-5", "An invented prompt.",
                                           {"type": "OBJECT", "properties": {}}, api_key="", max_retries=3,
                                           initial_delay_ms=1, meta={"stage": "s", "attempts": attempts})
    except Exception as exc:  # noqa: BLE001
        return attempts, exc
    return attempts, None


@pytest.mark.asyncio
async def test_anthropic_success(monkeypatch):
    attempts, error = await _anthropic(monkeypatch, _anthropic_message())
    assert error is None and len(attempts) == 1 and set(attempts[0]) == KEYS
    assert (attempts[0]["provider"], attempts[0]["status"], attempts[0]["request_id"]) == ("anthropic", "completed",
                                                                                           "msg_1")


@pytest.mark.asyncio
async def test_anthropic_retry_then_success(monkeypatch):
    attempts, error = await _anthropic(monkeypatch, _OverloadedError(), _anthropic_message())
    assert error is None
    assert [a["status"] for a in attempts] == ["failed", "completed"]
    assert attempts[0]["http_status"] == 529


@pytest.mark.asyncio
async def test_anthropic_failure(monkeypatch):
    attempts, error = await _anthropic(monkeypatch, ValueError("bad request"))
    assert isinstance(error, ValueError)
    assert [a["status"] for a in attempts] == ["failed"]


# --- OpenAI image -----------------------------------------------------------------------------------------------------


class _Reply:
    def __init__(self, status, body):
        self.status_code, self._body = status, body
        self.headers = {"x-request-id": "req_img"}
        self.text = str(body)

    def json(self):
        return self._body


class _NoLimit:
    async def __aenter__(self):
        return None

    async def __aexit__(self, *a):
        return False


def _image_client(reply):
    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, **kwargs):
            if isinstance(reply, Exception):
                raise reply
            return reply

    return _Client


@pytest.fixture
def image_env(monkeypatch):
    settings = SimpleNamespace(image_draw_provider="openai", openai_api_key="sk-test-not-real",
                               openai_image_quality="high")
    monkeypatch.setattr(image_mod, "get_settings", lambda: settings)
    monkeypatch.setattr(image_mod, "distributed_rate_limit", lambda name: _NoLimit())
    monkeypatch.setattr(image_mod, "log_ai_call", lambda **k: None)
    model, usage = IMAGE_MODEL_USED.set(None), IMAGE_USAGE.set(None)
    yield monkeypatch
    IMAGE_MODEL_USED.reset(model)
    IMAGE_USAGE.reset(usage)


def _draw_request():
    return ImageGenerateRequest(prompt="An invented lighthouse at dusk.", aspect_ratio="16:9", stage="rc3_frame")


@pytest.mark.asyncio
async def test_image_success_records_one_attempt_and_the_breakdown(image_env):
    body = {"data": [{"b64_json": base64.b64encode(PNG).decode()}],
            "usage": {"input_tokens": 900, "output_tokens": 2000,
                      "input_tokens_details": {"text_tokens": 100, "image_tokens": 800, "cached_tokens": 0}}}
    image_env.setattr(image_mod.httpx, "AsyncClient", _image_client(_Reply(200, body)))
    assert await image_mod.openai_image_provider.generate_image(_draw_request(), "") == PNG
    usage = IMAGE_USAGE.get()
    assert (usage["inputTextTokens"], usage["inputImageTokens"], usage["requestId"]) == (100, 800, "req_img")
    assert [a["status"] for a in usage["attempts"]] == ["completed"]
    assert set(usage["attempts"][0]) == KEYS


@pytest.mark.asyncio
async def test_image_http_failure_records_a_failed_attempt(image_env):
    image_env.setattr(image_mod.httpx, "AsyncClient", _image_client(_Reply(500, {"error": {"message": "boom"}})))
    with pytest.raises(Exception):
        await image_mod.openai_image_provider.generate_image(_draw_request(), "")
    attempts = IMAGE_USAGE.get()["attempts"]
    assert [(a["status"], a["error_kind"], a["http_status"]) for a in attempts] == [("failed", "http", 500)]


@pytest.mark.asyncio
async def test_image_connection_failure_records_a_failed_attempt(image_env):
    image_env.setattr(image_mod.httpx, "AsyncClient", _image_client(image_mod.httpx.ConnectError("down")))
    with pytest.raises(Exception):
        await image_mod.openai_image_provider.generate_image(_draw_request(), "")
    attempts = IMAGE_USAGE.get()["attempts"]
    assert [a["status"] for a in attempts] == ["failed"] and attempts[0]["error_kind"] == "connection"


@pytest.mark.asyncio
async def test_image_reply_without_a_picture_is_an_invalid_reply(image_env):
    image_env.setattr(image_mod.httpx, "AsyncClient", _image_client(_Reply(200, {"data": []})))
    with pytest.raises(Exception):
        await image_mod.openai_image_provider.generate_image(_draw_request(), "")
    assert IMAGE_USAGE.get()["attempts"][0]["error_kind"] == "invalid_reply"
