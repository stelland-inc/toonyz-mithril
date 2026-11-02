#!/usr/bin/env python
"""
Read-only check for plan step 14 (#971): did the hard-scene tagger give every clip a state?

For each project, reads the per-part storyboard clips (flat path when there are no parts) and
compares each clip's effective-text hashes (`effective_texts`) with `directionAnalysis.hardScene.byText`.
Writes nothing. Prints counts and clip positions only, never prompt text or quotes.

Per distinct effective text (the unit probe M1 used):
  assessed   entry with status "assessed", by level
  withheld   entry with status "withheld", by reason
  missing    no entry for that hash (tagger did not run, failed, or the text changed since)
A clip "shows a state" when every one of its texts has an entry. The withheld rate is
withheld / (assessed + withheld) over the texts that have an entry, to compare with the M1 range.

Usage:
    python scripts/check_hard_scene_projects.py --env-file sandbox/.env \
        --project-id e8KqgH3Xj9nLffCjVEw1 --project-id 4YAoUFG5M1rfoUe7hMJN --project-id iAVlsvXA33Z9yCk88m5H
"""

import argparse
import asyncio
import sys
from collections import Counter
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

# Probe M1, non-NSFW, sandbox, 2026-10-27 (plan "Probe results").
M1_RANGE = {"gemini-2.5-flash": 22.1, "gemini-2.5-pro": 13.5}


async def _fetch_part_indexes(db, project_id: str) -> list[int]:
    parts_ref = (
        db.collection("projects").document(project_id)
        .collection("storyboard").document("data").collection("parts")
    )
    indexes = []
    for doc in await parts_ref.get():
        suffix = doc.id.removeprefix("part_")
        if suffix.isdigit():
            indexes.append(int(suffix))
    return sorted(indexes)


async def _fetch_clips(project_id: str) -> list[tuple[int | None, dict]]:
    from app.services.firestore import StoryboardService

    storyboard = StoryboardService()
    clips: list[tuple[int | None, dict]] = []
    parts = await _fetch_part_indexes(storyboard.db, project_id)
    for part_index in parts:
        clips += [(part_index, c) for c in await storyboard.get_all_clips(project_id, part_index)]
    if not clips:
        clips = [(None, c) for c in await storyboard.get_all_clips(project_id)]
    return clips


def _check_project(project_id: str, clips: list[tuple[int | None, dict]]) -> dict:
    from app.core.hard_scene import effective_texts

    texts = Counter()
    levels = Counter()
    reasons = Counter()
    models = Counter()
    clips_total = clips_with_da = clips_ok = 0
    missing_clips: list[str] = []
    no_da_clips: list[str] = []

    for part_index, clip in clips:
        clips_total += 1
        where = f"part {part_index} scene {clip.get('__scene_index')} clip {clip.get('__clip_index')}"
        da = clip.get("directionAnalysis")
        if not isinstance(da, dict) or not da:
            no_da_clips.append(where)
            continue
        clips_with_da += 1
        hashes = effective_texts(da)
        if not hashes:
            no_da_clips.append(where)
            continue
        hard_scene = da.get("hardScene") if isinstance(da.get("hardScene"), dict) else {}
        by_text = hard_scene.get("byText") or {}
        if hard_scene.get("model"):
            models[hard_scene["model"]] += 1
        clip_ok = True
        for h in hashes:
            entry = by_text.get(h)
            if not isinstance(entry, dict):
                texts["missing"] += 1
                clip_ok = False
            elif entry.get("status") == "assessed":
                texts["assessed"] += 1
                levels[entry.get("level")] += 1
            else:
                texts["withheld"] += 1
                reasons[entry.get("withheldReason") or "unknown"] += 1
        if clip_ok:
            clips_ok += 1
        else:
            missing_clips.append(where)

    return {
        "project_id": project_id, "clips": clips_total, "clips_with_da": clips_with_da,
        "clips_ok": clips_ok, "texts": texts, "levels": levels, "reasons": reasons, "models": models,
        "missing_clips": missing_clips, "no_da_clips": no_da_clips,
    }


def _rate(withheld: int, entered: int) -> str:
    return f"{100 * withheld / entered:.1f}%" if entered else "n/a"


def _print_project(r: dict) -> None:
    t = r["texts"]
    entered = t["assessed"] + t["withheld"]
    print(f"\n== {r['project_id']}")
    print(f"clips: {r['clips']} total, {r['clips_with_da']} with Direction Analysis, "
          f"{r['clips_ok']} with a state on every text")
    print(f"texts: assessed {t['assessed']}, withheld {t['withheld']}, missing {t['missing']}; "
          f"withheld rate {_rate(t['withheld'], entered)}")
    print(f"levels (assessed texts): {dict(sorted(r['levels'].items(), key=lambda kv: str(kv[0])))}")
    print(f"withheld reasons: {dict(r['reasons'])}")
    print(f"tagger models: {dict(r['models'])}")
    if r["no_da_clips"]:
        print(f"clips without Direction Analysis ({len(r['no_da_clips'])}): {r['no_da_clips'][:10]}")
    if r["missing_clips"]:
        print(f"clips missing a state ({len(r['missing_clips'])}): {r['missing_clips'][:10]}")


async def check(project_ids: list[str]) -> bool:
    results = []
    for project_id in project_ids:
        results.append(_check_project(project_id, await _fetch_clips(project_id)))
    for r in results:
        _print_project(r)

    total = Counter()
    models = Counter()
    for r in results:
        total.update(r["texts"])
        models.update(r["models"])
    entered = total["assessed"] + total["withheld"]
    clips_with_da = sum(r["clips_with_da"] for r in results)
    clips_ok = sum(r["clips_ok"] for r in results)
    print("\n== all projects")
    print(f"clips with DA: {clips_with_da}, with a state on every text: {clips_ok}")
    print(f"texts: assessed {total['assessed']}, withheld {total['withheld']}, missing {total['missing']}; "
          f"withheld rate {_rate(total['withheld'], entered)}")
    for model in models:
        ref = M1_RANGE.get(model)
        if ref is not None:
            print(f"probe M1 for {model}: {ref}% (non-NSFW)")
    if not models:
        print("no hardScene docs found: gate OFF, DA not re-run, or tagging failed")

    every_clip_ok = clips_with_da > 0 and clips_ok == clips_with_da
    print(f"\nEvery clip shows a state: {'YES' if every_clip_ok else 'NO'}")
    return every_clip_ok


def main() -> None:
    parser = argparse.ArgumentParser(description="Check hard-scene tags on projects (read-only, #971 step 14).")
    parser.add_argument("--project-id", action="append", required=True, dest="project_ids",
                        help="Project to check; repeat for several")
    parser.add_argument("--env-file", default=None,
                        help="Read Firestore settings from this dotenv instead of .env (e.g. sandbox/.env)")
    args = parser.parse_args()

    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached, and process env
        # outranks the `.env` file pydantic-settings reads, so these values win.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(check(args.project_ids))


if __name__ == "__main__":
    main()
