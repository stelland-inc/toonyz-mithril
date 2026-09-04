"""Does any series actually carry character canon, and what text does it resolve to?

Two jobs in one script:

1. **#827 Step 0** -- the blocking precheck. No character master workbook is in the
   repo and `scripts/character-master-import.ts` is a manual one-off, so master data
   exists only wherever someone ran it. If nothing is populated, #827 has nothing to
   score and closes as blocked on data (a valid outcome, not a failure) -- and a canon
   demo would be showing empty collections.

2. **A live check of the #828 loader** -- resolves `master + override` against real
   Firestore documents and prints the exact text `load_character_canon` produces. The
   unit tests prove the shape against fakes; this proves it against the real store.

Read-only. Writes nothing, and never enables the feature gate anywhere but in this
process's own settings object.

    # Step 0: what series have canon at all?
    python mithril-backend/scripts/inspect_character_canon.py

    # Resolve one series (add --project-id to layer episode overrides in)
    python mithril-backend/scripts/inspect_character_canon.py \
        --series-id this-life --project-id episode-001

Needs the same Firebase credentials the worker uses (FIREBASE_PROJECT_ID +
FIREBASE_SERVICE_ACCOUNT_JSON, or application default credentials).
"""

import argparse
import asyncio
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

# Canon is authored in Korean, and a Windows console defaults to cp1252 -- printing
# a character name would raise UnicodeEncodeError and kill the run mid-output. Force
# UTF-8 on the way out. Best-effort: some streams (a pipe under older Pythons) have
# no reconfigure, and a crash here would defeat the purpose.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass

from app.services.firestore import get_db  # noqa: E402
from app.workers.handlers import character_canon  # noqa: E402
from app.workers.handlers.character_canon import load_character_canon  # noqa: E402


async def _list_series() -> list[tuple[str, int, int]]:
    """(series_id, character_count, characters_with_fixed_attributes) per series.

    The third number is the one that matters for #827: a master row with no
    `fixedAttributes` carries nothing to contradict, so a series can look
    populated and still be unscorable.
    """
    db = get_db()
    rows: list[tuple[str, int, int]] = []

    # Series documents can be "empty" (no fields, only a subcollection), which
    # `.get()` on the parent collection may not return. list_documents surfaces
    # them either way.
    # AsyncCollectionReference.list_documents() is an async generator, not an iterable.
    async for series_ref in db.collection("characterMasters").list_documents():
        series_id = series_ref.id
        characters = await series_ref.collection("characters").get()
        with_attrs = 0
        for doc in characters:
            data = doc.to_dict() or {}
            attributes = data.get("fixedAttributes") or data.get("fixed_attributes") or []
            if isinstance(attributes, list) and attributes:
                with_attrs += 1
        rows.append((series_id, len(characters), with_attrs))

    return rows


async def _override_projects(series_id: str) -> dict[str, int]:
    """{project_id: how many characters carry an override for it}.

    Needed because the caller has no other way to learn which project id to pass:
    overrides are keyed by project (episode), and passing one that has none
    silently yields master-only canon that looks like a working merge.
    """
    db = get_db()
    characters = await db.collection("characterMasters").document(series_id).collection("characters").get()
    projects: dict[str, int] = {}
    for doc in characters:
        overrides = (
            db.collection("characterMasters")
            .document(series_id)
            .collection("characters")
            .document(doc.id)
            .collection("episodeOverrides")
        )
        async for override_ref in overrides.list_documents():
            projects[override_ref.id] = projects.get(override_ref.id, 0) + 1
    return projects


async def _count_overrides(series_id: str, project_id: str) -> int:
    db = get_db()
    characters = await db.collection("characterMasters").document(series_id).collection("characters").get()
    found = 0
    for doc in characters:
        snapshot = (
            await db.collection("characterMasters")
            .document(series_id)
            .collection("characters")
            .document(doc.id)
            .collection("episodeOverrides")
            .document(project_id)
            .get()
        )
        if snapshot.exists:
            found += 1
    return found


def _verdict(rows: list[tuple[str, int, int]]) -> str:
    if not rows:
        return (
            "NO DATA -- no series carries character masters.\n"
            "  #827 closes as blocked on data. Nothing to demo; the canon store is\n"
            "  designed and loadable but has never been populated.\n"
            "  Next step is guides/character-master-seeding.md, not engineering."
        )
    best = max(rows, key=lambda r: r[2])
    if best[2] < 5:
        return (
            f"THIN -- best series '{best[0]}' has {best[2]} character(s) with fixed attributes.\n"
            "  A violation rate over this few characters means nothing. #827 should\n"
            "  report 'insufficient data' rather than a low rate."
        )
    return (
        f"SCORABLE -- '{best[0]}' has {best[2]} characters with fixed attributes.\n"
        f"  #827's Step 0 passes. Re-run with --series-id {best[0]} to see resolved canon."
    )


def _parse_args() -> argparse.Namespace:
    """Parsed outside the event loop: argparse exits via SystemExit for --help and
    for a bad flag, and inside asyncio.run that surfaces as a traceback.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series-id", help="resolve this series instead of listing all")
    parser.add_argument(
        "--project-id",
        default="",
        help="project (episode) whose overrides to layer in; omit for master-only",
    )
    parser.add_argument("--limit", type=int, default=5, help="characters to print (default 5)")
    return parser.parse_args()


async def main(args: argparse.Namespace) -> int:
    if not args.series_id:
        rows = await _list_series()
        print(f"characterMasters -- {len(rows)} series\n")
        if rows:
            print(f"  {'series_id':<32} {'characters':>10} {'with attrs':>11}")
            for series_id, total, with_attrs in sorted(rows, key=lambda r: -r[2]):
                print(f"  {series_id:<32} {total:>10} {with_attrs:>11}")
            print()
        print(_verdict(rows))

        # Overrides are the time axis -- without them a series can only prove the
        # store, not "state at episode N". Report where they are so the caller
        # knows which project id resolves a real merge.
        for series_id, _total, with_attrs in rows:
            if not with_attrs:
                continue
            projects = await _override_projects(series_id)
            if projects:
                listed = ", ".join(f"{pid} ({n} chars)" for pid, n in sorted(projects.items()))
                print(f"\n  '{series_id}' episode overrides: {listed}")
            else:
                print(
                    f"\n  '{series_id}' has NO episode overrides."
                    " Master-only: the time axis is unexercised."
                )
        return 0

    # The gate is OFF by default and this is a read-only inspection, so force it
    # on for this process only. Nothing is written and no deployed config changes.
    character_canon.settings.character_canon_enabled = True

    canon = await load_character_canon(args.series_id, args.project_id, "[INSPECT]")
    if canon is None:
        print(
            f"load_character_canon returned None for series '{args.series_id}'.\n"
            "That is the fail-open path: no masters, or the read failed. Run without\n"
            "--series-id to see which series carry data."
        )
        return 1

    characters = canon["characters"]
    override_count = await _count_overrides(args.series_id, args.project_id) if args.project_id else 0

    print(f"series:    {canon['seriesId']}")
    print(f"project:   {args.project_id or '(none -- master-only resolution)'}")
    print(f"characters: {len(characters)}")
    print(f"overrides:  {override_count} character(s) carry an override for this project")
    if args.project_id and override_count == 0:
        print(
            "\n  NOTE: no episode overrides for this project id. What prints below is\n"
            "  master-only -- the merge half is untested against real data. Confirm the\n"
            "  project id is one that actually has overrides before reading this as\n"
            "  proof the merge works."
        )
    print("\n" + "=" * 72)

    for entry in list(characters.values())[: args.limit]:
        print(f"\n--- {entry['characterId']} / {entry['characterName']} ---")
        print(entry["prompt"] or "(empty -- master row carries no resolvable fields)")

    if len(characters) > args.limit:
        print(f"\n... {len(characters) - args.limit} more (raise --limit)")

    print("\n" + "=" * 72)
    print(
        "This is the exact text load_character_canon hands to a caller. #829 injects\n"
        "it into the Stage 05 prompt; today nothing reads it."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(_parse_args())))
