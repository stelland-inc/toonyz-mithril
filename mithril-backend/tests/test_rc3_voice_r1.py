"""Owner decision R1 (2026-11-18): no shipped RC3 line is ever an ``eleven_multilingual_v2`` read.

The analysis of 2026-11-18 found one silent path: a line whose eleven_v3 take could not be prepared (any TTS, STT,
upload or ffmpeg error) was rendered anyway and voiced with a flat v2 read. Now:

- ``prepare`` gives such a line no text, voice or take, so nothing can lay it with another model;
- the clip handler stops before Seedance with ``VOICE_PREPARE_FAILED`` (nothing rendered, the chain goes on); a
  silent draft renders on without the line;
- a re-voice whose take fails stops with the same code and leaves the clip as it was;
- ``plain_mux`` only lays a take; with none it synthesizes nothing and ships the clip without its line;
- a line too long to sync, and every fallback, lay the eleven_v3 take in every mode.
"""

import inspect

import pytest

from app.api.routes import rc3_approvals
from app.services import provider_readiness as pr
from app.services.tts import ELEVENLABS_MODEL_ID, ELEVENLABS_V3_MODEL_ID
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_lipsync
from app.workers.handlers.lipsync_dialogue import LineAudio
from app.workers.handlers.rc3_lipsync import Skipped
from tests.test_audio_v5 import done_clip, revoice_env
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401  (fixture)
from tests.test_rc3_clip_lipsync import PREPARED, lip, off_screen  # noqa: F401  (fixture)
from tests.test_rc3_lipsync_tts_booking import FakeMedia, _prepare, tts  # noqa: F401  (fixture)

# --- prepare: every failure leaves no line to lay ---------------------------------------------------


def _models(state, monkeypatch):
    """Record the model of every synthesis, so a test can say no v2 read was asked for."""
    models: list[str | None] = []

    async def synth(text, voice_id, api_key, model_id=ELEVENLABS_MODEL_ID, **_):
        models.append(model_id)
        if state.get("fail_model") in (model_id, "any"):
            raise RuntimeError("ElevenLabs TTS error 500: upstream")
        return b"audio"

    monkeypatch.setattr(rc3_lipsync, "synthesize_dialogue", synth)
    return models


def _assert_no_line(out):
    assert isinstance(out, Skipped) and out.reason == rc3_lipsync.REASON_PREPARE_FAILED
    assert (out.text, out.voice_id, out.take) == (None, None, None) and out.error


@pytest.mark.asyncio
@pytest.mark.parametrize("one_take", [True, False])
@pytest.mark.rc4_audio
async def test_a_failed_tts_leaves_no_line_and_asks_for_no_v2_read(tts, tmp_path, monkeypatch, one_take):  # noqa: F811
    monkeypatch.setattr(rc3_lipsync.get_settings(), "rc3_voice_delivery_enabled", one_take)
    tts["fail_model"] = ELEVENLABS_V3_MODEL_ID
    models = _models(tts, monkeypatch)
    _assert_no_line(await _prepare(tts, tmp=str(tmp_path)))
    assert models == [ELEVENLABS_V3_MODEL_ID]


@pytest.mark.asyncio
async def test_a_failed_transcript_leaves_no_line(tts, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rc3_lipsync.get_settings(), "rc3_voice_delivery_enabled", True)
    models = _models(tts, monkeypatch)

    async def no_words(project_id, key):
        return None

    async def stt_down(*a, **k):
        raise RuntimeError("scribe down")

    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "get_tts_v3_transcript", no_words)
    monkeypatch.setattr(rc3_lipsync, "transcribe_words", stt_down)
    _assert_no_line(await _prepare(tts, tmp=str(tmp_path)))
    assert ELEVENLABS_MODEL_ID not in models


@pytest.mark.asyncio
async def test_a_failed_reference_upload_leaves_no_line(tts, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rc3_lipsync.get_settings(), "rc3_voice_delivery_enabled", True)
    models = _models(tts, monkeypatch)

    async def upload_down(*a, **k):
        raise RuntimeError("s3 down")

    monkeypatch.setattr(rc3_lipsync, "upload_video", upload_down)
    _assert_no_line(await _prepare(tts, tmp=str(tmp_path)))
    assert models == [ELEVENLABS_V3_MODEL_ID]


@pytest.mark.asyncio
async def test_a_failed_padding_leaves_no_line(tts, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rc3_lipsync.get_settings(), "rc3_voice_delivery_enabled", True)
    _models(tts, monkeypatch)

    async def upload(*a, **k):
        return None

    class ShortMedia(FakeMedia):
        async def video_duration(self, path):
            return 1.0  # shorter than Seedance's minimum: padded with ffmpeg

        async def run_ffmpeg(self, *a, **k):
            raise RuntimeError("ffmpeg failed")

    monkeypatch.setattr(rc3_lipsync, "upload_video", upload)
    out = await rc3_lipsync.prepare(
        project_id="p1", plan_doc={}, plan_job={"job_id": "VJ-S02_SH05", "shot_ids": ["S02_SH05"]},
        direction_doc={"direction": {"shots": [{"shot_id": "S02_SH05", "primary_beat_ids": ["B1"]}]}},
        script={"scenes": [{"beats": [{"beat_id": "B1", "kind": "dialogue", "text": "안돼", "actor_refs": ["C_A"]}]}]},
        duration_sec=5, tmpdir=str(tmp_path), media=ShortMedia(), on_tts=tts["on_tts"],
    )
    _assert_no_line(out)


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_legacy_mode_reference_failing_leaves_no_line(tts, tmp_path, monkeypatch):  # noqa: F811
    """One-take off: the Seedance reference is a v2 read (never shipped); its failure ships no v2 line either."""
    monkeypatch.setattr(rc3_lipsync.get_settings(), "rc3_voice_delivery_enabled", False)
    tts["fail_model"] = ELEVENLABS_MODEL_ID
    _models(tts, monkeypatch)
    _assert_no_line(await _prepare(tts, tmp=str(tmp_path)))


@pytest.mark.asyncio
@pytest.mark.parametrize("one_take", [True, False])
@pytest.mark.rc4_audio
async def test_a_line_too_long_carries_its_v3_take_and_who_spoke_in_every_mode(tts, tmp_path, monkeypatch, one_take):  # noqa: F811
    monkeypatch.setattr(rc3_lipsync.get_settings(), "rc3_voice_delivery_enabled", one_take)
    _models(tts, monkeypatch)
    out = await rc3_lipsync.prepare(
        project_id="p1", plan_doc={}, plan_job={"job_id": "VJ-S02_SH05", "shot_ids": ["S02_SH05"]},
        direction_doc={"direction": {"shots": [{"shot_id": "S02_SH05", "primary_beat_ids": ["B1"]}]}},
        script={"scenes": [{"beats": [{"beat_id": "B1", "kind": "dialogue", "text": "안돼", "actor_refs": ["C_A"]}]}]},
        duration_sec=1, tmpdir=str(tmp_path), media=FakeMedia(), on_tts=tts["on_tts"],
    )
    assert isinstance(out, Skipped) and out.reason == "line_too_long"
    assert out.take is not None and out.take.audio and out.speaker == "C_A" and out.voice_id


# --- the clip: nothing is rendered, no other model reads the line ----------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("skipped", [Skipped(rc3_lipsync.REASON_PREPARE_FAILED, error="RuntimeError"),
                                     # a record shaped as before R1 (text and voice) is stopped all the same
                                     Skipped(rc3_lipsync.REASON_PREPARE_FAILED, "긴 대사", "voice-1")])
@pytest.mark.rc4_audio
async def test_a_failed_take_stops_the_clip_before_seedance_and_the_chain_goes_on(lip, skipped):  # noqa: F811
    lip.job.rc3_chain = True
    lip.fakes.prepare_result = skipped
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert FakeSeedance.instances == [] or all(i.submits == [] for i in FakeSeedance.instances)
    assert lip.fakes.mux_calls == []
    clip = lip.runs.clips["SH1"]
    assert clip["status"] == "failed" and clip["error"]["code"] == handler.VOICE_PREPARE_FAILED
    assert "no other voice model" in clip["error"]["message"]
    assert not any(r["provider_id"] == "seedance" for r in lip.credits.rows)
    assert lip.runs.clips["SH2"]["status"] != "failed" and lip.enqueued == ["clip-SH2"]


@pytest.mark.asyncio
async def test_a_silent_draft_renders_on_without_the_line(lip):  # noqa: F811
    """E2E 2026-11-18 (L-3): a silent draft prepares no line at all, so a take that would fail is never asked for."""
    lip.runs.plan["audioMode"] = pr.SILENT_DRAFT
    lip.fakes.prepare_result = Skipped(rc3_lipsync.REASON_PREPARE_FAILED, error="RuntimeError")
    await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["dialogueAudio"] == "none"
    assert lip.fakes.prepare_calls == [] and lip.fakes.mux_calls == []


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_skipped_line_with_text_but_no_take_lays_nothing(lip, monkeypatch):  # noqa: F811
    """A take is the only line laid: text and a voice alone never reach the mux, so no model is asked to read it."""
    off_screen(monkeypatch)  # L-2: on screen, the clip would stop before Seedance
    lip.fakes.prepare_result = Skipped("line_too_long", "긴 대사", "voice-1", speaker="C_A")
    await handler.process_rc3_clip("clip-SH1")
    assert lip.fakes.mux_calls == [] and lip.runs.clips["SH1"]["dialogueAudio"] == "none"


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_line_too_long_records_who_spoke_it(lip, monkeypatch):  # noqa: F811
    """Owner decision R3: the voice and Voice Bible version of a laid take are recorded, as for a synced line (L-2:
    its speaker off screen)."""
    off_screen(monkeypatch)
    profile = {"key": "C_A", "docId": "p1", "version": 3}
    lip.fakes.prepare_result = Skipped("line_too_long", "긴 대사", "voice-1", take=PREPARED.line, speaker="C_A",
                                       voice_profile=profile)
    await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    assert clip["lipsyncVoice"] == {"speaker": "C_A", "voiceId": "voice-1", "profile": profile}
    assert lip.fakes.mux_calls[-1]["take"] is PREPARED.line


# --- re-voice ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_re_voice_whose_take_fails_leaves_the_clip_as_it_was(lip, monkeypatch):  # noqa: F811
    downloads = revoice_env(lip, monkeypatch, done_clip())
    lip.fakes.prepare_result = Skipped(rc3_lipsync.REASON_PREPARE_FAILED, error="RuntimeError")
    await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    assert clip["revoice"]["status"] == "failed" and clip["revoice"]["error"]["code"] == handler.VOICE_PREPARE_FAILED
    assert clip["videoKey"] == "old.mp4" and clip["status"] == "done" and downloads == []
    assert lip.fakes.mux_calls == [] and FakeSeedance.instances == []


# --- the mux and the code ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_without_a_take_the_mux_synthesizes_nothing_and_strips_the_audio(tmp_path, monkeypatch):
    ran, synthesized, muxed = [], [], []

    class Media:
        async def run_ffmpeg(self, args, label):
            ran.append(args)

    async def synth(*a, **k):
        synthesized.append(a)
        return b"v2"

    async def v2_line(*a, **k):
        synthesized.append(a)

    async def mux(*a, **k):
        muxed.append(a)  # a mux that would succeed: only the missing take may stop it

    monkeypatch.setattr(rc3_lipsync, "synthesize_dialogue", synth)
    monkeypatch.setattr(rc3_lipsync, "v2_line", v2_line)
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "mux_cached_audio", mux)
    for take in (None, LineAudio(audio=b"", words=[])):
        ok = await rc3_lipsync.plain_mux(raw_path="raw.mp4", out_path="out.mp4", tmpdir=str(tmp_path), media=Media(),
                                         take=take)
        assert ok is False
    assert synthesized == [] and muxed == [] and len(ran) == 2 and all("-an" in args for args in ran)


def test_no_shipped_path_on_the_rc4_path_can_reach_the_v2_model():
    """On the RC4 path the v2 line is reachable only through the legacy Seedance reference (never shipped).

    Merge of integration/rc4-redesign with sandbox (owner decision 2026-11-24): the #1030 path, the default, ships v2
    reads on purpose (``measure``, ``plain_mux_lines``); the RC4 path (``_prepare_rc4``, ``plain_mux``) never does.
    """
    mux = inspect.getsource(rc3_lipsync.plain_mux)
    assert "v2_line(" not in mux and "synthesize_dialogue(" not in mux
    assert "v2_line(" not in inspect.getsource(rc3_lipsync._prepare_rc4)
    clip_handler = inspect.getsource(handler)
    assert "v2_line(" not in clip_handler and "ELEVENLABS_MODEL_ID" not in clip_handler
    callers = sorted(name for name, fn in inspect.getmembers(rc3_lipsync, inspect.isfunction)
                     if fn.__module__ == rc3_lipsync.__name__ and name != "v2_line" and "v2_line(" in inspect.getsource(fn))
    assert callers == ["measure", "plain_mux_lines", "reference_url"]


# --- R3: the rates the page estimates with -----------------------------------------------------


def test_the_config_gives_the_rates_a_clip_action_is_estimated_with(monkeypatch):
    s = rc3_approvals.get_settings()
    monkeypatch.setattr(s, "rc3_clip_reserve_usd_per_sec", 0.121)
    monkeypatch.setattr(s, "lipsync_max_regenerations", 2)
    monkeypatch.setattr(s, "elevenlabs_cost_per_char", 0.000182)
    monkeypatch.setattr(s, "elevenlabs_stt_usd_per_hour", 0.2)
    monkeypatch.setattr(s, "rc3_dialogue_lipsync_enabled", True)
    monkeypatch.setattr(s, "rc3_closed_mouth_fallback_enabled", False)
    assert rc3_approvals.clip_cost(s) == {"usdPerSec": 0.121, "dialogueRenders": 3, "ttsUsdPerChar": 0.000182,
                                          "sttUsdPerHour": 0.2}
    monkeypatch.setattr(s, "rc3_closed_mouth_fallback_enabled", True)
    assert rc3_approvals.clip_cost(s)["dialogueRenders"] == 4
    monkeypatch.setattr(s, "rc3_dialogue_lipsync_enabled", False)
    assert rc3_approvals.clip_cost(s)["dialogueRenders"] == 1


@pytest.mark.asyncio
async def test_the_config_route_serves_the_rates(monkeypatch):
    s = rc3_approvals.get_settings()
    monkeypatch.setattr(s, "rc3_dialogue_lipsync_enabled", True)
    monkeypatch.setattr(s, "rc3_closed_mouth_fallback_enabled", False)
    monkeypatch.setattr(s, "lipsync_max_regenerations", 2)
    config = await rc3_approvals.rc3_config(object())
    assert config["clipCost"] == rc3_approvals.clip_cost(s) and config["clipCost"]["dialogueRenders"] == 3


def test_a_history_draw_keeps_the_voice_it_was_spoken_with():
    voice = {"speaker": "C_A", "voiceId": "v1", "profile": {"docId": "p1", "version": 1}}
    entry = handler._draw_entry({"videoKey": "old.mp4", "lipsyncVoice": voice})
    assert entry["lipsyncVoice"] == voice
    assert handler._draw_entry({"videoKey": "old.mp4"})["lipsyncVoice"] is None
