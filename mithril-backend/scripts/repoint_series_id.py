#!/usr/bin/env python
"""
Repoint every project carrying one `seriesId` onto another.

A series acquires a duplicate id when episodes are created against a
hand-typed `seriesId` that differs in case or punctuation ("THISLIFE" vs
"this-life"). Firestore treats them as two series, so everything keyed by
`seriesId` forks: `characterMasters/{seriesId}/characters`,
`seriesVideoGuides/{seriesId}`, and — since #769 —
`series/{seriesId}/locationRegistry/map`.

The registry fork is the one that bites permanently. Location numbers are
allocated per registry and never reassigned, so once two registries exist for
one series, the same room holds a different number depending on which id its
episode happened to carry. Run this BEFORE `backfill_location_registry.py`,
which seeds one registry per distinct `seriesId` it finds.

Only the `projects/{id}.seriesId` field is written. Nothing under the source
id is moved: this is deliberate. If the source id owns character masters or a
video guide, repointing its projects would orphan them, so the script refuses
to run in that case and tells you to merge those first.

Idempotent: projects already on the target are not counted or written.

Dry-run by default — prints what it WOULD change. Pass --apply to write.

Usage:
    # Preview
    python scripts/repoint_series_id.py --from THISLIFE --to this-life

    # Write
    python scripts/repoint_series_id.py --from THISLIFE --to this-life --apply
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# The house scripts print unicode separators; Windows consoles default to
# cp1252 and die mid-run on them. Force utf-8 rather than depending on the
# caller exporting PYTHONIOENCODING.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from google.cloud.firestore_v1.base_query import FieldFilter

from app.services.firestore import get_db


async def _projects_for_series(db, series_id: str) -> list[tuple[str, dict]]:
    query = db.collection("projects").where(filter=FieldFilter("seriesId", "==", series_id))
    return [(doc.id, doc.to_dict() or {}) async for doc in query.stream()]


async def _owned_artifacts(db, series_id: str) -> list[str]:
    """Series-scoped data that lives under `series_id` and would be orphaned by a
    repoint. Returns human-readable descriptions; empty means safe to repoint."""
    owned: list[str] = []

    characters = [
        doc.id
        async for doc in db.collection("characterMasters")
        .document(series_id)
        .collection("characters")
        .stream()
    ]
    if characters:
        owned.append(f"characterMasters/{series_id}/characters ({len(characters)} doc(s))")

    guide = await db.collection("seriesVideoGuides").document(series_id).get()
    if guide.exists:
        owned.append(f"seriesVideoGuides/{series_id}")

    registry = (
        await db.collection("series")
        .document(series_id)
        .collection("locationRegistry")
        .document("map")
        .get()
    )
    if registry.exists:
        owned.append(f"series/{series_id}/locationRegistry/map")

    return owned


async def repoint(from_series: str, to_series: str, apply: bool) -> int:
    db = get_db()

    if from_series == to_series:
        print("Source and target are the same id — nothing to do.")
        return 0

    source_projects = await _projects_for_series(db, from_series)
    target_projects = await _projects_for_series(db, to_series)

    print(f"Source '{from_series}': {len(source_projects)} project(s)")
    print(f"Target '{to_series}': {len(target_projects)} project(s)")

    if not source_projects:
        print("\nNothing to repoint (already merged, or the source id has no projects).")
        return 0

    # Refuse rather than orphan. Merging character masters or a video guide is a
    # different migration with its own merge semantics — not this script's job.
    orphaned = await _owned_artifacts(db, from_series)
    if orphaned:
        print(f"\nABORT: '{from_series}' owns series-scoped data that a repoint would orphan:")
        for item in orphaned:
            print(f"  - {item}")
        print(
            "\nMerge (or delete) those under "
            f"'{to_series}' first, then re-run. Only the projects' seriesId field "
            "is safe for this script to move."
        )
        return 1

    print()
    for project_id, data in source_projects:
        name = data.get("name") or data.get("title") or "(unnamed)"
        episode = data.get("episodeNumber")
        print(
            f"  [repoint] {project_id} | ep={episode} | {name} "
            f"— seriesId '{from_series}' -> '{to_series}'"
        )

    if not apply:
        print(f"\nDry-run: {len(source_projects)} project(s) would be repointed.")
        print("Re-run with --apply to write.")
        return 0

    for project_id, _ in source_projects:
        await db.collection("projects").document(project_id).update({"seriesId": to_series})

    print(f"\nApplied: {len(source_projects)} project(s) repointed to '{to_series}'.")
    print("Next: python scripts/backfill_location_registry.py   (dry-run first)")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Repoint projects from one seriesId onto another (pre-#769-backfill cleanup)."
    )
    parser.add_argument("--from", dest="from_series", required=True, help="seriesId to merge away")
    parser.add_argument("--to", dest="to_series", required=True, help="canonical seriesId to keep")
    parser.add_argument("--apply", action="store_true", help="write (default is dry-run)")
    args = parser.parse_args()

    sys.exit(asyncio.run(repoint(args.from_series, args.to_series, args.apply)))


if __name__ == "__main__":
    main()
