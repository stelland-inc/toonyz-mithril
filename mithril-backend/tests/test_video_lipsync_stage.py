"""#1009 step 9: lip-sync wired into video_generation.py (R1-R4, R12, R14).

`run_lipsync` has its own tests (test_lipsync_dialogue.py). Here it is replaced so the test sees
only what the video handler wires around it: the request it submits, what the job records at
submit and at completion, and which file ships.
"""

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.errors import VideoJobError
from app.core.lipsync_warp import speak_prompt
from app.models.job import JobDocument, JobStatus, JobType
from app.models.provider import VideoSubmitRequest
from app.workers.handlers import trailer_lipsync
from app.workers.handlers import video_generation as handler
from app.workers.handlers.lipsync_dialogue import LineAudio, LipsyncResult

START = "https://cdn/start.webp"
RAW_LINE = "C_A [angry]: 도와줘!"
LINE = LineAudio(audio=b"v3", words=[{"text": "도와줘!", "start": 0.0, "end": 1.0}])


def _job(**kw) -> JobDocument:
    now = datetime.now(timezone.utc)
    base = dict(
        id=str(uuid.uuid4()), type=JobType.VIDEO, project_id="p", scene_index=0, clip_index=0,
        provider_id="seedance", prompt="A woman shouts.", aspect_ratio="16:9",
        status=JobStatus.PENDING, created_at=now, updated_at=now, user_id="u",
        image_url=START, duration=5,
        revoice_dialogue=RAW_LINE, revoice_voice_id="voice-1", revoice_dialogue_hash="h",
    )
    return JobDocument(**(base | kw))


def _request(job: JobDocument) -> VideoSubmitRequest:
    return VideoSubmitRequest(
        prompt=job.prompt, image_url=job.image_url, duration=job.duration, aspect_ratio="16:9"
    )


@pytest.fixture
def on(monkeypatch):
    s = handler.settings
    monkeypatch.setattr(s, "dialogue_lipsync_enabled", True)
    monkeypatch.setattr(s, "elevenlabs_api_key", "key")
    # prepare() reads get_settings(), the same cached object
    from app.workers.handlers import rc3_lipsync

    calls = SimpleNamespace(tts=[])

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts=None, **_):
        calls.v3 = (text, voice_id, tag)
        if on_tts:
            await on_tts(len(text))
        return calls.line

    async def reference_url(*a, **k):
        return "https://cdn/ref.mp3"

    calls.line = LINE
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    monkeypatch.setattr(rc3_lipsync, "reference_url", reference_url)
    monkeypatch.setattr("app.core.dialogue_mux.record_tts_credit", AsyncMock())
    monkeypatch.setattr(trailer_lipsync, "FfmpegMedia", lambda: object())
    return calls


# --- prepare ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gate_off_leaves_the_request_untouched(monkeypatch):
    monkeypatch.setattr(handler.settings, "dialogue_lipsync_enabled", False)
    job = _job()
    request = _request(job)
    before = request.model_dump()
    assert await trailer_lipsync.prepare(job, request) is None
    assert request.model_dump() == before


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_id", ["veo3", "sora"])
async def test_other_providers_are_untouched_even_when_on(on, provider_id):
    job = _job(provider_id=provider_id)
    request = _request(job)
    before = request.model_dump()
    assert await trailer_lipsync.prepare(job, request) is None
    assert request.model_dump() == before


@pytest.mark.asyncio
async def test_one_speaker_adds_suffix_reference_and_audio(on):
    job = _job()
    request = _request(job)
    prepared = await trailer_lipsync.prepare(job, request)
    assert isinstance(prepared, trailer_lipsync.Prepared)
    assert request.prompt == speak_prompt("A woman shouts.", "도와줘!")
    assert request.reference_audio_url == "https://cdn/ref.mp3"
    assert request.generate_audio is True
    assert request.send_reference_audio is True
    assert on.v3[1] == "voice-1"


@pytest.mark.asyncio
async def test_pd_delivery_tag_wins_over_the_parsed_emotion(on):
    job = _job(revoice_delivery="whispering")
    await trailer_lipsync.prepare(job, _request(job))
    assert on.v3[2] == "[whispering]"


@pytest.mark.asyncio
async def test_no_line_or_no_voice_or_no_companion_image_is_not_in_play(on):
    for kw in ({"revoice_dialogue": None}, {"revoice_voice_id": None}, {"image_url": None}):
        job = _job(**kw)
        request = _request(job)
        before = request.model_dump()
        assert await trailer_lipsync.prepare(job, request) is None
        assert request.model_dump() == before


@pytest.mark.asyncio
async def test_two_speakers_skip_and_leave_the_request_alone(on):
    job = _job(revoice_dialogue="C_A: 도와줘!\nC_B: 싫어!")
    request = _request(job)
    before = request.model_dump()
    out = await trailer_lipsync.prepare(job, request)
    assert isinstance(out, trailer_lipsync.Skipped) and out.reason == "multi_speaker"
    assert request.model_dump() == before


@pytest.mark.asyncio
async def test_line_longer_than_the_clip_skips_before_any_render(on):
    on.line = LineAudio(audio=b"v3", words=[{"text": "도와줘!", "start": 0.0, "end": 4.9}])
    job = _job()
    request = _request(job)
    before = request.model_dump()
    out = await trailer_lipsync.prepare(job, request)
    assert isinstance(out, trailer_lipsync.Skipped) and out.reason == "line_too_long"
    assert request.model_dump() == before


@pytest.mark.asyncio
async def test_setup_error_ships_the_clip_the_old_way(on, monkeypatch):
    from app.workers.handlers import rc3_lipsync

    monkeypatch.setattr(rc3_lipsync, "v3_line", AsyncMock(side_effect=RuntimeError("boom")))
    job = _job()
    request = _request(job)
    before = request.model_dump()
    out = await trailer_lipsync.prepare(job, request)
    assert isinstance(out, trailer_lipsync.Skipped) and out.reason == "prepare_failed"
    assert request.model_dump() == before


@pytest.mark.asyncio
async def test_fresh_synthesis_books_a_tts_credit(on, monkeypatch):
    booked = AsyncMock()
    monkeypatch.setattr("app.core.dialogue_mux.record_tts_credit", booked)
    job = _job()
    await trailer_lipsync.prepare(job, _request(job))
    booked.assert_awaited_once()


# --- _stage_submit ------------------------------------------------------------------------------


def _submit_env(monkeypatch, provider):
    svc = MagicMock()
    svc.update_job = AsyncMock()
    svc.update_job_status = AsyncMock()
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: svc)
    monkeypatch.setattr(handler.settings, "seedance_reference_binding_enabled", False)
    sm = MagicMock()
    return svc, sm


def _provider(submit):
    return SimpleNamespace(
        id="seedance", validate_request=lambda request: None, submit_job=submit
    )


@pytest.mark.asyncio
async def test_gate_off_submit_is_byte_identical_for_seedance_and_others(monkeypatch):
    monkeypatch.setattr(handler.settings, "dialogue_lipsync_enabled", False)
    for provider_id in ("seedance", "veo3"):
        seen = []

        async def submit(request, key):
            seen.append(request.model_dump())
            return SimpleNamespace(job_id="t1")

        svc, sm = _submit_env(monkeypatch, None)
        job = _job(provider_id=provider_id)
        out = await handler._stage_submit(job, _provider(submit), "k", sm)
        assert seen == [_request(job).model_dump()]
        assert out["lipsync"] is None and out["lipsync_skip"] is None
        kwargs = svc.update_job_status.call_args.kwargs
        assert kwargs["revoice_applied"] is False


@pytest.mark.asyncio
async def test_gate_on_submit_carries_the_line_but_never_marks_it_applied(on, monkeypatch):
    seen = []

    async def submit(request, key):
        seen.append(request.model_copy())
        return SimpleNamespace(job_id="t1")

    svc, sm = _submit_env(monkeypatch, None)
    out = await handler._stage_submit(_job(), _provider(submit), "k", sm)
    assert seen[0].prompt.endswith("the character speaks: {도와줘!}")
    assert seen[0].generate_audio is True and seen[0].send_reference_audio is True
    assert isinstance(out["lipsync"], trailer_lipsync.Prepared)
    assert svc.update_job_status.call_args.kwargs["revoice_applied"] is False


@pytest.mark.asyncio
async def test_refused_audio_retries_once_silent_and_records_a_fallback(on, monkeypatch):
    seen = []

    async def submit(request, key):
        seen.append(request.model_copy())
        if len(seen) == 1:
            raise RuntimeError("input audio may contain sensitive information")
        return SimpleNamespace(job_id="t2")

    svc, sm = _submit_env(monkeypatch, None)
    out = await handler._stage_submit(_job(), _provider(submit), "k", sm)
    assert len(seen) == 2
    assert seen[1].prompt == "A woman shouts."
    assert seen[1].reference_audio_url is None and seen[1].generate_audio is False
    assert out["lipsync"] is None
    assert (out["lipsync_skip"].status, out["lipsync_skip"].reason) == ("fallback", "moderation")


@pytest.mark.asyncio
async def test_a_plain_submit_failure_still_raises_when_lipsync_is_off(monkeypatch):
    monkeypatch.setattr(handler.settings, "dialogue_lipsync_enabled", False)
    svc, sm = _submit_env(monkeypatch, None)
    with pytest.raises(VideoJobError):
        await handler._stage_submit(
            _job(), _provider(AsyncMock(side_effect=RuntimeError("down"))), "k", sm
        )


# --- _stage_lipsync -----------------------------------------------------------------------------


class FakeMedia:
    async def run_ffmpeg(self, args, label):
        self.args = args
        with open(args[-1], "wb") as f:
            f.write(b"SILENT")


@pytest.fixture
def stage(monkeypatch):
    env = SimpleNamespace(uploads={}, results=None, run_kwargs=None)
    svc = MagicMock()
    svc.update_job_status = AsyncMock()
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: svc)
    monkeypatch.setattr(handler, "FfmpegMedia", FakeMedia)
    monkeypatch.setattr("app.services.credits.get_seedance_token_cost", lambda t: t / 1000)
    monkeypatch.setattr("app.services.s3.upload_json_object", AsyncMock())

    async def upload(data, name, *a, **k):
        env.uploads[name] = data
        return f"https://cdn/{name}"

    monkeypatch.setattr(handler, "upload_video", upload)

    async def fake_run(params, **kwargs):
        env.run_kwargs = kwargs
        return await env.script(kwargs)

    monkeypatch.setattr(handler, "run_lipsync", fake_run)
    env.svc = svc
    return env


def _prepared():
    return trailer_lipsync.Prepared("도와줘!", "voice-1", "[angry]", LINE, "A woman shouts.")


def _provider_with_video(data=b"RAW"):
    return SimpleNamespace(
        download_video=AsyncMock(return_value=data),
        submit_job=AsyncMock(return_value=SimpleNamespace(job_id="t2")),
    )


@pytest.mark.asyncio
async def test_pass_ships_the_warped_file_and_marks_it_applied(stage, tmp_path):
    async def script(kw):
        shipped = tmp_path / "shipped.mp4"
        shipped.write_bytes(b"WARPED")
        raw = kw["first_render"].video_path
        return LipsyncResult(
            status="applied", video_path=str(shipped), raw_video_path=raw, renders=1,
            report_key="projects/p/lipsync-reports/j.json",
        )

    stage.script = script
    sm = MagicMock()
    out = await handler._stage_lipsync(
        _job(), _provider_with_video(), "t1", "k", _request(_job()), _prepared(), 100, sm
    )
    assert out["job_fields"]["revoice_applied"] is True
    assert out["job_fields"]["lipsync_status"] == "applied"
    assert out["job_fields"]["lipsync_attempts"] == []
    assert stage.uploads[out["s3_file_name"]] == b"WARPED"
    assert stage.uploads[out["job_fields"]["seedance_raw_s3_file_name"]] == b"RAW"
    assert out["job_fields"]["lipsync_report_s3_key"] == "projects/p/lipsync-reports/j.json"
    assert stage.run_kwargs["first_render"].cost_usd == 0.1


@pytest.mark.asyncio
async def test_fallback_ships_the_raw_clip_without_its_audio_and_not_applied(stage):
    async def script(kw):
        raw = kw["first_render"].video_path
        return LipsyncResult(
            status="fallback", video_path=raw, raw_video_path=raw, renders=3,
            attempts=[{"attempt": 1, "reason": "wrong_line"}], reason="wrong_line",
        )

    stage.script = script
    out = await handler._stage_lipsync(
        _job(), _provider_with_video(), "t1", "k", _request(_job()), _prepared(), None, MagicMock()
    )
    fields = out["job_fields"]
    assert fields["revoice_applied"] is False
    assert (fields["lipsync_status"], fields["lipsync_reason"]) == ("fallback", "wrong_line")
    assert fields["lipsync_attempts"] == [{"attempt": 1, "reason": "wrong_line"}]
    assert stage.uploads[out["s3_file_name"]] == b"SILENT"   # Seedance's own voice never ships
    assert stage.uploads[fields["seedance_raw_s3_file_name"]] == b"RAW"
    assert stage.run_kwargs["first_render"].cost_usd is None


@pytest.mark.asyncio
async def test_a_regeneration_resubmits_the_same_request_and_polls(stage, monkeypatch):
    seen = {}

    async def script(kw):
        seen["outcome"] = await kw["render_fn"](2)
        await kw["before_regen"](2)
        raw = kw["first_render"].video_path
        return LipsyncResult(status="fallback", video_path=raw, raw_video_path=raw, reason="x")

    stage.script = script
    polled = AsyncMock(return_value=200)
    monkeypatch.setattr(handler, "_stage_poll", polled)
    monkeypatch.setattr(handler, "check_cancellation", AsyncMock())
    provider = _provider_with_video()
    request = _request(_job())
    await handler._stage_lipsync(
        _job(), provider, "t1", "k", request, _prepared(), 100, MagicMock()
    )
    provider.submit_job.assert_awaited_once_with(request, "k")
    assert polled.await_args.args[2] == "t2"
    assert seen["outcome"].video_path and seen["outcome"].cost_usd == 0.2
    handler.check_cancellation.assert_awaited()


@pytest.mark.asyncio
async def test_a_refused_regeneration_is_a_moderation_outcome_at_no_cost(stage):
    async def script(kw):
        seen = await kw["render_fn"](2)
        assert seen.moderation and seen.cost_usd == 0.0 and seen.video_path is None
        raw = kw["first_render"].video_path
        return LipsyncResult(
            status="fallback", video_path=raw, raw_video_path=raw, reason="moderation"
        )

    stage.script = script
    provider = _provider_with_video()
    provider.submit_job = AsyncMock(side_effect=RuntimeError("content policy"))
    out = await handler._stage_lipsync(
        _job(), provider, "t1", "k", _request(_job()), _prepared(), 100, MagicMock()
    )
    assert out["job_fields"]["lipsync_reason"] == "moderation"


@pytest.mark.asyncio
async def test_no_clip_at_all_fails_the_job(stage):
    async def script(kw):
        return LipsyncResult(
            status="fallback", video_path=None, raw_video_path=None, reason="error"
        )

    stage.script = script
    with pytest.raises(VideoJobError):
        await handler._stage_lipsync(
            _job(), _provider_with_video(), "t1", "k", _request(_job()), _prepared(), 1, MagicMock()
        )


# --- _stage_complete ----------------------------------------------------------------------------


def _complete_env(monkeypatch):
    svc = MagicMock()
    svc.update_job_status = AsyncMock()
    clips = MagicMock()
    clips.update_clip_status = AsyncMock()
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: svc)
    monkeypatch.setattr(handler, "get_video_clip_service", lambda: clips)
    return svc


@pytest.mark.asyncio
async def test_complete_without_lipsync_writes_exactly_todays_fields(monkeypatch):
    svc = _complete_env(monkeypatch)
    await handler._stage_complete(_job(), {"video_url": "u", "s3_file_name": "n"}, MagicMock())
    assert svc.update_job_status.call_args.kwargs == {
        "video_url": "u", "s3_file_name": "n", "progress": 1.0,
    }


@pytest.mark.asyncio
async def test_complete_writes_the_lipsync_fields_with_the_job(monkeypatch):
    svc = _complete_env(monkeypatch)
    fields = trailer_lipsync.job_fields(status="applied", raw_s3_file_name="raw.mp4")
    await handler._stage_complete(
        _job(), {"video_url": "u", "s3_file_name": "n", "job_fields": fields}, MagicMock()
    )
    kwargs = svc.update_job_status.call_args.kwargs
    assert kwargs["revoice_applied"] is True and kwargs["lipsync_status"] == "applied"
    assert kwargs["seedance_raw_s3_file_name"] == "raw.mp4"


def test_a_skipped_clip_is_never_marked_applied():
    fields = trailer_lipsync.job_fields(status="skipped", reason="multi_speaker")
    assert fields["revoice_applied"] is False
    assert fields["lipsync_reason"] == "multi_speaker"
    assert "seedance_raw_s3_file_name" not in fields

