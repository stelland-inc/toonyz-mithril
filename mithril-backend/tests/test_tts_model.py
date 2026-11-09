"""TTS model_id parameter and the v3 lip-sync cache keys (#1009)."""

from __future__ import annotations

import contextlib
import json

import httpx
import pytest

from app.core import dialogue_mux
from app.services import tts


class _FakeClient:
    sent: dict = {}

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, **kwargs):
        _FakeClient.sent = {"url": url, **kwargs}
        return httpx.Response(200, content=b"mp3")


@pytest.fixture
def fake_http(monkeypatch):
    @contextlib.asynccontextmanager
    async def no_limit(_name):
        yield

    monkeypatch.setattr(tts, "distributed_rate_limit", no_limit)
    monkeypatch.setattr(tts.httpx, "AsyncClient", _FakeClient)


@pytest.mark.asyncio
async def test_default_model_is_unchanged(fake_http):
    assert await tts.synthesize_dialogue("안녕", "voice1", "key") == b"mp3"
    assert _FakeClient.sent["json"] == {"text": "안녕", "model_id": "eleven_multilingual_v2"}
    assert _FakeClient.sent["url"].endswith("/voice1")


@pytest.mark.asyncio
async def test_v3_model_is_passed_through(fake_http):
    await tts.synthesize_dialogue(
        "[angry] 안녕", "voice1", "key", model_id=tts.ELEVENLABS_V3_MODEL_ID
    )
    assert _FakeClient.sent["json"] == {"text": "[angry] 안녕", "model_id": "eleven_v3"}


def test_cache_hash_changes_with_every_input():
    base = dialogue_mux.lipsync_cache_hash("안녕", "v1", "eleven_v3", "[angry]")
    assert base == dialogue_mux.lipsync_cache_hash("안녕", "v1", "eleven_v3", "[angry]")
    assert len(base) == 32
    for other in (
        dialogue_mux.lipsync_cache_hash("안녕!", "v1", "eleven_v3", "[angry]"),
        dialogue_mux.lipsync_cache_hash("안녕", "v2", "eleven_v3", "[angry]"),
        dialogue_mux.lipsync_cache_hash("안녕", "v1", "eleven_multilingual_v2", "[angry]"),
        dialogue_mux.lipsync_cache_hash("안녕", "v1", "eleven_v3", "[sad]"),
        dialogue_mux.lipsync_cache_hash("안녕", "v1", "eleven_v3", ""),
    ):
        assert other != base


def test_cache_hash_has_no_field_boundary_collision():
    a = dialogue_mux.lipsync_cache_hash("ab", "c", "m", "")
    b = dialogue_mux.lipsync_cache_hash("a", "bc", "m", "")
    assert a != b


def test_keys_are_apart_from_the_v2_cache():
    h = "abc123"
    v3 = dialogue_mux.tts_v3_cache_key("p1", h)
    assert v3 == "projects/p1/audio-embed/tts-v3-cache/abc123.mp3"
    assert dialogue_mux.tts_v3_transcript_key("p1", h).endswith("tts-v3-cache/abc123.transcript.json")
    assert v3 != dialogue_mux.tts_cache_key("p1", h)


@pytest.mark.asyncio
async def test_transcript_round_trip_and_miss(monkeypatch):
    store: dict[str, bytes] = {}

    async def fake_upload(data, key, content_type="video/mp4"):
        store[key] = data
        return key

    async def fake_get(key):
        return store.get(key)

    monkeypatch.setattr(dialogue_mux, "upload_video", fake_upload)
    monkeypatch.setattr(dialogue_mux, "_get_object_or_none", fake_get)

    words = [{"text": "감히", "start": 0.3, "end": 0.44}]
    assert await dialogue_mux.get_tts_v3_transcript("p1", "h") is None
    await dialogue_mux.put_tts_v3_transcript("p1", "h", words)
    assert json.loads(store[dialogue_mux.tts_v3_transcript_key("p1", "h")]) == words
    assert await dialogue_mux.get_tts_v3_transcript("p1", "h") == words

    assert await dialogue_mux.get_tts_v3_cache("p1", "h") is None
    await dialogue_mux.put_tts_v3_cache("p1", "h", b"audio")
    assert await dialogue_mux.get_tts_v3_cache("p1", "h") == b"audio"
