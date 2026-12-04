"""#1009 step 7: RC3 clip handler with lip-sync on (R1, R4, R11-R13, R16-R20). Since native audio is always on
(intent/1080-rc3-switches-are-too-many-to-set) the handler never prepares an ElevenLabs line; the tests of that path went
with it, and these are what still applies.

The attempts loop has its own tests (test_lipsync_dialogue.py); here `run_lipsync`, `prepare`
and `plain_mux` are replaced so the test sees only what the handler wires around them.
"""

import pytest

from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers.lipsync_dialogue import LineAudio, LipsyncResult
from app.workers.handlers.rc3_lipsync import Prepared, Skipped, VoicedLine
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401

SUFFIX = "; the character speaks: {도와줘!}"
PREPARED = Prepared(
    text="도와줘!",
    speaker="C_A",
    beats=[{"id": "B2", "text": "도와줘!"}],
    voice_id="voice-1",
    tag="[angry]",
    line=LineAudio(audio=b"v3", words=[{"text": "도와줘!", "start": 0.0, "end": 1.0}]),
    reference_url="https://cdn/ref.mp3",
)


def off_screen(monkeypatch):
    """E2E 2026-11-18 (L-2): the line's speaker (C_A) is not in the shot, so a line too long to sync is still laid
    over the render; with the speaker on screen the clip stops before Seedance (``LINE_DOES_NOT_FIT``)."""
    monkeypatch.setattr(handler.rc3_scene_graph, "in_frame_of", lambda direction_doc, shot_id: ["C_OTHER"])


class Fakes:
    def __init__(self):
        self.prepare_result = PREPARED
        self.prepare_calls = []
        self.mux_calls = []
        self.script = None  # async (render_fn, before_regen, params) -> LipsyncResult
        self.before_regen_answers = []
        self.mux_speedup = 1.0


@pytest.fixture
def lip(env, monkeypatch):  # noqa: F811
    fakes = Fakes()
    async def prepare(**kwargs):
        fakes.prepare_calls.append(kwargs)
        return fakes.prepare_result

    async def plain_mux(**kwargs):
        fakes.mux_calls.append(kwargs)
        with open(kwargs["out_path"], "wb") as f:
            f.write(b"MUXED")
        return fakes.mux_speedup

    async def fake_run(params, *, line, render_fn, before_regen, **_):
        return await fakes.script(render_fn, before_regen, params)

    monkeypatch.setattr(handler.rc3_lipsync, "prepare", prepare)
    monkeypatch.setattr(handler.rc3_lipsync, "plain_mux", plain_mux)
    # The #1030 path's mux of lines (merge 2026-11-24): the same fake.
    monkeypatch.setattr(handler.rc3_lipsync, "plain_mux_lines", plain_mux)
    monkeypatch.setattr(handler, "run_lipsync", fake_run)
    monkeypatch.setattr(handler, "FfmpegMedia", lambda: object())
    env.fakes = fakes
    return env


def _applied(render_path, tmp_name="shipped.mp4"):
    import os

    shipped = os.path.join(os.path.dirname(render_path), tmp_name)
    with open(shipped, "wb") as f:
        f.write(b"SHIPPED")
    return LipsyncResult(
        status="applied",
        video_path=shipped,
        raw_video_path=render_path,
        renders=1,
        dialogue_timing=[{"beatId": "B2", "startSec": 0.5, "endSec": 1.4}],
        report_key="rk",
    )


@pytest.mark.asyncio
async def test_render_without_token_usage_marks_the_clip_cost_unknown(lip):
    FakeSeedance.tokens = None

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return _applied(outcome.video_path)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    clip = lip.runs.clips["SH1"]
    assert clip["costUsd"] is None and clip["costUnknown"] is True
    assert len(lip.credits.rows) == 1 and lip.credits.rows[0]["estimated"] is True


@pytest.mark.asyncio
async def test_a_render_that_fails_its_poll_in_a_lipsync_run_books_nothing(lip):
    FakeSeedance.statuses = ["failed"]

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        assert outcome.video_path is None
        return LipsyncResult(status="failed", video_path=None, raw_video_path=None, reason="render")

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    assert lip.credits.rows == []


@pytest.mark.asyncio
async def test_skipped_without_a_measurement_has_no_fit(lip):
    lip.fakes.prepare_result = Skipped("multi_speaker")
    await handler.process_rc3_clip("clip-SH1")

    assert "lipsyncFit" not in lip.runs.clips["SH1"]


# ---------------------------------------------------------------------------
# #1030 step 6: every line ships; stops before the render
# ---------------------------------------------------------------------------

TWO_LINES = [
    VoicedLine("B1", "누구야", "C_A", "voice-a"),
    VoicedLine("B2", "나야", None, "narrator"),
]


# --- From sandbox (merged 2026-11-24) ---


