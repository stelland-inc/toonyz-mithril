#!/usr/bin/env python
"""
Backfill script: fill `directionAnalysis.videoPrompts` on existing storyboard clips (#987, child 3).

Direction Analysis now stores the text the trailer sends to the video provider in
`directionAnalysis.videoPrompts` (written by the handler through `assemble_video_prompts`).
Clips analysed before that have no such field, and the trailer fell back to a TS assembler
for them. This script assembles the missing ones with the same Python assembler so the TS
copy can be deleted.

Walks, per project, both clip locations:
  storyboard/data/parts/part_N/scenes/scene_M/clips/clip_K   (per-part, read by the frontend)
  storyboard/data/scenes/scene_M/clips/clip_K                (flat, backward compat)

Writes ONLY the nested field `directionAnalysis.videoPrompts` (no `videoPromptVersion`, no
`jobId`: those would claim a prompt version the clip was never run with, and the trailer reads
a missing version as unknown). Never touches the storyboard `videoPrompt*` fields, frame docs
or video jobs. Clips with no Direction Analysis, or one that already has all four variants
stored, are left alone, so a second run writes nothing.

Dry run by default: prints counts by format and writes nothing. Pass --apply to write.

Usage:
    python scripts/backfill_da_video_prompts.py                       # dry run, all projects
    python scripts/backfill_da_video_prompts.py --project-id <PID>    # dry run, one project
    python scripts/backfill_da_video_prompts.py --project-id <PID> --apply
"""

import argparse
import asyncio
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.video_prompt import VARIANTS, assemble_video_prompts


def missing_video_prompts(clip: dict) -> dict | None:
    """The `videoPrompts` to write for this clip, or None when it needs nothing."""
    da = clip.get("directionAnalysis")
    if not isinstance(da, dict) or not da:
        return None
    stored = da.get("videoPrompts")
    if isinstance(stored, dict) and all(isinstance(stored.get(v), str) for v in VARIANTS):
        return None
    return assemble_video_prompts(da)


async def _clip_docs(db, project_id: str):
    """Yield every clip doc snapshot under both storyboard paths."""
    data = db.collection("projects").document(project_id).collection("storyboard").document("data")
    scene_collections = [data.collection("scenes")]
    for part in await data.collection("parts").get():
        scene_collections.append(part.reference.collection("scenes"))
    for scenes in scene_collections:
        for scene in await scenes.get():
            for clip in await scene.reference.collection("clips").get():
                yield clip


async def backfill(db, project_id_filter: str | None, apply: bool) -> Counter:
    counts: Counter = Counter()
    for project in await db.collection("projects").get():
        if project_id_filter and project.id != project_id_filter:
            continue
        counts["projects"] += 1
        async for clip_doc in _clip_docs(db, project.id):
            clip = clip_doc.to_dict() or {}
            counts["clips"] += 1
            prompts = missing_video_prompts(clip)
            if prompts is None:
                counts["skipped_has_prompts_or_no_da"] += 1
                continue
            counts[f"missing_{prompts['format']}"] += 1
            if apply:
                await clip_doc.reference.update({"directionAnalysis.videoPrompts": prompts})
                counts["written"] += 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project-id", help="Only this project")
    parser.add_argument("--apply", action="store_true", help="Write (default is a dry run)")
    args = parser.parse_args()

    from app.services.firestore import get_db

    counts = asyncio.run(backfill(get_db(), args.project_id, args.apply))
    mode = "APPLY" if args.apply else "DRY RUN"
    print(f"[{mode}]")
    for key in sorted(counts):
        print(f"  {key}: {counts[key]}")
    missing = counts["missing_beat"] + counts["missing_legacy"]
    print(f"missing videoPrompts: {missing}" + ("" if args.apply else " (nothing written)"))


if __name__ == "__main__":
    main()
