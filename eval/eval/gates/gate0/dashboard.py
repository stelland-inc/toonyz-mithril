"""Gate 0 per-episode results dashboard (issue #315).

Aggregates every Gate 0 metric output into a single per-episode table and
writes three artefacts:

  results/dashboard-YYYYMMDDTHHMMSS.json   — versioned snapshot (machine-readable)
  results/dashboard-YYYYMMDDTHHMMSS.csv    — tabular (for spreadsheet reviewers)
  results/dashboard-YYYYMMDDTHHMMSS.html   — static page with colour-coded table

Data sources (all auto-discovered from results_dir unless overridden):
  schema-*.json        — schema validation pass/fail per episode
  faithfulness-*.json  — AlignScore + SummaC means per episode
  coverage-*.json      — coverage_mean per episode
  review-queue-*.json  — P1/P2/P3 flag counts per episode

Episode metadata (title, genre, media_type, project_id, spot_check_status) is
read directly from the episode JSON files in dataset_dir.

Re-runnable: calling the command again after new metric runs overwrites nothing —
each run produces its own timestamped artefact.  A MANIFEST entry in
results/dashboard-manifest.json tracks all historical snapshots.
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

CSV_FIELDNAMES = [
    "episode_id",
    "episode_no",
    "title",
    "project_id",
    "genre",
    "media_type",
    "schema_valid",
    "spot_check_status",
    "n_scenes",
    "n_scored_faith",
    "alignscore_mean",
    "summac_mean",
    "n_scored_cov",
    "coverage_mean",
    "flagged_p1",
    "flagged_p2",
    "flagged_p3",
    "total_flagged",
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[return-value]


def _latest(results_dir: Path, prefix: str) -> Path | None:
    matches = sorted(results_dir.glob(f"{prefix}-*.json"), key=lambda p: p.stat().st_mtime)
    return matches[-1] if matches else None


def _fmt(value: float | None, digits: int = 3) -> str:
    return f"{value:.{digits}f}" if value is not None else "—"


# ---------------------------------------------------------------------------
# Source parsers
# ---------------------------------------------------------------------------


def _parse_schema(report: dict[str, Any]) -> dict[str, bool]:
    """Return {episode_id: valid} from a schema report.

    The schema report only lists *failed* episode filenames in `errors`.
    Episodes not listed are considered valid.  We derive the set of all
    episode IDs from the total count — but since the schema report doesn't
    store individual IDs, we mark failed IDs as False and leave all others
    to be filled with True by the episode-metadata pass.
    """
    failed: set[str] = set()
    for e in report.get("errors", []):
        # error file names look like "ep01.json"
        stem = Path(e.get("file", "")).stem
        if stem:
            failed.add(stem)
    return {ep_id: False for ep_id in failed}


def _parse_faithfulness(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return {episode_id: {alignscore_mean, summac_mean, n_scored}} ."""
    idx: dict[str, dict[str, Any]] = {}
    for ep in report.get("episodes", []):
        idx[ep["episode_id"]] = {
            "alignscore_mean": ep.get("alignscore_mean"),
            "summac_mean": ep.get("summac_mean"),
            "n_scored_faith": ep.get("n_scored", 0),
        }
    return idx


def _parse_coverage(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return {episode_id: {coverage_mean, n_scored}} ."""
    idx: dict[str, dict[str, Any]] = {}
    for ep in report.get("episodes", []):
        idx[ep["episode_id"]] = {
            "coverage_mean": ep.get("coverage_mean"),
            "n_scored_cov": ep.get("n_scored", 0),
        }
    return idx


def _parse_review_queue(report: dict[str, Any]) -> dict[str, dict[str, int]]:
    """Return {episode_id: {p1, p2, p3, total}} scene-flag counts."""
    counts: dict[str, dict[str, int]] = {}
    for row in report.get("review_queue", []):
        ep_id: str = row["episode_id"]
        if ep_id not in counts:
            counts[ep_id] = {"flagged_p1": 0, "flagged_p2": 0, "flagged_p3": 0, "total_flagged": 0}
        p = row.get("priority", "")
        if p == "P1-both":
            counts[ep_id]["flagged_p1"] += 1
        elif p == "P2-faithfulness":
            counts[ep_id]["flagged_p2"] += 1
        elif p == "P3-coverage":
            counts[ep_id]["flagged_p3"] += 1
        counts[ep_id]["total_flagged"] += 1
    return counts


# ---------------------------------------------------------------------------
# Build the per-episode table
# ---------------------------------------------------------------------------


def _build_rows(
    dataset_dir: Path,
    schema_failed: dict[str, bool],
    faith_idx: dict[str, dict[str, Any]],
    cov_idx: dict[str, dict[str, Any]],
    rq_idx: dict[str, dict[str, int]],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    for ep_file in sorted(dataset_dir.glob("*.json")):
        try:
            raw = _load_json(ep_file)
        except Exception as exc:
            logger.warning("Skipping %s: %s", ep_file.name, exc)
            continue

        ep_id: str = raw.get("episode_id", ep_file.stem)
        schema_valid = ep_id not in schema_failed

        translation_meta = raw.get("translation_meta") or {}
        spot_check_status = translation_meta.get("spot_check_status", "pending")

        faith = faith_idx.get(ep_id, {})
        cov = cov_idx.get(ep_id, {})
        rq = rq_idx.get(ep_id, {"flagged_p1": 0, "flagged_p2": 0, "flagged_p3": 0, "total_flagged": 0})

        rows.append(
            {
                "episode_id": ep_id,
                "episode_no": raw.get("episode_no"),
                "title": raw.get("title", ""),
                "project_id": raw.get("project_id", ""),
                "genre": raw.get("genre", ""),
                "media_type": raw.get("media_type", ""),
                "schema_valid": schema_valid,
                "spot_check_status": spot_check_status,
                "n_scenes": len(raw.get("scenes", [])),
                "n_scored_faith": faith.get("n_scored_faith", 0),
                "alignscore_mean": faith.get("alignscore_mean"),
                "summac_mean": faith.get("summac_mean"),
                "n_scored_cov": cov.get("n_scored_cov", 0),
                "coverage_mean": cov.get("coverage_mean"),
                "flagged_p1": rq["flagged_p1"],
                "flagged_p2": rq["flagged_p2"],
                "flagged_p3": rq["flagged_p3"],
                "total_flagged": rq["total_flagged"],
            }
        )

    rows.sort(key=lambda r: (r.get("episode_no") or 9999, r["episode_id"]))
    return rows


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------


def _write_json(
    path: Path,
    rows: list[dict[str, Any]],
    meta: dict[str, Any],
) -> None:
    n_valid = sum(1 for r in rows if r["schema_valid"])
    n_flagged = sum(1 for r in rows if r["total_flagged"] > 0)
    align_vals = [r["alignscore_mean"] for r in rows if r["alignscore_mean"] is not None]
    summac_vals = [r["summac_mean"] for r in rows if r["summac_mean"] is not None]
    cov_vals = [r["coverage_mean"] for r in rows if r["coverage_mean"] is not None]

    report = {
        **meta,
        "summary": {
            "total_episodes": len(rows),
            "schema_valid": n_valid,
            "schema_pass_rate": n_valid / len(rows) if rows else None,
            "episodes_with_flags": n_flagged,
            "alignscore_dataset_mean": sum(align_vals) / len(align_vals) if align_vals else None,
            "summac_dataset_mean": sum(summac_vals) / len(summac_vals) if summac_vals else None,
            "coverage_dataset_mean": sum(cov_vals) / len(cov_vals) if cov_vals else None,
        },
        "episodes": rows,
    }
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            flat = dict(row)
            flat["alignscore_mean"] = _fmt(flat["alignscore_mean"])
            flat["summac_mean"] = _fmt(flat["summac_mean"])
            flat["coverage_mean"] = _fmt(flat["coverage_mean"])
            writer.writerow(flat)


_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mithril Eval — Gate 0 Dashboard ({run_at})</title>
<style>
  *{{box-sizing:border-box;margin:0;padding:0}}
  body{{font-family:system-ui,-apple-system,sans-serif;background:#0f0f0f;color:#e0e0e0;padding:1.5rem}}
  h1{{font-size:1.25rem;margin-bottom:.25rem;color:#fff}}
  .meta{{font-size:.8rem;color:#888;margin-bottom:1.25rem}}
  .summary{{display:flex;gap:1.5rem;flex-wrap:wrap;margin-bottom:1.5rem}}
  .stat{{background:#1a1a1a;border:1px solid #2a2a2a;border-radius:6px;padding:.75rem 1rem;min-width:130px}}
  .stat-label{{font-size:.7rem;color:#888;text-transform:uppercase;letter-spacing:.04em}}
  .stat-value{{font-size:1.4rem;font-weight:600;color:#fff;margin-top:.2rem}}
  .stat-value.good{{color:#4ade80}}
  .stat-value.warn{{color:#facc15}}
  .stat-value.bad{{color:#f87171}}
  table{{width:100%;border-collapse:collapse;font-size:.82rem}}
  th{{background:#1a1a1a;color:#aaa;font-weight:500;text-align:left;padding:.5rem .6rem;
      border-bottom:1px solid #2a2a2a;white-space:nowrap;cursor:pointer;user-select:none}}
  th:hover{{color:#fff}}
  td{{padding:.4rem .6rem;border-bottom:1px solid #1e1e1e;white-space:nowrap}}
  tr:hover td{{background:#161616}}
  .pill{{display:inline-block;padding:.15rem .5rem;border-radius:3px;font-size:.7rem;font-weight:600}}
  .pill-green{{background:#14532d;color:#4ade80}}
  .pill-red{{background:#450a0a;color:#f87171}}
  .pill-yellow{{background:#422006;color:#fb923c}}
  .pill-grey{{background:#27272a;color:#a1a1aa}}
  .score-good{{color:#4ade80}}
  .score-warn{{color:#facc15}}
  .score-bad{{color:#f87171}}
  .score-none{{color:#555}}
  .flags{{color:#f87171;font-weight:600}}
  .no-flags{{color:#555}}
  caption{{text-align:left;margin-bottom:.5rem;font-size:.75rem;color:#555}}
  .sort-asc::after{{content:" ▲"}}
  .sort-desc::after{{content:" ▼"}}
</style>
</head>
<body>
<h1>Mithril Eval — Gate 0 Dashboard</h1>
<div class="meta">Generated {run_at} &nbsp;|&nbsp; Sources: {sources}</div>

<div class="summary">
  <div class="stat">
    <div class="stat-label">Episodes</div>
    <div class="stat-value">{total_episodes}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Schema valid</div>
    <div class="stat-value {schema_cls}">{schema_valid}/{total_episodes}</div>
  </div>
  <div class="stat">
    <div class="stat-label">AlignScore (mean)</div>
    <div class="stat-value {align_cls}">{alignscore_mean}</div>
  </div>
  <div class="stat">
    <div class="stat-label">SummaC (mean)</div>
    <div class="stat-value {summac_cls}">{summac_mean}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Coverage (mean)</div>
    <div class="stat-value {cov_cls}">{coverage_mean}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Episodes w/ flags</div>
    <div class="stat-value {flag_cls}">{episodes_with_flags}</div>
  </div>
</div>

<table id="ep-table">
<caption>Click a column header to sort. Scores shown as dataset means; — = not yet computed.</caption>
<thead>
<tr>
  <th data-col="episode_no">#</th>
  <th data-col="episode_id">Episode</th>
  <th data-col="title">Title</th>
  <th data-col="genre">Genre</th>
  <th data-col="schema_valid">Schema</th>
  <th data-col="spot_check">Spot-check</th>
  <th data-col="alignscore_mean">AlignScore</th>
  <th data-col="summac_mean">SummaC</th>
  <th data-col="coverage_mean">Coverage</th>
  <th data-col="total_flagged">Flagged scenes</th>
</tr>
</thead>
<tbody>
{rows}
</tbody>
</table>

<script>
(function(){{
  const table = document.getElementById('ep-table');
  const headers = table.querySelectorAll('th[data-col]');
  let sortCol = null, sortAsc = true;

  function cellVal(row, col) {{
    const i = [...headers].findIndex(h => h.dataset.col === col);
    const td = row.cells[i];
    return td ? (td.dataset.sort ?? td.textContent.trim()) : '';
  }}

  function sortTable(col) {{
    if (sortCol === col) sortAsc = !sortAsc;
    else {{ sortCol = col; sortAsc = true; }}
    headers.forEach(h => h.classList.remove('sort-asc','sort-desc'));
    const active = [...headers].find(h => h.dataset.col === col);
    if (active) active.classList.add(sortAsc ? 'sort-asc' : 'sort-desc');

    const tbody = table.tBodies[0];
    const rows = [...tbody.rows];
    rows.sort((a, b) => {{
      let av = cellVal(a, col), bv = cellVal(b, col);
      const an = parseFloat(av), bn = parseFloat(bv);
      if (!isNaN(an) && !isNaN(bn)) return sortAsc ? an - bn : bn - an;
      return sortAsc ? av.localeCompare(bv) : bv.localeCompare(av);
    }});
    rows.forEach(r => tbody.appendChild(r));
  }}

  headers.forEach(h => h.addEventListener('click', () => sortTable(h.dataset.col)));
}})();
</script>
</body>
</html>"""


def _score_class(value: float | None, good: float, warn: float, higher_is_better: bool = True) -> str:
    if value is None:
        return "score-none"
    if higher_is_better:
        if value >= good:
            return "score-good"
        if value >= warn:
            return "score-warn"
        return "score-bad"
    else:
        if value <= good:
            return "score-good"
        if value <= warn:
            return "score-warn"
        return "score-bad"


def _render_rows(rows: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for row in rows:
        schema_pill = (
            '<span class="pill pill-green">✓ valid</span>'
            if row["schema_valid"]
            else '<span class="pill pill-red">✗ fail</span>'
        )

        sc_status = row["spot_check_status"] or "pending"
        if sc_status == "passed":
            sc_pill = '<span class="pill pill-green">passed</span>'
        elif sc_status == "issues_filed":
            sc_pill = '<span class="pill pill-yellow">issues filed</span>'
        else:
            sc_pill = '<span class="pill pill-grey">pending</span>'

        align_val = row["alignscore_mean"]
        summac_val = row["summac_mean"]
        cov_val = row["coverage_mean"]

        align_cls = _score_class(align_val, good=0.80, warn=0.65)
        summac_cls = _score_class(summac_val, good=0.50, warn=0.35)
        cov_cls = _score_class(cov_val, good=0.60, warn=0.45)

        total_flagged = row["total_flagged"]
        flag_cell = (
            f'<span class="flags" data-sort="{total_flagged}">'
            f'P1:{row["flagged_p1"]} P2:{row["flagged_p2"]} P3:{row["flagged_p3"]}</span>'
            if total_flagged > 0
            else '<span class="no-flags" data-sort="0">—</span>'
        )

        parts.append(
            f"<tr>"
            f"<td>{row.get('episode_no') or '—'}</td>"
            f"<td>{row['episode_id']}</td>"
            f"<td>{row['title']}</td>"
            f"<td>{row.get('genre') or '—'}</td>"
            f"<td data-sort=\"{'1' if row['schema_valid'] else '0'}\">{schema_pill}</td>"
            f"<td data-sort=\"{sc_status}\">{sc_pill}</td>"
            f"<td class=\"{align_cls}\" data-sort=\"{align_val if align_val is not None else -1}\">"
            f"{_fmt(align_val)}</td>"
            f"<td class=\"{summac_cls}\" data-sort=\"{summac_val if summac_val is not None else -1}\">"
            f"{_fmt(summac_val)}</td>"
            f"<td class=\"{cov_cls}\" data-sort=\"{cov_val if cov_val is not None else -1}\">"
            f"{_fmt(cov_val)}</td>"
            f"<td>{flag_cell}</td>"
            f"</tr>"
        )
    return "\n".join(parts)


def _write_html(
    path: Path,
    rows: list[dict[str, Any]],
    meta: dict[str, Any],
    summary: dict[str, Any],
) -> None:
    run_at = meta.get("run_at", "")
    sources = ", ".join(meta.get("sources", []))

    total = summary["total_episodes"]
    schema_valid = summary["schema_valid"]
    schema_cls = "good" if schema_valid == total else ("warn" if schema_valid >= total * 0.9 else "bad")

    align_mean = summary.get("alignscore_dataset_mean")
    summac_mean = summary.get("summac_dataset_mean")
    cov_mean = summary.get("coverage_dataset_mean")
    flag_count = summary.get("episodes_with_flags", 0)

    align_cls = _score_class(align_mean, good=0.80, warn=0.65)
    summac_cls = _score_class(summac_mean, good=0.50, warn=0.35)
    cov_cls = _score_class(cov_mean, good=0.60, warn=0.45)
    flag_cls = "good" if flag_count == 0 else ("warn" if flag_count <= total * 0.2 else "bad")

    html = _HTML_TEMPLATE.format(
        run_at=run_at,
        sources=sources or "—",
        total_episodes=total,
        schema_valid=schema_valid,
        schema_cls=schema_cls,
        alignscore_mean=_fmt(align_mean),
        summac_mean=_fmt(summac_mean),
        coverage_mean=_fmt(cov_mean),
        align_cls=align_cls,
        summac_cls=summac_cls,
        cov_cls=cov_cls,
        episodes_with_flags=flag_count,
        flag_cls=flag_cls,
        rows=_render_rows(rows),
    )
    path.write_text(html, encoding="utf-8")


def _update_manifest(results_dir: Path, entry: dict[str, Any]) -> None:
    manifest_path = results_dir / "dashboard-manifest.json"
    manifest: list[dict[str, Any]] = []
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest = []
    manifest.append(entry)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def run_dashboard(
    dataset_dir: str | Path,
    results_dir: str | Path,
    *,
    schema_report: str | Path | None = None,
    faithfulness_report: str | Path | None = None,
    coverage_report: str | Path | None = None,
    review_queue_report: str | Path | None = None,
    output_html: bool = True,
    output_csv: bool = True,
) -> None:
    dataset_dir = Path(dataset_dir)
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    episode_files = list(dataset_dir.glob("*.json"))
    if not episode_files:
        print(f"[eval][dashboard] No episode JSON files found in {dataset_dir.resolve()}")
        sys.exit(0)

    # --- resolve report paths ---
    def _resolve(explicit: str | Path | None, prefix: str, label: str) -> Path | None:
        if explicit is not None:
            return Path(explicit)
        found = _latest(results_dir, prefix)
        if found:
            print(f"[eval][dashboard] Auto-discovered {label}: {found.name}")
        else:
            print(f"[eval][dashboard] No {label} report found — column will be empty.")
        return found

    schema_path = _resolve(schema_report, "schema", "schema")
    faith_path = _resolve(faithfulness_report, "faithfulness", "faithfulness")
    cov_path = _resolve(coverage_report, "coverage", "coverage")
    rq_path = _resolve(review_queue_report, "review-queue", "review-queue")

    sources_used: list[str] = []

    schema_failed: dict[str, bool] = {}
    if schema_path:
        try:
            schema_failed = _parse_schema(_load_json(schema_path))
            sources_used.append(f"schema:{schema_path.name}")
        except Exception as exc:
            logger.warning("Could not read schema report: %s", exc)

    faith_idx: dict[str, dict[str, Any]] = {}
    if faith_path:
        try:
            faith_idx = _parse_faithfulness(_load_json(faith_path))
            sources_used.append(f"faithfulness:{faith_path.name}")
        except Exception as exc:
            logger.warning("Could not read faithfulness report: %s", exc)

    cov_idx: dict[str, dict[str, Any]] = {}
    if cov_path:
        try:
            cov_idx = _parse_coverage(_load_json(cov_path))
            sources_used.append(f"coverage:{cov_path.name}")
        except Exception as exc:
            logger.warning("Could not read coverage report: %s", exc)

    rq_idx: dict[str, dict[str, int]] = {}
    if rq_path:
        try:
            rq_idx = _parse_review_queue(_load_json(rq_path))
            sources_used.append(f"review-queue:{rq_path.name}")
        except Exception as exc:
            logger.warning("Could not read review-queue report: %s", exc)

    # --- build rows ---
    rows = _build_rows(dataset_dir, schema_failed, faith_idx, cov_idx, rq_idx)

    if not rows:
        print("[eval][dashboard] No episodes could be read. Check dataset_dir.")
        sys.exit(1)

    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    run_at = datetime.now(tz=timezone.utc).isoformat()

    meta: dict[str, Any] = {
        "run_at": run_at,
        "dataset_dir": str(dataset_dir.resolve()),
        "sources": sources_used,
    }

    # Compute summary for HTML
    n_valid = sum(1 for r in rows if r["schema_valid"])
    n_flagged = sum(1 for r in rows if r["total_flagged"] > 0)
    align_vals = [r["alignscore_mean"] for r in rows if r["alignscore_mean"] is not None]
    summac_vals = [r["summac_mean"] for r in rows if r["summac_mean"] is not None]
    cov_vals = [r["coverage_mean"] for r in rows if r["coverage_mean"] is not None]

    summary: dict[str, Any] = {
        "total_episodes": len(rows),
        "schema_valid": n_valid,
        "schema_pass_rate": n_valid / len(rows),
        "episodes_with_flags": n_flagged,
        "alignscore_dataset_mean": sum(align_vals) / len(align_vals) if align_vals else None,
        "summac_dataset_mean": sum(summac_vals) / len(summac_vals) if summac_vals else None,
        "coverage_dataset_mean": sum(cov_vals) / len(cov_vals) if cov_vals else None,
    }

    # --- write outputs ---
    json_out = results_dir / f"dashboard-{ts}.json"
    _write_json(json_out, rows, {**meta, "summary": summary})
    print(f"[eval][dashboard] JSON written: {json_out}")

    if output_csv:
        csv_out = results_dir / f"dashboard-{ts}.csv"
        _write_csv(csv_out, rows)
        print(f"[eval][dashboard] CSV written:  {csv_out}")

    if output_html:
        html_out = results_dir / f"dashboard-{ts}.html"
        _write_html(html_out, rows, meta, summary)
        print(f"[eval][dashboard] HTML written: {html_out}")

    # --- manifest ---
    manifest_entry: dict[str, Any] = {
        "run_at": run_at,
        "json": json_out.name,
        "csv": (results_dir / f"dashboard-{ts}.csv").name if output_csv else None,
        "html": (results_dir / f"dashboard-{ts}.html").name if output_html else None,
        "sources": sources_used,
        "total_episodes": len(rows),
        "schema_pass_rate": summary["schema_pass_rate"],
        "episodes_with_flags": n_flagged,
    }
    _update_manifest(results_dir, manifest_entry)

    # --- print summary ---
    print(
        f"\n[eval][dashboard] {len(rows)} episodes  |  "
        f"schema {n_valid}/{len(rows)} valid  |  "
        f"flagged {n_flagged} episode(s)"
    )
    if align_vals:
        print(f"  AlignScore dataset mean : {summary['alignscore_dataset_mean']:.3f}")
    if summac_vals:
        print(f"  SummaC dataset mean     : {summary['summac_dataset_mean']:.3f}")
    if cov_vals:
        print(f"  Coverage dataset mean   : {summary['coverage_dataset_mean']:.3f}")
