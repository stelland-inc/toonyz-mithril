#!/usr/bin/env python
"""
Backfill script: seed the series-scoped location registry from existing work (#770 task 1).

Before #769, a storyboard job's backgroundId location numbers were derived per
job from that job's own IdConverter glossary order — never persisted. This
script makes the registry retroactive: for each series, it picks the newest
episode (the project with the highest episodeNumber), reads that project's
glossary and storyboard the same way the old per-job numbering did, and seeds
`series/{seriesId}/locationRegistry/map` so future storyboard jobs continue
numbering from where existing background docs already point — instead of
colliding with them.

Idempotent by construction: `LocationRegistryService.seed_legacy` refuses to
write over a registry doc that already exists (a series a storyboard job has
run against since #769 owns its own state), so re-running this script is a
no-op for every series it already seeded.

Dry-run by default — prints what it WOULD seed. Pass --apply to write.

Usage:
    # Preview every series with no registry yet
    python scripts/backfill_location_registry.py

    # Limit to one series and apply
    python scripts/backfill_location_registry.py --series-id <SERIES_ID> --apply
"""

import argparse
import asyncio
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.services.firestore import LocationRegistryService, get_db, get_location_registry_service

_BG_ID_PREFIX = re.compile(r"^(\d+)")
_BG_NAME_NUMBER = re.compile(r"background\s+(\d+)", re.IGNORECASE)


def _episode_sort_key(project: dict) -> tuple:
    episode_number = project.get("episodeNumber")
    has_episode = isinstance(episode_number, (int, float))
    updated_at = project.get("updatedAt")
    updated_ts = getattr(updated_at, "timestamp", lambda: 0)() if updated_at else 0
    # Prefer an explicit episode number; fall back to most-recently-updated.
    return (1 if has_episode else 0, episode_number if has_episode else 0, updated_ts)


async def _newest_episode_project(projects: list[dict]) -> dict:
    return max(projects, key=_episode_sort_key)


async def _glossary_location_ids(db, project_id: str) -> list[str]:
    """Same ordered read as `loadDetectedLocations` (frontend idConverter.ts):
    LOCATION entities, flattened to their variant ids, in glossary order."""
    doc = await db.collection("projects").document(project_id).collection(
        "idConverter"
    ).document("data").get()
    if not doc.exists:
        return []
    glossary = (doc.to_dict() or {}).get("glossary") or []
    ids: list[str] = []
    for entity in glossary:
        if entity.get("type") != "LOCATION":
            continue
        for variant in entity.get("variants") or []:
            variant_id = str(variant.get("id", "")).strip()
            if variant_id:
                ids.append(variant_id)
    return ids


async def _max_location_number(db, project_id: str) -> int:
    """Highest numeric location prefix used in the project's storyboard result,
    falling back to bgSheet background docs (locationNumber, then a parsed
    "Background N" name) when the storyboard doc is missing or stale."""
    max_number = 0

    storyboard_doc = await db.collection("projects").document(project_id).collection(
        "storyboard"
    ).document("data").get()
    if storyboard_doc.exists:
        data = storyboard_doc.to_dict() or {}
        for scene in data.get("scenes", []) or []:
            for clip in scene.get("clips", []) or []:
                for field in (
                    "backgroundId", "backgroundIdA", "backgroundIdB",
                    "backgroundIdC", "backgroundIdD",
                ):
                    match = _BG_ID_PREFIX.match(str(clip.get(field) or ""))
                    if match:
                        max_number = max(max_number, int(match.group(1)))

    bg_docs = await db.collection("projects").document(project_id).collection(
        "bgSheet"
    ).document("settings").collection("backgrounds").get()
    for bg_doc in bg_docs:
        bg = bg_doc.to_dict() or {}
        raw = bg.get("locationNumber")
        if raw is None:
            match = _BG_NAME_NUMBER.search(str(bg.get("name") or ""))
            raw = match.group(1) if match else None
        if raw is not None:
            try:
                max_number = max(max_number, int(raw))
            except (TypeError, ValueError):
                pass

    return max_number


async def backfill(series_id_filter: str | None, apply: bool) -> None:
    db = get_db()
    registry_service = get_location_registry_service()

    projects_snapshot = await db.collection("projects").get()
    by_series: dict[str, list[dict]] = defaultdict(list)
    for doc in projects_snapshot:
        data = doc.to_dict() or {}
        series_id = data.get("seriesId")
        if not series_id:
            continue
        if series_id_filter and series_id != series_id_filter:
            continue
        data["_id"] = doc.id
        by_series[series_id].append(data)

    if not by_series:
        print("No series with projects found matching the criteria.")
        return

    print(f"Found {len(by_series)} series to check.\n")

    seeded = 0
    skipped_existing = 0
    skipped_empty = 0

    for series_id, projects in sorted(by_series.items()):
        existing = await registry_service.get(series_id)
        if existing is not None:
            print(f"  [skip] {series_id}: registry already seeded (nextNumber={existing.get('nextNumber')})")
            skipped_existing += 1
            continue

        newest = await _newest_episode_project(projects)
        newest_id = newest["_id"]

        glossary_ids = await _glossary_location_ids(db, newest_id)
        max_used = await _max_location_number(db, newest_id)

        _, update = LocationRegistryService._apply(None, glossary_ids)
        seed_data = update or {"slugs": {}, "aliases": {}, "rawVariants": {}, "nextNumber": 1}
        seed_data["nextNumber"] = max(seed_data.get("nextNumber", 1), max_used + 1)

        if not seed_data["slugs"] and max_used == 0:
            print(f"  [flag] {series_id}: newest episode {newest_id} has no glossary and no numbered backgrounds — nothing to seed")
            skipped_empty += 1
            continue

        print(
            f"  [seed] {series_id}: from episode {newest.get('episodeNumber', '?')} "
            f"(project {newest_id}) — {len(seed_data['slugs'])} slug(s), nextNumber={seed_data['nextNumber']}"
        )

        if apply:
            await registry_service.seed_legacy(series_id, seed_data)
        seeded += 1

    print(
        f"\n{'Applied' if apply else 'Dry-run'}: "
        f"{seeded} series seeded, {skipped_existing} already had a registry, "
        f"{skipped_empty} had nothing to seed."
    )
    if not apply and seeded:
        print("Re-run with --apply to write.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed the location registry from existing series' newest episode."
    )
    parser.add_argument(
        "--series-id", default=None, help="Limit to a single series (default: all)"
    )
    parser.add_argument(
        "--apply", action="store_true", help="Actually write the registry (default: dry-run)"
    )

    args = parser.parse_args()
    asyncio.run(backfill(series_id_filter=args.series_id, apply=args.apply))


if __name__ == "__main__":
    main()
