"""Batch 2, intent rc3-clip-defects-reach-the-final-cut: free ffmpeg checks on RC3 clips."""

import shutil
import subprocess

import pytest

from app.core import clip_checks as cc
from app.models.provider import VideoStatusResult
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_clip_handler as clip_tests

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")

# --- parsers -----------------------------------------------------------------------------


def test_cuts_ignore_changes_at_either_end():
    log = "pts_time:0.04 x\npts_time:1.83 y\npts_time:4.95 z"
    assert cc.parse_cuts(log, 5.04) == [1.83]
    assert cc.parse_cuts("", 5) == []


def test_black_segments_and_similarity_are_read_from_the_log():
    log = "black_start:0 black_end:0.5 black_duration:0.5\nblack_start:4.6 black_end:5 black_duration:0.4"
    assert cc.parse_black(log) == [[0.0, 0.5], [4.6, 5.0]]
    assert cc.parse_similarity("SSIM Y:0.812345 (7.2) All:0.812345 (7.2)") == 0.812
    assert cc.parse_similarity("no ssim here") is None


def test_flags_follow_the_measurements():
    assert cc.summarize([], [], 0.85)["flags"] == []
    flagged = cc.summarize([1.83], [[4.6, 5.0]], 0.21)
    assert flagged["flags"] == [cc.IN_CLIP_CUT, cc.FADE_TO_BLACK, cc.OPENING_NOT_FRAME]
    assert flagged["openingSimilarity"] == 0.21 and flagged["cuts"] == [1.83]
    # No frame to compare: no opening flag.
    assert cc.summarize([], [], None)["flags"] == []


def _frames(values, step=0.25):
    return [(round(i * step, 3), float(y)) for i, y in enumerate(values)]


def test_the_light_is_read_frame_by_frame_from_the_log():
    log = ("[Parsed_metadata_1 @ 0x1] frame:0    pts:0       pts_time:0\n"
           "[Parsed_metadata_1 @ 0x1] lavfi.signalstats.YAVG=158.02\n"
           "[Parsed_metadata_1 @ 0x1] frame:1    pts:512     pts_time:0.041667\n"
           "[Parsed_metadata_1 @ 0x1] lavfi.signalstats.YAVG=105.9\n"
           "lavfi.signalstats.YAVG=99\n")  # a value with no frame before it is never read
    assert cc.parse_light(log) == [(0.0, 158.02), (0.042, 105.9)]
    assert cc.parse_light("") == []
    assert "signalstats,metadata=print:key=lavfi.signalstats.YAVG" in cc.light_args("in.mp4")


def test_a_sudden_flicker_that_comes_back_is_a_light_jump():
    """1-2 (2026-12-20): the backlit meadow went a third darker for half a second and came back."""
    frames = _frames([158, 149, 106, 106, 128, 148, 148, 147, 144, 144, 144, 144, 144, 144, 143, 143, 142])
    assert cc.light_jumps(frames) == [[0.5, 1.0, 0.26]]
    brighter = _frames([100, 100, 100, 130, 130, 100, 100, 100, 100])
    assert cc.light_jumps(brighter) == [[0.75, 1.25, 0.3]]
    # How far it went is the deepest frame of the dip, not its first.
    deepening = _frames([100, 100, 100, 80, 60, 80, 100, 100, 100, 100])
    assert cc.light_jumps(deepening) == [[0.75, 1.5, 0.4]]


def test_a_steady_light_a_slow_glow_and_a_change_that_stays_are_no_jump():
    assert cc.light_jumps(_frames([144] * 12)) == []
    # 1-4: the boy fades into light over three seconds (5 % a quarter second at most), and the light goes back.
    glow = _frames([165, 161, 161, 163, 164, 166, 171, 180, 186, 187, 192, 205, 205, 202, 199, 197, 192, 187, 182, 178,
                    172, 168, 168, 168, 175])
    assert cc.light_jumps(glow) == []
    # A lamp switched on: the light leaves the level and never comes back within the flicker's time.
    lamp = _frames([100] * 6 + [140] * 10, step=0.2)
    assert cc.light_jumps(lamp) == []
    # Just under the share is not flagged; a dip longer than the flicker's time is not either.
    assert cc.light_jumps(_frames([100, 100, 100, 86, 86, 100, 100, 100])) == []
    long_dip = _frames([100] * 4 + [60] * 8 + [100] * 6, step=0.25)
    assert cc.light_jumps(long_dip) == []
    assert cc.light_jumps(_frames([100, 50])) == [] and cc.light_jumps(_frames([0, 0, 0, 0])) == []
    assert cc.light_jumps([]) == []


def test_a_clip_that_opens_off_its_level_is_never_flagged():
    """Nothing before it: a flicker cannot be told from a lamp switched on a moment later."""
    assert cc.light_jumps(_frames([60, 60, 100, 100, 100, 100, 100, 100])) == []
    # The same dip one frame later is.
    assert cc.light_jumps(_frames([100, 60, 60, 100, 100, 100, 100, 100])) == [[0.25, 0.75, 0.4]]


def test_the_light_flag_is_raised_and_recorded_only_when_measured():
    assert "lightJumps" not in cc.summarize([], [], 0.9)
    steady = cc.summarize([], [], 0.9, [])
    assert steady["lightJumps"] == [] and steady["flags"] == []
    flicker = cc.summarize([], [], 0.9, [[0.5, 1.0, 0.26]])
    assert flicker["flags"] == [cc.LIGHT_JUMP] and flicker["lightJumps"] == [[0.5, 1.0, 0.26]]


# --- real ffmpeg on synthetic clips --------------------------------------------------------


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def _log(args):
    return subprocess.run(["ffmpeg", *args], capture_output=True, text=True).stderr


@needs_ffmpeg
def test_a_hard_cut_and_a_fade_are_found_and_an_unchanged_clip_passes(tmp_path):
    cut = tmp_path / "cut.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2",
        "-f", "lavfi", "-i", "mandelbrot=size=320x180:rate=24",
        "-filter_complex", "[1:v]trim=duration=2,setpts=PTS-STARTPTS[b];[0:v][b]concat=n=2:v=1[v]",
        "-map", "[v]", "-pix_fmt", "yuv420p", str(cut),
    )
    cuts = cc.parse_cuts(_log(cc.scene_args(str(cut))), 4.0)
    assert len(cuts) == 1 and 1.9 <= cuts[0] <= 2.1

    faded = tmp_path / "faded.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=3",
        "-vf", "fade=t=out:st=2:d=0.5", "-pix_fmt", "yuv420p", str(faded),
    )
    assert cc.parse_black(_log(cc.black_args(str(faded))))

    still = tmp_path / "still.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2", "-pix_fmt", "yuv420p", str(still))
    assert cc.parse_cuts(_log(cc.scene_args(str(still))), 2.0) == []


@needs_ffmpeg
def test_opening_similarity_is_high_for_the_frame_and_low_for_another_picture(tmp_path):
    clip = tmp_path / "clip.mp4"
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=1", "-pix_fmt", "yuv420p", str(clip))
    same = tmp_path / "same.png"
    _ffmpeg("-i", str(clip), "-frames:v", "1", str(same))
    other = tmp_path / "other.png"
    _ffmpeg("-i", str(same), "-vf", "negate", str(other))  # the same layout, inverted

    high = cc.parse_similarity(_log(cc.similarity_args(str(clip), str(same))))
    low = cc.parse_similarity(_log(cc.similarity_args(str(clip), str(other))))
    assert high is not None and high > 0.9
    assert low is not None and low < cc.OPENING_MIN_SIMILARITY


# --- clip handler ------------------------------------------------------------------------


@pytest.fixture
def env(monkeypatch):
    state = clip_tests.env.__wrapped__(monkeypatch)
    state.logs = []

    async def ffmpeg_log(args):
        state.logs.append(args)
        if "-filter_complex" in args:
            return "SSIM Y:0.2 All:0.21 (0.9)"
        if any("blackdetect" in a for a in args):
            return ""
        return "pts_time:1.83"

    class Response:
        content = b"png"

        def raise_for_status(self):
            return None

    class FakeHttp:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url):
            state.frame_fetched = url
            return Response()

    async def check_status(self, job_id, api_key):
        return VideoStatusResult(job_id=job_id, status="completed", total_tokens=clip_tests.FakeSeedance.tokens)

    monkeypatch.setattr(handler, "_ffmpeg_log", ffmpeg_log)
    monkeypatch.setattr(handler.httpx, "AsyncClient", lambda **kw: FakeHttp())
    monkeypatch.setattr(clip_tests.FakeSeedance, "check_status", check_status)
    return state


@pytest.mark.asyncio
async def test_gate_on_records_the_checks_on_the_clip(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_clip_checks_enabled", True)

    await handler.process_rc3_clip("clip-SH1")

    checks = env.runs.clips["SH1"]["clipChecks"]
    assert checks == {
        "cuts": [1.83],
        "blackSegments": [],
        "openingSimilarity": 0.21,
        "flags": [cc.IN_CLIP_CUT, cc.OPENING_NOT_FRAME],
    }
    assert env.frame_fetched == "https://cdn/SH1.png" and len(env.logs) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_light_is_measured_only_with_its_switch(env, monkeypatch, on):
    monkeypatch.setattr(handler.settings, "rc3_clip_checks_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_light_check_enabled", on)
    plain = handler._ffmpeg_log

    async def with_light(args):
        if any("signalstats" in a for a in args):
            return "".join(f"pts_time:{i * 0.25}\nlavfi.signalstats.YAVG={y}\n"
                           for i, y in enumerate([158, 149, 106, 106, 128, 148, 148, 147, 144, 144, 144, 144]))
        return await plain(args)

    monkeypatch.setattr(handler, "_ffmpeg_log", with_light)
    await handler.process_rc3_clip("clip-SH1")

    checks = env.runs.clips["SH1"]["clipChecks"]
    if on:
        assert checks["lightJumps"] == [[0.5, 1.0, 0.26]] and cc.LIGHT_JUMP in checks["flags"]
    else:
        assert "lightJumps" not in checks and cc.LIGHT_JUMP not in checks["flags"]
    assert len(env.logs) == 3  # the light's log never goes through the plain fake


@pytest.mark.asyncio
async def test_gate_off_runs_no_checks(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_clip_checks_enabled", False)

    await handler.process_rc3_clip("clip-SH1")

    assert "clipChecks" not in env.runs.clips["SH1"] and env.logs == []


@pytest.mark.asyncio
async def test_a_failed_check_never_fails_the_clip(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_clip_checks_enabled", True)

    async def broken(args):
        raise RuntimeError("ffmpeg missing")

    monkeypatch.setattr(handler, "_ffmpeg_log", broken)
    result = await handler.process_rc3_clip("clip-SH1")

    clip = env.runs.clips["SH1"]
    assert result["status"] == "completed" and clip["status"] == "done"
    assert "clipChecks" not in clip
