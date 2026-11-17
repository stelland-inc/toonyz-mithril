#!/usr/bin/env python
"""
Read-only audit: how long does RC3 wait between an approval and the next text stage? (#1023, plan step 1)

No writes, no provider calls, no spend. Walks every RC3 run on the connected Firestore:

  projects/{p}/rc3Runs/{r}                                   approval  -> first direction created after it
  .../directions/{d}                                         approval  -> first storyboard created after it
  .../directions/{d}/storyboards/{s}  (last frame approval)  -> first video plan created after it

Per stage pair: approvals seen, approvals never followed by the next stage, and the gap in
seconds (approvedAt -> next doc createdAt) as min / median / p90 / max. A "never followed" count
is an approval whose upstream has no later child doc at all. Approvals and docs carry Firestore
timestamps; docs missing either timestamp are skipped and counted.

Usage:
    python scripts/audit_rc3_approval_gaps.py --env-file sandbox/.env
    python scripts/audit_rc3_approval_gaps.py --env-file sandbox/.env --verbose
"""

import argparse
import asyncio
import statistics
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))


def to_dt(value: Any) -> datetime | None:
    return value if isinstance(value, datetime) else None


def first_after(approved_at: datetime, created: list[datetime]) -> datetime | None:
    later = [c for c in created if c >= approved_at]
    return min(later) if later else None


def pct(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    return sorted_vals[min(len(sorted_vals) - 1, int(p * len(sorted_vals)))]


class Stage:
    def __init__(self, name: str) -> None:
        self.name = name
        self.approvals = 0
        self.never = 0
        self.skipped = 0
        self.gaps: list[float] = []
        self.rows: list[tuple[float | None, str]] = []

    def add(self, approved_at: datetime | None, created: list[datetime], path: str) -> None:
        self.approvals += 1
        if approved_at is None or any(c is None for c in created):
            self.skipped += 1
            return
        nxt = first_after(approved_at, created)
        if nxt is None:
            self.never += 1
            self.rows.append((None, path))
            return
        gap = (nxt - approved_at).total_seconds()
        self.gaps.append(gap)
        self.rows.append((gap, path))

    def report(self, verbose: bool) -> None:
        print(f"\n{self.name}")
        print(
            f"  approvals {self.approvals}, never followed {self.never}, "
            f"skipped (no timestamp) {self.skipped}"
        )
        if self.gaps:
            g = sorted(self.gaps)
            print(
                f"  gap seconds: min {g[0]:.0f}  median {statistics.median(g):.0f}  "
                f"p90 {pct(g, .9):.0f}  max {g[-1]:.0f}"
            )
        if verbose:
            for gap, path in sorted(self.rows, key=lambda r: -1 if r[0] is None else -r[0]):
                print(f"  {'never' if gap is None else f'{gap:>8.0f}s'}  {path}")


async def created_times(collection: Any) -> list[datetime | None]:
    return [to_dt((s.to_dict() or {}).get("createdAt")) async for s in collection.stream()]


async def audit(verbose: bool) -> None:
    from app.services.firestore import get_db

    db = get_db()
    script = Stage("script approval -> direction (03)")
    direction = Stage("direction approval -> storyboard (05)")
    frames = Stage("last frame approval -> video plan (06)")
    runs = 0

    async for run_snap in db.collection_group("rc3Runs").stream():
        run = run_snap.to_dict() or {}
        runs += 1
        run_ref = run_snap.reference
        direction_docs = [d async for d in run_ref.collection("directions").stream()]

        approval = run.get("approval") or {}
        if approval.get("approvedAt") is not None:
            created = [to_dt((d.to_dict() or {}).get("createdAt")) for d in direction_docs]
            script.add(to_dt(approval["approvedAt"]), created, run_ref.path)

        for d_snap in direction_docs:
            d = d_snap.to_dict() or {}
            sb_docs = [s async for s in d_snap.reference.collection("storyboards").stream()]
            d_approval = d.get("approval") or {}
            if d_approval.get("approvedAt") is not None:
                created = [to_dt((s.to_dict() or {}).get("createdAt")) for s in sb_docs]
                direction.add(to_dt(d_approval["approvedAt"]), created, d_snap.reference.path)

            for s_snap in sb_docs:
                frame_docs = [f async for f in s_snap.reference.collection("frames").stream()]
                approvals = [(f.to_dict() or {}).get("approval") or {} for f in frame_docs]
                if not frame_docs or any(a.get("approvedAt") is None for a in approvals):
                    continue  # storyboard never fully approved
                last = max(to_dt(a["approvedAt"]) or datetime.min for a in approvals)
                plans = await created_times(s_snap.reference.collection("videoPlans"))
                frames.add(last, plans, s_snap.reference.path)

    print(f"RC3 runs scanned: {runs}")
    for stage in (script, direction, frames):
        stage.report(verbose)


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 approval -> next stage gap audit (read-only).")
    parser.add_argument("--verbose", action="store_true", help="List every approval")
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
