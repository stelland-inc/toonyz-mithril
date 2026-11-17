"""#1030 step 3: several dialogue lines on one clip (D6, D8, R3)."""

import json
import shutil
import subprocess

import pytest

from app.core import dialogue_mux
from app.core.voice_assignment import DEFAULT_VOICE_POOL, NARRATOR_VOICE_ID


def test_narrator_is_rachel_from_the_pool():
    assert NARRATOR_VOICE_ID == "21m00Tcm4TlvDq8ikWAM"
    assert any(v["id"] == NARRATOR_VOICE_ID and v["name"] == "Rachel" for v in DEFAULT_VOICE_POOL)


def test_line_starts_back_to_back_with_gap():
    assert dialogue_mux.line_starts([1.0, 2.0, 0.5], 0.3) == [0.0, 1.3, 3.6]
    assert dialogue_mux.line_starts([], 0.3) == []


def _graph(args: list[str]) -> str:
    return args[args.index("-filter_complex") + 1]


def test_lines_args_place_lines_on_a_bed():
    args = dialogue_mux.build_lines_mux_args(
        ["a.mp3", "b.mp3"], [1.0, 2.0], "out.wav", 5.0, gap_s=0.3
    )
    graph = _graph(args)
    assert args.count("-i") == 2
    assert graph.startswith("anullsrc=r=44100:cl=mono,atrim=end=5.000[bed]")
    assert "[0:a]aresample=44100,aformat=channel_layouts=mono,adelay=0:all=1[l0]" in graph
    assert "[1:a]aresample=44100,aformat=channel_layouts=mono,adelay=1300:all=1[l1]" in graph
    assert "[bed][l0][l1]amix=inputs=3:normalize=0:duration=first," in graph
    assert "atempo" not in graph
    assert args[-1] == "out.wav" and "pcm_s16le" in args


def test_lines_args_speed_up_only_above_one():
    args = dialogue_mux.build_lines_mux_args(
        ["a.mp3"], [5.2], "out.wav", 5.0, gap_s=0.3, speedup=1.1
    )
    graph = _graph(args)
    # Bed covers the clip after the speed-up; the track is trimmed back to the clip.
    assert "atrim=end=5.500[bed]" in graph
    assert "atempo=1.1000,atrim=end=5.000" in graph


def test_swap_args_keep_the_video():
    args = dialogue_mux.build_lines_swap_args("v.mp4", "l.wav", "o.mp4")
    assert args[args.index("-c:v") + 1] == "copy"
    assert ["-map", "0:v:0", "-map", "1:a:0"] == args[args.index("-map") : args.index("-map") + 4]
    assert "-shortest" in args and "apad" in args


def _probe(path: str) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,start_time",
         "-of", "json", path],
        capture_output=True, text=True, check=True,
    ).stdout
    return json.loads(out)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
@pytest.mark.asyncio
async def test_mux_lines_real_ffmpeg(tmp_path):
    """Local run: clip keeps its length, audio starts at 0 (the #1009 start_time gotcha)."""
    video = str(tmp_path / "clip.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=24:d=5",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", video],
        check=True,
    )
    lines = []
    for i, (freq, sec) in enumerate([(440, 2.4), (660, 2.6)]):
        path = str(tmp_path / f"line{i}.mp3")
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=f={freq}:d={sec}",
             "-ar", "44100", path],
            check=True,
        )
        lines.append(path)
    out = str(tmp_path / "out.mp4")
    # 2.4 + 0.3 + 2.6 = 5.3 s on a 5 s clip: needs 5.3 / 4.7 = 1.128x.
    factor = 5.3 / 4.7
    await dialogue_mux.mux_lines(
        video, lines, [2.4, 2.6], 5.0, out, str(tmp_path), gap_s=0.3, speedup=factor
    )
    info = _probe(out)
    assert float(info["format"]["duration"]) == pytest.approx(5.0, abs=0.1)
    audio = [s for s in info["streams"] if s["codec_type"] == "audio"]
    assert audio and abs(float(audio[0]["start_time"])) < 0.05
    # The speed-up ended the dialogue before the clip's tail: the last 0.25 s is silent.
    tail = subprocess.run(
        ["ffmpeg", "-v", "info", "-ss", "4.75", "-i", out, "-vn", "-af", "volumedetect",
         "-f", "null", "-"],
        capture_output=True, text=True,
    ).stderr
    assert "max_volume: -91" in tail or "max_volume: -inf" in tail
