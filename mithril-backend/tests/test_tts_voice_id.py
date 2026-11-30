"""Phase 0 P0-4c (P4b-L2): the speech call refuses a voice ID that is not 1 to 64 letters and digits before any request,
so a request's voice ID can never steer the server's key to another path of the speech service. The HTTP client and the
rate limit are replaced; nothing leaves the process.
"""

from __future__ import annotations

import contextlib

import httpx
import pytest

from app.services import tts


class _Client:
    posts: list[str] = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, **kwargs):
        _Client.posts.append(url)
        return httpx.Response(200, content=b"mp3")


@pytest.fixture
def speech(monkeypatch):
    @contextlib.asynccontextmanager
    async def no_limit(_name):
        yield

    _Client.posts = []
    monkeypatch.setattr(tts, "distributed_rate_limit", no_limit)
    monkeypatch.setattr(tts.httpx, "AsyncClient", _Client)


@pytest.mark.asyncio
@pytest.mark.parametrize("voice_id", ["../../v1/user", "a/b", "..", "%2e%2e", "voice-1", "abc?x=1", "", "a" * 65, None, 7])
async def test_the_speech_call_refuses_a_malformed_voice_id_before_any_request(speech, voice_id):
    with pytest.raises(ValueError, match="The voice ID is malformed"):
        await tts.synthesize_dialogue("안녕", voice_id, "key")
    assert _Client.posts == []


@pytest.mark.asyncio
async def test_the_speech_call_uses_the_voice_s_own_path(speech):
    assert await tts.synthesize_dialogue("안녕", "21m00Tcm4TlvDq8ikWAM", "key") == b"mp3"
    assert await tts.synthesize_dialogue("안녕", "A1" * 32, "key") == b"mp3"
    assert _Client.posts == [
        "https://api.elevenlabs.io/v1/text-to-speech/21m00Tcm4TlvDq8ikWAM",
        f"https://api.elevenlabs.io/v1/text-to-speech/{'A1' * 32}",
    ]
