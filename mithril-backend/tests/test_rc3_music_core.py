"""#1044 step 5 - pure music helpers and the ElevenLabs Music client (httpx faked)."""

import contextlib
import json

import httpx
import pytest

from app.core import rc3_music as core
from app.services import elevenlabs_music as provider


def test_scene_purposes_keep_order_and_drop_blanks():
    script = {"scenes": [{"purpose": " 첫 "}, {"purpose": ""}, {"x": 1}, "bad", {"purpose": "끝"}]}
    assert core.scene_purposes(script) == ["첫", "끝"]
    assert core.scene_purposes(None) == [] and core.scene_purposes({"scenes": None}) == []


def test_scene_purposes_are_capped():
    script = {"scenes": [{"purpose": "가" * 1000}] * 100}
    got = core.scene_purposes(script)
    assert len(got) == core.MAX_PURPOSES and len(got[0]) == core.MAX_PURPOSE_CHARS


@pytest.mark.parametrize(
    "value, expected",
    [(3, 10), (10, 10), (33.2, 34), (180, 180), (400, 180), (None, 10), (float("nan"), 10), ("x", 10)],
)
def test_length_rounds_up_and_clamps(value, expected):
    assert core.round_length_sec(value) == expected


def test_cost_is_length_over_a_minute_at_the_rate():
    assert core.music_cost_usd(60, 0.15) == pytest.approx(0.15)
    assert core.music_cost_usd(34, 0.15) == pytest.approx(0.085)


def test_body_is_instrumental_v2_5_and_exact_ms():
    assert core.compose_body("calm", 34) == {
        "prompt": "calm",
        "music_length_ms": 34000,
        "model_id": "music_v2_5",
        "force_instrumental": True,
    }
    assert core.compose_body("x", 5)["music_length_ms"] == 10000


def test_parse_brief_caps_prompt_and_moods():
    raw = json.dumps({"prompt": "p" * 900, "mood": ["a", " ", 3, *list("bcdefgh")]})
    prompt, moods = core.parse_brief(raw)
    assert len(prompt) == core.MAX_PROMPT_CHARS and moods == ["a", "b", "c", "d", "e", "f"]


@pytest.mark.parametrize("raw", ["nope", "[]", '{"prompt": ""}', '{"mood": []}', None])
def test_parse_brief_refuses_unusable(raw):
    with pytest.raises(core.BriefError):
        core.parse_brief(raw)


# --- provider ---------------------------------------------------------------------------


class _Client:
    script: list = []
    calls: list = []

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, **kwargs):
        _Client.calls.append({"url": url, **kwargs})
        item = _Client.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture(autouse=True)
def _patch(monkeypatch):
    @contextlib.asynccontextmanager
    async def no_limit(_name):
        yield

    _Client.script, _Client.calls = [], []
    monkeypatch.setattr(provider, "distributed_rate_limit", no_limit)
    monkeypatch.setattr(provider.httpx, "AsyncClient", _Client)


def _resp(status, content=b"", text=""):
    return httpx.Response(status, content=content or text.encode())


@pytest.mark.asyncio
async def test_compose_posts_the_body_and_returns_bytes():
    _Client.script = [_resp(200, b"mp3")]
    assert await provider.compose("calm", 34, "key") == b"mp3"
    call = _Client.calls[0]
    assert call["url"] == provider.ELEVENLABS_MUSIC_URL
    assert call["params"] == {"output_format": "mp3_44100_128"}
    assert call["headers"]["xi-api-key"] == "key"
    assert call["json"]["force_instrumental"] is True and call["json"]["music_length_ms"] == 34000


@pytest.mark.asyncio
async def test_a_5xx_is_retried_once():
    _Client.script = [_resp(503, text="busy"), _resp(200, b"ok")]
    assert await provider.compose("p", 12, "k") == b"ok"
    assert len(_Client.calls) == 2


@pytest.mark.asyncio
async def test_a_timeout_is_retried_once():
    _Client.script = [httpx.ReadTimeout("slow"), _resp(200, b"ok")]
    assert await provider.compose("p", 12, "k") == b"ok"


@pytest.mark.asyncio
async def test_two_failures_raise_with_the_last_error():
    _Client.script = [_resp(500, text="a"), _resp(502, text="down")]
    with pytest.raises(RuntimeError, match="502"):
        await provider.compose("p", 12, "k")
    _Client.script = [httpx.ConnectTimeout("x"), httpx.ConnectTimeout("y")]
    with pytest.raises(RuntimeError, match="ConnectTimeout"):
        await provider.compose("p", 12, "k")


@pytest.mark.asyncio
async def test_a_4xx_is_not_retried():
    _Client.script = [_resp(422, text="bad prompt")]
    with pytest.raises(RuntimeError, match="422"):
        await provider.compose("p", 12, "k")
    assert len(_Client.calls) == 1


def test_each_purpose_carries_its_scenes_seconds_in_the_video():
    """Steps 6-7 audit, gap 10: the script's estimates, scaled to the video's length."""
    scenes = [{"purpose": "시작", "estimated_duration_sec": 10}, {"purpose": " ", "estimated_duration_sec": 10},
              {"purpose": "끝", "estimated_duration_sec": 20}]
    assert core.timed_purposes({"scenes": scenes}, 80) == ["(0-20 s) 시작", "(40-80 s) 끝"]
    assert core.timed_purposes({"scenes": [{"purpose": "시작"}]}, 80) == ["시작"]
    assert core.timed_purposes(None, 80) == []
