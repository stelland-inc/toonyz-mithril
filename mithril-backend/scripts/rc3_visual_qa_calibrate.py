#!/usr/bin/env python
"""
Calibrate the RC3 visual checks (batch 6, intent rc3-frames-and-clips-are-not-checked-against-the-plan).

No provider calls, no spend. Two steps:

  export  Read every stored check of one storyboard (keyframes) and, with --plan, its clips.
          Write a CSV with one row per answered question and an empty `pd` column.
  score   Read the CSV after the PD wrote pass or fail in `pd` for what the image or clip
          really shows. Print, per check kind: labelled items, Cohen's kappa, and whether the
          kind is ready to block (at least 50 items and kappa >= 0.6).
          With --save (audit P2.3), store the result: with RC3_QA_CALIBRATION_ENABLED a redraw
          kind acts only once this record marks it ready.
          D-03: the record is stamped with the model and prompt version that answered the labelled
          rows (columns check_model, prompt_id, prompt_version). --save refuses rows that mix
          versions or do not say, and the worker uses a record only for the same model and prompt.

Export with --append to add another storyboard's rows to the same sheet (about 50 frames per
kind). The `image` column links the frame or clip the PD labels.

Usage:
    python scripts/rc3_visual_qa_calibrate.py export --env-file sandbox/.env \\
        --project P --run R --direction D --storyboard S [--plan V] --out labels.csv [--append]
    python scripts/rc3_visual_qa_calibrate.py score labels.csv [--save --env-file sandbox/.env]
"""

import argparse
import asyncio
import csv
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core import rc3_visual_qa  # noqa: E402

COLUMNS = ["media", "shot_id", "id", "kind", "question", "expected", "answer", "seen", "model", "pd", "image",
           *rc3_visual_qa.CALIBRATION_STAMP_COLUMNS]
# D-03: exit code of ``score --save`` when the labelled rows cannot be stamped; nothing is written.
REFUSED = 2


def rows_from(frames: list[dict[str, Any]], clips: list[dict[str, Any]]) -> list[dict[str, str]]:
    out = []
    for frame in frames:
        rows = rc3_visual_qa.calibration_rows("keyframe", frame.get("shotId", ""), frame.get("visualQa"))
        out.extend({**row, "image": frame.get("imageUrl") or ""} for row in rows)
    for clip in clips:
        rows = rc3_visual_qa.calibration_rows("clip", clip.get("shotId", ""), clip.get("visualQa"))
        out.extend({**row, "image": clip.get("videoUrl") or ""} for row in rows)
    return out


def calibration_doc(scores: dict[str, dict[str, Any]], source: str, stamp: dict[str, str]) -> dict[str, Any]:
    from datetime import UTC, datetime

    return {
        "kinds": scores,
        # D-03: the model and prompt version these labels calibrated (``rc3_visual_qa.calibration_mismatch``).
        "stamp": dict(stamp),
        "minItems": rc3_visual_qa.CALIBRATION_MIN_ITEMS,
        "kappaReady": rc3_visual_qa.KAPPA_READY,
        "source": source,
        "labelledAt": datetime.now(UTC).isoformat(),
    }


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
    append = bool(getattr(args, "append", False)) and Path(args.out).exists()
    with open(args.out, "a" if append else "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        if not append:
            writer.writeheader()
        writer.writerows(rows)
    print(f"{'added' if append else 'wrote'} {len(rows)} rows to {args.out}")
    return 0


def score(path: str, save: bool = False) -> int:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    scores = rc3_visual_qa.score_rows(rows)
    print(report(scores))
    stamp, reason = rc3_visual_qa.calibration_stamp(rows)
    # The table stays the only thing on stdout; the stamp line goes to stderr.
    print(f"calibrated: {stamp['model']}, {stamp['promptId']} {stamp['promptVersion']}" if stamp
          else f"not stamped: {reason}", file=sys.stderr)
    if save:
        if stamp is None:
            print("refused: nothing saved; a calibration must say which model and prompt version it measured",
                  file=sys.stderr)
            return REFUSED
        from app.services.firestore import get_rc3_run_service

        asyncio.run(get_rc3_run_service().set_qa_calibration(calibration_doc(scores, Path(path).name, stamp)))
        print("saved: rc3Calibration/visualQa")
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
    ex.add_argument("--append", action="store_true")
    sc = sub.add_parser("score")
    sc.add_argument("csv")
    sc.add_argument("--save", action="store_true")
    sc.add_argument("--env-file")
    args = parser.parse_args()
    if args.command == "score" and not args.save:
        return score(args.csv)
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    if args.command == "score":
        return score(args.csv, save=True)
    return asyncio.run(export(args))


if __name__ == "__main__":
    sys.exit(main())
