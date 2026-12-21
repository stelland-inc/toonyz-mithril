"""CC-13, owner decision Q2 (2026-12-15): the re-voice keeps Seedance's own track under the new voice, ducked while a
voice speaks and restored between lines, with the voice's timing unchanged.

Real ffmpeg on synthetic audio, compared by decoded samples (tone levels per window), never by encoded bytes. The
"render's own track" is a steady 440 Hz tone (its ambience); the "new voice" is a 1000 Hz tone from 1.0 s to 2.0 s.
Skipped where ffmpeg is not installed (this Mac); the API image has it (run there under the heavy-test lock). $0.
"""

from __future__ import annotations

import array
import asyncio
import math
import shutil
import subprocess

import pytest

from app.core import rc4_first_frame_voice as core
from app.services.lipsync_media import FfmpegMedia
from app.workers.handlers import rc4_voice_after

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="needs ffmpeg and ffprobe")

RATE = 44100
LENGTH = 4.0
BED_HZ, VOICE_HZ = 440.0, 1000.0
VOICE = (1.0, 2.0)


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def _clip(path: str, audio: str | None, *, rate: int = RATE, stereo: bool = False) -> None:
    """A 4 s clip: a grey picture and, when given, the ``aevalsrc`` expression as its soundtrack."""
    video = ["-f", "lavfi", "-i", f"color=c=gray:s=64x64:r=24:d={LENGTH}"]
    expression = f"{audio}|{audio}" if stereo else audio
    layout = ":c=stereo" if stereo else ""
    sound = ["-f", "lavfi", "-i", f"aevalsrc='{expression}':s={rate}{layout}:d={LENGTH}"] if audio else []
    codecs = ["-c:v", "mpeg4"] + (["-c:a", "aac", "-b:a", "192k", "-shortest"] if audio else [])
    _ffmpeg(*video, *sound, *codecs, path)


def _samples(path: str) -> array.array:
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", "0:a:0", "-ac", "1", "-ar", str(RATE),
                          "-f", "s16le", "-"], check=True, capture_output=True).stdout
    return array.array("h", out)


def _level(samples: array.array, hz: float, start: float, end: float) -> float:
    """The amplitude of one frequency between two times (Goertzel), as a fraction of full scale."""
    a, b = int(start * RATE), int(end * RATE)
    chunk = samples[a:b]
    w = 2 * math.pi * hz / RATE
    coeff, s1, s2 = 2 * math.cos(w), 0.0, 0.0
    for x in chunk:
        s1, s2 = x / 32768.0 + coeff * s1 - s2, s1
    power = s1 * s1 + s2 * s2 - coeff * s1 * s2
    return 2 * math.sqrt(max(power, 0.0)) / max(len(chunk), 1)


def _db(ratio: float) -> float:
    return 20 * math.log10(max(ratio, 1e-9))


def _onset(samples: array.array, hz: float) -> float:
    """When the tone first reaches half its level, in 10 ms steps."""
    peak = _level(samples, hz, VOICE[0] + 0.2, VOICE[1] - 0.2)
    t = 0.0
    while t < LENGTH - 0.02:
        if _level(samples, hz, t, t + 0.02) > peak / 2:
            return t
        t += 0.01
    return LENGTH


def _duration(path: str) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                check=True, capture_output=True, text=True).stdout.strip())


@pytest.fixture
def clips(tmp_path):
    raw, voiced = str(tmp_path / "raw.mp4"), str(tmp_path / "voiced.mp4")
    _clip(raw, f"0.3*sin(2*PI*{BED_HZ}*t)")
    _clip(voiced, f"0.3*sin(2*PI*{VOICE_HZ}*t)*between(t,{VOICE[0]},{VOICE[1]})")
    return tmp_path, raw, voiced


def _lay(tmp_path, raw: str, voiced: str, timing: list[dict] | None, own: list[dict] | None = None):
    """``own``: when Seedance's own voice spoke in the render (the draw's timing); None ducks the whole clip."""
    previous = {"videoKey": "raw-key", "durationSec": LENGTH, "dialogueTiming": own,
                "voiceAfter": {"status": core.NEEDED, "videoKey": "raw-key"}}
    return asyncio.run(rc4_voice_after.lay_bed(previous, "raw-key", raw, voiced, str(tmp_path), FfmpegMedia(), timing))


def test_the_render_s_own_track_is_ducked_under_the_voice_and_restored_between_lines(clips):
    tmp_path, raw, voiced = clips
    line = [{"beatId": "B1", "startSec": VOICE[0], "endSec": VOICE[1]}]
    out, mark = _lay(tmp_path, raw, voiced, line, own=line)
    assert mark["bed"]["kind"] == core.BED_DUCKED and mark["bed"]["windows"] == [{"startSec": VOICE[0], "endSec": VOICE[1]}]
    before, after = _samples(raw), _samples(out)
    voice_in = _samples(voiced)
    fade = core.DUCK_FADE_SEC
    # Before and after the line the render's own track is back at its level (within 1 dB).
    for start, end in ((0.1, VOICE[0] - fade - 0.05), (VOICE[1] + fade + 0.05, LENGTH - 0.2)):
        assert abs(_db(_level(after, BED_HZ, start, end) / _level(before, BED_HZ, start, end))) < 1.0, (start, end)
    # While the voice speaks the track is ducked to DUCK_GAIN (about -20 dB, within 1.5 dB).
    ducked = _db(_level(after, BED_HZ, VOICE[0] + 0.05, VOICE[1] - 0.05) /
                 _level(before, BED_HZ, VOICE[0] + 0.05, VOICE[1] - 0.05))
    assert abs(ducked - _db(core.DUCK_GAIN)) < 1.5, ducked
    # The voice is unchanged: the same level (within 1 dB) and the same start (within 30 ms); silent outside its line.
    assert abs(_db(_level(after, VOICE_HZ, *VOICE) / _level(voice_in, VOICE_HZ, *VOICE))) < 1.0
    assert abs(_onset(after, VOICE_HZ) - _onset(voice_in, VOICE_HZ)) <= 0.03
    assert _level(after, VOICE_HZ, 2.5, 3.5) < 0.01 * _level(after, VOICE_HZ, *VOICE)
    # The clip keeps its length.
    assert abs(_duration(out) - _duration(voiced)) < 0.1


def test_no_timing_ducks_the_whole_clip(clips):
    tmp_path, raw, voiced = clips
    out, mark = _lay(tmp_path, raw, voiced, [])
    assert mark["bed"]["windows"] == [{"startSec": 0.0, "endSec": LENGTH}]
    before, after = _samples(raw), _samples(out)
    # The mono render's own track is ducked by DUCK_GAIN exactly: no other level change on the way to stereo.
    for start, end in ((0.3, 0.9), (2.5, 3.5)):
        ratio = _db(_level(after, BED_HZ, start, end) / _level(before, BED_HZ, start, end))
        assert abs(ratio - _db(core.DUCK_GAIN)) < 1.5, (start, end, ratio)


def test_a_render_without_a_soundtrack_ships_the_voice_alone(clips):
    tmp_path, _, voiced = clips
    silent = str(tmp_path / "silent.mp4")
    _clip(silent, None)
    out, mark = _lay(tmp_path, silent, voiced, [{"startSec": 1.0, "endSec": 2.0}])
    assert out == voiced and mark["bed"] == {"kind": core.BED_NONE, "error": "the render has no soundtrack"}


def test_a_48k_stereo_render_under_a_mono_voice_from_the_first_moment(tmp_path):
    """Review M-3: Seedance's track is 48 kHz stereo, the laid voice mono at another rate, and a line may start at once
    (the fade then begins before 0 s)."""
    raw, voiced = str(tmp_path / "raw48.mp4"), str(tmp_path / "voiced.mp4")
    _clip(raw, f"0.3*sin(2*PI*{BED_HZ}*t)", rate=48000, stereo=True)
    _clip(voiced, f"0.3*sin(2*PI*{VOICE_HZ}*t)*between(t,0.05,1.0)", rate=22050)
    line = [{"startSec": 0.05, "endSec": 1.0}]
    out, mark = _lay(tmp_path, raw, voiced, line, own=line)
    assert mark["bed"]["kind"] == core.BED_DUCKED and mark["bed"]["windows"] == [{"startSec": 0.05, "endSec": 1.0}]
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                            "stream=sample_rate,channels", "-of", "csv=p=0", out], check=True, capture_output=True,
                           text=True).stdout.strip()
    assert probe == "48000,2"  # the render's own format is kept
    before, after = _samples(raw), _samples(out)
    ducked = _db(_level(after, BED_HZ, 0.2, 0.9) / _level(before, BED_HZ, 0.2, 0.9))
    assert abs(ducked - _db(core.DUCK_GAIN)) < 1.5, ducked
    assert abs(_db(_level(after, BED_HZ, 1.5, 3.5) / _level(before, BED_HZ, 1.5, 3.5))) < 1.0
    # The mono voice keeps its level on both sides (never ffmpeg's -3 dB upmix).
    assert abs(_db(_level(after, VOICE_HZ, 0.2, 0.9) / _level(_samples(voiced), VOICE_HZ, 0.2, 0.9))) < 1.0
