"""Owner review 2026-12-20 ("suara double"): the render's own voice is turned down wherever it speaks, not only between
the word times heard (rc4_own_voice_duck_enabled)."""

import math
import struct

import pytest

from app.core import rc4_first_frame_voice as core
from app.core import rc4_own_voice as ov
from app.workers.handlers import rc4_voice_after
from tests.test_rc4_cc13_first_frame_voice import BedMedia

RATE = ov.RATE


def _tone(sec, hz=150.0, level=0.3):
    return [level * math.sin(2 * math.pi * hz * i / RATE) for i in range(int(sec * RATE))]


def _noise(sec, level=0.3, seed=7):
    import random

    rnd = random.Random(seed)
    return [level * (rnd.random() * 2 - 1) for _ in range(int(sec * RATE))]


def _silence(sec):
    return [0.0] * int(sec * RATE)


def test_windows_open_earlier_and_close_later_inside_the_clip():
    """3-6: the render's voice began at 2.52 s, its first word was heard at 2.88 s."""
    assert ov.padded([(2.88, 3.84)], 4.0) == [(2.63, 4.0)]
    assert ov.padded([(0.1, 1.0), (1.3, 2.0)], None) == [(0.0, 2.2)]  # met once padded
    assert ov.padded([], 4.0) == []
    assert ov.merge([(2.0, 2.5), (0.5, 1.0), (2.6, 3.0)], join=0.15) == [(0.5, 1.0), (2.0, 3.0)]
    assert ov.merge([(1.0, 1.0)]) == []
    assert ov.merge([(0.0, 1.0), (1.0, 2.0)]) == [(0.0, 2.0)]  # windows that touch are one


def test_a_voice_is_found_and_a_thud_or_a_quiet_hum_is_not():
    samples = [*_silence(0.5), *_tone(0.3), *_silence(0.5), *_noise(0.3), *_silence(0.3), *_tone(0.3, level=0.002),
               *_silence(0.2)]
    spans = ov.voiced_spans(samples)
    assert len(spans) == 1
    start, end = spans[0]
    assert 0.4 <= start <= 0.55 and 0.75 <= end <= 0.9
    # A tone above a person's pitch (a keypad's beep) is no voice either.
    assert ov.voiced_spans([*_silence(0.2), *_tone(0.3, hz=1800.0), *_silence(0.2)]) == []
    assert ov.voiced_spans(_silence(0.05)) == [] and ov.voiced_spans([]) == []


def test_a_voice_wavers_but_one_frame_is_no_voice():
    """3-9 at 5.2 s read 0.50, 0.62, 0.47, 0.56; a single frame (a click) never counts."""
    f = ov.FRAME_S
    assert ov.spans_of([0.1, 0.5, 0.62, 0.47, 0.56, 0.1]) == [(round(f, 3), round(6 * f, 3))]
    assert ov.spans_of([0.1, 0.9, 0.1]) == []  # one frame
    assert ov.spans_of([0.46, 0.48, 0.49, 0.1]) == []  # never reaches a voice
    assert ov.spans_of([0.6, 0.6, 0.3, 0.3, 0.6, 0.6]) == [(0.0, 0.28)]  # 0.04 s apart: one
    assert ov.spans_of([0.6, 0.6, 0.3, 0.3, 0.3, 0.3, 0.3, 0.6, 0.6]) == [(0.0, 0.12), (0.28, 0.4)]


def test_the_track_is_read_as_mono_samples():
    assert ov.pcm_args("raw.mp4", "own.pcm") == ["-y", "-v", "error", "-i", "raw.mp4", "-vn", "-ac", "1", "-ar", "8000",
                                                 "-f", "s16le", "own.pcm"]
    pcm = struct.pack("<3h", 0, 16384, -32768) + b"\x01"  # an odd byte is dropped
    assert list(ov.samples_of(pcm)) == [0.0, 0.5, -1.0]


class VoiceMedia(BedMedia):
    """The render's own track: a voice at 3.0-3.3 s that no word time holds."""

    def __init__(self, samples=None, broken=False, **kw):
        super().__init__(**kw)
        self.samples = samples if samples is not None else [*_silence(3.0), *_tone(0.3), *_silence(1.7)]
        self.broken = broken

    async def run_ffmpeg(self, args, label):
        if label == "rc4 own voice":
            self.calls.append((label, args))
            if self.broken:
                raise RuntimeError("no track")
            with open(args[-1], "wb") as f:
                f.write(struct.pack(f"<{len(self.samples)}h", *(int(v * 32767) for v in self.samples)))
            return
        await super().run_ffmpeg(args, label)


def _previous(own):
    mark = core.shipped(core.needed("C_A", "v", None, None), "raw.mp4", "k")
    return mark, {"videoKey": "raw.mp4", "rawVideoKey": "raw.mp4", "durationSec": 5.0, "dialogueTiming": own,
                  "voiceAfter": mark}


def _windows(out_mark):
    return [(w["startSec"], w["endSec"]) for w in out_mark["bed"]["windows"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_the_bed_is_turned_down_over_the_renders_own_voice_only_with_the_switch(tmp_path, monkeypatch, on):
    monkeypatch.setattr(rc4_voice_after.get_settings(), "rc4_own_voice_duck_enabled", on)
    own = [{"beatId": "B1", "startSec": 0.5, "endSec": 1.2}]
    new = [{"beatId": "B1", "startSec": 0.7, "endSec": 1.6}]
    mark, previous = _previous(own)
    media = VoiceMedia()
    path, out_mark = await rc4_voice_after.lay_bed(previous, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path), media,
                                                   new)
    windows = _windows(out_mark)
    if on:
        assert windows[0] == (0.25, 1.8)
        assert len(windows) == 2 and 2.9 <= windows[1][0] <= 3.0 and 3.3 <= windows[1][1] <= 3.4
        assert [label for label, _ in media.calls].count("rc4 own voice") == 1
        bed_args = next(args for label, args in media.calls if label == "rc3 bed")
        assert core.duck_expression(windows) in " ".join(bed_args)
    else:
        assert out_mark == core.bed(mark, core.BED_DUCKED, [(0.5, 1.6)])
        assert "rc4 own voice" not in [label for label, _ in media.calls]


@pytest.mark.asyncio
async def test_a_render_said_to_be_silent_that_has_a_voice_is_ducked_in_full(tmp_path, monkeypatch):
    """Asked for no speech and none heard, the bed only steps back a little; a gasp found in it is turned down in full."""
    monkeypatch.setattr(rc4_voice_after.get_settings(), "rc4_own_voice_duck_enabled", True)
    mark, previous = _previous([])
    previous["voiceAfter"] = {**mark, "ownSpeech": []}
    new = [{"beatId": "B1", "startSec": 0.7, "endSec": 1.6}]
    _, out_mark = await rc4_voice_after.lay_bed(previous, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path),
                                                VoiceMedia(), new)
    assert out_mark["bed"]["gain"] == core.DUCK_GAIN and len(_windows(out_mark)) == 2
    # No voice in it: as before, a little quieter under the line only (padded).
    _, out_mark = await rc4_voice_after.lay_bed(previous, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path),
                                                VoiceMedia(samples=_silence(5.0)), new)
    assert out_mark["bed"]["gain"] == core.QUIET_GAIN and _windows(out_mark) == [(0.45, 1.8)]


@pytest.mark.asyncio
async def test_a_track_that_cannot_be_read_keeps_the_padded_windows(tmp_path, monkeypatch):
    monkeypatch.setattr(rc4_voice_after.get_settings(), "rc4_own_voice_duck_enabled", True)
    _, previous = _previous([{"beatId": "B1", "startSec": 0.5, "endSec": 1.2}])
    path, out_mark = await rc4_voice_after.lay_bed(previous, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path),
                                                   VoiceMedia(broken=True), [{"startSec": 0.7, "endSec": 1.6}])
    assert path.endswith("voiced_bed.mp4") and _windows(out_mark) == [(0.25, 1.8)]
