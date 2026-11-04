#!/usr/bin/env python
"""
Read-only dry run for RC3 clip image binding (#1005). No writes, no provider calls, no spend.

For every `ready` video plan in Firestore, build each shot's clip request exactly as the clip
handler does, bind it with `rc3_binding`, and check:

  1. No `CHAR:` / `ITEM:` / `BG:` tag is left in the sent text.
  2. Each roster number maps to the image at that position in the payload
     (`ordered_references`, the function the Seedance provider uses).
  3. How many sheets would be named generically ("a character sheet") because no readable
     name exists. A high count means the roster binds nothing for those sheets.

Also lists every tag removed from a prompt, so the removals can be reviewed by eye.

The paid render arm of the original probe was waived (see intent/1005 plan.md).

Usage:
    python scripts/probe_rc3_image_binding.py --env-file sandbox/.env
    python scripts/probe_rc3_image_binding.py --env-file sandbox/.env --verbose
"""

import argparse
import asyncio
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

RAW_TAG = re.compile(r"(CHAR|ITEM|BG):")


async def run(verbose: bool) -> int:
    from app.core import rc3_binding, rc3_video
    from app.core.reference_binding import ordered_references
    from app.services.firestore import (
        get_db,
        get_id_converter_service,
        get_rc3_run_service,
    )

    db = get_db()
    runs = get_rc3_run_service()
    converter = get_id_converter_service()
    glossaries: dict[str, object] = {}

    stats: Counter = Counter()
    removals: list[tuple[str, str, str]] = []
    problems: list[str] = []

    async for plan_snapshot in db.collection_group("videoPlans").stream():
        plan_doc = plan_snapshot.to_dict() or {}
        if plan_doc.get("status") != "ready" or not plan_doc.get("plan"):
            continue
        # projects/{p}/rc3Runs/{r}/directions/{d}/storyboards/{s}/videoPlans/{plan}
        parts = plan_snapshot.reference.path.split("/")
        project_id, run_id, direction_id, storyboard_id, plan_id = (
            parts[1], parts[3], parts[5], parts[7], parts[9],
        )
        direction = await runs.get_direction(project_id, run_id, direction_id) or {}
        run_doc = await runs.get_run(project_id, run_id) or {}
        if project_id not in glossaries:
            try:
                doc = await converter.get_data(project_id)
                glossaries[project_id] = (doc or {}).get("glossary")
            except Exception:
                glossaries[project_id] = None
        glossary = glossaries[project_id]
        stats["plans"] += 1

        replies = {
            j["job_id"]: j.get("provider_prompt") or ""
            for j in (plan_doc.get("generation") or {}).get("jobs") or []
        }
        for plan_job in plan_doc["plan"]["jobs"]:
            shot_id = plan_job["shot_ids"][0]
            frame = {"imageKey": "k", "imageUrl": f"https://frame/{shot_id}"}
            request = rc3_video.clip_request(
                plan_job, frame, direction.get("assetSources") or {}, replies.get(plan_job["job_id"], "")
            )
            asset_ids = [r["assetId"] for r in request["references"]]
            names = rc3_binding.asset_names(
                asset_ids, direction.get("assetSources") or {}, glossary, run_doc.get("storyPack")
            )
            bound = rc3_binding.bind_clip_prompt(request["providerPrompt"], request, names)
            label = f"{project_id}/{run_id[:8]}/{plan_id[:8]}/{shot_id}"
            stats["jobs"] += 1

            if RAW_TAG.search(bound["sent_prompt"]):
                stats["raw_tags_left"] += 1
                problems.append(f"{label}: raw tag left in sent text")

            payload = ordered_references(
                frame["imageUrl"], None,
                [r["imageRef"] for r in request["references"]],
                [r["assetId"] for r in request["references"]],
            )
            roster = bound["roster"]
            if [r["n"] for r in roster] != list(range(1, len(payload) + 1)) or [
                r["assetId"] for r in roster
            ] != [p.id for p in payload]:
                stats["number_mismatches"] += 1
                problems.append(f"{label}: roster does not match payload order")

            for entry in roster:
                if entry["role"] == "sheet":
                    stats["sheets"] += 1
                    if not entry["name"]:
                        stats["generic_names"] += 1
                        stats[f"generic_{entry['kind']}"] += 1
                        if verbose:
                            print(f"  generic name: {label} {entry['assetId']}")
            for tag in bound["unbound_tags"]:
                stats["removed_tags"] += 1
                removals.append((label, tag, request["providerPrompt"]))
            if request["skipped"]:
                stats["jobs_with_skipped_sheet"] += 1

    print(f"plans (ready): {stats['plans']}   jobs: {stats['jobs']}")
    print(f"raw tags left in sent text: {stats['raw_tags_left']}")
    print(f"roster/payload number mismatches: {stats['number_mismatches']}")
    print(
        f"sheets: {stats['sheets']}   generic-name fallbacks: {stats['generic_names']} "
        f"(character {stats['generic_character']}, item {stats['generic_item']}, "
        f"background {stats['generic_background']})"
    )
    print(f"jobs with a sheet skipped (no image): {stats['jobs_with_skipped_sheet']}")
    print(f"tags removed (unsent or unknown): {stats['removed_tags']}")
    for label, tag, prompt in removals:
        at = prompt.find(tag)
        print(f"  removed {tag} in {label}: ...{prompt[max(0, at - 40): at + len(tag) + 40]!r}...")
    for problem in problems:
        print(f"PROBLEM {problem}")
    return 1 if problems else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="RC3 image binding dry run (read-only).")
    parser.add_argument("--env-file", default=None, help="Firestore settings dotenv, e.g. sandbox/.env")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(asyncio.run(run(args.verbose)))


if __name__ == "__main__":
    main()
