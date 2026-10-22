#!/usr/bin/env python
"""
Read-only audit: does a part that starts mid-scene keep the place the scene was in? (#970)

User report: "the scene in front of Suwan's house became a gallery." Part 2 started in the
middle of a scene Part 1 placed in `L_SUWAN_YARD`, named no place for 15 lines, and the
model wrote `backgroundContext: "조용한 갤러리 혹은 전시회 공간."`. Stage 35 has no
structured place, so nothing can say whether "gallery" is in the source.

This is the baseline for the epic (spec §5.1). It writes nothing to Firestore or S3.

  M1  Parts after the first with no location tag (`L_...`) in their first 15% of text, and
      how many of those have a place to carry (the previous part has a location tag).
  M2  Hand-check list: scenes' `backgroundContext` from parts counted in M1 and from other
      parts. Is the place stated in, or carried from, the source? A reader marks it.
  M3  Projects whose split text has no location tag at all (a carried place cannot help).
  M4  Hand-check list: location tags with a sentence of tagged text on each side. Correct,
      wrong owner, too broad, too narrow, or untagged-but-should-be.
  M5  Wall-clock (created_at -> completed_at) of the completed jobs. The LLM span comes from
      scripts/analyze_story_adaptation_ai_calls.py; this is the cheap cross-check.

The hand-check lists hold client text. They go to a CSV directory that must be OUTSIDE the
repository (`--handcheck-dir`); the script refuses a path inside it. Console output carries
counts and IDs only.

Text-to-video types only: manga/webtoon jobs are skipped.

Usage:
    python scripts/audit_adaptation_places.py --env-file sandbox/.env
    python scripts/audit_adaptation_places.py --env-file sandbox/.env --days 90 --project-id <PID>
    python scripts/audit_adaptation_places.py --env-file sandbox/.env --handcheck-dir C:/tmp/places
"""

import argparse
import asyncio
import csv
import random
import re
import statistics
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core.original_dialogue import _GLOSSARY_ID  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]

# A part "starts without a place" when its first location tag sits past this share of the text.
HEAD_RATIO = 0.15
M2_SAMPLE_PER_GROUP = 30
M4_SAMPLE = 40
SAMPLE_SEED = 970
# Chars kept on each side of a tag in the M4 list when no sentence end is found sooner.
CONTEXT_CHARS = 160
_SENTENCE_END = re.compile(r"[.!?。…\n]|(?<=[다요죠까])\s")


# --------------------------------------------------------------------------- pure helpers


def location_ids(text: str) -> list[str]:
    """Location IDs (`L_...`) in order of appearance, repeats kept."""
    return [m.group(0) for m in _GLOSSARY_ID.finditer(text or "") if m.group(0).startswith("L_")]


def first_place_ratio(text: str) -> float | None:
    """Where the first location tag sits in `text`, 0..1; None when the text has none."""
    if not text:
        return None
    for m in _GLOSSARY_ID.finditer(text):
        if m.group(0).startswith("L_"):
            return m.start() / len(text)
    return None


def starts_without_place(text: str, head_ratio: float = HEAD_RATIO) -> bool:
    ratio = first_place_ratio(text)
    return ratio is None or ratio > head_ratio


def last_place(text: str) -> str | None:
    """The last location ID in `text`, or None. The carried place for the next part (FR1)."""
    ids = location_ids(text)
    return ids[-1] if ids else None


def location_names(glossary: list | None) -> dict[str, str]:
    """{location ID: name} from the IdConverter glossary (`type == "LOCATION"`)."""
    names: dict[str, str] = {}
    for entry in glossary or []:
        if not isinstance(entry, dict) or str(entry.get("type") or "").upper() != "LOCATION":
            continue
        name = str(entry.get("name") or "").strip()
        ids = [entry.get("id")] + [v.get("id") for v in entry.get("variants") or [] if isinstance(v, dict)]
        for entry_id in ids:
            if isinstance(entry_id, str) and entry_id.startswith("L_"):
                names[entry_id] = name
    return names


@dataclass
class PartPlace:
    index: int
    starts_without_place: bool
    has_carry: bool  # the previous part ends with a location tag
    carried: str | None


def evaluate_parts(parts: list[str]) -> list[PartPlace]:
    """M1 rows: one per part after the first."""
    rows = []
    for i in range(1, len(parts)):
        carried = last_place(parts[i - 1])
        rows.append(PartPlace(i, starts_without_place(parts[i]), carried is not None, carried))
    return rows


def split_has_no_places(parts: list[str]) -> bool:
    """M3: nothing in the split to carry or to check."""
    return not any(location_ids(p) for p in parts)


def sample(items: list, n: int, seed: int = SAMPLE_SEED) -> list:
    """Deterministic sample, in the original order."""
    if len(items) <= n:
        return list(items)
    picked = sorted(random.Random(seed).sample(range(len(items)), n))
    return [items[i] for i in picked]


def tag_context(text: str, start: int, end: int, chars: int = CONTEXT_CHARS) -> str:
    """A sentence on each side of text[start:end], capped at `chars` per side."""
    left = text[max(0, start - chars):start]
    left_ends = [m.end() for m in _SENTENCE_END.finditer(left)]
    # The last boundary opens the tag's own sentence; the one before it opens the previous sentence.
    left_from = left_ends[-2] if len(left_ends) >= 2 else 0
    right = text[end:end + chars]
    right_ends = [m.end() for m in _SENTENCE_END.finditer(right)]
    # The first boundary closes the tag's sentence; the second closes the next one.
    right_to = right_ends[1] if len(right_ends) >= 2 else len(right)
    return re.sub(r"\s+", " ", left[left_from:] + text[start:end] + right[:right_to]).strip()


def tag_occurrences(text: str) -> list[tuple[str, int, int]]:
    """(ID, start, end) for each location tag."""
    return [(m.group(0), m.start(), m.end()) for m in _GLOSSARY_ID.finditer(text or "")
            if m.group(0).startswith("L_")]


def clip_backgrounds(scenes: list) -> list[tuple[int, int, str]]:
    """(scene index, clip index, backgroundContext) for every clip that has one."""
    rows = []
    for si, scene in enumerate(s for s in scenes or [] if isinstance(s, dict)):
        for ci, clip in enumerate(c for c in scene.get("clips") or [] if isinstance(c, dict)):
            text = str(clip.get("backgroundContext") or "").strip()
            if text:
                rows.append((si, ci, text))
    return rows


def wall_clock_seconds(created_at: datetime | None, completed_at: datetime | None) -> float | None:
    if not created_at or not completed_at:
        return None
    seconds = (completed_at - created_at).total_seconds()
    return seconds if seconds > 0 else None


def is_inside_repo(path: Path) -> bool:
    try:
        path.resolve().relative_to(REPO_ROOT)
    except ValueError:
        return False
    return True


# --------------------------------------------------------------------------- reporting


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}%" if d else "-"


def _write_csv(path: Path, cols: list[str], rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols)
        writer.writeheader()
        writer.writerows(rows)
    print(f"  wrote {len(rows)} row(s) to {path}")


# --------------------------------------------------------------------------- driver


async def _load_split(project_id: str) -> list[str] | None:
    """Part texts of the project's split, or None when it cannot be loaded."""
    try:
        from app.services.firestore import get_story_splits_service

        splits = await get_story_splits_service().get_story_splits(project_id) or {}
        parts = splits.get("parts")
        if not parts and splits.get("resultKey"):
            from app.services.s3 import download_json_object

            parts = await download_json_object(splits["resultKey"])
        if not isinstance(parts, list):
            return None
        return [p["text"] if isinstance(p, dict) and isinstance(p.get("text"), str) else "" for p in parts]
    except Exception as exc:
        print(f"  [warn] {project_id}: split not loadable ({type(exc).__name__})", file=sys.stderr)
        return None


async def _load_glossary(project_id: str) -> dict[str, str]:
    try:
        from app.services.firestore import get_id_converter_service

        data = await get_id_converter_service().get_data(project_id) or {}
        return location_names(data.get("glossary"))
    except Exception as exc:
        print(f"  [warn] {project_id}: glossary not loadable ({type(exc).__name__})", file=sys.stderr)
        return {}


async def audit(days: int, limit: int, project_id: str | None, handcheck_dir: Path | None) -> None:
    # Lazy: these pull in the Firestore client, which the unit tests never need.
    from scripts.audit_adaptation_coverage import _fetch, _is_i2v

    since = datetime.now(UTC) - timedelta(days=days)
    jobs = [j for j in await _fetch(project_id, since) if not _is_i2v(j.get("project_type"))][:limit]
    print(f"Completed text-to-video story_adaptation jobs in the last {days} day(s): {len(jobs)}")

    # Newest first (`_fetch`), so the first job seen per (project, part) is its latest.
    latest: dict[tuple[str, int], dict] = {}
    for job in jobs:
        if job.get("project_id"):
            part = job.get("part_index") if job.get("part_index") is not None else 0
            latest.setdefault((job["project_id"], part), job)
    project_ids = sorted({pid for pid, _ in latest})
    print(f"Projects: {len(project_ids)}; latest job per part: {len(latest)}")

    splits: dict[str, list[str]] = {}
    glossaries: dict[str, dict[str, str]] = {}
    for pid in project_ids:
        parts = await _load_split(pid)
        if parts:
            splits[pid] = parts
            glossaries[pid] = await _load_glossary(pid)
    print(f"Splits loaded: {len(splits)}/{len(project_ids)}")

    # M3
    untagged = [pid for pid, parts in splits.items() if split_has_no_places(parts)]
    print("\nM3  Projects with no location tag in the split")
    print(f"  {len(untagged)}/{len(splits)} ({_pct(len(untagged), len(splits))})  <- a carried place cannot help these")
    for pid in untagged[:10]:
        print(f"    {pid}")

    # M1
    multi = {pid: p for pid, p in splits.items() if len(p) > 1}
    rows: dict[tuple[str, int], PartPlace] = {}
    for pid, parts in multi.items():
        for row in evaluate_parts(parts):
            rows[(pid, row.index)] = row
    blank = [k for k, r in rows.items() if r.starts_without_place]
    carryable = [k for k in blank if rows[k].has_carry]
    print(f"\nM1  Parts after the first with no location tag in their first {HEAD_RATIO:.0%}")
    print(f"  parts after the first          {len(rows)} in {len(multi)} multi-part project(s)")
    print(f"  start without a place          {len(blank)} ({_pct(len(blank), len(rows))})")
    print(f"  of those, a place to carry     {len(carryable)} ({_pct(len(carryable), len(blank))})")
    for pid, i in blank[:10]:
        print(f"    {pid} part {i + 1} carried={rows[(pid, i)].carried or '-'}")

    # M2
    blank_set = set(blank)
    group_a: list[dict] = []
    group_b: list[dict] = []
    for (pid, part), job in sorted(latest.items()):
        scenes = (job.get("story_adaptation_result") or {}).get("adaptedScenes") or []
        names = glossaries.get(pid, {})
        for si, ci, text in clip_backgrounds(scenes):
            record = {"project_id": pid, "part": part + 1, "job_id": job["id"], "scene": si + 1, "clip": ci + 1,
                      "start_without_place": (pid, part) in blank_set,
                      "carried_place": rows[(pid, part)].carried if (pid, part) in rows else "",
                      "carried_name": names.get(rows[(pid, part)].carried or "", "") if (pid, part) in rows else "",
                      "backgroundContext": text, "verdict": ""}
            (group_a if (pid, part) in blank_set else group_b).append(record)
    m2 = sample(group_a, M2_SAMPLE_PER_GROUP) + sample(group_b, M2_SAMPLE_PER_GROUP)
    print("\nM2  Hand-check list (is the place in backgroundContext stated in, or carried from, the source?)")
    print(f"  clips with a backgroundContext  {len(group_a)} in parts that start without a place, {len(group_b)} elsewhere")
    print(f"  sampled                         {len(m2)}")

    # M4
    all_tags: list[dict] = []
    for pid, parts in splits.items():
        names = glossaries.get(pid, {})
        for part_index, text in enumerate(parts):
            for tag, start, end in tag_occurrences(text):
                all_tags.append({"project_id": pid, "part": part_index + 1, "tag": tag, "name": names.get(tag, ""),
                                 "context": tag_context(text, start, end), "verdict": ""})
    m4 = sample(all_tags, M4_SAMPLE)
    unnamed = sum(1 for t in all_tags if not t["name"])
    print("\nM4  Location tag hand-check list (correct / wrong owner / too broad / too narrow / untagged)")
    print(f"  location tags in the splits     {len(all_tags)} ({unnamed} with an ID missing from the glossary)")
    print(f"  sampled                         {len(m4)}")

    # M5
    from scripts.audit_adaptation_coverage import _ts

    spans = [s for s in (wall_clock_seconds(_ts(j.get("created_at")), _ts(j.get("completed_at")))
                         for j in jobs) if s]
    print("\nM5  Wall-clock, created_at -> completed_at (queue wait included)")
    if spans:
        spans.sort()
        print(f"  jobs {len(spans)}  p50 {statistics.median(spans):.0f}s  mean {statistics.fmean(spans):.0f}s  "
              f"p90 {spans[min(len(spans) - 1, int(0.9 * len(spans)))]:.0f}s")
    print("  LLM span: python scripts/analyze_story_adaptation_ai_calls.py <worker log>")

    print("\nHand-check files")
    if handcheck_dir is None:
        print("  --handcheck-dir not given: nothing written. Lists hold client text.")
        return
    handcheck_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(handcheck_dir / "m2_background_context.csv",
               ["project_id", "part", "job_id", "scene", "clip", "start_without_place", "carried_place",
                "carried_name", "backgroundContext", "verdict"], m2)
    _write_csv(handcheck_dir / "m4_location_tags.csv",
               ["project_id", "part", "tag", "name", "context", "verdict"], m4)


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit part-start places in Story Adaptation (read-only).")
    parser.add_argument("--days", type=int, default=60, help="Look-back window in days (default: 60)")
    parser.add_argument("--limit", type=int, default=300, help="Max newest jobs to evaluate (default: 300)")
    parser.add_argument("--project-id", default=None, help="Limit to a single project (default: all)")
    parser.add_argument("--handcheck-dir", default=None,
                        help="Write the M2/M4 hand-check CSVs here. Must be outside the repository.")
    parser.add_argument("--env-file", default=None,
                        help="Read Firestore/S3 settings from this dotenv instead of .env (e.g. sandbox/.env)")
    args = parser.parse_args()

    handcheck_dir = Path(args.handcheck_dir) if args.handcheck_dir else None
    if handcheck_dir and is_inside_repo(handcheck_dir):
        parser.error(f"--handcheck-dir {handcheck_dir}: inside the repository; the lists hold client text")
    if args.env_file:
        # Before anything imports app.config: get_settings() is lru_cached, and process env
        # outranks the `.env` file pydantic-settings reads, so these values win.
        from dotenv import load_dotenv

        if not load_dotenv(args.env_file, override=True):
            parser.error(f"--env-file {args.env_file}: not found or empty")
    from app.config import get_settings

    print(f"Reading Firestore project: {get_settings().firebase_project_id}")

    # Hand-check text is Korean; the default Windows console codec cannot print it.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(audit(args.days, args.limit, args.project_id, handcheck_dir))


if __name__ == "__main__":
    main()
