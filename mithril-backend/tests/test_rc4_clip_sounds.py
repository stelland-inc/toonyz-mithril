"""When something sounds in a finished clip (``app/core/rc4_clip_sounds.py``; owner, 2026-12-31)."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from app.core import rc4_clip_sounds as c


def test_the_levels_are_read_from_ffmpeg_s_own_words():
    said = ("[Parsed_ametadata_4 @ 0x1] frame:0    pts:0       pts_time:0\n[Parsed_ametadata_4 @ 0x1] lavfi.astats.Overall.RMS_level=-31.5\n"
            "[Parsed_ametadata_4 @ 0x1] lavfi.astats.Overall.RMS_level=-inf\n")
    assert c.parse_levels(said) == [-31.5, -120.0]


def _levels(*parts):
    return [level for seconds, level in parts for _ in range(round(seconds / c.STEP_SEC))]


def test_a_door_is_found_where_it_begins_and_a_swelling_wind_is_not():
    assert c.sudden(_levels((1, -50), (0.2, -15), (1, -50), (0.1, -30), (1, -50))) == [(1.0, 35.0), (2.2, 20.0)]
    assert c.sudden([-50 + i * 0.3 for i in range(100)]) == []


def test_what_is_hardly_heard_is_no_moment():
    assert c.sudden(_levels((1, -90), (0.2, -60), (1, -90))) == [] and c.sudden([]) == []


def test_of_two_jumps_close_together_the_higher_counts():
    assert c.sudden(_levels((1, -60), (0.1, -40), (1, -10))) == [(1.1, 50.0)]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")
def test_a_click_is_found_for_real(tmp_path):
    clip = str(tmp_path / "c.wav")
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=f=300:d=4", "-af", "volume='if(between(t,2,2.2),1,0.003)':eval=frame", clip],
                   check=True, capture_output=True)
    said = subprocess.run(["ffmpeg", *c.measure_args(clip)], check=True, capture_output=True, text=True).stderr
    ((at, _),) = c.sudden(c.parse_levels(said))
    assert at == pytest.approx(2.0, abs=0.06)
