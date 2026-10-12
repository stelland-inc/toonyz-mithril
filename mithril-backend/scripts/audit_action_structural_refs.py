#!/usr/bin/env python
"""
Read-only audit: how often does Story Adaptation clip `action` point at another part of
the video instead of describing what is on screen? (#927, epic #925)

Re-runs `app.core.action_lint` over every persisted stage 35 part, so it measures old
parts (written before the lint existed) the same way as new ones. It does not read the
stored `actionLint` field; it recomputes.

Parts are found with a `parts` collection-group query filtered to `/storyAdaptation/`.
Do not stream `projects` instead: a project whose parent doc was never written is a
phantom and is skipped by a collection stream (the first #925 scan missed a third of
prod parts that way).

Prints the rate overall, by direction pattern, and by ISO week, plus callback counts
(#926) per week so a fall in leaks can be read against whether the bookend intent moved
into `callback` or simply disappeared.

Writes nothing to Firestore.

Usage:
    python scripts/audit_action_structural_refs.py
    python scripts/audit_action_structural_refs.py --since 2026-10-12 --samples 20
    python scripts/audit_action_structural_refs.py --project-id <PID>
"""

import argparse
import asyncio
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.action_lint import find_structural_reference  # noqa: E402
from app.services.firestore import get_job_queue_service  # noqa: E402


def _part_time(doc: dict) -> datetime | None:
    value = doc.get("updatedAt") or doc.get("createdAt")
    return value if isinstance(value, datetime) else None


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({n / d * 100:.2f}%)" if d else "0/0"


async def main(args: argparse.Namespace) -> None:
    db = get_job_queue_service().db
    since = (
        datetime.fromisoformat(args.since).replace(tzinfo=timezone.utc) if args.since else None
    )

    parts = clips = flagged = callbacks = 0
    by_pattern: dict[str, Counter] = defaultdict(Counter)
    by_week: dict[str, Counter] = defaultdict(Counter)
    projects: set[str] = set()
    samples: list[dict] = []

    async for part in db.collection_group("parts").stream():
        path = part.reference.path
        if "/storyAdaptation/" not in path:
            continue
        project_id = path.split("/")[1]
        if args.project_id and project_id != args.project_id:
            continue
        doc = part.to_dict() or {}
        when = _part_time(doc)
        if since and (when is None or when < since):
            continue

        parts += 1
        projects.add(project_id)
        week = f"{when.isocalendar().year}-W{when.isocalendar().week:02d}" if when else "unknown"
        by_week[week]["parts"] += 1

        for scene_pos, scene in enumerate(doc.get("adaptedScenes") or []):
            if not isinstance(scene, dict):
                continue
            pattern = scene.get("directionPatternId") or "-"
            for clip_pos, clip in enumerate(scene.get("clips") or []):
                if not isinstance(clip, dict):
                    continue
                clips += 1
                by_pattern[pattern]["clips"] += 1
                by_week[week]["clips"] += 1
                if "callback" in clip:
                    callbacks += 1
                    by_week[week]["callbacks"] += 1
                match = find_structural_reference(clip.get("action"))
                if match is None:
                    continue
                flagged += 1
                by_pattern[pattern]["flagged"] += 1
                by_week[week]["flagged"] += 1
                if len(samples) < args.samples:
                    samples.append({
                        "project": project_id,
                        "part": path.rsplit("/", 1)[-1],
                        "scene": scene_pos,
                        "clip": clip_pos,
                        "pattern": pattern,
                        "match": match,
                        "action": (clip.get("action") or "")[:200],
                    })

    print(f"parts={parts} projects={len(projects)} clips={clips} callbacks={callbacks}")
    print(f"flagged: {_pct(flagged, clips)}")

    print("\nby direction pattern (patterns with at least one flag):")
    for pattern, c in sorted(by_pattern.items(), key=lambda kv: -kv[1]["flagged"]):
        if c["flagged"]:
            print(f"  {pattern:6} {_pct(c['flagged'], c['clips'])}")

    print("\nby ISO week (parts / clips / flagged / callbacks):")
    for week in sorted(by_week):
        c = by_week[week]
        print(f"  {week}  {c['parts']:4}  {c['clips']:5}  {_pct(c['flagged'], c['clips']):>18}  {c['callbacks']:4}")

    if samples:
        print("\nsamples:")
        for s in samples:
            print("  " + json.dumps(s, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--since", help="only parts updated on/after this UTC date (YYYY-MM-DD[THH:MM])")
    parser.add_argument("--project-id", help="only this project")
    parser.add_argument("--samples", type=int, default=10, help="flagged samples to print (default 10)")
    asyncio.run(main(parser.parse_args()))
