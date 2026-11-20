"""#1009 lip-sync orchestrator: attempts loop with every side effect faked."""

from __future__ import annotations

import pytest

from app.workers.handlers.lipsync_dialogue import (
    LineAudio,
    LipsyncParams,
    RenderOutcome,
    run_lipsync,
)

TEXT = "감히 내 앞에서"


def _w(text, start, end):
    return {"text": text, "start": start, "end": end}


REF = [_w("감히", 0.30, 0.44), _w("내", 0.54, 0.60), _w("앞에서", 1.10, 1.50)]
SEED = [_w("감히", 0.58, 0.72), _w("내", 0.82, 0.88), _w("앞에서", 1.60, 2.10)]
OTHER = [_w("형", 0.5, 0.6), _w("진짜로", 0.7, 1.0), _w("멈출", 1.1, 1.4)]
GOOD_STREAM = {"start_time": 0.0, "duration": 5.0, "video_duration": 5.0}


class FakeMedia:
    """extract_wav writes the media path as the 'audio'; the fake STT reads it back."""

    def __init__(self, streams=None):
        self.streams = list(streams or [])
        self.ffmpeg_calls: list[str] = []

    async def video_duration(self, path):
        return 5.0

    async def extract_wav(self, media_path, wav_path):
        with open(wav_path, "wb") as f:
            f.write(media_path.encode())

    async def run_ffmpeg(self, args, label):
        self.ffmpeg_calls.append(label)

    async def audio_stream(self, path):
        return self.streams.pop(0) if self.streams else GOOD_STREAM


class Harness:
    """Scripted renders: each entry is what STT hears on that render (or an outcome)."""

    def __init__(self, tmp_path, renders, *, media=None, shipped_offset=0.0):
        self.tmp = str(tmp_path)
        self.renders = list(renders)
        self.media = media or FakeMedia()
        self.shipped_offset = shipped_offset
        self.submits = 0
        self.costs: list[tuple[int, float | None]] = []
        self.transcripts: dict[str, list[dict]] = {}

    async def render(self, attempt):
        self.submits += 1
        spec = self.renders.pop(0)
        if isinstance(spec, RenderOutcome):
            return spec
        path = f"{self.tmp}/render{attempt}.mp4"
        self.transcripts[path] = spec
        return RenderOutcome(video_path=path, cost_usd=0.61)

    async def transcribe(self, data, name):
        path = data.decode()
        if path.endswith("_shipped.mp4"):
            return [_w(w["text"], w["start"] + self.shipped_offset, w["end"]) for w in SEED]
        return self.transcripts[path]

    async def on_cost(self, attempt, cost):
        self.costs.append((attempt, cost))

    def run(self, **kw):
        params = LipsyncParams(
            spoken_text=TEXT, tmpdir=self.tmp, label="c",
            beats=[{"id": "b1", "text": TEXT}], **kw.pop("params", {}),
        )
        return run_lipsync(
            params,
            line=LineAudio(b"v3", REF),
            render_fn=self.render,
            transcribe_fn=self.transcribe,
            media=self.media,
            on_render_cost=self.on_cost,
            **kw,
        )


@pytest.mark.asyncio
async def test_pass_first_time(tmp_path):
    h = Harness(tmp_path, [SEED])
    r = await h.run()
    assert r.status == "applied" and r.applied
    assert h.submits == 1 and r.renders == 1 and r.attempts == []
    assert r.video_path.endswith("_shipped.mp4")
    assert r.raw_video_path.endswith("render1.mp4")
    assert [c for c in h.media.ffmpeg_calls] == ["lipsync warp c_a1", "lipsync swap c_a1"]
    assert r.dialogue_timing == [{"beatId": "b1", "startSec": 0.58, "endSec": 2.1}]


@pytest.mark.asyncio
async def test_wrong_line_regenerates_then_passes(tmp_path):
    h = Harness(tmp_path, [OTHER, SEED])
    r = await h.run()
    assert r.status == "applied"
    assert h.submits == 2 and r.renders == 2
    assert r.attempts == [{"attempt": 1, "reason": "wrong_line"}]
    assert r.raw_video_path.endswith("render2.mp4")


@pytest.mark.asyncio
async def test_three_failures_fall_back_with_the_raw_clip(tmp_path):
    h = Harness(tmp_path, [OTHER, OTHER, OTHER])
    r = await h.run()
    assert r.status == "fallback" and not r.applied
    assert h.submits == 3 and r.renders == 3  # 1 + 2 regenerations, never a fourth
    assert [a["attempt"] for a in r.attempts] == [1, 2, 3]
    assert r.reason == "wrong_line"
    assert r.video_path == r.raw_video_path and r.video_path.endswith("render3.mp4")


@pytest.mark.asyncio
async def test_max_regenerations_is_configurable(tmp_path):
    h = Harness(tmp_path, [OTHER, OTHER])
    r = await h.run(params={"max_regenerations": 0})
    assert r.status == "fallback" and h.submits == 1
    assert len(h.renders) == 1  # nothing consumed past the cap


@pytest.mark.asyncio
async def test_moderation_refusal_falls_back_without_regenerating(tmp_path):
    h = Harness(tmp_path, [RenderOutcome(video_path=None, cost_usd=0.0, moderation=True)])
    r = await h.run()
    assert r.status == "fallback" and r.reason == "moderation"
    assert h.submits == 1
    assert r.attempts == [{"attempt": 1, "reason": "moderation"}]


@pytest.mark.asyncio
async def test_bad_audio_stream_regenerates(tmp_path):
    bad = {"start_time": 0.54, "duration": 5.0, "video_duration": 5.0}
    h = Harness(tmp_path, [SEED, SEED], media=FakeMedia(streams=[bad, GOOD_STREAM]))
    r = await h.run()
    assert r.status == "applied" and h.submits == 2
    assert r.attempts == [{"attempt": 1, "reason": "stream_timestamps"}]


@pytest.mark.asyncio
async def test_sync_error_over_limit_regenerates(tmp_path):
    h = Harness(tmp_path, [SEED, SEED, SEED], shipped_offset=0.14)  # past the 125ms late limit
    r = await h.run()
    assert r.status == "fallback" and h.submits == 3
    assert {a["reason"] for a in r.attempts} == {"sync_over_80ms"}


@pytest.mark.asyncio
async def test_before_regen_stop_ends_as_budget_fallback_with_no_extra_submit(tmp_path):
    h = Harness(tmp_path, [OTHER, SEED])
    seen = []

    async def veto(attempt):
        seen.append(attempt)
        return "budget"

    r = await h.run(before_regen=veto)
    assert r.status == "fallback" and r.reason == "budget"
    assert h.submits == 1 and seen == [2]  # asked once, before the 2nd render; never asked for the 1st
    assert r.attempts == [{"attempt": 1, "reason": "wrong_line"}]


@pytest.mark.asyncio
async def test_each_render_cost_reported_once(tmp_path):
    h = Harness(tmp_path, [OTHER, OTHER, SEED])
    r = await h.run()
    assert r.status == "applied"
    assert h.costs == [(1, 0.61), (2, 0.61), (3, 0.61)]


@pytest.mark.asyncio
async def test_first_render_is_used_and_costed_without_a_submit(tmp_path):
    h = Harness(tmp_path, [])
    first_path = f"{tmp_path}/first.mp4"
    h.transcripts[first_path] = SEED
    r = await h.run(first_render=RenderOutcome(video_path=first_path, cost_usd=0.61))
    assert r.status == "applied" and h.submits == 0
    assert h.costs == [(1, 0.61)]
    assert r.raw_video_path == first_path


@pytest.mark.asyncio
async def test_unknown_cost_stops_regenerating(tmp_path):
    first = f"{tmp_path}/first.mp4"
    h = Harness(tmp_path, [SEED])
    h.transcripts[first] = OTHER
    r = await h.run(first_render=RenderOutcome(video_path=first, cost_usd=None))
    assert r.status == "fallback" and r.reason == "cost_unknown" and r.cost_unknown
    assert h.submits == 0


@pytest.mark.asyncio
async def test_render_error_counts_as_a_failed_attempt(tmp_path):
    h = Harness(tmp_path, [RenderOutcome(video_path=None, cost_usd=0.0, error="boom"), SEED])
    r = await h.run()
    assert r.status == "applied" and h.submits == 2
    assert r.attempts == [{"attempt": 1, "reason": "error"}]


@pytest.mark.asyncio
async def test_ffmpeg_failure_is_a_failed_attempt_not_a_crash(tmp_path):
    h = Harness(tmp_path, [SEED])

    async def boom(args, label):
        raise RuntimeError("ffmpeg died")

    h.media.run_ffmpeg = boom
    r = await h.run(params={"max_regenerations": 0})
    assert r.status == "fallback" and r.reason == "error"


@pytest.mark.asyncio
async def test_unalignable_reference_skips_before_any_render(tmp_path):
    h = Harness(tmp_path, [SEED])
    r = await run_lipsync(
        LipsyncParams(spoken_text=TEXT, tmpdir=str(tmp_path)),
        line=LineAudio(b"v3", REF[:2]),  # v3 transcript has 2 words, the line has 3
        render_fn=h.render, transcribe_fn=h.transcribe, media=h.media,
    )
    assert r.status == "skipped" and r.reason == "ref_transcript_mismatch"
    assert h.submits == 0 and r.renders == 0


@pytest.mark.asyncio
async def test_unverified_sample_skips_the_retranscribe(tmp_path):
    h = Harness(tmp_path, [SEED], shipped_offset=0.5)  # would fail sync if it were checked
    r = await h.run(params={"verify_sample_rate": 0.0}, rng=lambda: 0.5)
    assert r.status == "applied"
    assert r.report["attempts"][0]["verified"] is False


@pytest.mark.asyncio
async def test_report_is_sunk_with_attempts_and_status(tmp_path):
    h = Harness(tmp_path, [OTHER, SEED])
    sunk = []

    async def sink(report):
        sunk.append(report)
        return "projects/p/report.json"

    r = await h.run(report_sink=sink)
    assert r.report_key == "projects/p/report.json"
    assert sunk[0]["status"] == "applied" and len(sunk[0]["attempts"]) == 2
    assert sunk[0]["attempts"][0]["reasons"] == ["wrong_line"]


@pytest.mark.asyncio
async def test_every_render_is_archived_and_keyed_in_the_report(tmp_path):
    h = Harness(tmp_path, [OTHER, OTHER, SEED])
    archived = []

    async def archive(attempt, path):
        archived.append(attempt)
        return f"k{attempt}"

    r = await h.run(archive_render=archive)
    assert r.status == "applied" and archived == [1, 2, 3]
    assert [a.get("raw_key") for a in r.report["attempts"]] == ["k1", "k2", "k3"]


@pytest.mark.asyncio
async def test_archive_failure_never_fails_the_clip(tmp_path):
    h = Harness(tmp_path, [SEED])

    async def broken(attempt, path):
        raise RuntimeError("s3 down")

    r = await h.run(archive_render=broken)
    assert r.status == "applied" and "raw_key" not in r.report["attempts"][0]


# --- #1041 native_first -----------------------------------------------------------------

MISHEARD = [_w("감이", 0.58, 0.72), _w("내", 0.82, 0.88), _w("앞에서", 1.60, 2.10)]


@pytest.mark.asyncio
async def test_native_first_exact_match_ships_the_raw_render_with_seedance_timing(tmp_path):
    h = Harness(tmp_path, [SEED])
    r = await h.run(params={"native_first": True})
    assert r.status == "applied" and r.native
    assert r.video_path == r.raw_video_path and r.video_path.endswith("render1.mp4")
    assert h.media.ffmpeg_calls == []  # no warp, no swap
    assert r.dialogue_timing == [{"beatId": "b1", "startSec": 0.58, "endSec": 2.1}]
    assert r.report["attempts"][0]["native"]["ok"] is True


@pytest.mark.asyncio
async def test_native_first_miss_falls_to_the_warp_on_the_same_render(tmp_path):
    h = Harness(tmp_path, [MISHEARD])
    r = await h.run(params={"native_first": True, "cer_max": 0.2})
    assert r.status == "applied" and not r.native
    assert h.submits == 1 and r.renders == 1  # no extra render_fn call
    assert r.video_path.endswith("_shipped.mp4")
    assert h.media.ffmpeg_calls == ["lipsync warp c_a1", "lipsync swap c_a1"]
    native = r.report["attempts"][0]["native"]
    assert native["ok"] is False and 0 < native["cer"] <= 0.2


@pytest.mark.asyncio
async def test_native_first_wrong_line_regenerates_as_today(tmp_path):
    h = Harness(tmp_path, [OTHER, SEED])
    r = await h.run(params={"native_first": True})
    assert r.status == "applied" and r.native
    assert h.submits == 2
    assert r.attempts == [{"attempt": 1, "reason": "wrong_line"}]


@pytest.mark.asyncio
async def test_native_first_default_off_leaves_no_native_trace(tmp_path):
    h = Harness(tmp_path, [SEED])
    r = await h.run()
    assert not r.native and "native" not in r.report["attempts"][0]
