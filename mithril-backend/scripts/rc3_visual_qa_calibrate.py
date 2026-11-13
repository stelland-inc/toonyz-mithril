#!/usr/bin/env python
"""
Calibrate the RC3 visual checks (batch 6, intent rc3-frames-and-clips-are-not-checked-against-the-plan).

No provider calls, no spend. Two steps:

  export  Read every stored check of one storyboard (keyframes) and, with --plan, its clips.
          Write a CSV with one row per answered question and an empty `pd` column.
  score   Read the CSV after the PD wrote pass or fail in `pd` for what the image or clip
          really shows. Print, per check kind: labelled items, Cohen's kappa, and whether the
          kind is ready to block (at least 50 items and kappa >= 0.6).

Usage:
    python scripts/rc3_visual_qa_calibrate.py export --env-file sandbox/.env \\
        --project P --run R --direction D --storyboard S [--plan V] --out labels.csv
    python scripts/rc3_visual_qa_calibrate.py score labels.csv
"""

import argparse
import asyncio
import csv
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core import rc3_visual_qa  # noqa: E402

COLUMNS = ["media", "shot_id", "id", "kind", "question", "expected", "answer", "seen", "model", "pd"]


def rows_from(frames: list[dict[str, Any]], clips: list[dict[str, Any]]) -> list[dict[str, str]]:
    out = []
    for frame in frames:
        out.extend(rc3_visual_qa.calibration_rows("keyframe", frame.get("shotId", ""), frame.get("visualQa")))
    for clip in clips:
        out.extend(rc3_visual_qa.calibration_rows("clip", clip.get("shotId", ""), clip.get("visualQa")))
    return out


def report(scores: dict[str, dict[str, Any]]) -> str:
    lines = [f"{'kind':<12}{'n':>5}{'kappa':>8}  ready"]
    for kind, s in scores.items():
        kappa = "-" if s["kappa"] is None else f"{s['kappa']:.3f}"
        lines.append(f"{kind:<12}{s['n']:>5}{kappa:>8}  {'yes' if s['ready'] else 'no'}")
    return "\n".join(lines)


async def export(args: argparse.Namespace) -> int:
    from app.services.firestore import get_rc3_run_service

    runs = get_rc3_run_service()
    ids = (args.project, args.run, args.direction, args.storyboard)
    frames = await runs.list_frames(*ids)
    clips = await runs.list_clips(*ids, args.plan) if args.plan else []
    rows = rows_from(frames, clips)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} rows to {args.out}")
    return 0


def score(path: str) -> int:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    print(report(rc3_visual_qa.score_rows(rows)))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="RC3 visual check calibration (no spend).")
    sub = parser.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("export")
    ex.add_argument("--env-file")
    for name in ("project", "run", "direction", "storyboard"):
        ex.add_argument(f"--{name}", required=True)
    ex.add_argument("--plan")
    ex.add_argument("--out", required=True)
    sc = sub.add_parser("score")
    sc.add_argument("csv")
    args = parser.parse_args()
    if args.command == "score":
        return score(args.csv)
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    return asyncio.run(export(args))


if __name__ == "__main__":
    sys.exit(main())
