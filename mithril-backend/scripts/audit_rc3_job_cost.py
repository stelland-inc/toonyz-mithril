#!/usr/bin/env python
"""
Read-only audit: what does one RC3 job cost? (#1053, plan step 1)

No writes, no provider calls, no spend. Streams `credit_transactions` rows whose
`job_type` starts with `rc3_`, sums `cost_usd` per `job_id` (one job books several rows:
LLM + TTS + render), and prints per job type: jobs, median, p90 and max cost per job,
plus the share of rows flagged `estimated`.

The p90 per job type becomes the pre-flight estimate constant in
`app/core/credit_limit.py` (spec S10).

Usage:
    python scripts/audit_rc3_job_cost.py --env-file sandbox/.env
    python scripts/audit_rc3_job_cost.py --env-file sandbox/.env --since 2026-11-01
"""

import argparse
import asyncio
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))


def pct(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    return sorted_vals[min(len(sorted_vals) - 1, int(p * len(sorted_vals)))]


def summarize(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group rows by job type, then by job_id; return one stats dict per job type."""
    per_job: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    row_count: dict[str, int] = defaultdict(int)
    est_count: dict[str, int] = defaultdict(int)
    for row in rows:
        jt = row.get("job_type") or "unknown"
        per_job[jt][row.get("job_id") or "unknown"] += float(row.get("cost_usd") or 0.0)
        row_count[jt] += 1
        if row.get("estimated"):
            est_count[jt] += 1

    out = []
    for jt, jobs in per_job.items():
        costs = sorted(jobs.values())
        out.append(
            {
                "job_type": jt,
                "jobs": len(costs),
                "median": statistics.median(costs),
                "p90": pct(costs, 0.9),
                "max": costs[-1],
                "estimated_share": est_count[jt] / row_count[jt] if row_count[jt] else 0.0,
            }
        )
    return sorted(out, key=lambda r: r["job_type"])


async def audit(since: str | None) -> None:
    from app.services.firestore import get_db

    db = get_db()
    query = db.collection("credit_transactions").where("job_type", ">=", "rc3_").where(
        "job_type", "<", "rc3`"
    )
    rows: list[dict[str, Any]] = []
    async for snap in query.stream():
        data = snap.to_dict() or {}
        if since and (data.get("created_at") or "") < since:
            continue
        rows.append(data)

    print(f"rc3 credit rows: {len(rows)}")
    if not rows:
        return
    print(
        f"\n{'job_type':<20}{'jobs':>6}{'median':>10}{'p90':>10}{'max':>10}{'estimated':>11}"
    )
    for r in summarize(rows):
        print(
            f"{r['job_type']:<20}{r['jobs']:>6}{r['median']:>10.4f}{r['p90']:>10.4f}"
            f"{r['max']:>10.4f}{r['estimated_share']:>10.0%} "
        )
    print("\nCosts are USD per job (rows summed by job_id). Use p90 as the S10 estimate.")


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 per-job cost audit (read-only).")
    parser.add_argument("--since", default=None, help="ISO date; skip rows created before it")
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
    asyncio.run(audit(args.since))


if __name__ == "__main__":
    main()
