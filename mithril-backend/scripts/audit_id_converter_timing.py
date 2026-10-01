#!/usr/bin/env python
"""
Read-only audit: how long IdConverter conversions take, from job_queue history.

Pairs each glossary job with the batch job it chained (same project, batch
created while the glossary was running — the chain fires just before the
glossary's COMPLETED write) and reports, per conversion:

    glossary_s   glossary created_at -> completed_at   (queue wait + LLM + chain)
    gap_s        glossary completed_at -> batch created_at (negative is normal:
                 the batch doc is created before the glossary is marked done)
    batch_s      batch created_at -> completed_at      (queue wait + all chunks
                 + retry backoff, if any)
    per_chunk_s  batch_s / total_chunks
    total_s      glossary created_at -> batch completed_at

Then aggregates p50/p90/max, and a per-chunk-count breakdown — if per_chunk_s is
flat across buckets the batch is linear in chunk count (sequential LLM calls);
if it grows with chunk count, per-chunk overhead (full-array Firestore writes)
is growing too.

What this can NOT separate: queue wait vs processing, LLM vs Firestore time
within a chunk, thinking vs output tokens. Those need the per-chunk
instrumentation — this script is the population baseline, not the breakdown.

Only a projection of each doc is fetched (no originalText / chunks_data /
glossary payloads). Character counts are estimated as total_chunks * 5000.

Usage:
    python scripts/audit_id_converter_timing.py
    python scripts/audit_id_converter_timing.py --days 7 --csv idconv_timing.csv
    python scripts/audit_id_converter_timing.py --project-id <PID> --verbose
"""

import argparse
import asyncio
import csv
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Allow importing from app/
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.services.firestore import get_job_queue_service

# Mirrors CHUNK_SIZE in app/workers/handlers/id_converter_generation.py — not
# imported, to keep this script off the handler's provider/genai import chain.
CHUNK_SIZE = 5000

GLOSSARY_TYPE = "id_converter_glossary"
BATCH_TYPE = "id_converter_batch"

FIELDS = [
    "id",
    "type",
    "project_id",
    "status",
    "created_at",
    "updated_at",
    "completed_at",
    "total_chunks",
    "completed_chunks",
    "retry_count",
    "error_code",
    "error_message",
]

# A chained batch is created while its glossary is still running; allow some
# slack after the glossary's completed_at for the frontend fallback submit path.
PAIR_SLACK_S = 300

CHUNK_BUCKETS = [(1, 5), (6, 15), (16, 30), (31, 60), (61, 10_000)]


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


def _secs(start: datetime | None, end: datetime | None) -> float | None:
    if start is None or end is None:
        return None
    return (end - start).total_seconds()


def _pct(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, round(p / 100 * len(ordered)) - 1))
    return ordered[k]


def _fmt(v: float | None) -> str:
    if v is None:
        return "-"
    if abs(v) >= 120:
        return f"{v / 60:.1f}m"
    return f"{v:.1f}s"


async def _fetch(job_type: str, project_id: str | None) -> list[dict]:
    service = get_job_queue_service()
    query = service.db.collection(service.COLLECTION).where("type", "==", job_type)
    if project_id:
        query = query.where("project_id", "==", project_id)
    docs = await query.select(FIELDS).get()

    jobs = []
    for doc in docs:
        data = doc.to_dict() or {}
        data["id"] = data.get("id") or doc.id
        for key in ("created_at", "updated_at", "completed_at"):
            data[key] = _ts(data.get(key))
        jobs.append(data)
    return jobs


def _pair(glossaries: list[dict], batches: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return (conversions, unpaired_batches)."""
    batches_by_project: dict[str, list[dict]] = defaultdict(list)
    for b in batches:
        if b["created_at"]:
            batches_by_project[b.get("project_id")].append(b)
    for items in batches_by_project.values():
        items.sort(key=lambda b: b["created_at"])

    used: set[str] = set()
    conversions = []
    for g in sorted(glossaries, key=lambda g: g["created_at"] or datetime.min.replace(tzinfo=timezone.utc)):
        g_start = g["created_at"]
        g_end = g["completed_at"] or g["updated_at"]
        batch = None
        if g_start and g_end:
            window_end = g_end + timedelta(seconds=PAIR_SLACK_S)
            for b in batches_by_project.get(g.get("project_id"), []):
                if b["id"] in used:
                    continue
                if g_start <= b["created_at"] <= window_end:
                    batch = b
                    used.add(b["id"])
                    break
        conversions.append(_row(g, batch))

    unpaired = [b for b in batches if b["id"] not in used]
    return conversions, unpaired


def _row(g: dict | None, b: dict | None) -> dict:
    g = g or {}
    b = b or {}
    chunks = b.get("total_chunks") or 0
    batch_s = _secs(b.get("created_at"), b.get("completed_at"))
    return {
        "project_id": g.get("project_id") or b.get("project_id"),
        "glossary_job": g.get("id"),
        "batch_job": b.get("id"),
        "started": (g.get("created_at") or b.get("created_at")),
        "glossary_status": g.get("status"),
        "batch_status": b.get("status"),
        "chunks": chunks,
        "est_chars": chunks * CHUNK_SIZE,
        "retries": (g.get("retry_count") or 0) + (b.get("retry_count") or 0),
        "glossary_s": _secs(g.get("created_at"), g.get("completed_at")),
        "gap_s": _secs(g.get("completed_at"), b.get("created_at")),
        "batch_s": batch_s,
        "per_chunk_s": (batch_s / chunks) if (batch_s is not None and chunks) else None,
        "total_s": _secs(g.get("created_at"), b.get("completed_at")),
        "error_code": b.get("error_code") or g.get("error_code"),
        "error_message": (b.get("error_message") or g.get("error_message") or "")[:160],
    }


def _summary(label: str, values: list[float]) -> str:
    return (
        f"  {label:<12} n={len(values):<4} p50={_fmt(_pct(values, 50)):>7} "
        f"p90={_fmt(_pct(values, 90)):>7} max={_fmt(max(values) if values else None):>7}"
    )


def _report(rows: list[dict], unpaired: list[dict], verbose: bool) -> None:
    done = [r for r in rows if r["batch_status"] == "completed"]
    clean = [r for r in done if r["retries"] == 0]

    print(f"\nConversions: {len(rows)} glossary job(s), {len(done)} with a completed batch "
          f"({len(clean)} with zero retries), {len(unpaired)} unpaired batch job(s)\n")

    print("Completed conversions, zero retries (retry backoff would skew timings):")
    for key in ("glossary_s", "gap_s", "batch_s", "per_chunk_s", "total_s"):
        print(_summary(key, [r[key] for r in clean if r[key] is not None]))

    print("\nBy chunk count (completed, zero retries):")
    print(f"  {'chunks':<10} {'n':>4} {'p50 batch':>10} {'p50/chunk':>10} {'p90/chunk':>10} {'p50 total':>10}")
    for lo, hi in CHUNK_BUCKETS:
        bucket = [r for r in clean if lo <= r["chunks"] <= hi]
        if not bucket:
            continue
        per_chunk = [r["per_chunk_s"] for r in bucket if r["per_chunk_s"] is not None]
        batch = [r["batch_s"] for r in bucket if r["batch_s"] is not None]
        total = [r["total_s"] for r in bucket if r["total_s"] is not None]
        label = f"{lo}-{hi}" if hi < 10_000 else f"{lo}+"
        print(f"  {label:<10} {len(bucket):>4} {_fmt(_pct(batch, 50)):>10} "
              f"{_fmt(_pct(per_chunk, 50)):>10} {_fmt(_pct(per_chunk, 90)):>10} {_fmt(_pct(total, 50)):>10}")

    print("\nOutcomes by chunk count (all conversions with a batch):")
    for lo, hi in CHUNK_BUCKETS:
        bucket = [r for r in rows if r["batch_job"] and lo <= r["chunks"] <= hi]
        if not bucket:
            continue
        statuses: dict[str, int] = defaultdict(int)
        for r in bucket:
            statuses[r["batch_status"] or "?"] += 1
        retried = sum(1 for r in bucket if r["retries"])
        label = f"{lo}-{hi}" if hi < 10_000 else f"{lo}+"
        parts = ", ".join(f"{k}={v}" for k, v in sorted(statuses.items()))
        print(f"  {label:<10} n={len(bucket):<4} {parts}  retried={retried}")

    no_batch = [r for r in rows if not r["batch_job"]]
    if no_batch:
        statuses = defaultdict(int)
        for r in no_batch:
            statuses[r["glossary_status"] or "?"] += 1
        print(f"\nGlossary jobs with no chained batch: {len(no_batch)} "
              f"({', '.join(f'{k}={v}' for k, v in sorted(statuses.items()))})")

    errors: dict[str, int] = defaultdict(int)
    for r in rows:
        if r["error_code"]:
            errors[f"{r['error_code']}: {r['error_message'][:100]}"] += 1
    if errors:
        print("\nTop errors:")
        for msg, n in sorted(errors.items(), key=lambda kv: -kv[1])[:10]:
            print(f"  {n:>4}  {msg}")

    slowest = sorted((r for r in done if r["total_s"] is not None), key=lambda r: -r["total_s"])[:10]
    if slowest:
        print("\nSlowest 10 completed conversions:")
        for r in slowest:
            print(f"  {r['started']:%Y-%m-%d %H:%M}  project={r['project_id']}  chunks={r['chunks']:<3} "
                  f"retries={r['retries']}  glossary={_fmt(r['glossary_s'])}  batch={_fmt(r['batch_s'])}  "
                  f"total={_fmt(r['total_s'])}  batch_job={r['batch_job']}")

    if verbose:
        print("\nAll conversions:")
        for r in sorted(rows, key=lambda r: r["started"] or datetime.min.replace(tzinfo=timezone.utc)):
            started = f"{r['started']:%Y-%m-%d %H:%M}" if r["started"] else "?"
            print(f"  {started}  project={r['project_id']}  chunks={r['chunks']:<3} "
                  f"g={r['glossary_status']}/{_fmt(r['glossary_s'])}  "
                  f"b={r['batch_status']}/{_fmt(r['batch_s'])}  total={_fmt(r['total_s'])}")


def _write_csv(path: str, rows: list[dict]) -> None:
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        for r in rows:
            writer.writerow({**r, "started": r["started"].isoformat() if r["started"] else ""})
    print(f"\nWrote {len(rows)} row(s) to {path}")


async def audit(days: int, project_id: str | None, csv_path: str | None, verbose: bool) -> None:
    # Sequential on purpose: under gather, one query failing gets the other
    # cancelled and the traceback ends in a bare CancelledError, hiding the cause.
    glossaries = await _fetch(GLOSSARY_TYPE, project_id)
    batches = await _fetch(BATCH_TYPE, project_id)

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    glossaries = [g for g in glossaries if g["created_at"] and g["created_at"] >= cutoff]
    # Keep batches from slightly before the cutoff so an in-window glossary can
    # still pair; unpaired stragglers are filtered by the same cutoff below.
    batches = [b for b in batches if b["created_at"] and b["created_at"] >= cutoff - timedelta(hours=1)]

    conversions, unpaired = _pair(glossaries, batches)
    unpaired = [b for b in unpaired if b["created_at"] >= cutoff]
    rows = conversions + [_row(None, b) for b in unpaired]

    print(f"Window: last {days} day(s) (since {cutoff:%Y-%m-%d %H:%M} UTC)"
          + (f", project={project_id}" if project_id else ""))
    _report(conversions, unpaired, verbose)

    if csv_path:
        _write_csv(csv_path, rows)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Read-only timing audit of IdConverter glossary + batch jobs."
    )
    parser.add_argument("--days", type=int, default=30, help="Look-back window in days (default: 30)")
    parser.add_argument("--project-id", default=None, help="Limit to a single project (default: all)")
    parser.add_argument("--csv", dest="csv_path", default=None, help="Also write one row per conversion to this CSV")
    parser.add_argument("--verbose", action="store_true", help="Print every conversion")
    args = parser.parse_args()

    asyncio.run(audit(args.days, args.project_id, args.csv_path, args.verbose))


if __name__ == "__main__":
    main()
