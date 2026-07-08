#!/usr/bin/env python
"""
Cleanup script: mark orphaned (stuck non-terminal) jobs as cancelled.

A job that never reached a terminal state (worker crash, lost message, etc.)
stays in pending/generating forever. The frontend re-tracks such a job on the
initial Firestore snapshot and pins its loading spinner on every page visit
(see src/components/Mithril/hooks/useStoryboardSubscription.ts). This sweeps
those docs and marks them cancelled so they drop out of the in-flight set.

Dry-run by default — prints what it WOULD cancel. Pass --apply to write.

Usage:
    # Preview every stuck storyboard job across all projects
    python scripts/cleanup_stuck_jobs.py

    # Limit to one project / job type, older than 30 min, and apply
    python scripts/cleanup_stuck_jobs.py --project-id <PID> --type storyboard \
        --older-than 30 --apply
"""

import argparse
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.models.job import JobStatus
from app.services.firestore import get_job_queue_service

# Statuses that are NOT terminal — a job sitting here past the threshold is stuck.
NON_TERMINAL = {
    JobStatus.PENDING.value,
    JobStatus.SUBMITTED.value,
    JobStatus.POLLING.value,
    JobStatus.PREPARING.value,
    JobStatus.GENERATING.value,
    JobStatus.UPLOADING.value,
}


def _parse_ts(value: str | None) -> float:
    """Parse an ISO timestamp to epoch seconds; 0 if missing/unparseable."""
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return 0.0


async def cleanup(
    project_id: str | None,
    job_type: str | None,
    older_than_min: int,
    apply: bool,
) -> None:
    service = get_job_queue_service()
    db = service.db

    query = db.collection(service.COLLECTION)
    if project_id:
        query = query.where("project_id", "==", project_id)
    if job_type:
        query = query.where("type", "==", job_type)

    docs = await query.get()

    now = datetime.now(timezone.utc).timestamp()
    threshold_s = older_than_min * 60

    stuck: list[dict] = []
    for doc in docs:
        data = doc.to_dict()
        if data.get("status") not in NON_TERMINAL:
            continue
        last_activity = _parse_ts(data.get("updated_at")) or _parse_ts(
            data.get("created_at")
        )
        age_s = now - last_activity if last_activity else float("inf")
        if age_s < threshold_s:
            continue  # still fresh — may be legitimately running
        stuck.append(
            {
                "id": data.get("id", doc.id),
                "type": data.get("type", "video"),
                "project_id": data.get("project_id"),
                "status": data.get("status"),
                "age_min": round(age_s / 60, 1) if age_s != float("inf") else None,
            }
        )

    if not stuck:
        print("No stuck jobs found matching the criteria.")
        return

    print(f"Found {len(stuck)} stuck job(s):\n")
    for j in stuck:
        age = f"{j['age_min']}m" if j["age_min"] is not None else "unknown age"
        print(
            f"  {j['id']}  type={j['type']}  status={j['status']}  "
            f"project={j['project_id']}  idle={age}"
        )

    if not apply:
        print("\nDry-run only. Re-run with --apply to cancel these jobs.")
        return

    print(f"\nCancelling {len(stuck)} job(s)...")
    cancelled = 0
    for j in stuck:
        try:
            await service.update_job_status(
                j["id"],
                JobStatus.CANCELLED,
                error_code="stalled",
                error_message="Auto-cancelled by cleanup_stuck_jobs: job never reached a terminal state.",
            )
            cancelled += 1
        except Exception as exc:  # noqa: BLE001 — best-effort sweep
            print(f"  Failed to cancel {j['id']}: {exc}")

    print(f"Done. Cancelled {cancelled}/{len(stuck)} job(s).")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Mark orphaned (stuck non-terminal) jobs as cancelled."
    )
    parser.add_argument(
        "--project-id", default=None, help="Limit to a single project (default: all)"
    )
    parser.add_argument(
        "--type",
        dest="job_type",
        default=None,
        help="Limit to a job type, e.g. 'storyboard' (default: all types)",
    )
    parser.add_argument(
        "--older-than",
        type=int,
        default=15,
        help="Only cancel jobs idle for at least this many minutes (default: 15)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually cancel the jobs (default: dry-run)",
    )

    args = parser.parse_args()

    asyncio.run(
        cleanup(
            project_id=args.project_id,
            job_type=args.job_type,
            older_than_min=args.older_than,
            apply=args.apply,
        )
    )


if __name__ == "__main__":
    main()
