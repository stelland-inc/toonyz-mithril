#!/usr/bin/env python
"""
Read-only audit: does a stored cliffhanger sentence resolve to a whole-sentence cut? (#1141, plan step 1)

No writes, no provider calls. For every project with a stored split, takes each part's stored cliffhanger sentences
(`cliffhangers[].sentence`), locates them in that part's text with the `find_split_point` of the code that is
checked out, walking forward like the splitter does, and counts the ends that are whole
(`is_whole_cut`), not whole, and not found. Sources with line breaks inside words are counted separately.

Prints counts, project IDs and offsets. Never prints story text.

Run it on the code before the fix (git stash the two source files) and after it, and compare:
    python scripts/audit_split_cut_points.py --env-file sandbox/.env
    python scripts/audit_split_cut_points.py --env-file sandbox/.env --project Ti6STiVFalJJxwo7mErx
"""

import argparse
import asyncio
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

# A line break between two letters or digits: a break inside a word, not between sentences.
_BREAK_INSIDE_WORD = re.compile(r"[^\W_][ \t]*\r?\n[ \t]*[^\W_]")


def has_breaks_inside_words(text: str) -> bool:
    return bool(_BREAK_INSIDE_WORD.search(text))


def classify(sentences: list[str], source: str, locate, whole) -> list[tuple[str, int]]:
    """(verdict, end offset) per sentence; verdict is whole / not_whole / not_found. Walks forward."""
    out: list[tuple[str, int]] = []
    cursor = 0
    for sentence in sentences:
        rel = locate(sentence.strip(), source[cursor:])
        if rel == -1:
            out.append(("not_found", -1))
            continue
        end = cursor + rel
        cursor = end
        out.append(("whole" if whole(source, end) else "not_whole", end))
    return out


async def audit(only_project: str | None) -> None:
    from app.core.episode_slicing import is_whole_cut
    from app.services.firestore import get_db, get_story_splits_service
    from app.services.s3 import download_json_object
    from app.workers.handlers.story_splitter_generation import find_split_point

    db = get_db()
    totals: Counter[str] = Counter()
    by_kind: dict[str, Counter[str]] = {"breaks_inside_words": Counter(), "no_breaks": Counter()}
    bad: list[str] = []

    project_ids = [only_project] if only_project else [d.id async for d in db.collection("projects").stream()]
    for project_id in project_ids:
        splits = await get_story_splits_service().get_story_splits(project_id) or {}
        parts = splits.get("parts") or []
        if not parts and splits.get("resultKey"):
            loaded = await download_json_object(splits["resultKey"])
            parts = loaded if isinstance(loaded, list) else (loaded or {}).get("parts") or []
        for index, part in enumerate(p for p in parts if isinstance(p, dict)):
            source = part.get("text") if isinstance(part.get("text"), str) else ""
            sentences = [
                c["sentence"] for c in part.get("cliffhangers") or [] if isinstance(c, dict) and c.get("sentence")
            ]
            if not source or not sentences:
                continue
            kind = "breaks_inside_words" if has_breaks_inside_words(source) else "no_breaks"
            for verdict, end in classify(sentences, source, find_split_point, is_whole_cut):
                totals[verdict] += 1
                by_kind[kind][verdict] += 1
                if verdict != "whole":
                    bad.append(f"  {project_id} part={index} {verdict} offset={end}")

    print(f"sentences: {sum(totals.values())}  " + "  ".join(f"{k}={v}" for k, v in sorted(totals.items())))
    for kind, counter in by_kind.items():
        print(f"  {kind}: " + ("  ".join(f"{k}={v}" for k, v in sorted(counter.items())) or "none"))
    print("\n".join(bad))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", default="sandbox/.env")
    parser.add_argument("--project", help="audit one project instead of all")
    args = parser.parse_args()

    from scripts import _sandbox

    _sandbox.prepare(args.env_file, require_user=False, require_backend=False)
    asyncio.run(audit(args.project))


if __name__ == "__main__":
    main()
