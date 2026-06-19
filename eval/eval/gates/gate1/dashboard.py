"""Gate 1 rag_on-vs-control delta dashboard (issue #339).

Aggregates every Gate 1 metric output into a single per-title table of
**rag_on minus control** deltas and writes three artefacts:

  results/gate1-dashboard-YYYYMMDDTHHMMSS.json  — versioned snapshot (machine-readable)
  results/gate1-dashboard-YYYYMMDDTHHMMSS.csv   — tabular (for spreadsheet reviewers)
  results/gate1-dashboard-YYYYMMDDTHHMMSS.html  — static page with colour-coded table

Data sources (all auto-discovered from results_dir unless overridden):
  gate1-faithfulness-*.json     — AlignScore + SummaC means per run
  gate1-coverage-*.json         — coverage_score per run
  gate1-bertscore-*.json        — BERTScore P/R/F1 per run
  gate1-label-agreement-*.json  — per-field accuracy + macro-F1 per run
  gate1-schema-*.json           — schema validity per (run_id, file)
  gate1-judge-*.json            — rag_on-vs-control pairwise win-rate

Most metric reports carry a top-level ``"runs"`` list whose entries carry
``project_id``, ``config`` ("rag_on" | "control") and ``genre``. We split each
metric's runs by config, key by project_id, and compute ``rag_on - control`` for
titles present in BOTH configs. A positive delta = rag_on better (every metric
here is higher-is-better).

The schema report is shaped differently (a flat ``"results"`` list of
``{run_id, file, valid}`` with NO config) and the judge report is ALREADY a
rag_on-vs-control comparison; both are handled specially below.

The judge column is **screening-only / uncalibrated** — that caveat is carried
through into the dashboard meta + summary and surfaced as a banner in the HTML.

Re-runnable: each invocation produces its own timestamped artefact and appends a
``gate1-dashboard-manifest.json`` entry.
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

# Delta magnitudes below this are treated as neutral (no green/red colour).
EPSILON = 0.005

# data-sort value for None deltas — sorts them below any real delta in the
# HTML table (real deltas are roughly in [-1, 1]).
NONE_SORT_SENTINEL = -999

CSV_FIELDNAMES = [
    "project_id",
    "title",
    "genre",
    "d_alignscore",
    "d_summac",
    "d_coverage",
    "d_bertscore_f1",
    "d_label_macro_f1",
    "schema_rag_on",
    "schema_control",
    "judge_winner",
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


def _fmt_delta(value: float | None, digits: int = 3) -> str:
    """Format a delta with an explicit sign (— if None)."""
    if value is None:
        return "—"
    return f"{value:+.{digits}f}"


def _delta(rag_on: float | None, control: float | None) -> float | None:
    """rag_on - control, or None if either side is missing."""
    if rag_on is None or control is None:
        return None
    return rag_on - control


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _print(msg: str) -> None:
    """_print() that survives non-UTF-8 consoles (e.g. Windows cp1252).

    The em-dash placeholder and other non-ASCII chars are written verbatim into
    the JSON/CSV/HTML artefacts (UTF-8), but console output may use a narrower
    codec, so we degrade gracefully here instead of crashing after the files are
    already written.
    """
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode("ascii"))


# ---------------------------------------------------------------------------
# Source parsers — each returns {project_id: {"rag_on": value, "control": value}}
# ---------------------------------------------------------------------------


def _split_by_config(runs: list[dict[str, Any]], value_fn: Any) -> dict[str, dict[str, Any]]:
    """Split a metric's ``runs`` list into {project_id: {config: value}}.

    ``value_fn`` maps one run entry to its scalar value (may be None). Only
    entries whose ``config`` is "rag_on" or "control" are kept. Later entries
    for the same (project_id, config) overwrite earlier ones.
    """
    idx: dict[str, dict[str, Any]] = {}
    for run in runs:
        config = run.get("config")
        if config not in ("rag_on", "control"):
            continue
        project_id = run.get("project_id")
        if not project_id:
            continue
        idx.setdefault(project_id, {})[config] = value_fn(run)
    return idx


def _parse_faithfulness(report: dict[str, Any]) -> dict[str, dict[str, dict[str, Any]]]:
    """Return {project_id: {config: {alignscore_mean, summac_mean}}}."""
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for run in report.get("runs", []):
        config = run.get("config")
        if config not in ("rag_on", "control"):
            continue
        project_id = run.get("project_id")
        if not project_id:
            continue
        out.setdefault(project_id, {})[config] = {
            "alignscore_mean": run.get("alignscore_mean"),
            "summac_mean": run.get("summac_mean"),
        }
    return out


def _parse_coverage(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return {project_id: {config: coverage_score}}."""
    return _split_by_config(report.get("runs", []), lambda r: r.get("coverage_score"))


def _parse_bertscore(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return {project_id: {config: bertscore_f1}}."""
    return _split_by_config(report.get("runs", []), lambda r: r.get("bertscore_f1"))


def _run_label_macro_f1(run: dict[str, Any]) -> float | None:
    """Mean of the non-None per-field macro_f1 values for one label-agreement run.

    Note the load-bearing 0.0-vs-None distinction inherited from label_agreement:
    a field's macro_f1 of 0.0 means "aligned scenes existed but never matched"
    (a real, poor score that must count toward the mean), whereas None means the
    field had no aligned pairs at all (skipped — must NOT drag the mean to 0).
    """
    fields = run.get("fields") or {}
    vals = [
        m.get("macro_f1")
        for m in fields.values()
        if isinstance(m, dict) and m.get("macro_f1") is not None
    ]
    return _mean([float(v) for v in vals]) if vals else None


def _parse_label_agreement(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return {project_id: {config: mean_macro_f1}}."""
    return _split_by_config(report.get("runs", []), _run_label_macro_f1)


def _parse_judge(report: dict[str, Any]) -> dict[str, str]:
    """Return {project_id: winner} from a judge report (winner already rag_on/control/tie)."""
    out: dict[str, str] = {}
    for run in report.get("runs", []):
        project_id = run.get("project_id")
        winner = run.get("winner")
        if project_id and winner in ("rag_on", "control", "tie"):
            out[project_id] = winner
    return out


def _parse_schema(
    report: dict[str, Any],
    config_by_run_id: dict[str, str],
) -> tuple[dict[str, dict[str, bool]], dict[str, float | None]]:
    """Parse a schema report into per-title validity and per-config pass rates.

    The schema report has a flat ``"results"`` list of ``{run_id, file, valid}``
    with NO project_id/config, so we map each ``run_id`` to a config via
    ``config_by_run_id`` (read from each run dir's manifest.json).

    Returns ``(per_title, pass_rate)`` where:
      per_title  = {project_id: {"rag_on": bool, "control": bool}} — derived from
                   the ``file`` stem (== project_id) under each config's run.
      pass_rate  = {"rag_on": frac|None, "control": frac|None} — valid fraction
                   over all files in that config's run(s).
    """
    per_title: dict[str, dict[str, bool]] = {}
    counts: dict[str, dict[str, int]] = {
        "rag_on": {"valid": 0, "total": 0},
        "control": {"valid": 0, "total": 0},
    }
    for entry in report.get("results", []):
        run_id = entry.get("run_id")
        config = config_by_run_id.get(run_id) if run_id else None
        if config not in ("rag_on", "control"):
            continue
        valid = bool(entry.get("valid"))
        counts[config]["total"] += 1
        if valid:
            counts[config]["valid"] += 1
        project_id = Path(entry.get("file", "")).stem
        if project_id:
            per_title.setdefault(project_id, {})[config] = valid

    pass_rate: dict[str, float | None] = {}
    for config in ("rag_on", "control"):
        total = counts[config]["total"]
        pass_rate[config] = (counts[config]["valid"] / total) if total else None
    return per_title, pass_rate


# ---------------------------------------------------------------------------
# Run-dir → config mapping (mirrors gate1/judge.py:_read_manifest_config)
# ---------------------------------------------------------------------------


def _read_manifest_config(run_dir: Path) -> str | None:
    """Return the ``config`` field from a run dir's manifest.json, or None."""
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.exists():
        return None
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    config = raw.get("config")
    return str(config) if config in ("rag_on", "control") else None


def _config_by_run_id(runs_dir: Path) -> dict[str, str]:
    """Map each run_id (subdir name) under ``runs_dir`` to its manifest config."""
    out: dict[str, str] = {}
    if not runs_dir.exists():
        return out
    for d in sorted(p for p in runs_dir.iterdir() if p.is_dir()):
        config = _read_manifest_config(d)
        if config in ("rag_on", "control"):
            out[d.name] = config
    return out


def _title_for(project_id: str, episodes_dir: Path) -> str:
    """Best-effort human title from the episode JSON; falls back to project_id."""
    fpath = episodes_dir / f"{project_id}.json"
    if fpath.exists():
        try:
            raw = json.loads(fpath.read_text(encoding="utf-8"))
            title = raw.get("title")
            if title:
                return str(title)
        except Exception:
            pass
    return project_id


# ---------------------------------------------------------------------------
# Build the per-title delta table
# ---------------------------------------------------------------------------


def _build_rows(
    faith_idx: dict[str, dict[str, dict[str, Any]]],
    cov_idx: dict[str, dict[str, Any]],
    bert_idx: dict[str, dict[str, Any]],
    label_idx: dict[str, dict[str, Any]],
    schema_per_title: dict[str, dict[str, bool]],
    judge_idx: dict[str, str],
    episodes_dir: Path,
) -> list[dict[str, Any]]:
    """One row per project_id seen in any metric report (rag_on-vs-control deltas)."""
    project_ids: set[str] = set()
    project_ids |= set(faith_idx)
    project_ids |= set(cov_idx)
    project_ids |= set(bert_idx)
    project_ids |= set(label_idx)
    project_ids |= set(schema_per_title)
    project_ids |= set(judge_idx)

    rows: list[dict[str, Any]] = []
    for project_id in sorted(project_ids):
        faith = faith_idx.get(project_id, {})
        align_on = faith.get("rag_on", {}).get("alignscore_mean")
        align_ctrl = faith.get("control", {}).get("alignscore_mean")
        summac_on = faith.get("rag_on", {}).get("summac_mean")
        summac_ctrl = faith.get("control", {}).get("summac_mean")

        cov = cov_idx.get(project_id, {})
        cov_on, cov_ctrl = cov.get("rag_on"), cov.get("control")

        bert = bert_idx.get(project_id, {})
        bert_on, bert_ctrl = bert.get("rag_on"), bert.get("control")

        label = label_idx.get(project_id, {})
        label_on, label_ctrl = label.get("rag_on"), label.get("control")

        schema = schema_per_title.get(project_id, {})
        schema_rag_on = schema.get("rag_on")
        schema_control = schema.get("control")

        rows.append(
            {
                "project_id": project_id,
                "title": _title_for(project_id, episodes_dir),
                "genre": "",
                # deltas (rag_on - control)
                "d_alignscore": _delta(align_on, align_ctrl),
                "d_summac": _delta(summac_on, summac_ctrl),
                "d_coverage": _delta(cov_on, cov_ctrl),
                "d_bertscore_f1": _delta(bert_on, bert_ctrl),
                "d_label_macro_f1": _delta(label_on, label_ctrl),
                "schema_rag_on": schema_rag_on,
                "schema_control": schema_control,
                "judge_winner": judge_idx.get(project_id),
                # raw values kept alongside so the JSON is self-describing
                "raw": {
                    "alignscore": {"rag_on": align_on, "control": align_ctrl},
                    "summac": {"rag_on": summac_on, "control": summac_ctrl},
                    "coverage": {"rag_on": cov_on, "control": cov_ctrl},
                    "bertscore_f1": {"rag_on": bert_on, "control": bert_ctrl},
                    "label_macro_f1": {"rag_on": label_on, "control": label_ctrl},
                },
            }
        )
    return rows


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------


def _build_summary(
    rows: list[dict[str, Any]],
    schema_pass_rate: dict[str, float | None],
    judge_summary: dict[str, Any],
    sources: list[str],
) -> dict[str, Any]:
    delta_keys = [
        "d_alignscore",
        "d_summac",
        "d_coverage",
        "d_bertscore_f1",
        "d_label_macro_f1",
    ]

    def _has_all(row: dict[str, Any]) -> bool:
        metrics_ok = all(row[k] is not None for k in delta_keys)
        schema_ok = row["schema_rag_on"] is not None and row["schema_control"] is not None
        judge_ok = row["judge_winner"] is not None
        return metrics_ok and schema_ok and judge_ok

    mean_deltas = {
        k: _mean([r[k] for r in rows if r[k] is not None]) for k in delta_keys
    }

    schema_on = schema_pass_rate.get("rag_on")
    schema_ctrl = schema_pass_rate.get("control")
    schema_delta = _delta(schema_on, schema_ctrl)

    return {
        "total_titles": len(rows),
        "titles_with_all_metrics": sum(1 for r in rows if _has_all(r)),
        "mean_deltas": mean_deltas,
        "schema_rate": {
            "rag_on": schema_on,
            "control": schema_ctrl,
            "delta": schema_delta,
        },
        "judge": judge_summary,
        "sources": sources,
    }


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------


def _write_json(path: Path, rows: list[dict[str, Any]], meta: dict[str, Any], summary: dict[str, Any]) -> None:
    report = {
        **meta,
        "summary": summary,
        "titles": rows,
    }
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")


def _bool_cell(value: bool | None) -> str:
    if value is None:
        return "—"
    return "valid" if value else "fail"


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            flat = {
                "project_id": row["project_id"],
                "title": row["title"],
                "genre": row.get("genre") or "",
                "d_alignscore": _fmt_delta(row["d_alignscore"]),
                "d_summac": _fmt_delta(row["d_summac"]),
                "d_coverage": _fmt_delta(row["d_coverage"]),
                "d_bertscore_f1": _fmt_delta(row["d_bertscore_f1"]),
                "d_label_macro_f1": _fmt_delta(row["d_label_macro_f1"]),
                "schema_rag_on": _bool_cell(row["schema_rag_on"]),
                "schema_control": _bool_cell(row["schema_control"]),
                "judge_winner": row["judge_winner"] or "—",
            }
            writer.writerow(flat)


_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mithril Eval — Gate 1 Dashboard ({run_at})</title>
<style>
  *{{box-sizing:border-box;margin:0;padding:0}}
  body{{font-family:system-ui,-apple-system,sans-serif;background:#0f0f0f;color:#e0e0e0;padding:1.5rem}}
  h1{{font-size:1.25rem;margin-bottom:.25rem;color:#fff}}
  .meta{{font-size:.8rem;color:#888;margin-bottom:1rem}}
  .banner{{background:#422006;border:1px solid #7c4a03;color:#fb923c;border-radius:6px;
      padding:.6rem .85rem;font-size:.78rem;margin-bottom:1.25rem;line-height:1.4}}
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
  .pill-grey{{background:#27272a;color:#a1a1aa}}
  .delta-up{{color:#4ade80}}
  .delta-down{{color:#f87171}}
  .delta-flat{{color:#a1a1aa}}
  .delta-none{{color:#555}}
  caption{{text-align:left;margin-bottom:.5rem;font-size:.75rem;color:#555}}
  .sort-asc::after{{content:" ▲"}}
  .sort-desc::after{{content:" ▼"}}
</style>
</head>
<body>
<h1>Mithril Eval — Gate 1 Dashboard</h1>
<div class="meta">Generated {run_at} &nbsp;|&nbsp; Sources: {sources}</div>

<div class="banner">⚠ Judge column is <strong>screening-only / UNCALIBRATED</strong>
(calibrated = {calibrated}). Win-rate is a directional signal, not a validated
quality verdict, until the judge is calibrated against #312 human gold.</div>

<div class="summary">
  <div class="stat">
    <div class="stat-label">Titles</div>
    <div class="stat-value">{total_titles}</div>
  </div>
  <div class="stat">
    <div class="stat-label">All-metric titles</div>
    <div class="stat-value">{titles_with_all_metrics}/{total_titles}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Δ AlignScore (mean)</div>
    <div class="stat-value {d_align_cls}">{d_align}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Δ SummaC (mean)</div>
    <div class="stat-value {d_summac_cls}">{d_summac}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Δ Coverage (mean)</div>
    <div class="stat-value {d_cov_cls}">{d_coverage}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Δ BERTScore F1 (mean)</div>
    <div class="stat-value {d_bert_cls}">{d_bertscore_f1}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Δ Label macro-F1 (mean)</div>
    <div class="stat-value {d_label_cls}">{d_label_macro_f1}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Schema-rate Δ</div>
    <div class="stat-value {schema_cls}">{schema_delta}</div>
  </div>
  <div class="stat">
    <div class="stat-label">Judge win-rate</div>
    <div class="stat-value {win_cls}">{win_rate}</div>
  </div>
</div>

<table id="g1-table">
<caption>Click a column header to sort. Δ = rag_on − control (positive = rag_on better). — = not computed.</caption>
<thead>
<tr>
  <th data-col="project_id">Project</th>
  <th data-col="title">Title</th>
  <th data-col="genre">Genre</th>
  <th data-col="d_alignscore">Δ AlignScore</th>
  <th data-col="d_summac">Δ SummaC</th>
  <th data-col="d_coverage">Δ Coverage</th>
  <th data-col="d_bertscore_f1">Δ BERTScore F1</th>
  <th data-col="d_label_macro_f1">Δ Label macro-F1</th>
  <th data-col="schema_rag_on">Schema (rag_on)</th>
  <th data-col="schema_control">Schema (control)</th>
  <th data-col="judge_winner">Judge</th>
</tr>
</thead>
<tbody>
{rows}
</tbody>
</table>

<script>
(function(){{
  const table = document.getElementById('g1-table');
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


def _delta_class(value: float | None) -> str:
    if value is None:
        return "delta-none"
    if value > EPSILON:
        return "delta-up"
    if value < -EPSILON:
        return "delta-down"
    return "delta-flat"


def _delta_td(value: float | None) -> str:
    cls = _delta_class(value)
    sort = value if value is not None else NONE_SORT_SENTINEL
    return f'<td class="{cls}" data-sort="{sort}">{_fmt_delta(value)}</td>'


def _schema_td(value: bool | None) -> str:
    if value is None:
        return '<td data-sort="-1"><span class="pill pill-grey">—</span></td>'
    if value:
        return '<td data-sort="1"><span class="pill pill-green">✓ valid</span></td>'
    return '<td data-sort="0"><span class="pill pill-red">✗ fail</span></td>'


def _judge_td(winner: str | None) -> str:
    if winner == "rag_on":
        return '<td data-sort="2"><span class="pill pill-green">rag_on</span></td>'
    if winner == "control":
        return '<td data-sort="0"><span class="pill pill-red">control</span></td>'
    if winner == "tie":
        return '<td data-sort="1"><span class="pill pill-grey">tie</span></td>'
    return '<td data-sort="-1"><span class="pill pill-grey">—</span></td>'


def _render_rows(rows: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for row in rows:
        parts.append(
            "<tr>"
            f"<td>{row['project_id']}</td>"
            f"<td>{row['title']}</td>"
            f"<td>{row.get('genre') or '—'}</td>"
            f"{_delta_td(row['d_alignscore'])}"
            f"{_delta_td(row['d_summac'])}"
            f"{_delta_td(row['d_coverage'])}"
            f"{_delta_td(row['d_bertscore_f1'])}"
            f"{_delta_td(row['d_label_macro_f1'])}"
            f"{_schema_td(row['schema_rag_on'])}"
            f"{_schema_td(row['schema_control'])}"
            f"{_judge_td(row['judge_winner'])}"
            "</tr>"
        )
    return "\n".join(parts)


def _stat_cls(value: float | None) -> str:
    if value is None:
        return ""
    if value > EPSILON:
        return "good"
    if value < -EPSILON:
        return "bad"
    return "warn"


def _write_html(path: Path, rows: list[dict[str, Any]], meta: dict[str, Any], summary: dict[str, Any]) -> None:
    run_at = meta.get("run_at", "")
    sources = ", ".join(meta.get("sources", []))
    md = summary["mean_deltas"]
    schema = summary["schema_rate"]
    judge = summary["judge"]
    win_rate = judge.get("win_rate")

    html = _HTML_TEMPLATE.format(
        run_at=run_at,
        sources=sources or "—",
        calibrated=str(judge.get("calibrated", False)).lower(),
        total_titles=summary["total_titles"],
        titles_with_all_metrics=summary["titles_with_all_metrics"],
        d_align=_fmt_delta(md["d_alignscore"]),
        d_align_cls=_stat_cls(md["d_alignscore"]),
        d_summac=_fmt_delta(md["d_summac"]),
        d_summac_cls=_stat_cls(md["d_summac"]),
        d_coverage=_fmt_delta(md["d_coverage"]),
        d_cov_cls=_stat_cls(md["d_coverage"]),
        d_bertscore_f1=_fmt_delta(md["d_bertscore_f1"]),
        d_bert_cls=_stat_cls(md["d_bertscore_f1"]),
        d_label_macro_f1=_fmt_delta(md["d_label_macro_f1"]),
        d_label_cls=_stat_cls(md["d_label_macro_f1"]),
        schema_delta=_fmt_delta(schema["delta"]),
        schema_cls=_stat_cls(schema["delta"]),
        win_rate=_fmt(win_rate),
        win_cls=(
            "good" if (win_rate is not None and win_rate > 0.5)
            else "bad" if (win_rate is not None and win_rate < 0.5)
            else ""
        ),
        rows=_render_rows(rows),
    )
    path.write_text(html, encoding="utf-8")


def _update_manifest(results_dir: Path, entry: dict[str, Any]) -> None:
    manifest_path = results_dir / "gate1-dashboard-manifest.json"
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


def run_gate1_dashboard(
    results_dir: str | Path,
    *,
    runs_dir: str | Path = "data/runs",
    episodes_dir: str | Path = "data/episodes",
    faithfulness_report: str | Path | None = None,
    coverage_report: str | Path | None = None,
    bertscore_report: str | Path | None = None,
    label_agreement_report: str | Path | None = None,
    schema_report: str | Path | None = None,
    judge_report: str | Path | None = None,
    output_html: bool = True,
    output_csv: bool = True,
) -> None:
    """Aggregate Gate 1 metric reports into a per-title rag_on-vs-control delta dashboard."""
    results_dir = Path(results_dir)
    runs_dir = Path(runs_dir)
    episodes_dir = Path(episodes_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    def _resolve(explicit: str | Path | None, prefix: str, label: str) -> Path | None:
        if explicit is not None:
            return Path(explicit)
        found = _latest(results_dir, prefix)
        if found:
            _print(f"[eval][gate1-dashboard] Auto-discovered {label}: {found.name}")
        else:
            _print(f"[eval][gate1-dashboard] No {label} report found — column(s) will be empty.")
        return found

    faith_path = _resolve(faithfulness_report, "gate1-faithfulness", "faithfulness")
    cov_path = _resolve(coverage_report, "gate1-coverage", "coverage")
    bert_path = _resolve(bertscore_report, "gate1-bertscore", "bertscore")
    label_path = _resolve(label_agreement_report, "gate1-label-agreement", "label-agreement")
    schema_path = _resolve(schema_report, "gate1-schema", "schema")
    judge_path = _resolve(judge_report, "gate1-judge", "judge")

    sources_used: list[str] = []

    faith_idx: dict[str, dict[str, dict[str, Any]]] = {}
    cov_idx: dict[str, dict[str, Any]] = {}
    bert_idx: dict[str, dict[str, Any]] = {}
    label_idx: dict[str, dict[str, Any]] = {}
    schema_per_title: dict[str, dict[str, bool]] = {}
    schema_pass_rate: dict[str, float | None] = {"rag_on": None, "control": None}
    judge_idx: dict[str, str] = {}
    judge_summary: dict[str, Any] = {
        "win_rate": None,
        "rag_on_wins": 0,
        "control_wins": 0,
        "ties": 0,
        "calibrated": False,
        "note": None,
    }
    genre_lookup: dict[str, str] = {}

    def _collect_genres(runs: list[dict[str, Any]]) -> None:
        for run in runs:
            pid, genre = run.get("project_id"), run.get("genre")
            if pid and genre and pid not in genre_lookup:
                genre_lookup[pid] = str(genre)

    if faith_path:
        try:
            report = _load_json(faith_path)
            faith_idx = _parse_faithfulness(report)
            _collect_genres(report.get("runs", []))
            sources_used.append(faith_path.name)
        except Exception as exc:
            logger.warning("Could not read faithfulness report: %s", exc)

    if cov_path:
        try:
            report = _load_json(cov_path)
            cov_idx = _parse_coverage(report)
            _collect_genres(report.get("runs", []))
            sources_used.append(cov_path.name)
        except Exception as exc:
            logger.warning("Could not read coverage report: %s", exc)

    if bert_path:
        try:
            report = _load_json(bert_path)
            bert_idx = _parse_bertscore(report)
            _collect_genres(report.get("runs", []))
            sources_used.append(bert_path.name)
        except Exception as exc:
            logger.warning("Could not read bertscore report: %s", exc)

    if label_path:
        try:
            report = _load_json(label_path)
            label_idx = _parse_label_agreement(report)
            _collect_genres(report.get("runs", []))
            sources_used.append(label_path.name)
        except Exception as exc:
            logger.warning("Could not read label-agreement report: %s", exc)

    if schema_path:
        try:
            report = _load_json(schema_path)
            config_by_run_id = _config_by_run_id(runs_dir)
            schema_per_title, schema_pass_rate = _parse_schema(report, config_by_run_id)
            sources_used.append(schema_path.name)
        except Exception as exc:
            logger.warning("Could not read schema report: %s", exc)

    if judge_path:
        try:
            report = _load_json(judge_path)
            judge_idx = _parse_judge(report)
            _collect_genres(report.get("runs", []))
            js = report.get("summary", {})
            judge_summary = {
                "win_rate": js.get("win_rate"),
                "rag_on_wins": js.get("rag_on_wins", 0),
                "control_wins": js.get("control_wins", 0),
                "ties": js.get("ties", 0),
                "calibrated": report.get("calibrated", False),
                "note": report.get("interpretation"),
            }
            sources_used.append(judge_path.name)
        except Exception as exc:
            logger.warning("Could not read judge report: %s", exc)

    # --- build rows ---
    rows = _build_rows(
        faith_idx, cov_idx, bert_idx, label_idx, schema_per_title, judge_idx, episodes_dir
    )
    for row in rows:
        if not row["genre"]:
            row["genre"] = genre_lookup.get(row["project_id"], "")

    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    run_at = datetime.now(tz=timezone.utc).isoformat()

    meta: dict[str, Any] = {
        "run_at": run_at,
        "gate": "gate1",
        "metric": "dashboard",
        "runs_dir": str(runs_dir.resolve()),
        "episodes_dir": str(episodes_dir.resolve()),
        "sources": sources_used,
    }

    summary = _build_summary(rows, schema_pass_rate, judge_summary, sources_used)

    # --- write outputs ---
    json_out = results_dir / f"gate1-dashboard-{ts}.json"
    _write_json(json_out, rows, meta, summary)
    _print(f"[eval][gate1-dashboard] JSON written: {json_out}")

    csv_name = None
    if output_csv:
        csv_out = results_dir / f"gate1-dashboard-{ts}.csv"
        _write_csv(csv_out, rows)
        csv_name = csv_out.name
        _print(f"[eval][gate1-dashboard] CSV written:  {csv_out}")

    html_name = None
    if output_html:
        html_out = results_dir / f"gate1-dashboard-{ts}.html"
        _write_html(html_out, rows, meta, summary)
        html_name = html_out.name
        _print(f"[eval][gate1-dashboard] HTML written: {html_out}")

    # --- manifest ---
    _update_manifest(
        results_dir,
        {
            "run_at": run_at,
            "json": json_out.name,
            "csv": csv_name,
            "html": html_name,
            "sources": sources_used,
            "total_titles": summary["total_titles"],
            "titles_with_all_metrics": summary["titles_with_all_metrics"],
            "schema_rate_delta": summary["schema_rate"]["delta"],
            "judge_win_rate": summary["judge"]["win_rate"],
        },
    )

    # --- print summary ---
    md = summary["mean_deltas"]
    _print(
        f"\n[eval][gate1-dashboard] {summary['total_titles']} title(s)  |  "
        f"{summary['titles_with_all_metrics']} with all metrics"
    )
    _print(f"  mean d AlignScore     : {_fmt_delta(md['d_alignscore'])}")
    _print(f"  mean d SummaC         : {_fmt_delta(md['d_summac'])}")
    _print(f"  mean d Coverage       : {_fmt_delta(md['d_coverage'])}")
    _print(f"  mean d BERTScore F1   : {_fmt_delta(md['d_bertscore_f1'])}")
    _print(f"  mean d Label macro-F1 : {_fmt_delta(md['d_label_macro_f1'])}")
    _print(
        f"  schema-rate delta     : {_fmt_delta(summary['schema_rate']['delta'])} "
        f"(rag_on={_fmt(summary['schema_rate']['rag_on'])}, "
        f"control={_fmt(summary['schema_rate']['control'])})"
    )
    _print(
        f"  judge win-rate        : {_fmt(summary['judge']['win_rate'])} "
        "(screening-only / uncalibrated)"
    )
