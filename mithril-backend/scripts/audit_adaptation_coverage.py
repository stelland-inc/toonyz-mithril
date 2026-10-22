#!/usr/bin/env python
"""
Read-only audit: calibrate the Story Adaptation coverage thresholds (#908, epic #906).

Reads completed `story_adaptation` jobs from job_queue, loads each job's source text
(S3 key first, else inline — same order as story_adaptation_generation.py), and runs
`evaluate_source_coverage` over the persisted scenes.

The module only reports gaps above its thresholds, so each job is evaluated once with
both thresholds at 0. That yields every raw gap (head / internal / tail as a ratio of
the source), and the status for any candidate threshold pair is re-derived from them.
This is how the sweep table is produced without re-running the (slow) excerpt
matching per pair.

Prints:
  - status counts by adaptation mode and by target duration
  - histograms of head gap, tail gap, largest internal gap
  - unlocated-excerpt rate, split into "scene has no sourceExcerpt" vs "excerpt present
    but not found in the source" (the second is the model paraphrasing)
  - source chars per target second vs the partial rate (budget-pressure hypothesis)
  - a threshold sweep (partial rate per pair, animation mode)
  - the N worst partial jobs, with project IDs, for hand-checking

Manga/webtoon sources are skipped: their sourceExcerpt is prose, not a quote.

Usage:
    python scripts/audit_adaptation_coverage.py
    python scripts/audit_adaptation_coverage.py --days 60 --limit 300 --csv coverage.csv
    python scripts/audit_adaptation_coverage.py --project-id <PID> --verbose
"""

import argparse
import asyncio
import csv
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.core import story_adaptation_coverage as coverage
from app.core.clip_duration import parse_target_seconds
from app.services.firestore import get_job_queue_service

JOB_TYPE = "story_adaptation"

FIELDS = [
    "project_id",
    "status",
    "created_at",
    "completed_at",
    "target_duration",
    "story_adaptation_mode",
    "story_adaptation_text",
    "story_adaptation_text_s3_key",
    "story_adaptation_result",
    "project_type",
    "part_index",
    # #716: "{prompt_id}@{version}" per LLM call; lets the order audit keep only jobs
    # generated on a given prompt version (--prompt-version).
    "promptStamps",
]

# Sources whose sourceExcerpt is prose rather than a verbatim quote (out of scope for #906).
I2V_MARKERS = ("manga", "webtoon", "image-to-video")

# Candidate (head, tail, internal) thresholds for the sweep.
SWEEP = [
    (0.15, 0.15, 0.25),
    (0.15, 0.15, 1.0),
    (0.20, 0.15, 1.0),
    (0.30, 0.15, 0.25),
    (0.30, 0.15, 1.0),
    (0.30, 0.20, 1.0),
    (0.30, 0.25, 1.0),
]

HIST_EDGES = [0.0, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50, 1.01]


def _ts(value) -> datetime | None:
    """Firestore Timestamp / datetime / ISO string -> aware UTC datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


def _target_seconds(target_duration) -> int | None:
    """parse_target_seconds plus the "30s" form older jobs stored before the submit proxy
    started stripping the suffix (src/app/api/story-adaptation/orchestrator/submit/route.ts)."""
    seconds = parse_target_seconds(target_duration)
    if seconds is None and isinstance(target_duration, str):
        stripped = target_duration.strip()
        if stripped[-1:].lower() == "s" and stripped[:-1].isdigit():
            seconds = int(stripped[:-1])
    return seconds


def _is_i2v(project_type: str | None) -> bool:
    pt = (project_type or "").lower()
    return any(marker in pt for marker in I2V_MARKERS)


async def _fetch(project_id: str | None, since: datetime) -> list[dict]:
    service = get_job_queue_service()
    query = (
        service.db.collection(service.COLLECTION)
        .where("type", "==", JOB_TYPE)
        .where("status", "==", "completed")
    )
    if project_id:
        query = query.where("project_id", "==", project_id)
    docs = await query.select(FIELDS).get()

    jobs = []
    for doc in docs:
        data = doc.to_dict() or {}
        data["id"] = doc.id
        data["created_at"] = _ts(data.get("created_at"))
        # Filter client-side: an equality + range query would need a composite index.
        if data["created_at"] and data["created_at"] < since:
            continue
        jobs.append(data)
    jobs.sort(key=lambda j: j["created_at"] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    return jobs


async def _load_source(job: dict) -> str:
    key = job.get("story_adaptation_text_s3_key")
    if key:
        try:
            from app.services.s3 import download_text_object

            text = await download_text_object(key)
            if text:
                return text
        except Exception as exc:  # fall back to inline, as the handler does
            print(f"  [warn] {job['id']}: S3 download failed ({exc}); trying inline text", file=sys.stderr)
    return job.get("story_adaptation_text") or ""


def _evaluate_raw(source: str, scenes: list[dict]) -> dict:
    """Evaluate with both thresholds at 0 so every raw gap is reported."""
    saved = (coverage.HEAD_MAX_RATIO, coverage.TAIL_MAX_RATIO, coverage.INTERNAL_GAP_MAX_RATIO)
    coverage.HEAD_MAX_RATIO = coverage.TAIL_MAX_RATIO = coverage.INTERNAL_GAP_MAX_RATIO = 0.0
    try:
        report = coverage.evaluate_source_coverage(source, scenes)
    finally:
        coverage.HEAD_MAX_RATIO, coverage.TAIL_MAX_RATIO, coverage.INTERNAL_GAP_MAX_RATIO = saved

    norm_source = unicodedata.normalize("NFKC", source or "")
    total = len(norm_source)
    first_alnum = next((i for i, ch in enumerate(norm_source) if ch.isalnum()), 0)

    head = tail = 0.0
    internal: list[tuple[float, coverage.CoverageGap]] = []
    head_gap = tail_gap = None
    for gap in report.gaps:
        ratio = gap.end_ratio - gap.start_ratio
        if gap.start_char <= first_alnum:
            head, head_gap = ratio, gap
        elif gap.end_char >= total:
            tail, tail_gap = ratio, gap
        else:
            internal.append((ratio, gap))
    max_internal, max_internal_gap = max(internal, key=lambda g: g[0], default=(0.0, None))

    with_excerpt = sum(1 for s in scenes if isinstance(s, dict) and coverage.scene_excerpt(s).strip())
    return {
        "unverified": report.status == "unverified",
        "located": report.located_scene_count,
        "unlocated": report.unlocated_scene_count,
        "scenes": len(scenes),
        "scenes_no_excerpt": len(scenes) - with_excerpt,
        "head": head,
        "tail": tail,
        "max_internal": max_internal,
        "head_gap": head_gap,
        "tail_gap": tail_gap,
        "internal_gap": max_internal_gap,
    }


def _status(row: dict, head: float, tail: float, internal: float) -> str:
    if row["unverified"]:
        return "unverified"
    if row["head"] > head or row["tail"] > tail or row["max_internal"] > internal:
        return "partial"
    return "full"


def _worst_gap(row: dict) -> float:
    return max(row["head"], row["tail"], row["max_internal"])


def _hist(values: list[float]) -> list[str]:
    counts = Counter()
    for v in values:
        for lo, hi in zip(HIST_EDGES, HIST_EDGES[1:]):
            if lo <= v < hi:
                counts[(lo, hi)] += 1
                break
    lines = []
    for lo, hi in zip(HIST_EDGES, HIST_EDGES[1:]):
        n = counts[(lo, hi)]
        label = f"{lo:.2f}-{min(hi, 1.0):.2f}"
        lines.append(f"    {label:<10} {n:>4} {'#' * min(n, 60)}")
    return lines


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.0f}%" if d else "-"


def _report(rows: list[dict], skipped_i2v: int, skipped_other: int, worst_n: int, verbose: bool) -> None:
    hd, tl, ig = coverage.HEAD_MAX_RATIO, coverage.TAIL_MAX_RATIO, coverage.INTERNAL_GAP_MAX_RATIO
    for row in rows:
        row["status"] = _status(row, hd, tl, ig)

    print(f"\nCompleted story_adaptation jobs evaluated: {len(rows)} "
          f"(skipped: {skipped_i2v} manga/webtoon, {skipped_other} no source or no scenes)")
    print(f"Current thresholds: head > {hd}, tail > {tl}, internal > {ig}\n")
    if not rows:
        return

    print("Status by mode / target duration")
    by_mode: dict[str, list[dict]] = defaultdict(list)
    by_dur: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        by_mode[r["mode"]].append(r)
        by_dur[(r["mode"], r["target"])].append(r)
    for label, group in [(m, g) for m, g in sorted(by_mode.items())] + [
        (f"{m} / {t}", g) for (m, t), g in sorted(by_dur.items())
    ]:
        c = Counter(r["status"] for r in group)
        print(f"  {label:<28} n={len(group):<4} full={c['full']:<4} partial={c['partial']:<4} unverified={c['unverified']:<4}")

    verified = [r for r in rows if not r["unverified"]]
    animation = [r for r in verified if r["mode"] == "animation"]
    print(f"\nGap histograms (ratio of source; {len(verified)} verified jobs, all modes)")
    for label, key in (("head gap", "head"), ("tail gap", "tail"), ("largest internal gap", "max_internal")):
        print(f"  {label}")
        print("\n".join(_hist([r[key] for r in verified])))

    scenes = sum(r["scenes"] for r in rows)
    unlocated = sum(r["unlocated"] for r in rows)
    no_excerpt = sum(r["scenes_no_excerpt"] for r in rows)
    paraphrased = unlocated - no_excerpt
    print("\nUnlocated excerpts (all jobs)")
    print(f"  scenes total              {scenes}")
    print(f"  no sourceExcerpt at all   {no_excerpt} ({_pct(no_excerpt, scenes)})  <- schema/omission")
    print(f"  excerpt present, unlocated {paraphrased} ({_pct(paraphrased, scenes)})  <- paraphrase or ambiguous repeat")
    print(f"  located                   {scenes - unlocated} ({_pct(scenes - unlocated, scenes)})")
    per_job = sorted(r["unlocated"] / r["scenes"] for r in rows if r["scenes"])
    if per_job:
        print(f"  per-job unlocated share   p50={per_job[len(per_job) // 2]:.0%} "
              f"p90={per_job[min(len(per_job) - 1, int(len(per_job) * 0.9))]:.0%}")

    print("\nBudget pressure: source chars per target second vs partial rate (verified, all modes)")
    pressured = [r for r in verified if r["chars_per_s"] is not None]
    if len(pressured) >= 4:
        ordered = sorted(pressured, key=lambda r: r["chars_per_s"])
        size = max(1, len(ordered) // 4)
        quartiles = [ordered[i * size : (i + 1) * size] for i in range(3)] + [ordered[3 * size :]]
        for i, q in enumerate(quartiles, start=1):
            part = sum(1 for r in q if r["status"] == "partial")
            print(f"  Q{i}  chars/s {q[0]['chars_per_s']:>7.0f}-{q[-1]['chars_per_s']:<7.0f} "
                  f"n={len(q):<4} partial={part} ({_pct(part, len(q))})")
    else:
        print("  too few verified jobs with a parseable target duration")

    print(f"\nThreshold sweep (animation mode, {len(animation)} verified jobs)")
    for sweep in SWEEP:
        partial = sum(1 for r in animation if _status(r, *sweep) == "partial")
        marker = "  <- current" if sweep == (hd, tl, ig) else ""
        print(f"  head>{sweep[0]:.2f} tail>{sweep[1]:.2f} internal>{sweep[2]:.2f}  "
              f"partial={partial:<4} ({_pct(partial, len(animation))}){marker}")

    partials = sorted((r for r in rows if r["status"] == "partial"), key=_worst_gap, reverse=True)
    print(f"\n{min(worst_n, len(partials))} worst partial job(s) of {len(partials)} — hand-check these")
    for r in partials[:worst_n]:
        print(f"  project={r['project_id']} job={r['id']} mode={r['mode']} target={r['target']} "
              f"src={r['source_chars']}ch scenes={r['scenes']} located={r['located']}")
        for label, key, gap_key in (("head", "head", "head_gap"), ("tail", "tail", "tail_gap"),
                                    ("internal", "max_internal", "internal_gap")):
            gap = r[gap_key]
            if gap is not None and r[key] > {"head": hd, "tail": tl, "internal": ig}[label]:
                print(f"      {label:<8} {r[key]:.0%}  @{gap.start_ratio:.0%}-{gap.end_ratio:.0%}  \"{gap.preview}\"")

    if verbose:
        print("\nAll jobs")
        for r in rows:
            print(f"  {r['status']:<10} project={r['project_id']} job={r['id']} mode={r['mode']} "
                  f"target={r['target']} head={r['head']:.0%} tail={r['tail']:.0%} "
                  f"internal={r['max_internal']:.0%} located={r['located']}/{r['scenes']}")


async def audit(days: int, limit: int, project_id: str | None, csv_path: str | None,
                worst_n: int, verbose: bool) -> None:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    jobs = (await _fetch(project_id, since))[:limit]
    print(f"Fetched {len(jobs)} completed story_adaptation job(s) in the last {days} day(s)")

    rows: list[dict] = []
    skipped_i2v = skipped_other = 0
    for job in jobs:
        if _is_i2v(job.get("project_type")):
            skipped_i2v += 1
            continue
        result = job.get("story_adaptation_result") or {}
        scenes = result.get("adaptedScenes") or []
        source = await _load_source(job)
        if not source.strip() or not scenes:
            skipped_other += 1
            continue
        try:
            raw = _evaluate_raw(source, scenes)
        except Exception as exc:
            print(f"  [warn] {job['id']}: coverage evaluation failed ({exc})", file=sys.stderr)
            skipped_other += 1
            continue
        target = job.get("target_duration") or "-"
        seconds = _target_seconds(job.get("target_duration"))
        rows.append({
            **raw,
            "id": job["id"],
            "project_id": job.get("project_id"),
            "mode": job.get("story_adaptation_mode") or "animation",
            "target": target,
            "source_chars": len(source),
            "chars_per_s": (len(source) / seconds) if seconds else None,
        })

    _report(rows, skipped_i2v, skipped_other, worst_n, verbose)

    if csv_path and rows:
        cols = ["id", "project_id", "mode", "target", "source_chars", "chars_per_s", "scenes", "located",
                "unlocated", "scenes_no_excerpt", "unverified", "head", "tail", "max_internal", "status"]
        with open(csv_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        print(f"\nWrote {len(rows)} row(s) to {csv_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit Story Adaptation source coverage (read-only).")
    parser.add_argument("--days", type=int, default=60, help="Look-back window in days (default: 60)")
    parser.add_argument("--limit", type=int, default=300, help="Max newest jobs to evaluate (default: 300)")
    parser.add_argument("--project-id", default=None, help="Limit to a single project (default: all)")
    parser.add_argument("--worst", type=int, default=10, help="How many worst partial jobs to list (default: 10)")
    parser.add_argument("--csv", dest="csv_path", default=None, help="Also write one row per job to this CSV")
    parser.add_argument("--verbose", action="store_true", help="Print every job")
    args = parser.parse_args()

    # Gap previews are Korean; the default Windows console codec cannot print them.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    asyncio.run(audit(args.days, args.limit, args.project_id, args.csv_path, args.worst, args.verbose))


if __name__ == "__main__":
    main()
