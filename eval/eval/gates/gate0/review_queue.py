"""Gate 0 human-review queue (issue #311).

Combines per-scene flags from the faithfulness (#309) and coverage (#310)
reports into a single prioritised list for human reviewers.

Priority tiers
--------------
P1  Both faithfulness AND coverage flagged  → highest urgency
P2  Faithfulness flagged only               → hallucination risk
P3  Coverage flagged only                   → omission / compression risk

The automatic metrics are a *triage layer*, not a verdict.  Low scores route
scenes to people who make the final call.

Thresholds
----------
Each upstream report already applied its own threshold when producing flag
bits.  This module reads those pre-computed flags; it does NOT re-run the
models.  Thresholds for coverage are re-evaluated here from the coverage
report's scene `n_omitted` field (> 0 means at least one beat was below the
coverage threshold recorded in the upstream report).

Output
------
  results/review-queue-YYYYMMDDTHHMMSS.json  — structured, machine-readable
  results/review-queue-YYYYMMDDTHHMMSS.csv   — tabular, for spreadsheet review
"""
from __future__ import annotations

import csv
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Priority labels — kept as plain strings so they sort and display cleanly.
_P1 = "P1-both"
_P2 = "P2-faithfulness"
_P3 = "P3-coverage"

_PRIORITY_ORDER = {_P1: 0, _P2: 1, _P3: 2}

CSV_FIELDNAMES = [
    "priority",
    "project_id",
    "scene_id",
    "scene_order",
    "flag_faithfulness",
    "alignscore",
    "summac",
    "faith_flag_reasons",
    "flag_coverage",
    "coverage_score",
    "n_omitted",
]


# ---------------------------------------------------------------------------
# Helpers — parse upstream reports
# ---------------------------------------------------------------------------


def _load_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[return-value]
    except Exception as exc:
        logger.error("Failed to read %s: %s", path, exc)
        raise


def _latest_report(results_dir: Path, prefix: str) -> Path | None:
    """Return the most recently modified report matching ``prefix-*.json``."""
    matches = sorted(results_dir.glob(f"{prefix}-*.json"), key=lambda p: p.stat().st_mtime)
    return matches[-1] if matches else None


def _parse_faithfulness_report(
    report: dict[str, Any],
) -> dict[tuple[str, str], dict[str, Any]]:
    """Index faithfulness scene rows by (project_id, scene_id)."""
    index: dict[tuple[str, str], dict[str, Any]] = {}
    for batch in report.get("batches", []):
        proj_id: str = batch["project_id"]
        for scene in batch.get("scenes", []):
            key = (proj_id, scene["scene_id"])
            index[key] = {
                "project_id": proj_id,
                "scene_id": scene["scene_id"],
                "scene_order": scene.get("scene_order"),
                "alignscore": scene.get("alignscore"),
                "summac": scene.get("summac"),
                "flagged": bool(scene.get("flagged", False)),
                "flag_reasons": scene.get("flag_reasons", []),
            }
    return index


def _parse_coverage_report(
    report: dict[str, Any],
) -> dict[tuple[str, str], dict[str, Any]]:
    """Index coverage scene rows by (project_id, scene_id)."""
    index: dict[tuple[str, str], dict[str, Any]] = {}
    for batch in report.get("batches", []):
        proj_id: str = batch["project_id"]
        for scene in batch.get("scenes", []):
            key = (proj_id, scene["scene_id"])
            n_omitted: int = scene.get("n_omitted", 0)
            index[key] = {
                "project_id": proj_id,
                "scene_id": scene["scene_id"],
                "scene_order": scene.get("scene_order"),
                "coverage_score": scene.get("coverage_score"),
                "n_omitted": n_omitted,
                # A scene is coverage-flagged if at least one beat fell below
                # the threshold that was applied when the coverage report ran.
                "flagged": n_omitted > 0,
            }
    return index


# ---------------------------------------------------------------------------
# Core — merge and prioritise
# ---------------------------------------------------------------------------


def _build_queue(
    faith_index: dict[tuple[str, str], dict[str, Any]],
    cov_index: dict[tuple[str, str], dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge the two indexes and assign priority to every flagged scene."""
    all_keys = set(faith_index) | set(cov_index)
    rows: list[dict[str, Any]] = []

    for key in all_keys:
        faith = faith_index.get(key)
        cov = cov_index.get(key)

        flag_f = bool(faith and faith["flagged"])
        flag_c = bool(cov and cov["flagged"])

        if not (flag_f or flag_c):
            continue

        if flag_f and flag_c:
            priority = _P1
        elif flag_f:
            priority = _P2
        else:
            priority = _P3

        ep_id, scene_id = key
        scene_order = (faith or cov or {}).get("scene_order")  # type: ignore[union-attr]

        rows.append(
            {
                "priority": priority,
                "project_id": ep_id,
                "scene_id": scene_id,
                "scene_order": scene_order,
                "flag_faithfulness": flag_f,
                "alignscore": faith["alignscore"] if faith else None,
                "summac": faith["summac"] if faith else None,
                "faith_flag_reasons": (faith["flag_reasons"] if faith else []),
                "flag_coverage": flag_c,
                "coverage_score": cov["coverage_score"] if cov else None,
                "n_omitted": cov["n_omitted"] if cov else None,
            }
        )

    # Sort: priority tier first, then project_id, then scene_order.
    rows.sort(
        key=lambda r: (
            _PRIORITY_ORDER.get(r["priority"], 99),
            r["project_id"],
            r["scene_order"] if r["scene_order"] is not None else 9999,
        )
    )
    return rows


# ---------------------------------------------------------------------------
# I/O — write results
# ---------------------------------------------------------------------------


def _write_json(
    path: Path,
    queue: list[dict[str, Any]],
    meta: dict[str, Any],
) -> None:
    p1 = [r for r in queue if r["priority"] == _P1]
    p2 = [r for r in queue if r["priority"] == _P2]
    p3 = [r for r in queue if r["priority"] == _P3]

    report = {
        **meta,
        "summary": {
            "total_flagged": len(queue),
            "P1_both": len(p1),
            "P2_faithfulness_only": len(p2),
            "P3_coverage_only": len(p3),
        },
        "priority_guide": {
            _P1: "Both faithfulness AND coverage flagged — highest urgency",
            _P2: "Faithfulness flagged only — hallucination / contradiction risk",
            _P3: "Coverage flagged only — possible deliberate compression; review intent",
        },
        "review_queue": queue,
    }
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")


def _write_csv(path: Path, queue: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        for row in queue:
            flat = dict(row)
            flat["faith_flag_reasons"] = "; ".join(flat.get("faith_flag_reasons") or [])
            writer.writerow(flat)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def run_review_queue(
    results_dir: str | Path,
    *,
    faithfulness_report: str | Path | None = None,
    coverage_report: str | Path | None = None,
    output_csv: bool = True,
) -> None:
    """Produce the human-review queue from faithfulness + coverage reports.

    At least one report (faithfulness or coverage) must be provided or
    discoverable in ``results_dir``.
    """
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    # --- resolve report paths ---
    faith_path: Path | None = Path(faithfulness_report) if faithfulness_report else None
    cov_path: Path | None = Path(coverage_report) if coverage_report else None

    if faith_path is None:
        faith_path = _latest_report(results_dir, "faithfulness")
        if faith_path:
            print(f"[eval][review-queue] Auto-discovered faithfulness report: {faith_path.name}")

    if cov_path is None:
        cov_path = _latest_report(results_dir, "coverage")
        if cov_path:
            print(f"[eval][review-queue] Auto-discovered coverage report: {cov_path.name}")

    if faith_path is None and cov_path is None:
        print(
            "[eval][review-queue] ERROR: No faithfulness or coverage reports found. "
            "Run 'python -m eval faithfulness' and/or 'python -m eval coverage' first, "
            "or pass --faithfulness-report / --coverage-report explicitly."
        )
        sys.exit(1)

    # --- load reports ---
    faith_index: dict[tuple[str, str], dict[str, Any]] = {}
    cov_index: dict[tuple[str, str], dict[str, Any]] = {}
    sources_used: list[str] = []

    if faith_path is not None:
        faith_report = _load_json(faith_path)
        faith_index = _parse_faithfulness_report(faith_report)
        sources_used.append(f"faithfulness: {faith_path.name}")
        print(
            f"[eval][review-queue] Loaded faithfulness report: {faith_path.name} "
            f"({len(faith_index)} scene entries)"
        )

    if cov_path is not None:
        cov_report = _load_json(cov_path)
        cov_index = _parse_coverage_report(cov_report)
        sources_used.append(f"coverage: {cov_path.name}")
        print(
            f"[eval][review-queue] Loaded coverage report: {cov_path.name} "
            f"({len(cov_index)} scene entries)"
        )

    # --- build queue ---
    queue = _build_queue(faith_index, cov_index)

    p1_count = sum(1 for r in queue if r["priority"] == _P1)
    p2_count = sum(1 for r in queue if r["priority"] == _P2)
    p3_count = sum(1 for r in queue if r["priority"] == _P3)

    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    meta: dict[str, Any] = {
        "run_at": datetime.now(tz=timezone.utc).isoformat(),
        "sources": sources_used,
        "threshold_note": (
            "Thresholds are PROVISIONAL and were applied by the upstream faithfulness / "
            "coverage reports. Recalibrate before trusting pass/fail counts. "
            "P3 (coverage-only) flags often represent intentional compression — "
            "reviewer should confirm intent rather than automatically rewrite."
        ),
    }

    json_out = results_dir / f"review-queue-{ts}.json"
    _write_json(json_out, queue, meta)
    print(f"[eval][review-queue] JSON written: {json_out}")

    if output_csv:
        csv_out = results_dir / f"review-queue-{ts}.csv"
        _write_csv(csv_out, queue)
        print(f"[eval][review-queue] CSV written:  {csv_out}")

    # --- human-readable summary ---
    print(
        f"\n[eval][review-queue] {len(queue)} scene(s) queued for human review "
        f"across all episodes."
    )
    print(f"  {_P1}: {p1_count} scene(s)  (both metrics flagged)")
    print(f"  {_P2}: {p2_count} scene(s)  (faithfulness flagged)")
    print(f"  {_P3}: {p3_count} scene(s)  (coverage flagged)")

    if queue:
        print("\n  Top items (up to 10):")
        for row in queue[:10]:
            parts: list[str] = []
            if row["alignscore"] is not None:
                parts.append(f"align={row['alignscore']:.3f}")
            if row["summac"] is not None:
                parts.append(f"summac={row['summac']:.3f}")
            if row["coverage_score"] is not None:
                parts.append(f"cov={row['coverage_score']:.3f}")
            score_str = " ".join(parts) if parts else "(no scores)"
            print(
                f"  [{row['priority']}] {row['project_id']} / {row['scene_id']}  {score_str}"
            )
        if len(queue) > 10:
            print(f"  … and {len(queue) - 10} more (see report)")
