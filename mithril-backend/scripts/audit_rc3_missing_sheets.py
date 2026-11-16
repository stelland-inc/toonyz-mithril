#!/usr/bin/env python
"""
Read-only baseline: which RC3 directions list something in `missing` that now has a sheet? (#1024, plan step 1)

No writes, no provider calls, no spend. Walks every RC3 run on the connected Firestore:

  projects/{p}/rc3Runs/{r}/directions/{d}                      `missing` {characters, locations, items}
  .../directions/{d}/storyboards/{s}  (+ /frames)              built on that direction

For each direction it asks `build_assets` (the real function, so no second definition of "has a
sheet") whether each `missing` entry now has an asset on the project's current prop and
background docs. Prints per run: flagged directions, the entries that now have a sheet, and the
storyboards and frames built on them. Also notes (spec §9) directions that carry a pinned sheet
whose only change is an extra background angle: not detectable here, so it lists backgrounds
with more than one drawn angle on flagged projects for a manual look.

Usage:
    python scripts/audit_rc3_missing_sheets.py --env-file sandbox/.env
    python scripts/audit_rc3_missing_sheets.py --env-file sandbox/.env --verbose
"""

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent.parent))


def appeared(direction: dict[str, Any], built: dict[str, Any]) -> list[str]:
    """Asset ids of `missing` entries that `build_assets` now produces an asset for."""
    have = {a["asset_id"] for a in built["assets"]}
    missing = direction.get("missing") or {}
    out: list[str] = []
    for key, prefix in (("characters", "CHAR:"), ("items", "ITEM:"), ("locations", "BG:")):
        for ref in missing.get(key) or []:
            if isinstance(ref, str) and (prefix + ref.strip()) in have:
                out.append(prefix + ref.strip())
    return out


async def audit(verbose: bool) -> None:
    from app.core import rc3_direction
    from app.services.firestore import get_db, get_rc3_run_service

    db = get_db()
    runs_service = get_rc3_run_service()
    sheet_cache: dict[str, tuple[list[dict], list[dict]]] = {}

    runs = directions = flagged = storyboards = frames_total = no_pin = empty_pin = 0
    multi_angle: set[str] = set()
    auto_dirs = auto_with_missing = auto_rerun = 0
    auto_missing_ids: set[str] = set()
    rerun_runs: set[str] = set()

    async for run_snap in db.collection_group("rc3Runs").stream():
        runs += 1
        run_ref = run_snap.reference
        project_id = run_ref.parent.parent.id
        if project_id not in sheet_cache:
            props = await runs_service.list_character_props(
                project_id
            ) + await runs_service.list_object_props(project_id)
            sheet_cache[project_id] = (props, await runs_service.list_backgrounds(project_id))
        props, backgrounds = sheet_cache[project_id]

        lines: list[str] = []
        run_dirs: list[dict[str, Any]] = []
        async for d_snap in run_ref.collection("directions").stream():
            directions += 1
            d = d_snap.to_dict() or {}
            run_dirs.append({"id": d_snap.id, **d})
            if (d.get("autoStart") or {}).get("trigger") == "script_approval":
                auto_dirs += 1
                m = d.get("missing") or {}
                if (m.get("characters") or []) or (m.get("locations") or []):
                    auto_with_missing += 1
                    key = f"{run_ref.path}/directions/{d_snap.id}"
                    auto_missing_ids.add(key)
            pin = d.get("sheetPin")
            if pin is None:
                no_pin += 1
            elif pin == {}:
                empty_pin += 1
            missing = d.get("missing") or {}
            items = [i for i in (missing.get("items") or []) if isinstance(i, str)]
            built = rc3_direction.build_assets(props, backgrounds, items)
            new = appeared(d, built)
            if not new:
                continue
            flagged += 1
            sb_count = frame_count = 0
            async for s_snap in d_snap.reference.collection("storyboards").stream():
                sb_count += 1
                frame_count += len([f async for f in s_snap.reference.collection("frames").stream()])
            storyboards += sb_count
            frames_total += frame_count
            pin_kind = "no pin" if pin is None else ("empty pin" if pin == {} else "pinned")
            lines.append(
                f"  {d_snap.id}  [{pin_kind}]  now has sheet: {', '.join(new)}  "
                f"storyboards {sb_count}, frames {frame_count}"
            )
            for bg in backgrounds:
                drawn = [
                    a
                    for a in bg.get("angles") or []
                    if isinstance(a, dict) and (a.get("imageRef") or "").strip()
                ]
                if len(drawn) > 1:
                    multi_angle.add(f"{project_id}/{bg.get('id')}")

        # Runs where a script_approval direction with missing chars/places was followed by a
        # later direction on the same scriptDigest (the forced re-run #1025 removes).
        for d in run_dirs:
            if f"{run_ref.path}/directions/{d['id']}" not in auto_missing_ids:
                continue
            created = d.get("createdAt")
            if any(
                o["id"] != d["id"]
                and o.get("scriptDigest") == d.get("scriptDigest")
                and created is not None
                and o.get("createdAt") is not None
                and o["createdAt"] > created
                for o in run_dirs
            ):
                auto_rerun += 1
                rerun_runs.add(run_ref.path)

        if lines or verbose:
            print(f"\n{run_ref.path}  ({len(lines)} flagged)")
            for line in lines:
                print(line)

    print(f"\nRC3 runs scanned: {runs}")
    print(f"directions: {directions} (no sheetPin {no_pin}, sheetPin {{}} {empty_pin})")
    print(f"directions flagged (a `missing` entry now has a sheet): {flagged}")
    print(f"  storyboards built on flagged directions: {storyboards}")
    print(f"  frames on those storyboards: {frames_total}")
    print("\nAuto-start (#1025 baseline):")
    print(f"  directions with autoStart.trigger == script_approval: {auto_dirs}")
    print(f"  ...of which missing.characters/locations non-empty: {auto_with_missing}")
    print(f"  ...of which a later direction exists on the same scriptDigest: {auto_rerun}")
    print(f"  runs with such a re-run: {len(rerun_runs)}")
    print(f"\nSpec §9 manual look: backgrounds with >1 drawn angle on projects with flagged directions: {len(multi_angle)}")
    for path in sorted(multi_angle):
        print(f"  {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 missing-sheet baseline (read-only).")
    parser.add_argument("--verbose", action="store_true", help="List runs with no flagged direction too")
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
