#!/usr/bin/env python
"""
Backfill script: stamp `matchedLocationId` on existing background docs (#770 task 3, B5-d).

`matchedLocationId` was ~0% populated because the dominant BgSheet creation
path only ever had the numeric location id in scope — there was no slug to
write until the series-scoped registry (#769) existed as the number -> slug
inverse. This script walks every project's `bgSheet/settings/backgrounds`
collection and, for each doc, resolves its `locationNumber` against its
series' registry the same way the frontend's `resolveLocationSlug` does:
prefer a raw variant that already looks like a glossary id ("L_..."),
otherwise synthesize one from the normalized slug.

A number that predates the registry (or was never a slug — a purely-numeric
job with no glossary) has nothing to resolve against. Those docs are left
`matchedLocationId: null` and flagged `matchedLocationUnresolved: true` —
not guessed. Exception: a doc that already carries a `matchedLocationId` from
the analyze path keeps it untouched. The registry not knowing that number is
this backfill's gap, not evidence the stored id is wrong, and nulling it would
break the reuse lookup (`getBackgroundsByLocationId`).

Idempotent: resolution is a pure function of the doc's `locationNumber` and
its series' registry, so re-running recomputes the same answer and only
writes docs whose stored value actually differs (including newly-seeded
series resolving previously-unresolvable docs).

Two sources of truth, and the script measures them against each other before
writing anything (`--source`):

  registry  the series registry, seeded by `backfill_location_registry.py` from
            the series' NEWEST episode. Correct only if older episodes' glossary
            order matches it — pre-#769 numbering was per-project, so an
            inserted or removed location shifts every number after it.
  project   each project's own numbering, replayed from its glossary order. Exact
            for glossary-derived numbers, blind to storyboard-only split slugs.

Every run prints a divergence count. A `--source registry --apply` run ABORTS
without writing if the two ever disagree, because a wrong `matchedLocationId`
is worse than a null one — null is flagged, wrong is silent.

Run order matters: `backfill_location_registry.py` seeds the registry this
script resolves against, so run it first.

Dry-run by default — prints what it WOULD change. Pass --apply to write.

Usage:
    # Probe only: how far apart are the two numberings?
    python scripts/backfill_matched_location_id.py

    python scripts/backfill_matched_location_id.py --project-id <PID> --apply
    python scripts/backfill_matched_location_id.py --source project --apply
"""

import argparse
import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.services.firestore import (
    LocationRegistryService,
    get_db,
    get_location_registry_service,
)

_BG_NAME_NUMBER = re.compile(r"background\s+(\d+)", re.IGNORECASE)


def _location_number(bg: dict) -> str | None:
    """Mirrors `getBackgroundLocationNumber` (shared/backgroundResolution.ts)."""
    raw = bg.get("locationNumber")
    if raw:
        return str(raw)
    match = _BG_NAME_NUMBER.search(str(bg.get("name") or ""))
    return match.group(1) if match else None


def _resolve_slug(registry: dict | None, location_number: str | None) -> str | None:
    """Mirrors `resolveLocationSlug` (services/firestore/locationRegistry.ts)."""
    if not registry or not location_number:
        return None
    try:
        num = int(location_number)
    except ValueError:
        return None

    slugs: dict = registry.get("slugs") or {}
    slug = next((s for s, n in slugs.items() if n == num), None)
    if slug is None:
        return None

    raw_variants = (registry.get("rawVariants") or {}).get(slug) or []
    glossary_like = next((v for v in raw_variants if v.upper().startswith("L_")), None)
    return glossary_like or f"L_{slug}"


async def _project_number_to_slug(db, project_id: str) -> dict[int, str]:
    """Replay this project's *own* pre-#769 location numbering.

    Legacy numbering was `_normalize_background_ids`' `claim()` walking
    `detected_locations` — the project's LOCATION glossary variant ids, in
    glossary order — before touching any clip. Those ids are never purely
    numeric, so `claim` handed out 1, 2, 3... in that order with no conflict
    branch. Enumerating the same list reproduces the mapping exactly.

    What this cannot recover: keys that only ever appeared in the storyboard
    (split slugs like `L_CAFE__SPLIT1`), which claimed numbers after the
    glossary block. The stored storyboard has already had its backgroundIds
    rewritten to numbers, so the original slug is gone from the data. Those
    numbers simply miss here and their docs stay flagged — not guessed.
    """
    doc = await db.collection("projects").document(project_id).collection(
        "idConverter"
    ).document("data").get()
    if not doc.exists:
        return {}
    glossary = (doc.to_dict() or {}).get("glossary") or []
    ids: list[str] = []
    for entity in glossary:
        if entity.get("type") != "LOCATION":
            continue
        for variant in entity.get("variants") or []:
            variant_id = str(variant.get("id", "")).strip()
            if variant_id:
                ids.append(variant_id)
    return {index: raw for index, raw in enumerate(ids, start=1)}


def _project_slug(number_to_slug: dict[int, str], location_number: str | None) -> str | None:
    if not location_number:
        return None
    try:
        return number_to_slug.get(int(location_number))
    except ValueError:
        return None


def _same_slug(a: str | None, b: str | None) -> bool:
    """Compare two candidate ids by normalized key.

    The registry may hand back a synthesized `L_<NORMALIZED>` while the
    project's glossary holds the raw `L_Cafe_Interior`; those are the same
    location, so a raw string compare would report divergence that isn't real.
    """
    if a is None or b is None:
        return a is b
    return LocationRegistryService.normalize_key(a) == LocationRegistryService.normalize_key(b)


async def backfill(project_id_filter: str | None, apply: bool, source: str) -> None:
    db = get_db()
    registry_service = get_location_registry_service()

    projects_snapshot = await db.collection("projects").get()
    registry_cache: dict[str, dict | None] = {}

    resolved = 0
    unresolved = 0
    unchanged = 0
    no_series = 0
    kept_existing = 0

    # Divergence probe: registry answer vs. the project's own replayed numbering.
    # `agree` counts numbers both sources resolve identically; `differ` is the
    # dangerous bucket — a number the registry maps to a *different* room than
    # the project that burned it, i.e. a silent mis-stamp. `registry_only` /
    # `project_only` are one-sided resolutions, informational.
    agree = differ = registry_only = project_only = 0
    divergent_examples: list[str] = []
    pending_writes: list[tuple] = []

    for project_doc in projects_snapshot:
        project_id = project_doc.id
        if project_id_filter and project_id != project_id_filter:
            continue
        project_data = project_doc.to_dict() or {}
        series_id = project_data.get("seriesId")

        bg_docs = await db.collection("projects").document(project_id).collection(
            "bgSheet"
        ).document("settings").collection("backgrounds").get()
        if not bg_docs:
            continue

        registry = None
        if series_id:
            if series_id not in registry_cache:
                registry_cache[series_id] = await registry_service.get(series_id)
            registry = registry_cache[series_id]

        number_to_slug = await _project_number_to_slug(db, project_id)

        for bg_doc in bg_docs:
            bg = bg_doc.to_dict() or {}
            location_number = _location_number(bg)
            registry_slug = _resolve_slug(registry, location_number)
            project_slug = _project_slug(number_to_slug, location_number)

            if registry_slug is not None and project_slug is not None:
                if _same_slug(registry_slug, project_slug):
                    agree += 1
                else:
                    differ += 1
                    if len(divergent_examples) < 10:
                        divergent_examples.append(
                            f"    {project_id}/{bg_doc.id} (N={location_number}): "
                            f"registry={registry_slug!r} project={project_slug!r}"
                        )
            elif registry_slug is not None:
                registry_only += 1
            elif project_slug is not None:
                project_only += 1

            slug = project_slug if source == "project" else registry_slug

            existing_id = bg.get("matchedLocationId")

            if slug is not None:
                new_matched_id = slug
                new_unresolved = False
                resolved += 1
            elif existing_id:
                # The analyze path already matched this sheet to a glossary id.
                # The registry not knowing the number is our gap, not evidence
                # that id is wrong — never overwrite it with null.
                kept_existing += 1
                unchanged += 1
                continue
            else:
                new_matched_id = None
                new_unresolved = True
                unresolved += 1
                if not series_id:
                    no_series += 1

            if (
                bg.get("matchedLocationId") == new_matched_id
                and bool(bg.get("matchedLocationUnresolved")) == new_unresolved
            ):
                unchanged += 1
                continue

            action = f"matchedLocationId={new_matched_id!r}" if slug else "unresolved (flagged)"
            print(f"  [{'apply' if apply else 'dry-run'}] {project_id}/{bg_doc.id} (N={location_number}): {action}")

            # Staged, not written inline: the divergence verdict is only known
            # once every project has been scanned, and a mis-stamp is worse than
            # a null (null is flagged, wrong is silent). Nothing is written until
            # the whole corpus agrees.
            pending_writes.append(
                (
                    bg_doc.reference,
                    {
                        "matchedLocationId": new_matched_id,
                        "matchedLocationUnresolved": new_unresolved,
                    },
                )
            )

    print(
        f"\n{'Apply' if apply else 'Dry-run'} summary [source={source}]: "
        f"{resolved} resolved, {unresolved} unresolved ({no_series} with no series), "
        f"{unchanged} already correct ({kept_existing} kept an analyze-path id "
        f"the registry couldn't confirm)."
    )
    print(
        f"Divergence probe: {agree} agree, {differ} DIFFER, "
        f"{registry_only} registry-only, {project_only} project-only."
    )
    if divergent_examples:
        print("  first divergences:")
        for line in divergent_examples:
            print(line)

    if differ and source == "registry":
        print(
            "\nABORTED: the newest-episode registry maps at least one number to a "
            "different room than the project that burned it. Writing would silently "
            "mis-stamp those docs. Re-run with --source project to use each "
            "project's own replayed numbering."
        )
        return

    if not apply:
        if pending_writes:
            print(f"\n{len(pending_writes)} doc(s) would change. Re-run with --apply to write.")
        return

    for reference, update in pending_writes:
        await reference.set(update, merge=True)
    print(f"\nWrote {len(pending_writes)} doc(s).")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stamp matchedLocationId on existing background docs from the location registry."
    )
    parser.add_argument(
        "--project-id", default=None, help="Limit to a single project (default: all)"
    )
    parser.add_argument(
        "--apply", action="store_true", help="Actually write the docs (default: dry-run)"
    )
    parser.add_argument(
        "--source",
        choices=("registry", "project"),
        default="registry",
        help=(
            "Which numbering to resolve against: the series registry seeded from the "
            "newest episode (default), or each project's own replayed glossary order. "
            "A registry-sourced run aborts without writing if the two ever disagree."
        ),
    )

    args = parser.parse_args()
    asyncio.run(
        backfill(project_id_filter=args.project_id, apply=args.apply, source=args.source)
    )


if __name__ == "__main__":
    main()
