#!/usr/bin/env python
"""
Audit P3.1: the PD's listening test of a plan's dialogue (no provider calls, no spend).

  export  One row per clip that carries a line: the shot, the line, the speaker, the compiled
          delivery (tags and settings), which take shipped (the v3 take or a flat v2 read) and the
          clip's link. The PD fills `pd_match` (yes or no: does the delivery match the scene?) and
          `pd_notes`.
  score   The share of labelled lines whose delivery matches (the roadmap's bar is 80 %), and how
          many clips shipped a flat read.

Usage:
    python scripts/rc3_listening_test.py export --env-file sandbox/.env \\
        --project P --run R --direction D --storyboard S --plan V --out listening.csv
    python scripts/rc3_listening_test.py score listening.csv
"""

import argparse
import asyncio
import csv
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

COLUMNS = ["shot_id", "lines", "speaker", "text", "spoken", "voice_settings", "take", "fallback", "clip",
           "pd_match", "pd_notes"]
MATCH_BAR = 0.8


def rows_from(clips: list[dict[str, Any]]) -> list[dict[str, str]]:
    rows = []
    for clip in sorted(clips, key=lambda c: c.get("order") or 0):
        if clip.get("dialogueAudio") != "voice":
            continue
        delivery = clip.get("lipsyncDelivery") or {}
        take = clip.get("lipsyncTake") or {}
        rows.append({
            "shot_id": clip.get("shotId", ""),
            "lines": " ".join(t.get("beatId", "") for t in clip.get("dialogueTiming") or []),
            "speaker": (clip.get("lipsyncVoice") or {}).get("speaker") or "",
            "text": " ".join(s.get("text", "") for s in delivery.get("segments") or []),
            "spoken": delivery.get("spoken") or "",
            "voice_settings": str(delivery.get("voiceSettings") or ""),
            "take": take.get("source") or "unknown",
            "fallback": clip.get("lipsyncFallback") or "",
            "clip": clip.get("videoUrl") or "",
            "pd_match": "",
            "pd_notes": "",
        })
    return rows


def score(rows: list[dict[str, str]]) -> dict[str, Any]:
    labelled = [r for r in rows if (r.get("pd_match") or "").strip().lower() in ("yes", "no")]
    matched = sum(1 for r in labelled if r["pd_match"].strip().lower() == "yes")
    share = matched / len(labelled) if labelled else None
    return {
        "lines": len(rows),
        "labelled": len(labelled),
        "matched": matched,
        "share": None if share is None else round(share, 3),
        "passes": share is not None and share >= MATCH_BAR,
        "flatReads": sum(1 for r in rows if r.get("take") == "flat"),
    }


async def export(args: argparse.Namespace) -> int:
    from app.services.firestore import get_rc3_run_service

    clips = await get_rc3_run_service().list_clips(args.project, args.run, args.direction, args.storyboard, args.plan)
    rows = rows_from(clips)
    with open(args.out, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {len(rows)} lines to {args.out}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="RC3 listening test (no spend).")
    sub = parser.add_subparsers(dest="command", required=True)
    ex = sub.add_parser("export")
    ex.add_argument("--env-file")
    for name in ("project", "run", "direction", "storyboard", "plan"):
        ex.add_argument(f"--{name}", required=True)
    ex.add_argument("--out", required=True)
    sc = sub.add_parser("score")
    sc.add_argument("csv")
    args = parser.parse_args()
    if args.command == "score":
        with open(args.csv, newline="", encoding="utf-8") as f:
            print(score(list(csv.DictReader(f))))
        return 0
    if args.env_file:
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    return asyncio.run(export(args))


if __name__ == "__main__":
    sys.exit(main())
