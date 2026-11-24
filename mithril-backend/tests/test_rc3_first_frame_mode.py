"""Batch 2, intent rc3-clip-opening-frame-is-only-a-hint: the approved frame as Seedance's first frame."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core import rc3_binding, rc3_video
from app.core.rc3_binding import FIRST_FRAME_LINE, AssetName
from app.models.provider import VideoStatusResult, VideoSubmitRequest
from app.providers.seedance import SeedanceProvider
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_clip_handler as clip_tests

# --- provider ----------------------------------------------------------------------------


def _client(json_body):
    response = MagicMock()
    response.status_code = 200
    response.is_success = True
    response.json.return_value = json_body
    client = MagicMock()
    client.post = AsyncMock(return_value=response)
    client.get = AsyncMock(return_value=response)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return client


def _payload(**kwargs) -> dict:
    request = VideoSubmitRequest(prompt="p", duration=5, aspect_ratio="16:9", **kwargs)
    client = _client({"id": "task-1"})
    with patch("app.providers.seedance.httpx.AsyncClient", return_value=client):
        asyncio.run(SeedanceProvider().submit_job(request, api_key="k"))
    call = client.post.call_args
    return call.kwargs.get("json") or call.args[1]


def test_bound_frames_go_as_first_and_last_frame_with_no_references():
    payload = _payload(
        image_url="https://cdn/frame.png",
        image_end_url="https://cdn/end.png",
        bind_frames=True,
        return_last_frame=True,
    )
    images = [(c["image_url"]["url"], c["role"]) for c in payload["content"] if c["type"] == "image_url"]
    assert images == [("https://cdn/frame.png", "first_frame"), ("https://cdn/end.png", "last_frame")]
    assert payload["return_last_frame"] is True


def test_without_binding_everything_stays_a_reference_and_no_last_frame_is_asked():
    payload = _payload(image_url="https://cdn/frame.png", reference_image_urls=["https://cdn/p1.png"])
    roles = {c["role"] for c in payload["content"] if c["type"] == "image_url"}
    assert roles == {"reference_image"} and "return_last_frame" not in payload


@pytest.mark.parametrize(
    "extra",
    [
        {"reference_image_urls": ["https://cdn/p1.png"]},
        {"reference_video_url": "https://cdn/v.mp4"},
        {"reference_audio_url": "https://cdn/a.mp3", "send_reference_audio": True, "generate_audio": True},
    ],
)
def test_first_frame_mode_refuses_what_the_provider_cannot_mix(extra):
    with pytest.raises(ValueError, match="first-frame mode"):
        _payload(image_url="https://cdn/frame.png", bind_frames=True, **extra)


def test_first_frame_mode_needs_a_frame():
    with pytest.raises(ValueError, match="needs image_url"):
        _payload(bind_frames=True)


def test_status_reads_the_last_frame_url():
    body = {
        "status": "succeeded",
        "usage": {"total_tokens": 10},
        "content": {"video_url": "https://v", "last_frame_url": "https://f.jpg"},
    }
    client = _client(body)
    with patch("app.providers.seedance.httpx.AsyncClient", return_value=client):
        status = asyncio.run(SeedanceProvider().check_status("task-1", api_key="k"))
    assert status.status == "completed" and status.last_frame_url == "https://f.jpg"


# --- mode rule ---------------------------------------------------------------------------


def _request(*asset_ids, image="https://cdn/frame.png"):
    return {
        "startImage": {"imageUrl": image},
        "references": [{"assetId": a, "name": a, "imageRef": f"https://cdn/{a}.png"} for a in asset_ids],
    }


def _frame(*asset_ids):
    return {"references": [{"assetId": a} for a in asset_ids]}


def test_first_frame_when_the_frame_was_drawn_with_every_character():
    request = _request("CHAR:C_NARIN_PRESENT", "BG:L_ROOM")
    assert rc3_video.frame_mode(request, _frame("CHAR:C_NARIN_PRESENT", "BG:L_ROOM"), False) == (
        "first_frame",
        None,
    )
    # A background or item the frame lacks does not matter; the frame shows the place.
    assert rc3_video.frame_mode(request, _frame("CHAR:C_NARIN_PRESENT"), False)[0] == "first_frame"


def test_falls_back_to_references_when_first_frame_mode_would_lose_something():
    # S03_SH030 in the batch 1 run: the clip references Eunho, the frame was drawn without him.
    request = _request("CHAR:C_NARIN_PRESENT", "CHAR:C_BAEK_EUNHO_PRESENT")
    frame = _frame("CHAR:C_NARIN_PRESENT")
    assert rc3_video.frame_mode(request, frame, False) == ("omni_reference", "character_not_in_frame")
    assert rc3_video.frame_mode(_request("CHAR:A"), _frame("CHAR:A"), True) == (
        "omni_reference",
        "reference_audio",
    )
    assert rc3_video.frame_mode(_request("CHAR:A", image=None), _frame("CHAR:A"), False) == (
        "omni_reference",
        "no_frame",
    )


# --- prompt ------------------------------------------------------------------------------


def test_first_frame_prompt_drops_image_numbers_and_asset_asides():
    names = {
        "CHAR:C_NARIN_PRESENT": AssetName("Narin", "character", None),
        "BG:L_ROOM": AssetName("Narin's studio", "background", None),
    }
    # A 06 prompt from the batch 1 run (S03_SH070), shortened.
    prompt = (
        "Medium shot. Narin (asset CHAR:C_NARIN_PRESENT), snapping out of her shock, shoves Baek "
        "Eunho's chest in BG:L_ROOM. CHAR:C_X waits."
    )
    bound = rc3_binding.bind_first_frame_prompt(prompt, names)
    assert bound["sent_prompt"] == (
        FIRST_FRAME_LINE
        + "\n\nMedium shot. Narin, snapping out of her shock, shoves Baek Eunho's chest in "
        "Narin's studio. waits."
    )
    assert "Image" not in bound["sent_prompt"]
    assert bound["unbound_tags"] == ["CHAR:C_X"]
    assert bound["roster"] == [
        {"n": 1, "role": "first_frame", "assetId": None, "name": None, "kind": None}
    ]


# --- clip handler ------------------------------------------------------------------------


@pytest.fixture
def env(monkeypatch):
    state = clip_tests.env.__wrapped__(monkeypatch)
    state.images = {}

    async def upload_binary(key, data, *, content_type="application/octet-stream", bucket=None):
        state.images[key] = (data, content_type)
        return f"https://cdn/{key}"

    class FrameResponse:
        content = b"jpeg"

        def raise_for_status(self):
            return None

    class FakeHttp:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url):
            state.fetched = url
            return FrameResponse()

    async def check_status(self, job_id, api_key):
        return VideoStatusResult(
            job_id=job_id,
            status="completed",
            total_tokens=clip_tests.FakeSeedance.tokens,
            last_frame_url="https://ark/last.jpg",
        )

    monkeypatch.setattr(handler, "upload_binary_object", upload_binary)
    monkeypatch.setattr(handler.httpx, "AsyncClient", lambda **kw: FakeHttp())
    monkeypatch.setattr(clip_tests.FakeSeedance, "check_status", check_status)
    return state


def _draw_frames_with(env, *asset_ids):
    for frame in env.runs.frames:
        frame["references"] = [{"assetId": a} for a in asset_ids]
        frame["inputReferences"] = None  # merge 2026-11-24: a frame drawn before #1027 currency records no inputs to compare


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_gate_on_sends_the_frame_as_first_frame_and_keeps_the_last_frame(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", True)
    _draw_frames_with(env, "CHAR:P1", "BG:L1")

    await handler.process_rc3_clip("clip-SH1")

    request, _ = clip_tests.FakeSeedance.instances[-1].submits[0]
    assert request.bind_frames is True and request.return_last_frame is True
    assert request.image_url == "https://cdn/SH1.png" and request.reference_image_urls == []
    assert request.prompt.startswith(FIRST_FRAME_LINE)
    clip = env.runs.clips["SH1"]
    assert (clip["frameMode"], clip["frameModeReason"]) == ("first_frame", None)
    assert clip["sentPrompt"] == request.prompt
    key = f"{clip_tests.PREFIX}/SH1/clip-SH1.last.jpg"
    assert env.images[key] == (b"jpeg", "image/jpeg") and env.fetched == "https://ark/last.jpg"
    assert clip["lastFrameKey"] == key and clip["lastFrameUrl"] == f"https://cdn/{key}"


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_gate_on_falls_back_when_the_frame_lacks_a_referenced_character(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", True)
    _draw_frames_with(env, "BG:L1")

    await handler.process_rc3_clip("clip-SH1")

    request, _ = clip_tests.FakeSeedance.instances[-1].submits[0]
    assert request.bind_frames is False and request.return_last_frame is True
    assert request.reference_image_urls == ["https://cdn/p1.png", "https://cdn/l1.png"]
    clip = env.runs.clips["SH1"]
    assert (clip["frameMode"], clip["frameModeReason"]) == ("omni_reference", "character_not_in_frame")
    assert "lastFrameKey" in clip  # the last frame is kept in either mode


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_gate_off_is_todays_request(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", False)
    _draw_frames_with(env, "CHAR:P1", "BG:L1")

    await handler.process_rc3_clip("clip-SH1")

    request, _ = clip_tests.FakeSeedance.instances[-1].submits[0]
    assert request.bind_frames is False and request.return_last_frame is False
    assert request.prompt.startswith("Image 1 is the opening frame.")
    clip = env.runs.clips["SH1"]
    assert "frameMode" not in clip and "lastFrameKey" not in clip and env.images == {}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_last_frame_that_cannot_be_kept_does_not_fail_the_clip(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", True)
    _draw_frames_with(env, "CHAR:P1")

    async def broken(key, data, **kwargs):
        raise RuntimeError("s3 down")

    monkeypatch.setattr(handler, "upload_binary_object", broken)
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed"
    clip = env.runs.clips["SH1"]
    assert clip["status"] == "done" and "lastFrameKey" not in clip
