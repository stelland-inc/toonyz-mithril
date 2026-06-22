"""Tests for eval.gates.gate0.dashboard (issue #315).

All tests use synthetic data — no ML models are loaded.
"""
from __future__ import annotations

import csv as _csv
import json
from pathlib import Path

import pytest

from eval.gates.gate0.dashboard import (
    _build_rows,
    _parse_coverage,
    _parse_faithfulness,
    _parse_review_queue,
    _parse_schema,
    run_dashboard,
)


# ---------------------------------------------------------------------------
# Minimal synthetic fixtures
# ---------------------------------------------------------------------------

SCHEMA_REPORT_ALL_PASS = {
    "run_at": "2026-06-18T00:00:00+00:00",
    "total": 2,
    "passed": 2,
    "failed": 0,
    "errors": [],
}

SCHEMA_REPORT_ONE_FAIL = {
    "run_at": "2026-06-18T00:00:00+00:00",
    "total": 2,
    "passed": 1,
    "failed": 1,
    "errors": [{"file": "ep02.json", "error": "validation error"}],
}

FAITH_REPORT = {
    "run_at": "2026-06-18T00:00:00+00:00",
    "batches": [
        {
            "project_id": "proj001",
            "n_scenes": 3,
            "n_scored": 3,
            "alignscore_mean": 0.82,
            "summac_mean": 0.60,
            "scenes": [],
        },
        {
            "project_id": "proj002",
            "n_scenes": 2,
            "n_scored": 2,
            "alignscore_mean": 0.55,
            "summac_mean": 0.30,
            "scenes": [],
        },
    ],
}

COV_REPORT = {
    "run_at": "2026-06-18T00:00:00+00:00",
    "batches": [
        {
            "project_id": "proj001",
            "n_scenes": 3,
            "n_scored": 3,
            "coverage_mean": 0.75,
            "scenes": [],
        },
        {
            "project_id": "proj002",
            "n_scenes": 2,
            "n_scored": 2,
            "coverage_mean": 0.40,
            "scenes": [],
        },
    ],
}

RQ_REPORT = {
    "run_at": "2026-06-18T00:00:00+00:00",
    "review_queue": [
        {"priority": "P1-both", "project_id": "proj002", "scene_id": "proj002-s01", "scene_order": 1},
        {"priority": "P3-coverage", "project_id": "proj002", "scene_id": "proj002-s02", "scene_order": 2},
    ],
}

EP01_JSON = {
    "project_id": "proj001",
    "title": "First Title",
    "media_type": "webnovel",
    "genre": "fantasy",
    "translation_meta": {
        "translator_model": "gemini-2.0-flash-001",
        "translated_at": "2026-06-18T00:00:00+00:00",
        "spot_check_status": "passed",
    },
    "scenes": [
        {
            "scene_id": "ep01-s01",
            "source_range": "1-10",
            "scene_order": 1,
            "scene_summary": "Intro",
            "scene_purpose": "intro",
            "main_emotion": "curiosity",
            "hook_strength_score": 4,
            "visual_potential_score": 3,
            "hook_type": "H01",
            "cliffhanger_type": "none",
            "media_grammar": "MG_N01",
            "shortform_bracket": "15s",
            "viewer_question": "Who is this?",
            "must_keep_element": "The hero",
            "evidence": "Opening scene",
            "adaptation_action": "keep",
            "target_format": "15s",
            "format_role": "hook",
            "adaptation_priority": "high",
            "spoiler_level": "none",
            "ai_confidence": 4,
            "labeler_status": "approved",
            "pd_decision": "approved",
        }
    ],
}

EP02_JSON = {
    "project_id": "proj002",
    "title": "Second Title",
    "media_type": "webnovel",
    "genre": "action",
    "scenes": [
        {
            "scene_id": "ep02-s01",
            "source_range": "1-5",
            "scene_order": 1,
            "scene_summary": "Battle",
            "scene_purpose": "battle",
            "main_emotion": "tension",
            "hook_strength_score": 5,
            "visual_potential_score": 5,
            "hook_type": "H02",
            "cliffhanger_type": "CF01",
            "media_grammar": "MG_N02",
            "shortform_bracket": "30s",
            "viewer_question": "Will they win?",
            "must_keep_element": "The fight",
            "evidence": "Battle scene",
            "adaptation_action": "visualize",
            "target_format": "30s",
            "format_role": "climax",
            "adaptation_priority": "high",
            "spoiler_level": "minor",
            "ai_confidence": 5,
            "labeler_status": "approved",
            "pd_decision": "approved",
        }
    ],
}


# ---------------------------------------------------------------------------
# Helpers to write episode files
# ---------------------------------------------------------------------------


def _write_episodes(dataset_dir: Path) -> None:
    (dataset_dir / "ep01.json").write_text(json.dumps(EP01_JSON), encoding="utf-8")
    (dataset_dir / "ep02.json").write_text(json.dumps(EP02_JSON), encoding="utf-8")


def _write_reports(results_dir: Path) -> None:
    (results_dir / "schema-20260618T000001.json").write_text(
        json.dumps(SCHEMA_REPORT_ALL_PASS), encoding="utf-8"
    )
    (results_dir / "faithfulness-20260618T000002.json").write_text(
        json.dumps(FAITH_REPORT), encoding="utf-8"
    )
    (results_dir / "coverage-20260618T000003.json").write_text(
        json.dumps(COV_REPORT), encoding="utf-8"
    )
    (results_dir / "review-queue-20260618T000004.json").write_text(
        json.dumps(RQ_REPORT), encoding="utf-8"
    )


# ---------------------------------------------------------------------------
# Unit tests — parsers
# ---------------------------------------------------------------------------


def test_parse_schema_all_pass() -> None:
    failed = _parse_schema(SCHEMA_REPORT_ALL_PASS)
    assert failed == {}


def test_parse_schema_one_fail() -> None:
    failed = _parse_schema(SCHEMA_REPORT_ONE_FAIL)
    assert "ep02" in failed  # keyed by filename stem, not project_id
    assert failed["ep02"] is False


def test_parse_faithfulness_keys() -> None:
    idx = _parse_faithfulness(FAITH_REPORT)
    assert "proj001" in idx and "proj002" in idx


def test_parse_faithfulness_values() -> None:
    idx = _parse_faithfulness(FAITH_REPORT)
    assert idx["proj001"]["alignscore_mean"] == pytest.approx(0.82)
    assert idx["proj002"]["summac_mean"] == pytest.approx(0.30)
    assert idx["proj001"]["n_scored_faith"] == 3


def test_parse_coverage_values() -> None:
    idx = _parse_coverage(COV_REPORT)
    assert idx["proj001"]["coverage_mean"] == pytest.approx(0.75)
    assert idx["proj002"]["coverage_mean"] == pytest.approx(0.40)


def test_parse_review_queue_counts() -> None:
    idx = _parse_review_queue(RQ_REPORT)
    assert idx["proj002"]["flagged_p1"] == 1
    assert idx["proj002"]["flagged_p3"] == 1
    assert idx["proj002"]["total_flagged"] == 2
    assert "proj001" not in idx


# ---------------------------------------------------------------------------
# Unit tests — _build_rows
# ---------------------------------------------------------------------------


def test_build_rows_returns_one_row_per_episode(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    dataset_dir.mkdir()
    _write_episodes(dataset_dir)

    faith_idx = _parse_faithfulness(FAITH_REPORT)
    cov_idx = _parse_coverage(COV_REPORT)
    rq_idx = _parse_review_queue(RQ_REPORT)

    rows = _build_rows(dataset_dir, {}, faith_idx, cov_idx, rq_idx)
    assert len(rows) == 2


def test_build_rows_sorted_by_project_id(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    dataset_dir.mkdir()
    _write_episodes(dataset_dir)

    rows = _build_rows(dataset_dir, {}, {}, {}, {})
    # ep01.json (proj001) sorts before ep02.json (proj002)
    assert rows[0]["project_id"] == "proj001"
    assert rows[1]["project_id"] == "proj002"


def test_build_rows_schema_valid_field(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    dataset_dir.mkdir()
    _write_episodes(dataset_dir)

    schema_failed = _parse_schema(SCHEMA_REPORT_ONE_FAIL)
    rows = _build_rows(dataset_dir, schema_failed, {}, {}, {})
    ep_map = {r["project_id"]: r for r in rows}
    assert ep_map["proj001"]["schema_valid"] is True
    assert ep_map["proj002"]["schema_valid"] is False


def test_build_rows_spot_check_status(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    dataset_dir.mkdir()
    _write_episodes(dataset_dir)

    rows = _build_rows(dataset_dir, {}, {}, {}, {})
    ep_map = {r["project_id"]: r for r in rows}
    assert ep_map["proj001"]["spot_check_status"] == "passed"
    assert ep_map["proj002"]["spot_check_status"] == "pending"  # no translation_meta


def test_build_rows_flag_counts(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    dataset_dir.mkdir()
    _write_episodes(dataset_dir)

    rq_idx = _parse_review_queue(RQ_REPORT)
    rows = _build_rows(dataset_dir, {}, {}, {}, rq_idx)
    ep_map = {r["project_id"]: r for r in rows}
    assert ep_map["proj001"]["total_flagged"] == 0
    assert ep_map["proj002"]["total_flagged"] == 2
    assert ep_map["proj002"]["flagged_p1"] == 1


def test_build_rows_metrics_present(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    dataset_dir.mkdir()
    _write_episodes(dataset_dir)

    faith_idx = _parse_faithfulness(FAITH_REPORT)
    cov_idx = _parse_coverage(COV_REPORT)
    rows = _build_rows(dataset_dir, {}, faith_idx, cov_idx, {})
    ep_map = {r["project_id"]: r for r in rows}
    assert ep_map["proj001"]["alignscore_mean"] == pytest.approx(0.82)
    assert ep_map["proj001"]["coverage_mean"] == pytest.approx(0.75)
    assert ep_map["proj002"]["summac_mean"] == pytest.approx(0.30)


# ---------------------------------------------------------------------------
# Integration tests — run_dashboard
# ---------------------------------------------------------------------------


def test_run_dashboard_produces_all_outputs(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    results_dir = tmp_path / "results"
    dataset_dir.mkdir()
    results_dir.mkdir()
    _write_episodes(dataset_dir)
    _write_reports(results_dir)

    run_dashboard(dataset_dir=dataset_dir, results_dir=results_dir)

    # manifest also matches dashboard-*.json, so exclude it explicitly
    json_snapshots = [p for p in results_dir.glob("dashboard-*.json") if "manifest" not in p.name]
    assert len(json_snapshots) == 1
    assert len(list(results_dir.glob("dashboard-*.csv"))) == 1
    assert len(list(results_dir.glob("dashboard-*.html"))) == 1


def test_run_dashboard_json_structure(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    results_dir = tmp_path / "results"
    dataset_dir.mkdir()
    results_dir.mkdir()
    _write_episodes(dataset_dir)
    _write_reports(results_dir)

    run_dashboard(dataset_dir=dataset_dir, results_dir=results_dir)

    out = json.loads(next(results_dir.glob("dashboard-*.json")).read_text(encoding="utf-8"))
    assert "summary" in out
    assert "batches" in out
    assert out["summary"]["total_episodes"] == 2
    assert out["summary"]["schema_valid"] == 2
    assert out["summary"]["episodes_with_flags"] == 1  # ep02 has flags


def test_run_dashboard_csv_has_all_episodes(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    results_dir = tmp_path / "results"
    dataset_dir.mkdir()
    results_dir.mkdir()
    _write_episodes(dataset_dir)
    _write_reports(results_dir)

    run_dashboard(dataset_dir=dataset_dir, results_dir=results_dir)

    csv_path = next(results_dir.glob("dashboard-*.csv"))
    with csv_path.open(encoding="utf-8") as fh:
        rows = list(_csv.DictReader(fh))
    assert len(rows) == 2
    ep_ids = {r["project_id"] for r in rows}
    assert ep_ids == {"proj001", "proj002"}


def test_run_dashboard_html_contains_episode_ids(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    results_dir = tmp_path / "results"
    dataset_dir.mkdir()
    results_dir.mkdir()
    _write_episodes(dataset_dir)
    _write_reports(results_dir)

    run_dashboard(dataset_dir=dataset_dir, results_dir=results_dir)

    html = next(results_dir.glob("dashboard-*.html")).read_text(encoding="utf-8")
    assert "proj001" in html
    assert "proj002" in html
    assert "Gate 0 Dashboard" in html


def test_run_dashboard_no_csv(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    results_dir = tmp_path / "results"
    dataset_dir.mkdir()
    results_dir.mkdir()
    _write_episodes(dataset_dir)
    _write_reports(results_dir)

    run_dashboard(dataset_dir=dataset_dir, results_dir=results_dir, output_csv=False)

    assert len(list(results_dir.glob("dashboard-*.csv"))) == 0
    json_snapshots = [p for p in results_dir.glob("dashboard-*.json") if "manifest" not in p.name]
    assert len(json_snapshots) == 1


def test_run_dashboard_no_html(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    results_dir = tmp_path / "results"
    dataset_dir.mkdir()
    results_dir.mkdir()
    _write_episodes(dataset_dir)
    _write_reports(results_dir)

    run_dashboard(dataset_dir=dataset_dir, results_dir=results_dir, output_html=False)

    assert len(list(results_dir.glob("dashboard-*.html"))) == 0


def test_run_dashboard_updates_manifest(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    results_dir = tmp_path / "results"
    dataset_dir.mkdir()
    results_dir.mkdir()
    _write_episodes(dataset_dir)
    _write_reports(results_dir)

    run_dashboard(dataset_dir=dataset_dir, results_dir=results_dir)
    run_dashboard(dataset_dir=dataset_dir, results_dir=results_dir)

    manifest = json.loads(
        (results_dir / "dashboard-manifest.json").read_text(encoding="utf-8")
    )
    assert len(manifest) == 2  # two runs → two entries


def test_run_dashboard_no_reports_still_runs(tmp_path: Path) -> None:
    """Works with zero metric reports — schema_valid defaults to True, metrics to None."""
    dataset_dir = tmp_path / "episodes"
    results_dir = tmp_path / "results"
    dataset_dir.mkdir()
    results_dir.mkdir()
    _write_episodes(dataset_dir)
    # No metric reports written

    run_dashboard(dataset_dir=dataset_dir, results_dir=results_dir)

    out = json.loads(next(results_dir.glob("dashboard-*.json")).read_text(encoding="utf-8"))
    assert out["summary"]["total_episodes"] == 2
    # All episodes valid by default (no schema errors to record)
    assert out["summary"]["schema_valid"] == 2
    for ep in out["batches"]:
        assert ep["alignscore_mean"] is None
        assert ep["coverage_mean"] is None


def test_run_dashboard_explicit_report_paths(tmp_path: Path) -> None:
    dataset_dir = tmp_path / "episodes"
    results_dir = tmp_path / "results"
    other_dir = tmp_path / "other"
    dataset_dir.mkdir()
    results_dir.mkdir()
    other_dir.mkdir()
    _write_episodes(dataset_dir)

    faith_path = other_dir / "faith.json"
    faith_path.write_text(json.dumps(FAITH_REPORT), encoding="utf-8")

    run_dashboard(
        dataset_dir=dataset_dir,
        results_dir=results_dir,
        faithfulness_report=faith_path,
    )

    out = json.loads(next(results_dir.glob("dashboard-*.json")).read_text(encoding="utf-8"))
    ep_map = {ep["project_id"]: ep for ep in out["batches"]}
    assert ep_map["proj001"]["alignscore_mean"] == pytest.approx(0.82)
