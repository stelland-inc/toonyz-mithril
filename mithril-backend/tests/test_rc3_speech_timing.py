"""Batch 10, intent rc3-shots-are-timed-without-their-speech: shots fitted to measured lines."""

import asyncio
import pytest

from app.config import get_settings
from app.core import rc3_dialogue, rc3_duration, rc3_video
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
    monkeypatch.setattr(rc3_lipsync, "listed_voice", lambda project_id, speaker: asyncio.sleep(0, f"voice-{speaker}"))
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
    # The shot budget is always on: any whole 4-10 s, so the next whole second that fits, not the 5/8/10 grid.
    assert doc["plan"]["jobs"][0]["request_duration_sec"] == 9
    assert doc["speechTiming"] == {"SH1": {"lineSec": line_sec, "lengthenedFrom": 8}}
    # The shot budget's own OVER_TARGET may be there too; only the speech warning is this test's.
    assert doc["speechTooLong"] == [] and "SPEECH_DOES_NOT_FIT" not in doc["planWarnings"]

    async def too_long(**kwargs):
        return {"SH1": {"lineSec": 30.0, "speaker": "P1", "voiceId": "v", "text": "t"}}

    monkeypatch.setattr(handler.rc3_lipsync, "measure_lines", too_long)
    await _process(env, [generation_reply()])
    assert "SPEECH_DOES_NOT_FIT" in env.runs.doc["planWarnings"] and env.runs.doc["speechTooLong"] == ["SH1"]


@pytest.mark.asyncio
async def test_without_the_gate_nothing_is_measured(env, monkeypatch):  # noqa: F811
    _gates(monkeypatch, on=False)

    async def measure(**kwargs):
        raise AssertionError("measured without the gate")

    monkeypatch.setattr(handler.rc3_lipsync, "measure_lines", measure)
    await _process(env, [generation_reply()])
    assert "speechTiming" not in env.runs.doc


# --- E2E 2026-11-19 (option B): the voices confirmed for the run are measured, as they are voiced ---------------------
#
# 사방신 ep.1: both of the run's voices were drafts the PD confirmed for this run. The clip honours that
# (``prepare`` passes the plan's ``voiceAcknowledged``), but ``measure_lines`` did not, so every line was refused,
# nothing was measured, and the video plan failed AUDIO_MEASUREMENT_MISSING.


def _draft_voice(monkeypatch, line_sec=2.5):
    from types import SimpleNamespace

    from app.workers.handlers import rc3_voices

    settings = rc3_lipsync.get_settings()
    for name, value in (("elevenlabs_api_key", "k"), ("rc3_voice_bible_enabled", True),
                        ("rc3_voice_identity_enabled", True), ("rc3_series_voices_enabled", False)):
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "job_line",
                        lambda job, direction, script: {"text": "가자", "speaker": "C_A", "beats": []})
    monkeypatch.setattr(rc3_lipsync, "listed_voice", lambda project_id, speaker: asyncio.sleep(0, "hashed"))
    monkeypatch.setattr(rc3_lipsync, "performance_tag", lambda doc, job, speaker: None)

    async def gender(project_id, speaker):
        return None

    async def resolve(project_id, speaker):
        return SimpleNamespace(voice_id="draft-voice", profile={"key": "name:A", "version": 2, "status": "draft"})

    async def voice_plan(project_id, text, voice_id, profile):
        return voice_id, "ko", {}, {}

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts, **_):
        return LineAudio(audio=b"a", words=[{"text": text, "start": 0.2, "end": line_sec}])

    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(rc3_voices, "resolve", resolve)
    monkeypatch.setattr(rc3_lipsync, "voice_plan", voice_plan)
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    monkeypatch.setattr(rc3_lipsync, "line_delivery", lambda *a, **k: None)
    return [{"job_id": "VJ-SH1", "shot_ids": ["SH1"]}]


@pytest.mark.asyncio
async def test_a_draft_voice_confirmed_for_the_run_is_measured(monkeypatch):
    jobs = _draft_voice(monkeypatch)
    measured = await rc3_lipsync.measure_lines(project_id="p1", plan_jobs=jobs, direction_doc={}, script={},
                                               acknowledged={"name:A": {"version": 2}})
    assert measured == {"SH1": {"lineSec": 2.5, "speaker": "C_A", "voiceId": "draft-voice", "text": "가자"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("acknowledged", [None, {}, {"name:A": {"version": 1}}, {"name:B": {"version": 2}}])
async def test_a_draft_voice_not_confirmed_for_the_run_is_still_not_measured(monkeypatch, acknowledged):
    jobs = _draft_voice(monkeypatch)
    assert await rc3_lipsync.measure_lines(project_id="p1", plan_jobs=jobs, direction_doc={}, script={},
                                           acknowledged=acknowledged) == {}


@pytest.mark.asyncio
async def test_the_plan_measures_with_the_run_s_confirmed_voices(env, monkeypatch):  # noqa: F811
    _gates(monkeypatch)
    monkeypatch.setattr(handler.settings, "rc3_voice_identity_enabled", False)  # no gate before measuring
    env.runs.run["voiceAcknowledged"] = {"name:A": {"version": 2}}
    seen = {}

    async def measure(**kwargs):
        seen.update(kwargs)
        return {}

    monkeypatch.setattr(handler.rc3_lipsync, "measure_lines", measure)
    await _process(env, [generation_reply()])
    assert seen["acknowledged"] == {"name:A": {"version": 2}}


# --- every line of a clip is measured, not only the lip-synced one (2026-12-20) -----------------------------------------------


def _scene(monkeypatch, beats, visible, seconds):
    """A shot with these lines (id, speaker, text), who is seen in it, and how long each text takes to say."""
    monkeypatch.setattr(get_settings(), "elevenlabs_api_key", "key")
    monkeypatch.setattr(get_settings(), "rc3_dialogue_director_enabled", True)
    monkeypatch.setattr(rc3_lipsync.rc3_scene_graph, "in_frame_of", lambda doc, shot: visible)
    monkeypatch.setattr(rc3_lipsync, "listed_voice", lambda project_id, speaker: asyncio.sleep(0, f"voice-{speaker}"))
    monkeypatch.setattr(rc3_lipsync, "performance_tag", lambda doc, job, speaker: "calm")
    monkeypatch.setattr(rc3_lipsync, "speaker_gender", lambda project_id, speaker: asyncio.sleep(0, None))

    async def v3_line(project_id, text, *_, **__):
        return LineAudio(audio=b"a", words=[{"text": text, "start": 0.0, "end": seconds[text]}] if text in seconds else [])

    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    script = {"scenes": [{"scene_id": "S1", "beats": [
        {"beat_id": b, "kind": "dialogue", "actor_refs": [who], "text": text} for b, who, text in beats]}]}
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "S1", "primary_beat_ids": [b for b, _, _ in beats]}]}
    return {"project_id": "p1", "plan_jobs": [{"job_id": "VJ-SH1", "shot_ids": ["SH1"]}],
            "direction_doc": {"direction": direction}, "script": script}, direction, script


@pytest.mark.asyncio
async def test_a_voice_nobody_is_seen_saying_is_measured(monkeypatch):
    given, direction, script = _scene(monkeypatch, [("B1", "C_A", "Wait")], ["C_B"], {"Wait": 2.5})
    measured = await rc3_lipsync.measure_lines(**given)
    assert (measured["SH1"]["lineSec"], measured["SH1"]["layerSec"]) == (2.5, 2.5)
    found = rc3_duration.needs(direction, script, measured, stretch_max=1.35)[0]
    assert (found["speechSource"], found["needSec"]) == ("measured", 4)  # no mouth to wait for: the line, its lead and its tail


@pytest.mark.asyncio
async def test_the_second_speaker_counts_for_the_length_of_the_clip(monkeypatch):
    given, direction, script = _scene(monkeypatch, [("B1", "C_A", "What"), ("B2", "C_B", "Marry me")], ["C_A", "C_B"],
                                      {"What": 4.0, "Marry me": 5.0})
    measured = await rc3_lipsync.measure_lines(**given)
    assert (measured["SH1"]["lineSec"], measured["SH1"]["layerSec"]) == (9.3, 5.3)  # with the pause between them
    # 4.0 s lip-synced needs 6 s; the other line keeps its own time
    assert rc3_duration.needs(direction, script, measured, stretch_max=1.35)[0]["needSec"] == 12


@pytest.mark.asyncio
async def test_a_laid_line_that_cannot_be_timed_leaves_the_shot_unmeasured(monkeypatch):
    given, *_ = _scene(monkeypatch, [("B1", "C_A", "What"), ("B2", "C_B", "Gone")], ["C_A", "C_B"], {"What": 4.0})
    assert await rc3_lipsync.measure_lines(**given) == {}


@pytest.mark.parametrize(("seconds", "laid_after", "need"), [
    (11.24, True, 15), (11.24, False, 16), (13.8, True, 15), (14.0, True, 20), (8.08, True, 12), (8.08, False, 12)])
def test_a_line_the_longest_clip_holds_is_not_too_long_for_a_voice_laid_afterwards(seconds, laid_after, need):
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "S1", "primary_beat_ids": ["B1"]}]}
    script = {"scenes": [{"scene_id": "S1", "beats": [{"beat_id": "B1", "kind": "dialogue", "text": "x"}]}]}
    found = rc3_duration.needs(direction, script, {"SH1": {"lineSec": seconds}}, stretch_max=1.35, laid_after=laid_after)
    assert found[0]["needSec"] == need
