#!/usr/bin/env python
"""
CC-10 (G-20): the identity drift report of one episode's keyframes. Read only: no provider call, no write, no spend.

Reads the ``identityScore`` each keyframe recorded (``rc4_identity_drift_enabled``; a shadow metric that never gates
anything) and prints the score distribution (all, solo frames, frames shared by two or more people), why people went
unscored, and each person's drift across the shots in order: their scores shot by shot, first to last, the largest drop
between two consecutive scored shots, and the spread. A frame whose score belongs to a picture it no longer shows is
left out and listed.

Read it as a measurement, not a verdict: a score means nothing until it separates known-good from known-bad frames
(AUC >= 0.8 on owner-labelled pairs). In a shared frame the crop call may have boxed another person's face.

Usage:
    python scripts/rc3_identity_drift_report.py --env-file sandbox/.env \\
        --project P --run R --direction D --storyboard S [--json out.json]
    python scripts/rc3_identity_drift_report.py --frames frames.json [--json out.json]
        (frames.json: a list of frame docs with ``shotId``, in shot order, e.g. exported earlier)
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core import rc4_identity_drift as drift  # noqa: E402


def report_of(frames: list[dict[str, Any]]) -> dict[str, Any]:
    """The report of frame docs in shot order (each with its ``shotId``)."""
    return drift.episode_report([(str(f.get("shotId") or ""), f) for f in frames])


def _number(value: Any) -> str:
    return f"{value:.3f}" if isinstance(value, int | float) else "-"


def _line(label: str, summary: dict[str, Any]) -> str:
    if not summary.get("count"):
        return f"{label}: no scores"
    return (f"{label}: {summary['count']} scores, min {_number(summary['min'])}, median {_number(summary['median'])}, "
            f"mean {_number(summary['mean'])}, max {_number(summary['max'])} (p10 {_number(summary['p10'])}, "
            f"p90 {_number(summary['p90'])})")


def text_of(report: dict[str, Any]) -> str:
    """The report as plain text for a person to read."""
    out = [
        "Identity drift report (CC-10, shadow: it records and never gates)",
        f"Frames: {report['frames']}, scored {report['scoredFrames']}, no score {len(report['noScore'])}, "
        f"score of an older picture {len(report['notCurrent'])}",
        _line("All", report["distribution"]),
        _line("Solo frames", report["solo"]),
        _line("Shared frames (the face may be another person's)", report["shared"]),
        "Histogram (0.0-0.1 ... 0.9-1.0): " + " ".join(str(n) for n in report["distribution"]["histogram"]),
    ]
    if report["unscored"]:
        out.append("Not scored: " + ", ".join(f"{k} {v}" for k, v in report["unscored"].items()))
    for person in report["people"]:
        d = person["drift"]
        out.append("")
        out.append(f"{person['name']} ({person['entityId']})")
        out.append("  " + _line("scores", d["summary"]))
        if "firstToLast" in d:
            drop = d["largestDrop"]
            out.append(f"  first to last {d['firstToLast']:+.3f}; largest drop {drop['by']:+.3f} from {drop['from']} to "
                       f"{drop['to']}; spread (stdev) {d['stdev']:.3f}")
        for shot in person["shots"]:
            shared = " (shared)" if shot["castSize"] > 1 else ""
            out.append(f"  {shot['shotId']}: {shot['score']:.3f}{shared}")
        for miss in person["unscored"]:
            out.append(f"  {miss['shotId']}: not scored ({miss['reason']})")
    return "\n".join(out)


async def _read(args: argparse.Namespace) -> list[dict[str, Any]]:
    from app.services.firestore import get_rc3_run_service

    return await get_rc3_run_service().list_frames(args.project, args.run, args.direction, args.storyboard)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CC-10 identity drift report (read only, no spend).")
    parser.add_argument("--env-file")
    for name in ("project", "run", "direction", "storyboard"):
        parser.add_argument(f"--{name}")
    parser.add_argument("--frames", help="a JSON list of frame docs (with shotId), in shot order")
    parser.add_argument("--json", help="also write the report as JSON here")
    args = parser.parse_args(argv)
    if args.frames:
        frames = json.loads(Path(args.frames).read_text())
        if not isinstance(frames, list):
            parser.error("--frames: expected a JSON list of frame docs")
    else:
        missing = [n for n in ("project", "run", "direction", "storyboard") if not getattr(args, n)]
        if missing:
            parser.error("give --frames, or all of --project --run --direction --storyboard")
        if args.env_file:
            from dotenv import load_dotenv

            if not load_dotenv(args.env_file, override=True):
                parser.error(f"--env-file {args.env_file}: not found or empty")
        frames = asyncio.run(_read(args))
    report = report_of(frames)
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(text_of(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
