"""Batch 10, intent rc3-shots-are-timed-without-their-speech: shots fitted to measured lines."""

import pytest

from app.core import rc3_dialogue, rc3_video
from app.workers.handlers import rc3_lipsync
from app.workers.handlers import rc3_video_request_generation as handler
from app.workers.handlers.lipsync_dialogue import LineAudio
from tests.test_rc3_video_request_handler import _process, env, generation_reply  # noqa: F401

STRETCH = 1.35


def test_a_shot_grows_to_the_shortest_length_its_line_fits():
    just_over_5 = rc3_dialogue.max_line_sec(5, STRETCH) + 0.1
    lengths, lengthened, too_long = rc3_video.speech_lengths(
        {"SH1": 5, "SH2": 5, "SH3": 10, "SH4": 5},
        {
            "SH1": {"lineSec": 1.0},
            "SH2": {"lineSec": just_over_5},
            "SH3": {"lineSec": 2.0},  # already long enough: never shortened
            "SH4": {"lineSec": rc3_dialogue.max_line_sec(10, STRETCH) + 1},
        },
        None,
        STRETCH,
    )
    assert lengths == {"SH1": 5, "SH2": 8, "SH3": 10, "SH4": 10}
    assert lengthened == {"SH2": 5, "SH4": 5} and too_long == ["SH4"]

    budget, _, _ = rc3_video.speech_lengths({"SH2": 4}, {"SH2": {"lineSec": just_over_5}}, [4, 5, 6, 7, 8, 9, 10], STRETCH)
    assert budget["SH2"] == min(d for d in range(4, 11) if rc3_dialogue.fits_duration(just_over_5, d, STRETCH))


@pytest.mark.asyncio
async def test_lines_are_measured_with_the_clips_voice_and_tag_and_skips_are_left_out(monkeypatch):
    settings = rc3_lipsync.get_settings()
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(settings, "rc3_series_voices_enabled", False)
    lines = {"VJ-SH1": {"text": "Run!", "speaker": "P1", "beats": []}, "VJ-SH2": {"skip": "multi_speaker"},
             "VJ-SH3": {"text": "Boom", "speaker": "P2", "beats": []}}
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "job_line", lambda job, direction, script: lines[job["job_id"]])
    monkeypatch.setattr(rc3_lipsync, "voice_for_speaker", lambda speaker, gender=None: f"voice-{speaker}")
    monkeypatch.setattr(rc3_lipsync, "performance_tag", lambda doc, job, speaker: "panicked")

    async def gender(project_id, speaker):
        return None

    calls = []

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts, **_):
        calls.append((text, voice_id, tag))
        if text == "Boom":
            raise RuntimeError("ElevenLabs 401")
        return LineAudio(audio=b"a", words=[{"text": "Run!", "start": 0.1, "end": 1.234}])

    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    jobs = [{"job_id": f"VJ-SH{i}", "shot_ids": [f"SH{i}"]} for i in (1, 2, 3)]
    measured = await rc3_lipsync.measure_lines(project_id="p1", plan_jobs=jobs, direction_doc={}, script={})
    assert measured == {"SH1": {"lineSec": 1.23, "speaker": "P1", "voiceId": "voice-P1", "text": "Run!"}}
    assert calls[0] == ("Run!", "voice-P1", "[panicked]")

    monkeypatch.setattr(settings, "elevenlabs_api_key", "")
    assert await rc3_lipsync.measure_lines(project_id="p1", plan_jobs=jobs, direction_doc={}, script={}) == {}


def _gates(monkeypatch, on=True):
    monkeypatch.setattr(handler.settings, "rc3_speech_timing_enabled", on)
    monkeypatch.setattr(handler.settings, "rc3_dialogue_lipsync_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_shot_budget_enabled", False)


@pytest.mark.asyncio
async def test_the_plan_fits_shots_to_their_lines_and_warns_when_one_fits_nothing(env, monkeypatch):  # noqa: F811
    _gates(monkeypatch)
    line_sec = rc3_dialogue.max_line_sec(8, handler.settings.lipsync_stretch_max) + 0.2

    async def measure(**kwargs):
        assert kwargs["plan_jobs"][0]["shot_ids"] == ["SH1"]
        return {"SH1": {"lineSec": line_sec, "speaker": "P1", "voiceId": "v", "text": "t"}}

    monkeypatch.setattr(handler.rc3_lipsync, "measure_lines", measure)
    await _process(env, [generation_reply()])
    doc = env.runs.doc
    assert doc["plan"]["jobs"][0]["request_duration_sec"] == 10
    assert doc["speechTiming"] == {"SH1": {"lineSec": line_sec, "lengthenedFrom": 8}}
    assert doc["speechTooLong"] == [] and doc["planWarnings"] == []

    async def too_long(**kwargs):
        return {"SH1": {"lineSec": 30.0, "speaker": "P1", "voiceId": "v", "text": "t"}}

    monkeypatch.setattr(handler.rc3_lipsync, "measure_lines", too_long)
    await _process(env, [generation_reply()])
    assert env.runs.doc["planWarnings"] == ["SPEECH_DOES_NOT_FIT"] and env.runs.doc["speechTooLong"] == ["SH1"]


@pytest.mark.asyncio
async def test_without_the_gate_nothing_is_measured(env, monkeypatch):  # noqa: F811
    _gates(monkeypatch, on=False)

    async def measure(**kwargs):
        raise AssertionError("measured without the gate")

    monkeypatch.setattr(handler.rc3_lipsync, "measure_lines", measure)
    await _process(env, [generation_reply()])
    assert "speechTiming" not in env.runs.doc
