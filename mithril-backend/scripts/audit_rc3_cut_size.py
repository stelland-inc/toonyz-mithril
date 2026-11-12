#!/usr/bin/env python
"""
Read-only audit: how big is an RC3 final cut? (#1017, plan step 1)

No writes, no provider calls, no spend. Walks every RC3 video plan on the connected Firestore:

  projects/{p}/rc3Runs/{r}/directions/{d}/storyboards/{s}/videoPlans/{plan}/clips/{shot}

Per plan: clips total, clips `done` with a video, total seconds and longest clip of the done
clips. Clip seconds come from the clip's `durationSec`, else the plan job's
`request_duration_sec`. Then prints max / median / p90 across plans, and the plan-step-1
decision: one ffmpeg graph if max clips <= 20 and max seconds <= 180, else per-clip segments
plus a concat demuxer.

Usage:
    python scripts/audit_rc3_cut_size.py --env-file sandbox/.env
    python scripts/audit_rc3_cut_size.py --env-file sandbox/.env --verbose
"""

import argparse
import asyncio
import statistics
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))

MAX_CLIPS_ONE_GRAPH = 20
MAX_SECONDS_ONE_GRAPH = 180


def plan_seconds(plan_doc: dict[str, Any]) -> dict[str, float]:
    """shot_id -> planned seconds, from the plan's jobs."""
    out: dict[str, float] = {}
    for job in (plan_doc.get("plan") or {}).get("jobs") or []:
        shot_ids = job.get("shot_ids") or []
        if shot_ids and job.get("request_duration_sec") is not None:
            out[shot_ids[0]] = float(job["request_duration_sec"])
    return out


def pct(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    return sorted_vals[min(len(sorted_vals) - 1, int(p * len(sorted_vals)))]


async def audit(verbose: bool) -> None:
    from app.services.firestore import get_db

    db = get_db()
    rows: list[dict[str, Any]] = []

    async for plan_snap in db.collection_group("videoPlans").stream():
        # Only RC3 plans live under rc3Runs.
        if "/rc3Runs/" not in plan_snap.reference.path:
            continue
        plan_doc = plan_snap.to_dict() or {}
        planned = plan_seconds(plan_doc)
        total = done = 0
        seconds: list[float] = []
        async for clip_snap in plan_snap.reference.collection("clips").stream():
            clip = clip_snap.to_dict() or {}
            total += 1
            if clip.get("status") == "done" and clip.get("videoKey"):
                done += 1
                sec = clip.get("durationSec")
                if sec is None:
                    sec = planned.get(clip_snap.id)
                if sec is not None:
                    seconds.append(float(sec))
        if total:
            rows.append(
                {
                    "path": plan_snap.reference.path,
                    "clips": total,
                    "done": done,
                    "sec": sum(seconds),
                    "longest": max(seconds, default=0.0),
                    "unknown_sec": done - len(seconds),
                }
            )

    print(f"RC3 video plans with clips: {len(rows)}")
    if not rows:
        return
    if verbose:
        print(f"\n{'clips':>6}{'done':>6}{'sec':>8}{'longest':>9}{'no-sec':>8}  plan")
        for r in sorted(rows, key=lambda r: -r["sec"]):
            print(
                f"{r['clips']:>6}{r['done']:>6}{r['sec']:>8.0f}{r['longest']:>9.0f}"
                f"{r['unknown_sec']:>8}  {r['path']}"
            )

    clips = sorted(float(r["clips"]) for r in rows)
    done = sorted(float(r["done"]) for r in rows)
    secs = sorted(float(r["sec"]) for r in rows)
    longest = max(r["longest"] for r in rows)
    print(f"\n{'':<14}{'max':>8}{'p90':>8}{'median':>8}")
    print(f"{'clips':<14}{clips[-1]:>8.0f}{pct(clips, .9):>8.0f}{statistics.median(clips):>8.0f}")
    print(f"{'done clips':<14}{done[-1]:>8.0f}{pct(done, .9):>8.0f}{statistics.median(done):>8.0f}")
    print(f"{'done seconds':<14}{secs[-1]:>8.0f}{pct(secs, .9):>8.0f}{statistics.median(secs):>8.0f}")
    print(f"longest single clip: {longest:.0f}s")
    missing = sum(r["unknown_sec"] for r in rows)
    if missing:
        print(f"note: {missing} done clips had no known seconds (excluded from totals)")

    one_graph = done[-1] <= MAX_CLIPS_ONE_GRAPH and secs[-1] <= MAX_SECONDS_ONE_GRAPH
    print(
        f"\nDecision (max done clips <= {MAX_CLIPS_ONE_GRAPH} and max seconds <= "
        f"{MAX_SECONDS_ONE_GRAPH}): "
        + ("ONE ffmpeg graph." if one_graph else "PER-CLIP SEGMENTS + concat demuxer.")
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 final-cut size audit (read-only).")
    parser.add_argument("--verbose", action="store_true", help="List every plan")
    parser.add_argument(
        "--env-file",
        default=None,
        help="Read Firestore settings from this dotenv instead of .env (e.g. sandbox/.env)",
    )
    args = parser.parse_args()

    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(audit(args.verbose))


if __name__ == "__main__":
    main()
