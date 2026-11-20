"""#1041 native audio orchestration with every side effect faked."""

from __future__ import annotations

import pytest

from app.workers.handlers import rc3_native_audio as na
from app.workers.handlers.lipsync_dialogue import RenderOutcome

LINES = [
    {"beat_id": "b1", "text": "가 나", "speaker": "A"},
    {"beat_id": "b2", "text": "다 라", "speaker": "B"},
]
GOOD = ["가", "나", "다", "라"]
BAD = ["가", "나", "다", "마"]


def _words(texts):
    return [{"text": t, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, t in enumerate(texts)]


class FakeMedia:
    def __init__(self):
        self.ffmpeg: list[str] = []

    async def video_duration(self, path):
        return 5.0

    async def extract_wav(self, media_path, wav_path):
        with open(wav_path, "wb") as f:
            f.write(media_path.encode())

    async def run_ffmpeg(self, args, label):
        self.ffmpeg.append(label)

    async def audio_stream(self, path):
        return None


class Harness:
    """`renders` / `silent`: per call, a word list (heard on that render) or a RenderOutcome."""

    def __init__(self, tmp_path, renders, silent=(), veto_at=None):
        self.tmp = str(tmp_path)
        self.renders = list(renders)
        self.silent = list(silent)
        self.veto_at = veto_at
        self.media = FakeMedia()
        self.calls: list[tuple[str, int]] = []
        self.vetoes: list[int] = []
        self.heard: dict[str, list[dict]] = {}
        self.muxed: list[tuple[str, str]] = []

    async def _next(self, queue, kind, attempt):
        self.calls.append((kind, attempt))
        spec = queue.pop(0)
        if isinstance(spec, RenderOutcome):
            return spec
        path = f"{self.tmp}/{kind}{attempt}_{len(self.calls)}.mp4"
        self.heard[path] = _words(spec)
        return RenderOutcome(path, 0.6)

    async def render(self, attempt):
        return await self._next(self.renders, "native", attempt)

    async def silent_render(self, attempt):
        return await self._next(self.silent, "silent", attempt)

    async def transcribe(self, data, name):
        return self.heard[data.decode()]

    async def before(self, attempt):
        self.vetoes.append(attempt)
        return "budget" if self.veto_at == attempt else None

    async def mux(self, raw, out):
        self.muxed.append((raw, out))
        return 1.0

    def kw(self):
        return dict(
            tmpdir=self.tmp, label="c", render_fn=self.render, silent_render_fn=self.silent_render,
            transcribe_fn=self.transcribe, media=self.media, before_regen=self.before,
        )

    def multi(self, **extra):
        return na.run_native_multi(lines=LINES, max_regenerations=2, mux_fn=self.mux, **self.kw(), **extra)

    def effects(self, **extra):
        return na.run_native_effects(**self.kw(), **extra)


REFUSED = RenderOutcome(None, None, moderation=True, error="moderation")


@pytest.mark.asyncio
async def test_multi_pass_ships_native_with_seedance_timing(tmp_path):
    h = Harness(tmp_path, [GOOD])
    r = await h.multi()
    assert r.native and r.renders == 1 and r.native_reason is None
    assert r.video_path == r.raw_video_path and h.muxed == []
    assert [t["beatId"] for t in r.dialogue_timing] == ["b1", "b2"]
    assert h.vetoes == []  # the first render needs no veto


@pytest.mark.asyncio
async def test_multi_fail_regenerates_then_passes(tmp_path):
    h = Harness(tmp_path, [BAD, GOOD])
    r = await h.multi()
    assert r.native and r.renders == 2 and h.vetoes == [2]
    assert r.attempts == [{"attempt": 1, "reason": "wrong_line"}]


@pytest.mark.asyncio
async def test_multi_last_fail_muxes_the_raw_render(tmp_path):
    h = Harness(tmp_path, [BAD, BAD, BAD])
    r = await h.multi()
    assert r.audio_source == "mux" and r.native_reason == "check_failed"
    assert r.renders == 3 and h.vetoes == [2, 3]
    assert h.muxed == [(r.raw_video_path, r.video_path)] and r.raw_video_path.endswith(".mp4")
    assert r.speedup == 1.0


@pytest.mark.asyncio
async def test_multi_before_regen_veto_stops_paying_and_muxes_what_it_has(tmp_path):
    h = Harness(tmp_path, [BAD, GOOD], veto_at=2)
    r = await h.multi()
    assert r.renders == 1 and len(h.renders) == 1  # second render never submitted
    assert r.audio_source == "mux" and r.native_reason == "check_failed"


@pytest.mark.asyncio
async def test_multi_refusal_re_renders_once_silent_and_muxes(tmp_path):
    h = Harness(tmp_path, [REFUSED], silent=[[]])
    r = await h.multi()
    assert h.calls == [("native", 1), ("silent", 2)]
    assert r.audio_source == "mux" and r.native_reason == "refused" and r.renders == 2
    assert r.video_path and h.muxed


@pytest.mark.asyncio
async def test_effects_no_speech_keeps_the_sound(tmp_path):
    h = Harness(tmp_path, [[]])
    r = await h.effects()
    assert r.native and r.renders == 1 and h.media.ffmpeg == []


@pytest.mark.asyncio
async def test_effects_speech_heard_one_re_render_then_pass(tmp_path):
    h = Harness(tmp_path, [["네"], []])
    r = await h.effects()
    assert r.native and r.renders == 2 and h.vetoes == [2]
    assert r.video_path.endswith(".mp4") and "silent" not in r.video_path


@pytest.mark.asyncio
async def test_effects_speech_heard_twice_strips_to_silent(tmp_path):
    h = Harness(tmp_path, [["네"], ["네"]])
    r = await h.effects()
    assert r.audio_source == "silent" and r.native_reason == "invented_speech"
    assert r.renders == 2 and h.media.ffmpeg == ["strip audio"]  # never a third render


@pytest.mark.asyncio
async def test_effects_veto_skips_the_re_render_and_strips(tmp_path):
    h = Harness(tmp_path, [["네"], []], veto_at=2)
    r = await h.effects()
    assert r.renders == 1 and len(h.renders) == 1
    assert r.audio_source == "silent" and h.media.ffmpeg == ["strip audio"]


@pytest.mark.asyncio
async def test_effects_refusal_ships_one_silent_render(tmp_path):
    h = Harness(tmp_path, [REFUSED], silent=[[]])
    r = await h.effects()
    assert r.audio_source == "silent" and r.native_reason == "refused"
    assert r.renders == 2 and r.video_path == r.raw_video_path


@pytest.mark.asyncio
async def test_refusal_vetoed_leaves_nothing_to_ship(tmp_path):
    h = Harness(tmp_path, [REFUSED], veto_at=2)
    r = await h.effects()
    assert r.video_path is None and r.stopped == "budget" and r.native_reason == "refused"
    assert not any(kind == "silent" for kind, _ in h.calls)


@pytest.mark.asyncio
async def test_report_is_sunk(tmp_path):
    h = Harness(tmp_path, [GOOD])
    sunk = []

    async def sink(report):
        sunk.append(report)
        return "key.json"

    r = await h.multi(report_sink=sink)
    assert r.report_key == "key.json"
    assert sunk[0]["status"] == "applied" and sunk[0]["attempts"][0]["native"]["ok"] is True
