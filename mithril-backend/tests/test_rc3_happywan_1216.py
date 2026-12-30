"""#1216 Part 1: HappyWan as RC3's video model. Nothing here reaches Alibaba."""

import json

import httpx
import pytest

from app.core import credit_limit, rc3_video
from app.models.provider import VideoSubmitRequest
from app.providers import happywan
from app.runtime import errors as runtime_errors
from app.services import cost_ledger, provider_readiness
from app.services.credits import video_provider_id
from app.workers.handlers import rc3_clip_generation as handler
from scripts import rc3_preflight
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401
from tests.test_rc3_clip_lipsync import lip  # noqa: F401
from tests.test_rc3_clip_native import _words, native  # noqa: F401


@pytest.fixture
def api(monkeypatch):
    """The DashScope API: ``api.replies`` are answered in order, ``api.sent`` is what was asked."""

    class Api:
        sent: list = []
        replies: list = []

    state = Api()
    state.sent, state.replies = [], []

    def answer(request):
        state.sent.append(request)
        status, body = state.replies.pop(0)
        return httpx.Response(status, content=body) if isinstance(body, bytes) else httpx.Response(status, json=body)

    real = httpx.AsyncClient
    monkeypatch.setattr(happywan.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    monkeypatch.setattr(happywan.get_settings(), "dashscope_workspace_id", "ws1")
    return state


def _request(**kw):
    return VideoSubmitRequest(**{"prompt": "p", "duration": 5, "aspect_ratio": "16:9", "exact_duration": True, **kw})


async def _sent(api, **kw):
    api.replies.append((200, {"output": {"task_id": "t1", "task_status": "PENDING"}}))
    assert (await happywan.HappyWanProvider().submit_job(_request(**kw), "key")).job_id == "t1"
    request = api.sent[-1]
    assert request.url.host == "ws1.ap-southeast-1.maas.aliyuncs.com"
    assert request.headers["X-DashScope-Async"] == "enable" and request.headers["Authorization"] == "Bearer key"
    return json.loads(request.content)


@pytest.mark.asyncio
async def test_each_media_mode_sound_and_the_last_frame(api):
    text = await _sent(api)
    assert "media" not in text["input"] and text["model"] == "happywan"
    assert text["parameters"] == {"reference_task_type": "auto", "resolution": "720P", "ratio": "16:9",
                                  "duration": 5, "audio": False, "watermark": False}

    frames = await _sent(api, bind_frames=True, image_url="a", image_end_url="b", return_last_frame=True,
                         generate_audio=True, duration=7)
    assert [(m["type"], m["url"]) for m in frames["input"]["media"]] == [("first_frame", "a"), ("last_frame", "b")]
    assert frames["parameters"]["reference_task_type"] == "auto"
    assert frames["parameters"]["audio"] is True and frames["parameters"]["return_last_frame"] is True
    assert frames["parameters"]["duration"] == 7

    refs = await _sent(api, image_url="a", reference_image_urls=["b", "a"], generate_audio=True,
                       reference_audio_urls=["v"], send_reference_audio=True)
    assert [(m["type"], m["url"]) for m in refs["input"]["media"]] == [
        ("reference_image", "a"), ("reference_image", "b"), ("reference_audio", "v")]
    assert refs["parameters"]["reference_task_type"] == "reference"


@pytest.mark.asyncio
async def test_every_task_status(api):
    provider = happywan.HappyWanProvider()
    for task_status, wanted in {"PENDING": "pending", "RUNNING": "running", "SUCCEEDED": "completed",
                                "FAILED": "failed", "CANCELED": "failed", "UNKNOWN": "failed"}.items():
        api.replies.append((200, {"output": {"task_status": task_status, "last_frame_url": "f"}}))
        result = await provider.check_status("t1", "key")
        assert result.status == wanted
        assert result.last_frame_url == ("f" if wanted == "completed" else None)
    api.replies += [(200, {"output": {"video_url": "https://v/1.mp4"}}), (200, b"mp4")]
    assert await provider.download_video("t1", "key") == b"mp4"


@pytest.mark.asyncio
async def test_a_block_is_a_refusal_and_a_key_or_server_error_is_not(api):
    cases = [
        (400, {"code": "DataInspectionFailed", "message": "x"}, runtime_errors.POLICY),
        (400, {"code": "IPInfringementSuspect", "message": "x"}, runtime_errors.POLICY),
        (401, {"code": "InvalidApiKey", "message": "x"}, runtime_errors.PERMANENT),
        (500, {"message": "x"}, runtime_errors.TRANSIENT),
    ]
    for status, body, wanted in cases:
        api.replies.append((status, body))
        with pytest.raises(Exception) as caught:
            await happywan.HappyWanProvider().submit_job(_request(), "key")
        assert runtime_errors.classify(caught.value) == wanted
        assert handler._is_moderation(str(caught.value)) is (wanted == runtime_errors.POLICY)


@pytest.mark.asyncio
async def test_a_missing_workspace_is_said(api, monkeypatch):
    monkeypatch.setattr(happywan.get_settings(), "dashscope_workspace_id", "")
    with pytest.raises(ValueError, match="DASHSCOPE_WORKSPACE_ID"):
        await happywan.HappyWanProvider().submit_job(_request(), "key")
    assert api.sent == []


def test_the_setting_chooses_and_a_key_does_not(monkeypatch):
    settings = handler.settings
    monkeypatch.setattr(settings, "dashscope_api_key", "k")
    monkeypatch.setattr(settings, "rc3_video_provider", "")
    assert video_provider_id(settings) == "seedance"
    assert rc3_video.seedance_profile()["model_id"] == rc3_video.VIDEO_MODEL_ID
    monkeypatch.setattr(settings, "rc3_video_provider", "HappyWan")
    assert video_provider_id(settings) == "happywan"
    assert rc3_video.brief_overlay({}, 1, provider="happywan")["provider_profile"]["model_id"] == "happywan"
    assert credit_limit.estimate_usd("rc3_clip", {"duration_sec": 5}) == pytest.approx(0.5)
    quote = cost_ledger.video_quote("happywan", seconds=5)
    assert (quote.cost_usd, quote.source) == (pytest.approx(0.5), cost_ledger.PRICE_TABLE)


@pytest.mark.asyncio
async def test_readiness_asks_for_the_chosen_models_key(monkeypatch):
    asked = []

    async def check(provider):
        asked.append(provider)
        return {"status": "ok"}

    monkeypatch.setattr(provider_readiness, "check", check)
    for chosen in ("", "happywan"):
        monkeypatch.setattr(handler.settings, "rc3_video_provider", chosen)
        await provider_readiness.plan_problem({}, {}, {}, audio_mode="silent_draft")
    assert asked == ["ark", "dashscope"]

    async def live(provider, settings, client):
        return {"status": "ok"}

    monkeypatch.setattr(provider_readiness, "_check_live", live)
    assert list(await rc3_preflight.check(handler.settings)) == ["gemini", "dashscope", "elevenlabs"]


class FakeHappyWan(FakeSeedance):
    made: list = []
    submit_error: str | None = None

    def __init__(self):
        super().__init__()
        FakeHappyWan.made.append(self)

    async def submit_job(self, request, api_key):
        result = await super().submit_job(request, api_key)
        if FakeHappyWan.submit_error and request.send_reference_audio:
            raise Exception(FakeHappyWan.submit_error)
        return result


@pytest.fixture
def happy(monkeypatch):
    FakeHappyWan.made, FakeHappyWan.submit_error = [], None
    FakeSeedance.tokens = None
    monkeypatch.setattr(handler, "HappyWanProvider", FakeHappyWan)
    for name, value in (("rc3_video_provider", "happywan"), ("dashscope_api_key", "ds"),
                        ("dashscope_workspace_id", "ws1")):
        monkeypatch.setattr(handler.settings, name, value)


@pytest.mark.asyncio
async def test_a_clip_is_made_saved_and_booked_as_happywan(env, happy):  # noqa: F811
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed"
    clip = env.runs.clips["SH1"]
    assert (clip["videoProvider"], clip["model"]) == ("happywan", "happywan")
    assert clip["costUsd"] == pytest.approx(0.10 * clip["durationSec"]) and not clip["costUnknown"]
    [row] = env.credits.rows
    assert row["provider_id"] == "happywan" and row["cost_usd"] == pytest.approx(clip["costUsd"])
    assert not row.get("estimated")
    [(_, api_key)] = FakeHappyWan.made[0].submits
    assert api_key == "ds"
    assert clip["envTrace"]["references"]["provider"] == "happywan"


@pytest.mark.asyncio
async def test_an_older_take_keeps_its_model_after_a_failed_redo(env, happy):  # noqa: F811
    # A finished Seedance take; the Redo on HappyWan was sent (``videoProvider``) and failed, then is made again.
    env.runs.clips["SH1"].update({"status": "failed", "videoKey": "old.mp4", "drawnProvider": "seedance",
                                  "videoProvider": "happywan"})
    await handler.process_rc3_clip("clip-SH1")
    clip = env.runs.clips["SH1"]
    assert clip["drawnProvider"] == "happywan"
    assert [(h["videoKey"], h["videoProvider"]) for h in clip["history"]] == [("old.mp4", "seedance")]


@pytest.mark.asyncio
async def test_a_seedance_clip_resumed_after_a_switch_stays_on_seedance(env, happy, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_durable_runtime_enabled", True)
    FakeSeedance.tokens = 1_000_000
    env.runs.plan = {**env.runs.plan, "audioMode": "silent_draft"}
    env.runs.clips["SH1"].update({"status": "generating", "seedanceTaskId": "task-old", "jobId": env.job.id})
    await handler.process_rc3_clip(env.job.id)
    assert FakeHappyWan.made == [] and FakeSeedance.instances[0].submits == []
    assert env.runs.clips["SH1"]["videoProvider"] == "seedance"
    assert [r["provider_id"] for r in env.credits.rows] == ["seedance"]


@pytest.mark.asyncio
@pytest.mark.parametrize("error,renders", [
    ("HappyWan content policy refused it (DataInspectionFailed): x", 2),
    ("HappyWan submit failed: status 500: x", 1),
    ("The read operation timed out", 1),
])
async def test_only_a_refused_voice_reference_is_tried_again(native, happy, error, renders):  # noqa: F811
    native.heard = [_words("도와줘")]
    FakeHappyWan.submit_error = error
    await handler.process_rc3_clip(native.job.id)
    submits = FakeHappyWan.made[0].submits
    assert len(submits) == renders
    assert native.runs.clips["SH1"]["status"] == ("done" if renders == 2 else "failed")
