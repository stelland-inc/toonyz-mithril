"""Master QA plan INF-2/INF-6 (intent rc3-qa-has-no-known-answer): the media and export validator.

Parsing is tested on literal logs; the checks are tested on synthetic media made with ffmpeg (F-AV),
and a real local render of the RC3 cut is validated end to end. Free. The ffmpeg tests are skipped
when ffmpeg is not installed (the backend test image has it).
"""

import io
import json
import shutil
import struct
import subprocess

import pytest

from app.core import media_validator as mv
from app.core import video_cut
from scripts import qa_validate_media as cli

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")


# --- parsing (pure) -----------------------------------------------------------------------------------


def test_spans_pair_their_markers_and_an_open_span_ends_with_the_file():
    log = ("[freezedetect @ 0x1] lavfi.freezedetect.freeze_start: 1.5\n"
           "[freezedetect @ 0x1] lavfi.freezedetect.freeze_duration: 1\n"
           "[freezedetect @ 0x1] lavfi.freezedetect.freeze_end: 2.5\n"
           "[freezedetect @ 0x1] lavfi.freezedetect.freeze_start: 7.0\n")
    assert mv.parse_freeze(log, 9.0) == [[1.5, 2.5], [7.0, 9.0]]
    log = ("[silencedetect @ 0x2] silence_start: -0.0012\n"
           "[silencedetect @ 0x2] silence_end: 2.4 | silence_duration: 2.4\n")
    assert mv.parse_silence(log, 10.0) == [[0.0, 2.4]]


def test_loudness_reads_the_last_summary():
    log = ("[Parsed_ebur128_1 @ 0x3] Summary:\n\n  Integrated loudness:\n    I:         -16.4 LUFS\n"
           "    Threshold: -26.5 LUFS\n\n  True peak:\n    Peak:       -1.7 dBFS\n")
    assert mv.parse_loudness(log) == {"lufs": -16.4, "truePeak": -1.7}
    assert mv.parse_loudness("") == {"lufs": None, "truePeak": None}


def test_top_level_atoms_tell_faststart():
    def box(kind, payload=b""):
        return struct.pack(">I4s", 8 + len(payload), kind) + payload

    late = io.BytesIO(box(b"ftyp", b"isom") + box(b"mdat", b"x" * 20) + box(b"moov", b"y" * 4))
    assert mv.top_level_atoms(late) == ["ftyp", "mdat", "moov"]
    report = mv.evaluate({"streams": [], "format": {}}, atoms=["ftyp", "mdat", "moov"], spec={"require_audio": False})
    assert "EXPORT_NOT_FASTSTART" in [f["code"] for f in report["findings"]]


def test_planned_dips_and_pauses_are_not_findings():
    probe = {"streams": [{"codec_type": "video", "width": 1280, "height": 720, "avg_frame_rate": "30/1",
                          "duration": "20.0"},
                         {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "duration": "20.0"}],
             "format": {"duration": "20.0"}}
    log = ("[blackdetect @ 0x4] black_start:9.8 black_end:10.2 black_duration:0.4\n"
           "[silencedetect @ 0x5] silence_start: 12\n[silencedetect @ 0x5] silence_end: 15 | silence_duration: 3\n")
    codes = [f["code"] for f in mv.evaluate(probe, analysis_log=log)["findings"]]
    assert codes == ["EXPORT_BLACK", "EXPORT_SILENCE"]
    quiet = mv.evaluate(probe, analysis_log=log, planned={"dips": [10.0], "pauses": [[12, 15]]})
    assert quiet["findings"] == [] and quiet["verdict"] == "pass"
    spec = mv.evaluate(probe, spec={"width": 1920, "fps": 24})["findings"]
    assert [(f["code"], f["field"]) for f in spec] == [("EXPORT_SPEC_MISMATCH", "width"), ("EXPORT_SPEC_MISMATCH", "fps")]
    assert mv.evaluate(None)["findings"][0]["code"] == "EXPORT_UNREADABLE"


def test_duplicate_segments_by_average_hash():
    flat = bytes([10] * 32 + [200] * 32)
    other = bytes([200] * 32 + [10] * 32)
    hashes = [mv.average_hash(flat), mv.average_hash(other), mv.average_hash(flat)]
    assert mv.duplicate_segments(hashes) == [[0, 2]]
    assert mv.boundaries([5, 5, 8]) == [5.0, 10.0] and mv.midpoints([4, 2]) == [2.0, 5.0]


# --- synthetic media (F-AV) -----------------------------------------------------------------------------


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True, capture_output=True)


def video(path, seconds=3, size="640x360", rate=30, audio="sine=frequency=440:sample_rate=48000",
          volume="-20dB", faststart=True, vfilter=None):
    args = ["-f", "lavfi", "-i", f"testsrc2=size={size}:rate={rate}:duration={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"{audio}:duration={seconds}", "-af", f"volume={volume}", "-c:a", "aac"]
    if vfilter:
        args += ["-vf", vfilter]
    args += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast"]
    if faststart:
        args += ["-movflags", "+faststart"]
    ffmpeg(*args, "-shortest" if audio else "-an", str(path))
    return str(path)


def codes(report):
    return [f["code"] for f in report["findings"]]


def check(path, **kwargs):
    return cli.validate(path, kwargs.get("spec", {}), kwargs.get("planned", {"lufs": -20.0, "lufs_tolerance": 30}),
                        kwargs.get("segments", []), None)


@needs_ffmpeg
def test_a_clean_file_passes(tmp_path):
    report = check(video(tmp_path / "ok.mp4"), spec={"width": 640, "height": 360, "fps": 30, "video_codec": "h264",
                                                      "audio_codec": "aac", "sample_rate": 48000})
    assert codes(report) == [] and report["verdict"] == "pass"
    assert report["checksRun"] == ["probe", "decode", "analysis", "atoms"]
    assert report["measured"]["truePeak"] < -10


@needs_ffmpeg
def test_planted_defects_are_found(tmp_path):
    # black in the middle, and the same black allowed as a planned dip
    black = tmp_path / "black.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=1", "-f", "lavfi",
           "-i", "color=black:size=640x360:rate=30:duration=1", "-f", "lavfi",
           "-i", "testsrc2=size=640x360:rate=30:duration=1", "-f", "lavfi", "-i", "sine=duration=3",
           "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]", "-map", "3:a",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(black))
    assert "EXPORT_BLACK" in codes(check(str(black)))
    assert "EXPORT_BLACK" not in codes(check(str(black), planned={"dips": [1.0, 2.0], "lufs_tolerance": 30}))
    # a frozen second
    frozen = tmp_path / "freeze.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=2", "-f", "lavfi", "-i", "sine=duration=3.5",
           "-vf", "tpad=stop_mode=clone:stop_duration=1.5", "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-preset", "ultrafast", "-c:a", "aac", "-movflags", "+faststart", str(frozen))
    assert "EXPORT_FREEZE" in codes(check(str(frozen)))
    # clipped audio, no audio, no faststart, a wrong frame rate
    assert "EXPORT_TRUE_PEAK" in codes(check(video(tmp_path / "loud.mp4", volume="+24dB")))
    assert "EXPORT_NO_AUDIO" in codes(check(video(tmp_path / "mute.mp4", audio=None)))
    assert "EXPORT_NOT_FASTSTART" in codes(check(video(tmp_path / "late.mp4", faststart=False)))
    assert "EXPORT_SPEC_MISMATCH" in codes(check(video(tmp_path / "fps.mp4", rate=24), spec={"fps": 30}))
    # three silent seconds in the middle
    gap = tmp_path / "gap.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=7", "-f", "lavfi",
           "-i", "sine=duration=2,apad=pad_dur=3,asetpts=N/SR/TB", "-f", "lavfi", "-i", "sine=duration=2",
           "-filter_complex", "[1:a][2:a]concat=n=2:v=0:a=1[a]", "-map", "0:v", "-map", "[a]",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(gap))
    assert "EXPORT_SILENCE" in codes(check(str(gap)))
    # a truncated file
    broken = tmp_path / "broken.mp4"
    with open(video(tmp_path / "ok2.mp4"), "rb") as handle:
        data = handle.read()
    broken.write_bytes(data[: len(data) // 2])
    assert set(codes(check(str(broken)))) & {"EXPORT_UNREADABLE", "EXPORT_DECODE_ERRORS"}


@needs_ffmpeg
def test_duplicate_segments_and_the_cli_report(tmp_path):
    a = video(tmp_path / "a.mp4", seconds=2)
    joined = tmp_path / "joined.mp4"
    ffmpeg("-i", a, "-i", a, "-filter_complex", "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][o]", "-map", "[v]",
           "-map", "[o]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart",
           str(joined))
    out = tmp_path / "report.json"
    assert cli.main([str(joined), "--segments", "2,2", "--lufs", "-20", "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert "EXPORT_DUPLICATE_SEGMENT" in codes(report)


# --- a real local render of the RC3 cut (INF-6) -------------------------------------------------------------


def flash_beep(path, offset=0.4, seconds=0.8):
    """Black with one white frame at ``offset``; silence with a 50 ms beep at the same moment."""
    ffmpeg("-f", "lavfi", "-i", f"color=black:size=320x180:rate=30:duration={seconds}",
           "-f", "lavfi", "-i", f"sine=frequency=1000:sample_rate=48000:duration={seconds}",
           "-vf", f"drawbox=c=white:t=fill:enable='between(t,{offset},{offset + 0.033})'",
           "-af", f"volume=enable='not(between(t,{offset},{offset + 0.05}))':volume=0",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(path))
    return str(path)


@needs_ffmpeg
def test_a_25_clip_cut_renders_whole_in_sync_and_valid(tmp_path):
    clips = [video_cut.CutClip(path=flash_beep(tmp_path / f"c{i:02d}.mp4"), source_duration=0.8, has_audio=True)
             for i in range(25)]
    out = tmp_path / "cut.mp4"
    render = video_cut.build_cut_render(clips, str(out), video_cut.ExportOptions(), font_path="unused",
                                        captions_enabled=False, work_dir=str(tmp_path))
    assert render.concat_args is not None  # more than 20 clips: two graphs joined (EDT-011)
    for name, content in render.text_files.items():
        with open(name, "w", encoding="utf-8") as handle:
            handle.write(content)
    for segment in render.segments:
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *segment.args], check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *render.concat_args], check=True,
                   capture_output=True)

    report = cli.validate(str(out), {"width": 1280, "height": 720, "fps": 30, "pix_fmt": "yuv420p",
                                     "video_codec": "h264", "audio_codec": "aac", "sample_rate": 48000},
                          {"target_sec": 20.0, "duration_tolerance": 0.02, "lufs": -60, "lufs_tolerance": 60}, [], None)
    # every clip is black except its flash, so black and silence are expected here; nothing else is
    unexpected = [f for f in report["findings"] if f["code"] not in ("EXPORT_BLACK", "EXPORT_SILENCE", "EXPORT_FREEZE")]
    assert unexpected == []
    assert abs(report["measured"]["duration"] - 20.0) < 0.15
    assert report["measured"]["avLengthGap"] <= mv.AV_LENGTH_TOLERANCE_SEC
    assert report["measured"]["atoms"].index("moov") < report["measured"]["atoms"].index("mdat")

    # sync (EDT-004): each flash and its beep land together, in both graphs and after the join
    flashes = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(out), "-vf",
                              "blackdetect=d=0.05:pix_th=0.5", "-an", "-f", "null", "-"],
                             capture_output=True, check=True).stderr.decode()
    beeps = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(out), "-af",
                            "silencedetect=noise=-40dB:d=0.1", "-vn", "-f", "null", "-"],
                           capture_output=True, check=True).stderr.decode()
    flash_at = [span[1] for span in mv.parse_black(flashes)][:25]
    beep_at = [span[1] for span in mv.parse_silence(beeps, None)][:25]
    assert len(flash_at) >= 24 and len(beep_at) >= 24
    worst = max(abs(f - b) for f, b in zip(flash_at, beep_at, strict=False))
    assert worst <= 0.05, f"audio and picture drift by {worst:.3f} s"
