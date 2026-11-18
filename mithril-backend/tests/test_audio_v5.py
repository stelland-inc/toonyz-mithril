"""Audio V5 (intent rc3-audio-ships-unchecked-and-costs-a-render-to-fix): measured audio, re-voice."""

import pytest

from app.core import rc3_audio_qa as qa
from app.services.firestore import Rc3StoryboardRefused
from app.workers.handlers import lipsync_dialogue
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_cut_generation as cut_handler
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401
from tests.test_rc3_clip_lipsync import lip  # noqa: F401
from tests.test_rc3_video_route import CLIP_REQUEST, _ClipRuns, _service

AT = "2026-11-14T00:00:00+00:00"

# Real ffmpeg 7.1 output (2026-11-14): a 2 s tone at half scale then 1.5 s of silence.
TONE_THEN_SILENCE = """[silencedetect @ 0x1] silence_start: 1.999977
[Parsed_ebur128_0 @ 0x2] Summary:

  Integrated loudness:
    I:         -28.1 LUFS
    Threshold: -38.3 LUFS

  Loudness range:
    LRA:         1.2 LU
    Threshold: -50.1 LUFS

  True peak:
    Peak:      -24.1 dBFS
[silencedetect @ 0x1] silence_end: 3.5 | silence_duration: 1.500023
[Parsed_astats_1 @ 0x3] Overall
[Parsed_astats_1 @ 0x3] Peak level dB: -24.084520
[Parsed_astats_1 @ 0x3] RMS level dB: -29.524971
[Parsed_astats_1 @ 0x3] Flat factor: 0.000000
[Parsed_astats_1 @ 0x3] Peak count: 960.000000
size=N/A time=00:00:03.50 bitrate=N/A speed= 189x"""

# Real ffmpeg 7.1 output: a tone driven into 16-bit full scale (hard clipping).
CLIPPED = """    I:          -1.3 LUFS
    Peak:        0.1 dBFS
[Parsed_astats_1 @ 0x3] Peak level dB: 0.000000
[Parsed_astats_1 @ 0x3] Flat factor: 31.364034
[silencedetect @ 0x1] silence_start: 1.2
size=N/A time=00:00:02.00 bitrate=N/A speed= 283x"""


# --- measuring ---------------------------------------------------------------------------------


def test_real_ffmpeg_output_is_parsed():
    m = qa.parse(TONE_THEN_SILENCE)
    assert (m["lufs"], m["lra"], m["truePeak"], m["peakDb"], m["flatFactor"], m["duration"]) == (
        -28.1, 1.2, -24.1, -24.08452, 0.0, 3.5
    )
    assert m["silences"] == [{"start": 1.999977, "end": 3.5}] and qa.silent_share(m) == 0.429
    clipped = qa.parse(CLIPPED)
    assert clipped["silences"] == [{"start": 1.2, "end": 2.0}]  # silence running to the end
    assert qa.measure_args("/tmp/a.mp4")[:4] == ["-hide_banner", "-nostats", "-i", "/tmp/a.mp4"]


def test_clip_checks_follow_test_10():
    m = qa.parse(TONE_THEN_SILENCE)
    checks = {c["kind"]: c for c in qa.clip_checks(m, voiced=True, last_word_end=3.45, cer=0.2)}
    assert checks["true_peak"]["level"] == "ok" and checks["clipping"]["level"] == "ok"
    assert checks["truncation"]["level"] == "warn" and checks["truncation"]["value"] == 0.05
    assert checks["intelligibility"]["level"] == "warn" and checks["intelligibility"]["action"] == "re-voice the line"
    assert "silence" not in checks and "loudness" not in checks  # -28 LUFS, 43 % silent: heard

    clipped = {c["kind"]: c for c in qa.clip_checks(qa.parse(CLIPPED), voiced=True)}
    assert clipped["clipping"]["level"] == "fail" and clipped["true_peak"]["level"] == "warn"

    hush = qa.parse(TONE_THEN_SILENCE.replace("I:         -28.1", "I:         -41.0"))
    assert {c["kind"]: c["level"] for c in qa.clip_checks(hush, voiced=True)}["loudness"] == "warn"
    empty = {**qa.parse(TONE_THEN_SILENCE), "silences": [{"start": 0.0, "end": 3.4}]}
    assert {c["kind"]: c["level"] for c in qa.clip_checks(empty, voiced=True)}["silence"] == "fail"
    assert [c["kind"] for c in qa.clip_checks(empty, voiced=False)] == ["true_peak", "clipping"]


def test_cut_checks_judge_loudness_only_against_a_target():
    m = qa.parse(TONE_THEN_SILENCE)
    assert {c["kind"]: c["level"] for c in qa.cut_checks(m, -28.5)}["loudness"] == "ok"
    off = {c["kind"]: c for c in qa.cut_checks(m, -16.0)}["loudness"]
    assert off["level"] == "warn" and off["action"] == "turn on the master pass"
    assert [c["kind"] for c in qa.cut_checks(m, None)] == ["true_peak", "clipping"]


def test_the_record_takes_the_worst_level_and_the_line_cer_the_shipped_attempt():
    checks = qa.clip_checks(qa.parse(CLIPPED), voiced=False)
    rec = qa.record(checks, AT)
    assert rec["level"] == "fail" and rec["calibrated"] is False and rec["tool"] == qa.TOOL
    assert qa.record([], AT, error="ffmpeg exited 1") == {
        "checks": [], "level": "warn", "measuredAt": AT, "tool": qa.TOOL, "calibrated": False,
        "error": "ffmpeg exited 1",
    }
    report = {"attempts": [{"reasons": ["wrong_line"], "cer": 0.5}, {"cer": 0.08, "shipped_cer": 0.04}]}
    assert qa.line_cer(report) == 0.04
    assert qa.line_cer({"attempts": [{"cer": 0.1}]}) == 0.1 and qa.line_cer(None) is None


# --- the clip and cut handlers -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_clip_with_audio_gets_a_qa_record_only_with_the_gate(lip, monkeypatch):  # noqa: F811
    from tests.test_rc3_clip_lipsync import _applied

    measured = []

    async def run_measure(path):
        measured.append(path)
        return qa.parse(TONE_THEN_SILENCE)

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return _applied(outcome.video_path)

    lip.fakes.script = script
    monkeypatch.setattr(qa, "run_measure", run_measure)
    await handler.process_rc3_clip("clip-SH1")
    assert "audioQa" not in lip.runs.clips["SH1"] and measured == []

    monkeypatch.setattr(handler.settings, "rc3_audio_qa_enabled", True)
    await handler.process_rc3_clip("clip-SH1")
    record = lip.runs.clips["SH1"]["audioQa"]
    assert record["level"] == "ok" and {c["kind"] for c in record["checks"]} == {"true_peak", "clipping", "truncation"}

    async def broken(path):
        raise RuntimeError("ffmpeg exited 1")

    monkeypatch.setattr(qa, "run_measure", broken)
    await handler.process_rc3_clip("clip-SH1")
    assert lip.runs.clips["SH1"]["audioQa"]["error"] == "ffmpeg exited 1"
    assert lip.runs.clips["SH1"]["status"] == "done"


@pytest.mark.asyncio
async def test_the_cut_is_judged_against_the_master_target(monkeypatch):
    cut_env = cut_tests.env.__wrapped__(monkeypatch)
    settings = cut_handler.get_settings()
    monkeypatch.setattr(settings, "rc3_audio_qa_enabled", True)

    async def run_measure(path):
        return qa.parse(TONE_THEN_SILENCE)

    async def master(path, tmpdir):
        return {"lufs": -16.0, "target": {"lufs": -16.0, "truePeak": -1.5, "lra": 11.0}, "error": None}

    monkeypatch.setattr(qa, "run_measure", run_measure)
    cut_env.install(cut_tests.make_job([cut_tests.item("SH1")]))
    await cut_handler.process_rc3_cut("cut-1234567890")
    without_master = cut_env.runs.cut()["audioQa"]
    assert [c["kind"] for c in without_master["checks"]] == ["true_peak", "clipping"]

    monkeypatch.setattr(settings, "rc3_master_loudness_enabled", True)
    monkeypatch.setattr(cut_handler, "_master", master)
    cut_env.runs.cut_writes.clear()
    await cut_handler.process_rc3_cut("cut-1234567890")
    loud = {c["kind"]: c for c in cut_env.runs.cut()["audioQa"]["checks"]}["loudness"]
    assert loud["level"] == "warn" and loud["target"] == -16.0  # the fake measured -28.1


# --- re-voice: the request ---------------------------------------------------------------------


REVOICE = CLIP_REQUEST.model_copy(update={"chain": False, "revoice": True, "revoice_reason": " new voice "})


@pytest.mark.asyncio
async def test_a_re_voice_needs_its_gate_and_a_finished_clip_with_a_raw_render(monkeypatch):
    settings = handler.settings
    monkeypatch.setattr(settings, "rc3_revoice_enabled", False)
    runs = _ClipRuns(clips=[{"shotId": "SH1", "status": "done", "rawVideoKey": "raw"}])
    service, _ = _service(monkeypatch, runs)
    with pytest.raises(Rc3StoryboardRefused) as off:
        await service.create_rc3_clip_job(REVOICE, "u1")
    assert off.value.reason == "revoice_disabled"
    monkeypatch.setattr(settings, "rc3_revoice_enabled", True)
    for clip, code in (({"shotId": "SH1", "status": "done"}, "revoice_unavailable"),
                       ({"shotId": "SH1", "status": "failed", "rawVideoKey": "raw"}, "revoice_unavailable"),
                       ({"shotId": "SH1", "status": "done", "rawVideoKey": "raw", "revoice": {"status": "running"}},
                        "revoice_running")):
        service, _ = _service(monkeypatch, _ClipRuns(clips=[clip]))
        with pytest.raises(Rc3StoryboardRefused) as refused:
            await service.create_rc3_clip_job(REVOICE, "u1")
        assert refused.value.reason == code


@pytest.mark.asyncio
async def test_a_re_voice_job_leaves_the_clip_done_and_tracks_itself(monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_revoice_enabled", True)
    runs = _ClipRuns(clips=[{"shotId": "SH1", "status": "done", "rawVideoKey": "raw"}])
    service, ref = _service(monkeypatch, runs)
    job = await service.create_rc3_clip_job(REVOICE, "u1")
    assert job.rc3_revoice is True and job.rc3_revoice_reason == "new voice" and job.rc3_chain is False
    [(shot, fields)] = runs.upserts
    assert shot == "SH1" and set(fields) == {"revoice"}
    assert fields["revoice"]["status"] == "queued" and fields["revoice"]["jobId"] == job.id


# --- re-voice: the job -------------------------------------------------------------------------


def done_clip(**extra):
    return {
        "shotId": "SH1", "order": 0, "status": "done", "videoKey": "old.mp4", "videoUrl": "https://cdn/old.mp4",
        "rawVideoKey": "old.raw.mp4", "lipsyncReportKey": "old.lipsync.json", "costUsd": 0.6, "durationSec": 8,
        "seedanceTaskId": "task-1", "drawnAt": "2026-11-13", "lipsyncStatus": "applied",
        "dialogueTiming": [{"beatId": "B2", "startSec": 0.5, "endSec": 1.4}], "history": [], **extra,
    }


def revoice_env(state, monkeypatch, clip):
    state.runs.clips = {"SH1": clip}
    state.job.rc3_revoice, state.job.rc3_revoice_reason = True, "new voice"
    downloads = []

    async def download_binary(key):
        downloads.append(key)
        return b"RAW"

    async def download_json(key):
        return {"attempts": [{"seed_words": [{"text": "도와줘!", "start": 0.7, "end": 1.5}]}]}

    monkeypatch.setattr(handler, "download_binary_object", download_binary)
    monkeypatch.setattr(handler, "download_json_object", download_json)
    return downloads


@pytest.mark.asyncio
async def test_a_synced_clip_is_re_voiced_onto_its_raw_render_without_seedance(lip, monkeypatch):  # noqa: F811
    downloads = revoice_env(lip, monkeypatch, done_clip())
    seen = []

    async def check_render(params, line, ref_path, raw_path, attempt, report, result, transcribe, media, rng, align):
        seen.append((raw_path, rng(), align))
        shipped = raw_path.replace("raw.mp4", "shipped.mp4")
        with open(shipped, "wb") as f:
            f.write(b"NEW")
        result.video_path, result.dialogue_timing, result.timing_source = shipped, [
            {"beatId": "B2", "startSec": 0.7, "endSec": 1.6}], "stt"
        return []

    monkeypatch.setattr(lipsync_dialogue, "check_render", check_render)
    out = await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    assert out["status"] == "completed" and FakeSeedance.instances == []
    assert downloads == ["old.raw.mp4"] and seen[0][1] == 0.0 and seen[0][2] is None
    assert clip["status"] == "done" and clip["costUsd"] == 0.6 and clip["rawVideoKey"] == "old.raw.mp4"
    assert clip["videoKey"].endswith("/clip-SH1.mp4") and lip.videos[clip["videoKey"]] == b"NEW"
    assert clip["lipsyncStatus"] == "applied" and clip["dialogueTiming"][0]["startSec"] == 0.7
    assert clip["history"] == [{"videoKey": "old.mp4", "videoUrl": "https://cdn/old.mp4", "taskId": "task-1",
                                "costUsd": 0.0, "drawnAt": "2026-11-13", "lipsyncStatus": "applied",
                                "dialogueTiming": [{"beatId": "B2", "startSec": 0.5, "endSec": 1.4}],
                                # Owner decision R3: a history draw keeps the voice it was spoken with (none here).
                                "lipsyncVoice": None, "revoiced": True}]
    assert clip["revoice"]["status"] == "done" and clip["revoice"]["reason"] == "new voice"
    assert lip.json[clip["lipsyncReportKey"]]["revoice"] is True


@pytest.mark.asyncio
async def test_a_line_that_cannot_sync_is_laid_like_the_fallback(lip, monkeypatch):  # noqa: F811
    revoice_env(lip, monkeypatch, done_clip())

    async def check_render(*a):
        return ["wrong_line"]

    async def placed(path, beats, onset, transcribe):
        raise AssertionError("a laid take is timed from its own words")

    monkeypatch.setattr(lipsync_dialogue, "check_render", check_render)
    monkeypatch.setattr(handler.rc3_lipsync, "placed_timing", placed)
    await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    assert lip.fakes.mux_calls[-1]["delay_sec"] == 0.7  # where the render speaks, from the old report
    assert (clip["lipsyncStatus"], clip["lipsyncReason"], clip["lipsyncFallback"]) == ("fallback", "wrong_line", "talking")
    # Owner decision R1: the re-voice lays its new take in every mode, timed from its own words (0.7 + 1.0).
    assert lip.fakes.mux_calls[-1]["take"].audio == b"v3"
    assert clip["dialogueTiming"] == [{"beatId": "B2", "startSec": 0.7, "endSec": pytest.approx(1.7)}]

    revoice_env(lip, monkeypatch, done_clip(lipsyncStatus="fallback", lipsyncFallback="closed_mouth"))
    monkeypatch.setattr(handler.settings, "rc3_closed_mouth_lead_sec", 0.3)
    await handler.process_rc3_clip("clip-SH1")
    assert lip.fakes.mux_calls[-1]["delay_sec"] == 0.3
    assert lip.runs.clips["SH1"]["lipsyncFallback"] == "closed_mouth"


@pytest.mark.asyncio
async def test_a_failed_re_voice_keeps_the_clip_as_it_was(lip, monkeypatch):  # noqa: F811
    from app.workers.handlers.rc3_lipsync import Skipped

    revoice_env(lip, monkeypatch, done_clip())
    lip.fakes.prepare_result = Skipped("multi_speaker")
    out = await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    assert out["status"] == "failed" and clip["videoKey"] == "old.mp4" and clip["status"] == "done"
    assert clip["revoice"]["status"] == "failed" and clip["revoice"]["error"]["code"] == "revoice_unavailable"
    assert "multi_speaker" in clip["revoice"]["error"]["message"] and lip.queue.failures
