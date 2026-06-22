"""Tests for eval.gates.gate1.dashboard (issue #339).

All tests use synthetic JSON fixtures — no ML models are loaded.
"""
from __future__ import annotations

import csv as _csv
import json
from pathlib import Path

import pytest

from eval.gates.gate1.dashboard import (
    _build_rows,
    _config_by_run_id,
    _delta,
    _parse_bertscore,
    _parse_coverage,
    _parse_faithfulness,
    _parse_judge,
    _parse_label_agreement,
    _parse_schema,
    _run_label_macro_f1,
    run_gate1_dashboard,
)


# ---------------------------------------------------------------------------
# Minimal synthetic fixtures
# ---------------------------------------------------------------------------

FAITH_REPORT = {
    "gate": "gate1",
    "runs": [
        {"run_id": "run-on", "project_id": "proj001", "config": "rag_on", "genre": "fantasy",
         "alignscore_mean": 0.85, "summac_mean": 0.60},
        {"run_id": "run-ctrl", "project_id": "proj001", "config": "control", "genre": "fantasy",
         "alignscore_mean": 0.80, "summac_mean": 0.55},
        {"run_id": "run-on", "project_id": "proj002", "config": "rag_on", "genre": "action",
         "alignscore_mean": 0.70, "summac_mean": 0.40},
        {"run_id": "run-ctrl", "project_id": "proj002", "config": "control", "genre": "action",
         "alignscore_mean": 0.75, "summac_mean": 0.45},
        # proj003 only present in rag_on → delta should be None
        {"run_id": "run-on", "project_id": "proj003", "config": "rag_on", "genre": "romance",
         "alignscore_mean": 0.90, "summac_mean": 0.65},
    ],
}

COV_REPORT = {
    "gate": "gate1",
    "runs": [
        {"project_id": "proj001", "config": "rag_on", "genre": "fantasy", "coverage_score": 0.72},
        {"project_id": "proj001", "config": "control", "genre": "fantasy", "coverage_score": 0.60},
        {"project_id": "proj002", "config": "rag_on", "genre": "action", "coverage_score": 0.50},
        {"project_id": "proj002", "config": "control", "genre": "action", "coverage_score": 0.55},
    ],
}

BERT_REPORT = {
    "gate": "gate1",
    "runs": [
        {"project_id": "proj001", "config": "rag_on", "genre": "fantasy",
         "bertscore_precision": 0.8, "bertscore_recall": 0.8, "bertscore_f1": 0.82},
        {"project_id": "proj001", "config": "control", "genre": "fantasy",
         "bertscore_precision": 0.7, "bertscore_recall": 0.7, "bertscore_f1": 0.78},
        # proj002 control has None f1 (skipped) → delta None
        {"project_id": "proj002", "config": "rag_on", "genre": "action", "bertscore_f1": 0.60},
        {"project_id": "proj002", "config": "control", "genre": "action", "bertscore_f1": None},
    ],
}

LABEL_REPORT = {
    "gate": "gate1",
    "runs": [
        {"project_id": "proj001", "config": "rag_on", "genre": "fantasy", "fields": {
            "hook_type": {"accuracy": 0.9, "macro_f1": 0.80},
            "adaptation_action": {"accuracy": 0.8, "macro_f1": 0.70},
            "scene_purpose": {"accuracy": 0.85, "macro_f1": 0.90},
        }},
        {"project_id": "proj001", "config": "control", "genre": "fantasy", "fields": {
            "hook_type": {"accuracy": 0.7, "macro_f1": 0.60},
            "adaptation_action": {"accuracy": 0.6, "macro_f1": 0.50},
            # scene_purpose macro_f1 None → excluded from the per-run mean
            "scene_purpose": {"accuracy": None, "macro_f1": None},
        }},
    ],
}

# Schema report: flat results, run_id maps to config via manifests.
SCHEMA_REPORT = {
    "gate": "gate1",
    "summary": {"total": 4, "passed": 3, "failed": 1, "pass_rate": 0.75},
    "results": [
        {"run_id": "run-on", "file": "proj001.json", "valid": True},
        {"run_id": "run-on", "file": "proj002.json", "valid": True},
        {"run_id": "run-ctrl", "file": "proj001.json", "valid": True},
        {"run_id": "run-ctrl", "file": "proj002.json", "valid": False},
    ],
}

JUDGE_REPORT = {
    "gate": "gate1",
    "calibrated": False,
    "interpretation": "UNCALIBRATED / screening-only note.",
    "summary": {
        "total_pairs": 2,
        "rag_on_wins": 1,
        "control_wins": 0,
        "ties": 1,
        "win_rate": 1.0,
    },
    "runs": [
        {"project_id": "proj001", "winner": "rag_on", "genre": "fantasy"},
        {"project_id": "proj002", "winner": "tie", "genre": "action"},
    ],
}

EP01_JSON = {"project_id": "proj001", "title": "First Title", "genre": "fantasy", "scenes": []}
EP02_JSON = {"project_id": "proj002", "title": "Second Title", "genre": "action", "scenes": []}


# ---------------------------------------------------------------------------
# Fixture writers
# ---------------------------------------------------------------------------


def _write_reports(results_dir: Path) -> None:
    (results_dir / "gate1-faithfulness-20260618T000001.json").write_text(
        json.dumps(FAITH_REPORT), encoding="utf-8")
    (results_dir / "gate1-coverage-20260618T000002.json").write_text(
        json.dumps(COV_REPORT), encoding="utf-8")
    (results_dir / "gate1-bertscore-20260618T000003.json").write_text(
        json.dumps(BERT_REPORT), encoding="utf-8")
    (results_dir / "gate1-label-agreement-20260618T000004.json").write_text(
        json.dumps(LABEL_REPORT), encoding="utf-8")
    (results_dir / "gate1-schema-20260618T000005.json").write_text(
        json.dumps(SCHEMA_REPORT), encoding="utf-8")
    (results_dir / "gate1-judge-20260618T000006.json").write_text(
        json.dumps(JUDGE_REPORT), encoding="utf-8")


def _write_runs(runs_dir: Path) -> None:
    (runs_dir / "run-on").mkdir(parents=True)
    (runs_dir / "run-ctrl").mkdir(parents=True)
    (runs_dir / "run-on" / "manifest.json").write_text(
        json.dumps({"run_id": "run-on", "config": "rag_on"}), encoding="utf-8")
    (runs_dir / "run-ctrl" / "manifest.json").write_text(
        json.dumps({"run_id": "run-ctrl", "config": "control"}), encoding="utf-8")


def _write_episodes(episodes_dir: Path) -> None:
    (episodes_dir / "proj001.json").write_text(json.dumps(EP01_JSON), encoding="utf-8")
    (episodes_dir / "proj002.json").write_text(json.dumps(EP02_JSON), encoding="utf-8")


# ---------------------------------------------------------------------------
# Unit tests — parsers / split-by-config
# ---------------------------------------------------------------------------


def test_parse_faithfulness_splits_by_config() -> None:
    idx = _parse_faithfulness(FAITH_REPORT)
    assert idx["proj001"]["rag_on"]["alignscore_mean"] == pytest.approx(0.85)
    assert idx["proj001"]["control"]["summac_mean"] == pytest.approx(0.55)
    # proj003 only has rag_on
    assert "control" not in idx["proj003"]


def test_parse_coverage_keyed_by_project_and_config() -> None:
    idx = _parse_coverage(COV_REPORT)
    assert idx["proj001"]["rag_on"] == pytest.approx(0.72)
    assert idx["proj002"]["control"] == pytest.approx(0.55)


def test_parse_bertscore_uses_f1_and_keeps_none() -> None:
    idx = _parse_bertscore(BERT_REPORT)
    assert idx["proj001"]["rag_on"] == pytest.approx(0.82)
    assert idx["proj002"]["control"] is None  # skipped f1


def test_run_label_macro_f1_means_non_none() -> None:
    run = LABEL_REPORT["runs"][0]  # rag_on: 0.80, 0.70, 0.90
    assert _run_label_macro_f1(run) == pytest.approx((0.80 + 0.70 + 0.90) / 3)
    run_ctrl = LABEL_REPORT["runs"][1]  # control: 0.60, 0.50, None → mean of two
    assert _run_label_macro_f1(run_ctrl) == pytest.approx((0.60 + 0.50) / 2)


def test_parse_label_agreement_per_config() -> None:
    idx = _parse_label_agreement(LABEL_REPORT)
    assert idx["proj001"]["rag_on"] == pytest.approx((0.80 + 0.70 + 0.90) / 3)
    assert idx["proj001"]["control"] == pytest.approx((0.60 + 0.50) / 2)


def test_parse_judge_passthrough_winner() -> None:
    idx = _parse_judge(JUDGE_REPORT)
    assert idx["proj001"] == "rag_on"
    assert idx["proj002"] == "tie"


def test_delta_helper() -> None:
    assert _delta(0.85, 0.80) == pytest.approx(0.05)
    assert _delta(0.70, None) is None
    assert _delta(None, 0.5) is None


# ---------------------------------------------------------------------------
# Unit tests — schema per-config pass rate + run_id→config mapping
# ---------------------------------------------------------------------------


def test_config_by_run_id_from_manifests(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    _write_runs(runs_dir)
    mapping = _config_by_run_id(runs_dir)
    assert mapping == {"run-on": "rag_on", "run-ctrl": "control"}


def test_parse_schema_per_config_pass_rate() -> None:
    config_by_run_id = {"run-on": "rag_on", "run-ctrl": "control"}
    per_title, pass_rate = _parse_schema(SCHEMA_REPORT, config_by_run_id)
    # rag_on: both valid → 1.0 ; control: 1 of 2 valid → 0.5
    assert pass_rate["rag_on"] == pytest.approx(1.0)
    assert pass_rate["control"] == pytest.approx(0.5)
    # per-title booleans keyed by file stem == project_id
    assert per_title["proj001"]["rag_on"] is True
    assert per_title["proj002"]["control"] is False


def test_parse_schema_unmapped_run_id_ignored() -> None:
    # run_id not in mapping → entry skipped, no crash
    per_title, pass_rate = _parse_schema(SCHEMA_REPORT, {})
    assert per_title == {}
    assert pass_rate["rag_on"] is None
    assert pass_rate["control"] is None


# ---------------------------------------------------------------------------
# Unit tests — _build_rows delta computation
# ---------------------------------------------------------------------------


def test_build_rows_computes_deltas(tmp_path: Path) -> None:
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    _write_episodes(episodes_dir)

    faith = _parse_faithfulness(FAITH_REPORT)
    cov = _parse_coverage(COV_REPORT)
    bert = _parse_bertscore(BERT_REPORT)
    label = _parse_label_agreement(LABEL_REPORT)
    schema_per_title, _ = _parse_schema(SCHEMA_REPORT, {"run-on": "rag_on", "run-ctrl": "control"})
    judge = _parse_judge(JUDGE_REPORT)

    rows = _build_rows(faith, cov, bert, label, schema_per_title, judge, episodes_dir)
    by_id = {r["project_id"]: r for r in rows}

    # proj001: align 0.85-0.80=0.05
    assert by_id["proj001"]["d_alignscore"] == pytest.approx(0.05)
    assert by_id["proj001"]["d_coverage"] == pytest.approx(0.72 - 0.60)
    assert by_id["proj001"]["d_bertscore_f1"] == pytest.approx(0.82 - 0.78)
    assert by_id["proj001"]["title"] == "First Title"
    assert by_id["proj001"]["judge_winner"] == "rag_on"

    # proj002: bertscore control None → delta None
    assert by_id["proj002"]["d_bertscore_f1"] is None
    assert by_id["proj002"]["judge_winner"] == "tie"

    # proj003: only rag_on present → all deltas None, title falls back to id
    assert by_id["proj003"]["d_alignscore"] is None
    assert by_id["proj003"]["title"] == "proj003"


def test_build_rows_keeps_raw_values(tmp_path: Path) -> None:
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    faith = _parse_faithfulness(FAITH_REPORT)
    rows = _build_rows(faith, {}, {}, {}, {}, {}, episodes_dir)
    by_id = {r["project_id"]: r for r in rows}
    assert by_id["proj001"]["raw"]["alignscore"]["rag_on"] == pytest.approx(0.85)
    assert by_id["proj001"]["raw"]["alignscore"]["control"] == pytest.approx(0.80)


# ---------------------------------------------------------------------------
# Integration tests — run_gate1_dashboard
# ---------------------------------------------------------------------------


def _setup(tmp_path: Path) -> tuple[Path, Path, Path]:
    results_dir = tmp_path / "results"
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    results_dir.mkdir()
    episodes_dir.mkdir()
    _write_reports(results_dir)
    _write_runs(runs_dir)
    _write_episodes(episodes_dir)
    return results_dir, runs_dir, episodes_dir


def test_run_dashboard_produces_all_outputs(tmp_path: Path) -> None:
    results_dir, runs_dir, episodes_dir = _setup(tmp_path)
    run_gate1_dashboard(results_dir=results_dir, runs_dir=runs_dir, episodes_dir=episodes_dir)

    json_snapshots = [p for p in results_dir.glob("gate1-dashboard-*.json") if "manifest" not in p.name]
    assert len(json_snapshots) == 1
    assert len(list(results_dir.glob("gate1-dashboard-*.csv"))) == 1
    assert len(list(results_dir.glob("gate1-dashboard-*.html"))) == 1


def test_run_dashboard_json_structure(tmp_path: Path) -> None:
    results_dir, runs_dir, episodes_dir = _setup(tmp_path)
    run_gate1_dashboard(results_dir=results_dir, runs_dir=runs_dir, episodes_dir=episodes_dir)

    out = json.loads(
        next(p for p in results_dir.glob("gate1-dashboard-*.json") if "manifest" not in p.name)
        .read_text(encoding="utf-8")
    )
    assert "summary" in out and "titles" in out
    summ = out["summary"]
    assert summ["total_titles"] == 3  # proj001, proj002, proj003
    assert summ["mean_deltas"]["d_alignscore"] is not None
    # schema rate: rag_on 1.0, control 0.5, delta 0.5
    assert summ["schema_rate"]["rag_on"] == pytest.approx(1.0)
    assert summ["schema_rate"]["control"] == pytest.approx(0.5)
    assert summ["schema_rate"]["delta"] == pytest.approx(0.5)
    # judge passthrough
    assert summ["judge"]["win_rate"] == pytest.approx(1.0)
    assert summ["judge"]["rag_on_wins"] == 1
    assert summ["judge"]["ties"] == 1
    assert summ["judge"]["calibrated"] is False
    assert summ["judge"]["note"]


def test_run_dashboard_csv_one_row_per_title(tmp_path: Path) -> None:
    results_dir, runs_dir, episodes_dir = _setup(tmp_path)
    run_gate1_dashboard(results_dir=results_dir, runs_dir=runs_dir, episodes_dir=episodes_dir)

    csv_path = next(results_dir.glob("gate1-dashboard-*.csv"))
    with csv_path.open(encoding="utf-8") as fh:
        rows = list(_csv.DictReader(fh))
    assert len(rows) == 3
    assert {r["project_id"] for r in rows} == {"proj001", "proj002", "proj003"}
    by_id = {r["project_id"]: r for r in rows}
    assert by_id["proj001"]["d_alignscore"].startswith("+")
    assert by_id["proj003"]["d_alignscore"] == "—"


def test_run_dashboard_html_contains_title_and_heading(tmp_path: Path) -> None:
    results_dir, runs_dir, episodes_dir = _setup(tmp_path)
    run_gate1_dashboard(results_dir=results_dir, runs_dir=runs_dir, episodes_dir=episodes_dir)

    html = next(results_dir.glob("gate1-dashboard-*.html")).read_text(encoding="utf-8")
    assert "Gate 1 Dashboard" in html
    assert "First Title" in html
    assert "proj001" in html
    assert "screening-only" in html.lower()  # judge caveat banner


def test_run_dashboard_no_csv(tmp_path: Path) -> None:
    results_dir, runs_dir, episodes_dir = _setup(tmp_path)
    run_gate1_dashboard(
        results_dir=results_dir, runs_dir=runs_dir, episodes_dir=episodes_dir, output_csv=False
    )
    assert len(list(results_dir.glob("gate1-dashboard-*.csv"))) == 0
    json_snapshots = [p for p in results_dir.glob("gate1-dashboard-*.json") if "manifest" not in p.name]
    assert len(json_snapshots) == 1


def test_run_dashboard_no_html(tmp_path: Path) -> None:
    results_dir, runs_dir, episodes_dir = _setup(tmp_path)
    run_gate1_dashboard(
        results_dir=results_dir, runs_dir=runs_dir, episodes_dir=episodes_dir, output_html=False
    )
    assert len(list(results_dir.glob("gate1-dashboard-*.html"))) == 0


def test_run_dashboard_updates_manifest_across_runs(tmp_path: Path) -> None:
    results_dir, runs_dir, episodes_dir = _setup(tmp_path)
    run_gate1_dashboard(results_dir=results_dir, runs_dir=runs_dir, episodes_dir=episodes_dir)
    run_gate1_dashboard(results_dir=results_dir, runs_dir=runs_dir, episodes_dir=episodes_dir)

    manifest = json.loads(
        (results_dir / "gate1-dashboard-manifest.json").read_text(encoding="utf-8")
    )
    assert len(manifest) == 2
    assert manifest[0]["total_titles"] == 3
    assert manifest[0]["schema_rate_delta"] == pytest.approx(0.5)


def test_run_dashboard_zero_reports_graceful(tmp_path: Path) -> None:
    results_dir = tmp_path / "results"
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    results_dir.mkdir()
    runs_dir.mkdir()
    episodes_dir.mkdir()
    # No metric reports at all.
    run_gate1_dashboard(results_dir=results_dir, runs_dir=runs_dir, episodes_dir=episodes_dir)

    out = json.loads(
        next(p for p in results_dir.glob("gate1-dashboard-*.json") if "manifest" not in p.name)
        .read_text(encoding="utf-8")
    )
    assert out["summary"]["total_titles"] == 0
    assert out["summary"]["mean_deltas"]["d_alignscore"] is None
    assert out["summary"]["schema_rate"]["delta"] is None
    assert out["summary"]["judge"]["win_rate"] is None
    assert out["titles"] == []


def test_run_dashboard_explicit_report_paths(tmp_path: Path) -> None:
    results_dir = tmp_path / "results"
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    other_dir = tmp_path / "other"
    results_dir.mkdir()
    episodes_dir.mkdir()
    other_dir.mkdir()
    _write_runs(runs_dir)
    _write_episodes(episodes_dir)

    faith_path = other_dir / "faith.json"
    faith_path.write_text(json.dumps(FAITH_REPORT), encoding="utf-8")

    run_gate1_dashboard(
        results_dir=results_dir,
        runs_dir=runs_dir,
        episodes_dir=episodes_dir,
        faithfulness_report=faith_path,
    )
    out = json.loads(
        next(p for p in results_dir.glob("gate1-dashboard-*.json") if "manifest" not in p.name)
        .read_text(encoding="utf-8")
    )
    by_id = {r["project_id"]: r for r in out["titles"]}
    assert by_id["proj001"]["d_alignscore"] == pytest.approx(0.05)
