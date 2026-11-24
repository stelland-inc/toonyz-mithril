"""ElevenLabs STT client (#1009), httpx mocked."""

from __future__ import annotations

import contextlib

import httpx
import pytest

from app.services import stt


class _FakeClient:
    last: dict = {}
    response: httpx.Response

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, **kwargs):
        _FakeClient.last = {"url": url, **kwargs}
        return _FakeClient.response


@pytest.fixture(autouse=True)
def _patch(monkeypatch):
    @contextlib.asynccontextmanager
    async def no_limit(_name):
        yield

    monkeypatch.setattr(stt, "distributed_rate_limit", no_limit)
    monkeypatch.setattr(stt.httpx, "AsyncClient", _FakeClient)


@pytest.mark.asyncio
async def test_returns_words_only_with_float_times():
    _FakeClient.response = httpx.Response(200, json={"words": [
        {"text": "감히", "start": 0.3, "end": 0.44, "type": "word"},
        {"text": " ", "start": 0.44, "end": 0.5, "type": "spacing"},
        {"text": "(laughs)", "start": 0.5, "end": 0.9, "type": "audio_event"},
        {"text": "해?", "start": 1, "end": 2, "type": "word"},
    ]})
    words = await stt.transcribe_words(b"wav", "key")
    assert words == [
        {"text": "감히", "start": 0.3, "end": 0.44},
        {"text": "해?", "start": 1.0, "end": 2.0},
    ]


@pytest.mark.asyncio
async def test_request_shape():
    _FakeClient.response = httpx.Response(200, json={"words": []})
    assert await stt.transcribe_words(b"wav", "secret", language_code="eng") == []
    sent = _FakeClient.last
    assert sent["url"] == stt.ELEVENLABS_STT_URL
    assert sent["headers"] == {"xi-api-key": "secret"}
    assert sent["data"] == {
        "model_id": "scribe_v1",
        "language_code": "eng",
        "timestamps_granularity": "word",
    }
    assert sent["files"]["file"][1] == b"wav"


@pytest.mark.asyncio
async def test_error_status_raises(monkeypatch):
    from app.core import http_retry

    monkeypatch.setattr(http_retry, "RETRY_BASE_SEC", 0.0)  # audio V0: 429 is retried first
    _FakeClient.response = httpx.Response(429, text="slow down")
    with pytest.raises(RuntimeError, match="STT error 429"):
        await stt.transcribe_words(b"wav", "key")
