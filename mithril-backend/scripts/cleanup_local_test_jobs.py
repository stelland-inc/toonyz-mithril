#!/usr/bin/env python
"""
Cleanup script: hard-delete job_queue documents left in production Firestore by
local development runs.

Background: before the FIRESTORE_EMULATOR_HOST fix (see app/config.py's
firestore_emulator_host field and its use in app/main.py's lifespan hook and
app/workers/broker.py), setting that variable in .env alone had no effect --
google-cloud-firestore reads it straight from os.environ, which pydantic-settings
never populated. Any local run before that fix landed could have written test
job_queue documents straight to the production project instead of an emulator.

This is a HARD DELETE, unlike scripts/cleanup_stuck_jobs.py (which only flips a
job's status to cancelled). Deleting production data needs a human to look at the
dry-run output and confirm it's actually test junk before re-running with --apply
-- this script never runs itself, and its own default is read-only.

Dry-run by default -- prints what it WOULD delete. Pass --apply to actually delete,
and you must also repeat the project id via --confirm-project-id as a typo/paste-error
guard (a mismatch aborts without deleting anything).

Usage:
    # Preview job_queue docs for the known local-test project
    python scripts/cleanup_local_test_jobs.py --project-id bj8i2yUN5FgOFXu4usjK

    # Actually delete them, after reviewing the dry-run output above
    python scripts/cleanup_local_test_jobs.py --project-id bj8i2yUN5FgOFXu4usjK \
        --apply --confirm-project-id bj8i2yUN5FgOFXu4usjK
"""

import argparse
import asyncio
import sys
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.services.firestore import get_job_queue_service


async def cleanup(project_id: str, apply: bool, confirm_project_id: str | None) -> None:
    service = get_job_queue_service()
    db = service.db

    docs = await db.collection(service.COLLECTION).where("project_id", "==", project_id).get()

    if not docs:
        print(f"No job_queue documents found for project_id={project_id}.")
        return

    print(f"Found {len(docs)} job_queue document(s) for project_id={project_id}:\n")
    for doc in docs:
        data = doc.to_dict()
        print(
            f"  {doc.id}  type={data.get('type', 'video')}  status={data.get('status')}  "
            f"created_at={data.get('created_at')}  provider={data.get('provider_id')}"
        )

    if not apply:
        print(
            "\nDry-run only. Review the list above, then re-run with --apply "
            f"--confirm-project-id {project_id} to actually delete these documents."
        )
        return

    if confirm_project_id != project_id:
        print(
            "\nRefusing to delete: --confirm-project-id does not match --project-id "
            "(this is a paste-error guard, not an extra permission check)."
        )
        return

    print(f"\nDeleting {len(docs)} document(s)...")
    deleted = 0
    for doc in docs:
        try:
            await doc.reference.delete()
            deleted += 1
        except Exception as exc:  # noqa: BLE001 — best-effort sweep
            print(f"  Failed to delete {doc.id}: {exc}")

    print(f"Done. Deleted {deleted}/{len(docs)} document(s).")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Hard-delete job_queue documents for a specific project_id (dry-run by default)."
    )
    parser.add_argument(
        "--project-id", required=True, help="Only delete documents for this project id."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually delete the documents (default: dry-run).",
    )
    parser.add_argument(
        "--confirm-project-id",
        default=None,
        help="Repeat --project-id to confirm you reviewed the dry-run output before --apply.",
    )

    args = parser.parse_args()

    asyncio.run(
        cleanup(
            project_id=args.project_id,
            apply=args.apply,
            confirm_project_id=args.confirm_project_id,
        )
    )


if __name__ == "__main__":
    main()
