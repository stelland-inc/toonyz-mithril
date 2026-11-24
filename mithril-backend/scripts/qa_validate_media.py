"""Validate an exported cut or a clip for QA (master QA plan INF-2). Free: ffmpeg and ffprobe only.

    python scripts/qa_validate_media.py cut.mp4 --width 1280 --height 720 --fps 30 \
        --target 60 --dips 12.4,40.1 --segments 5,5,8,4 --contact-sheet sheet.png --out report.json

    python scripts/qa_validate_media.py --chain first.mp4 second.mp4   # SSIM of a chained join

Prints the findings and writes the JSON report. Exit code 1 when an error-level finding is present.
The checks are in ``app/core/media_validator.py``.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Any

from app.core import clip_checks
from app.core import media_validator as mv


def _run(binary: str, args: list[str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run([binary, *args], capture_output=True, timeout=900, check=False)


def _floats(text: str | None) -> list[float]:
    return [float(x) for x in (text or "").split(",") if x.strip()]


def validate(path: str, spec: dict[str, Any], planned: dict[str, Any], segments: list[float],
             contact_sheet: str | None) -> dict[str, Any]:
    probed = _run("ffprobe", mv.probe_args(path))
    probe_json = json.loads(probed.stdout) if probed.returncode == 0 and probed.stdout else None
    if probe_json is None:
        return mv.evaluate(None)
    has_audio = mv.audio_stream(probe_json) is not None
    decode = _run("ffmpeg", mv.decode_args(path)).stderr.decode("utf-8", "replace")
    analysis = _run("ffmpeg", mv.analysis_args(path, has_audio)).stderr.decode("utf-8", "replace")
    with open(path, "rb") as handle:
        atoms = mv.top_level_atoms(handle)
    report = mv.evaluate(probe_json, decode_log=decode, analysis_log=analysis, atoms=atoms, spec=spec, planned=planned)
    if segments:
        hashes = [mv.average_hash(_run("ffmpeg", mv.thumb_args(path, t)).stdout) for t in mv.midpoints(segments)]
        pairs = mv.duplicate_segments(hashes)
        report["measured"]["segmentHashes"] = hashes
        report["checksRun"].append("segments")
        for i, j in pairs:
            report["findings"].append({"code": "EXPORT_DUPLICATE_SEGMENT", "level": mv.WARNING,
                                       "message": f"segments {i + 1} and {j + 1} look the same", "segments": [i, j]})
    if contact_sheet and report["measured"].get("duration"):
        _run("ffmpeg", mv.contact_sheet_args(path, contact_sheet, report["measured"]["duration"]))
        report["contactSheet"] = contact_sheet
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("path", nargs="?")
    parser.add_argument("--chain", nargs=2, metavar=("FIRST", "SECOND"))
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--fps", type=float)
    parser.add_argument("--video-codec")
    parser.add_argument("--pix-fmt")
    parser.add_argument("--audio-codec")
    parser.add_argument("--sample-rate", type=int)
    parser.add_argument("--no-audio-ok", action="store_true")
    parser.add_argument("--target", type=float, help="target length in seconds")
    parser.add_argument("--dips", help="planned dip times, comma separated")
    parser.add_argument("--lufs", type=float, default=mv.DEFAULT_LUFS)
    parser.add_argument("--segments", help="planned segment lengths, comma separated (duplicate check)")
    parser.add_argument("--contact-sheet")
    parser.add_argument("--out")
    args = parser.parse_args(argv)

    if args.chain:
        log = _run("ffmpeg", mv.boundary_ssim_args(*args.chain)).stderr.decode("utf-8", "replace")
        report: dict[str, Any] = {"chainSsim": clip_checks.parse_similarity(log)}
    elif args.path:
        spec = {"width": args.width, "height": args.height, "fps": args.fps, "video_codec": args.video_codec,
                "pix_fmt": args.pix_fmt, "audio_codec": args.audio_codec, "sample_rate": args.sample_rate,
                "require_audio": not args.no_audio_ok}
        planned = {"dips": _floats(args.dips), "target_sec": args.target, "lufs": args.lufs}
        report = validate(args.path, spec, planned, _floats(args.segments), args.contact_sheet)
    else:
        parser.error("a file, or --chain FIRST SECOND")
    text = json.dumps(report, ensure_ascii=False, indent=1)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text)
    for finding in report.get("findings", []):
        print(f"{finding['level']:7} {finding['code']}: {finding['message']}")
    print(json.dumps({k: v for k, v in report.items() if k != "findings"}, ensure_ascii=False)[:2000])
    return 1 if report.get("verdict") == "fail" else 0


if __name__ == "__main__":
    sys.exit(main())
