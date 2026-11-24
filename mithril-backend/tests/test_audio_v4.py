"""Audio V4 (intent rc3-line-timing-is-guessed-by-stt): alignment as the timing source, the
closed-mouth fallback."""

from types import SimpleNamespace

import pytest

from app.core import lipsync_warp as warp
from app.models.provider import VideoSubmitResult
from app.prompts.rc3_shot_rules import NOBODY_SPEAKS
from app.services import alignment
from app.workers.handlers import lipsync_dialogue as loop
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_lipsync
from app.workers.handlers.lipsync_dialogue import LipsyncResult, RenderOutcome
from tests.test_lipsync_dialogue import REF, SEED, TEXT, Harness, _w
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401
from tests.test_rc3_clip_lipsync import lip  # noqa: F401

# --- the alignment client ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_alignment_sends_the_text_and_keeps_words_with_their_loss(monkeypatch):
    sent = []

    class Client:
        def __init__(self, **_):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers, data, files):
            sent.append((url, data, files["file"][0]))
            return SimpleNamespace(status_code=200, text="", json=lambda: {
                "words": [{"text": "감히", "start": 0.1, "end": 0.4, "loss": 0.2},
                          {"text": " ", "start": 0.4, "end": 0.5, "loss": 0.0},
                          {"text": "내", "start": 0.5, "end": 0.6, "loss": 0.4}],
                "loss": 0.3,
            })

    class NoLimit:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(alignment.httpx, "AsyncClient", Client)
    monkeypatch.setattr(alignment, "distributed_rate_limit", lambda name: NoLimit())
    found = await alignment.align(b"wav", "감히 내", "k", filename="a.wav")
    assert sent == [("https://api.elevenlabs.io/v1/forced-alignment", {"text": "감히 내"}, "a.wav")]
    assert found.words == [{"text": "감히", "start": 0.1, "end": 0.4, "loss": 0.2},
                           {"text": "내", "start": 0.5, "end": 0.6, "loss": 0.4}]
    assert found.loss == 0.3 and alignment.mean_loss(found.words) == 0.3


def test_aligned_words_must_follow_the_texts_words():
    words = [_w("감히", 0, 1), _w("—", 1, 1.1), _w("내", 1.1, 1.2)]
    assert [w["text"] for w in alignment.fit(words, "감히 — 내") or []] == []  # the dash is not a word
    assert [w["text"] for w in alignment.fit(words, "감히 내")] == ["감히", "내"]
    assert alignment.fit(words, "감히 내 앞에서") is None


def test_the_word_check_can_ignore_the_word_count():
    heard = [_w("감히내", 0, 1), _w("앞에서", 1, 2)]  # STT joined two words
    assert warp.word_check(TEXT, heard)[0] is False
    assert warp.word_check(TEXT, heard, same_count=False)[0] is True
    assert warp.word_check(TEXT, [_w("형", 0, 1)], same_count=False)[0] is False


# --- the loop ----------------------------------------------------------------------------------


ALIGNED_SEED = [{**w, "start": w["start"] + 0.02, "loss": 0.1} for w in SEED]
ALIGNED_SHIPPED = [{**w, "start": w["start"] + 0.03, "loss": 0.2} for w in SEED]


class Aligner:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    async def __call__(self, data, name, text):
        self.calls.append((data.decode(), text))
        if self.fail:
            return None
        return ALIGNED_SHIPPED if data.decode().endswith("_shipped.mp4") else ALIGNED_SEED


@pytest.mark.asyncio
async def test_with_alignment_the_shipped_timing_comes_from_it_and_stt_only_checks(tmp_path):
    joined = [_w("감히내", 0.58, 0.88), _w("앞에서", 1.6, 2.1)]  # STT hears two words, the text has three
    h = Harness(tmp_path, [joined])
    align = Aligner()
    result = await h.run(align_fn=align)
    assert result.status == "applied" and result.timing_source == "alignment"
    assert result.alignment_loss == 0.2
    assert [t for _, t in align.calls] == [TEXT, TEXT]
    attempt = result.report["attempts"][0]
    assert attempt["seed_aligned"] is True and attempt["seed_stt_words"] == joined
    assert attempt["word_errors_ms"] == [10, 10, 10]
    assert result.dialogue_timing == [{"beatId": "b1", "startSec": 0.61, "endSec": 2.1}]


@pytest.mark.asyncio
async def test_without_alignment_the_count_still_matters(tmp_path):
    joined = [_w("감히내", 0.58, 0.88), _w("앞에서", 1.6, 2.1)]
    h = Harness(tmp_path, [joined, joined, joined])
    result = await h.run()
    assert result.status == "fallback" and result.timing_source is None


@pytest.mark.asyncio
async def test_a_failed_alignment_keeps_stt_times(tmp_path):
    h = Harness(tmp_path, [SEED])
    result = await h.run(align_fn=Aligner(fail=True))
    assert result.status == "applied" and result.timing_source == "stt" and result.alignment_loss is None
    assert result.report["attempts"][0]["seed_aligned"] is False


@pytest.mark.asyncio
async def test_a_shipped_line_that_stt_cannot_hear_fails_the_attempt(tmp_path):
    h = Harness(tmp_path, [SEED, SEED, SEED])

    async def deaf(data, name):
        path = data.decode()
        return [_w("형", 0.5, 0.6)] if path.endswith("_check.wav") or "_shipped" in path else h.transcripts[path]

    h.transcribe = deaf
    result = await h.run(align_fn=Aligner())
    assert result.status == "fallback" and result.attempts[0]["reason"] == warp.WRONG_LINE


# --- the TTS line ------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_tts_lines_times_come_from_alignment_once_stt_heard_it(monkeypatch):
    store, aligned_calls, booked = {}, [], []

    async def get_cache(project_id, cache_hash):
        return b"mp3"

    async def get_words(project_id, key):
        return store.get(key)

    async def put_words(project_id, key, words):
        store[key] = words

    async def align(audio, text, api_key, filename="audio.wav"):
        aligned_calls.append(text)
        return alignment.Alignment([{**w, "loss": 0.1} for w in REF], 0.1)

    async def on_stt(seconds):
        booked.append(seconds)

    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "get_tts_v3_cache", get_cache)
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "get_tts_v3_transcript", get_words)
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "put_tts_v3_transcript", put_words)
    monkeypatch.setattr(rc3_lipsync.alignment, "align", align)

    async def heard(*a, **k):
        return [_w("감히내", 0.3, 0.6), _w("앞에서", 1.1, 1.5)]  # right words, wrong count

    monkeypatch.setattr(rc3_lipsync, "transcribe_words", heard)
    line = await rc3_lipsync.v3_line("p1", TEXT, "v1", "", "k", align=True, on_stt=on_stt)
    assert [w["text"] for w in line.words] == ["감히", "내", "앞에서"] and aligned_calls == [TEXT]
    # #1057 stage 7 follow-up: the STT check (no language) is paid too, so both calls are booked.
    assert booked == [1.5, 1.5]
    again = await rc3_lipsync.v3_line("p1", TEXT, "v1", "", "k", align=True, on_stt=on_stt)
    assert again.words == line.words and aligned_calls == [TEXT]  # cached

    store.clear()

    async def tag_read_aloud(*a, **k):
        return [_w("angry", 0.0, 0.2), _w("형", 0.3, 0.5)]

    monkeypatch.setattr(rc3_lipsync, "transcribe_words", tag_read_aloud)
    kept = await rc3_lipsync.v3_line("p1", TEXT, "v1", "", "k", align=True)
    assert [w["text"] for w in kept.words] == ["angry", "형"] and aligned_calls == [TEXT]
    plain = await rc3_lipsync.v3_line("p1", TEXT, "v1", "", "k")
    assert [w["text"] for w in plain.words] == ["angry", "형"]


# --- the clip handler --------------------------------------------------------------------------


def test_onset_errors_and_the_timing_record():
    result = LipsyncResult(status="applied", video_path="s", raw_video_path="r",
                           dialogue_timing=[{"beatId": "B1", "startSec": 0, "endSec": 1}])
    result.timing_source, result.alignment_loss = "alignment", 0.12
    result.report = {"attempts": [{"word_errors_ms": [300, 300]}, {"word_errors_ms": [10, -40, 20, 200]}]}
    assert handler._onset_errors(result) == {"medianMs": 30.0, "p95Ms": 200, "words": 4}
    assert handler._timing_record(result, [], True) == {
        "source": "alignment", "alignmentLoss": 0.12, "onsetErrorMs": {"medianMs": 30.0, "p95Ms": 200, "words": 4}
    }
    fallback = LipsyncResult(status="fallback", video_path="r", raw_video_path="r")
    assert handler._timing_record(fallback, [{"beatId": "B1"}], True)["source"] == "placed-alignment"
    assert handler._timing_record(fallback, [{"beatId": "B1"}], False)["source"] == "placed-stt"
    assert handler._timing_record(fallback, [], False) is None


@pytest.mark.asyncio
async def test_with_the_gate_a_failed_sync_ships_a_closed_mouth_render_with_the_line(lip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_closed_mouth_fallback_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_closed_mouth_lead_sec", 0.3)
    lip.runs.plan["budgetUsd"] = 100.0  # room for the extra render (the cap test is below)

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return LipsyncResult(status="fallback", video_path=outcome.video_path, raw_video_path=outcome.video_path,
                             reason="wrong_line", renders=1)

    async def placed(path, beats, onset, transcribe):
        raise AssertionError("a laid take is timed from its own words")

    lip.fakes.script = script
    monkeypatch.setattr(handler.rc3_lipsync, "placed_timing", placed)
    await handler.process_rc3_clip("clip-SH1")

    submits = FakeSeedance.instances[-1].submits
    closed, _ = submits[-1]
    assert len(submits) == 2 and closed.generate_audio is False and closed.prompt.endswith(NOBODY_SPEAKS)
    mux = lip.fakes.mux_calls[-1]
    assert mux["delay_sec"] == 0.3 and mux["raw_path"].endswith("raw_a90.mp4")
    clip = lip.runs.clips["SH1"]
    assert clip["lipsyncFallback"] == "closed_mouth"
    assert clip["lipsyncTiming"] == {"source": "placed-stt", "alignmentLoss": None, "onsetErrorMs": None}
    # Owner decision R1: the take is laid in every mode, timed from its own words at the lead (0.3 + 1.0).
    assert clip["dialogueTiming"] == [{"beatId": "B2", "startSec": 0.3, "endSec": pytest.approx(1.3)}]


@pytest.mark.asyncio
async def test_a_refused_audio_render_is_already_closed_and_the_cap_skips_the_extra_render(lip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_audio_fixes_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_closed_mouth_fallback_enabled", True)

    async def submit_job(self, request, api_key):
        self.submits.append((request, api_key))
        if request.send_reference_audio:
            raise RuntimeError("input audio may contain sensitive information")
        return VideoSubmitResult(job_id="task-silent")

    monkeypatch.setattr(FakeSeedance, "submit_job", submit_job)

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return LipsyncResult(status="fallback", video_path=outcome.video_path, raw_video_path=outcome.video_path,
                             reason=loop.REASON_MODERATION, renders=1)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")
    assert len(FakeSeedance.instances[-1].submits) == 2  # the refused submit and its silent retry only
    assert lip.runs.clips["SH1"]["lipsyncFallback"] == "closed_mouth"


@pytest.mark.asyncio
async def test_without_the_gate_the_talking_fallback_stays(lip, monkeypatch):  # noqa: F811
    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return LipsyncResult(status="fallback", video_path=outcome.video_path, raw_video_path=outcome.video_path,
                             reason="wrong_line", renders=1)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")
    assert len(FakeSeedance.instances[-1].submits) == 1
    assert lip.runs.clips["SH1"]["lipsyncFallback"] == "talking"
    # Owner decision R1: the talking fallback lays the line's take (never a v2 read), timed from its own words.
    assert lip.fakes.mux_calls[-1]["take"].audio == b"v3"
    assert lip.runs.clips["SH1"]["lipsyncTiming"] == {"source": "placed-stt", "alignmentLoss": None, "onsetErrorMs": None}
    assert lip.runs.clips["SH1"]["dialogueTiming"] == [{"beatId": "B2", "startSec": 0.0, "endSec": 1.0}]


@pytest.mark.asyncio
async def test_the_closed_mouth_render_respects_the_cap():
    calls = []

    async def render(attempt, request=None):
        calls.append(attempt)
        return RenderOutcome("/tmp/closed.mp4", 0.6)

    async def over_cap(attempt):
        return "budget"

    async def under_cap(attempt):
        return None

    submit = SimpleNamespace(prompt="x", model_copy=lambda update: SimpleNamespace(**update))
    original = handler.settings.rc3_closed_mouth_fallback_enabled
    handler.settings.rc3_closed_mouth_fallback_enabled = True
    try:
        assert await handler._closed_mouth_raw("/tmp/raw.mp4", set(), render, submit, "t", over_cap) is None
        assert calls == []
        assert await handler._closed_mouth_raw("/tmp/raw.mp4", set(), render, submit, "t", under_cap) == "/tmp/closed.mp4"
        assert calls == [90]
        assert await handler._closed_mouth_raw("/tmp/raw.mp4", {"/tmp/raw.mp4"}, render, submit, "t", over_cap) == "/tmp/raw.mp4"
    finally:
        handler.settings.rc3_closed_mouth_fallback_enabled = original


@pytest.mark.asyncio
async def test_the_loop_gets_the_aligner_only_with_its_gate(lip, monkeypatch):  # noqa: F811
    seen = []

    async def fake_run(params, *, line, render_fn, before_regen, align_fn=None, **_):
        seen.append(align_fn)
        outcome = await render_fn(1)
        return LipsyncResult(status="fallback", video_path=outcome.video_path, raw_video_path=outcome.video_path,
                             reason="wrong_line", renders=1)

    monkeypatch.setattr(handler, "run_lipsync", fake_run)
    await handler.process_rc3_clip("clip-SH1")
    monkeypatch.setattr(handler.settings, "rc3_alignment_enabled", True)
    await handler.process_rc3_clip("clip-SH1")
    assert seen[0] is None and callable(seen[1])
