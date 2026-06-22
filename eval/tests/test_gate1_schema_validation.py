"""Tests for the Gate 1 schema validator (issue #336)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from eval.gates.gate1.schema import ModelRun, ModelScene
from eval.gates.gate1.schema_validator import run_schema_validation_gate1


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_scene(index: int, title: str = "Scene") -> ModelScene:
    return ModelScene(
        sceneIndex=index,
        sceneTitle=title,
        hookType="H01",
        adaptationAction=None,
        flattened_text=f"Scene {index} content covering the story beat.",
        clipCount=2,
    )


def _make_run(
    project_id: str = "IP_001",
    run_id: str = "rag_on_abc12345_20260618_143022",
    config: str = "rag_on",
) -> ModelRun:
    return ModelRun(
        run_id=run_id,
        config=config,  # type: ignore[arg-type]
        model="gemini-2.5-pro",
        git_sha="abc12345",
        project_id=project_id,
        genre="fantasy",
        rag_skipped=config == "control",
        captured_at=datetime.now(tz=timezone.utc),
        scenes=[_make_scene(0, "Opening"), _make_scene(1, "Climax")],
    )


def _write_run(run_dir: Path, project_id: str, run: ModelRun) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / f"{project_id}.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")


def _latest_report(results_dir: Path) -> dict:
    report_files = list(results_dir.glob("gate1-schema-*.json"))
    assert len(report_files) == 1
    return json.loads(report_files[0].read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_valid_run_passes(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    results_dir = tmp_path / "results"
    run_id = "rag_on_abc12345_20260618_143022"
    _write_run(runs_dir / run_id, "IP_001", _make_run(run_id=run_id))

    # No validation errors -> returns normally (no SystemExit).
    run_schema_validation_gate1(runs_dir=runs_dir, results_dir=results_dir)

    report = _latest_report(results_dir)
    assert report["gate"] == "gate1"
    assert report["metric"] == "schema_validation"
    assert report["summary"]["total"] == 1
    assert report["summary"]["passed"] == 1
    assert report["summary"]["failed"] == 0
    assert report["summary"]["pass_rate"] == pytest.approx(1.0)
    assert report["summary"]["parse_errors"] == 0
    assert report["errors"] == []
    assert report["results"][0]["valid"] is True


def test_malformed_json_is_recorded_as_error(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    results_dir = tmp_path / "results"
    run_subdir = runs_dir / "rag_on_abc12345_20260618_143022"
    run_subdir.mkdir(parents=True)
    (run_subdir / "IP_001.json").write_text("not valid json {{{{", encoding="utf-8")

    with pytest.raises(SystemExit) as exc_info:
        run_schema_validation_gate1(runs_dir=runs_dir, results_dir=results_dir)
    assert exc_info.value.code == 1

    report = _latest_report(results_dir)
    assert report["summary"]["total"] == 1
    assert report["summary"]["passed"] == 0
    assert report["summary"]["failed"] == 1
    assert report["summary"]["parse_errors"] == 1
    assert report["summary"]["pass_rate"] == pytest.approx(0.0)
    assert len(report["errors"]) == 1
    assert report["errors"][0]["run_id"] == "rag_on_abc12345_20260618_143022"


def test_validation_failure_is_recorded(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    results_dir = tmp_path / "results"
    run_subdir = runs_dir / "rag_on_abc12345_20260618_143022"
    run_subdir.mkdir(parents=True)
    # Valid JSON but missing required ModelRun fields (e.g. run_id, scenes).
    (run_subdir / "IP_001.json").write_text(
        json.dumps({"config": "rag_on", "model": "gemini-2.5-pro"}), encoding="utf-8"
    )

    with pytest.raises(SystemExit) as exc_info:
        run_schema_validation_gate1(runs_dir=runs_dir, results_dir=results_dir)
    assert exc_info.value.code == 1

    report = _latest_report(results_dir)
    assert report["summary"]["failed"] == 1
    assert report["summary"]["passed"] == 0
    assert len(report["errors"]) == 1
    assert report["results"][0]["valid"] is False


def test_manifest_json_is_excluded(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    results_dir = tmp_path / "results"
    run_id = "rag_on_abc12345_20260618_143022"
    run_subdir = runs_dir / run_id
    _write_run(run_subdir, "IP_001", _make_run(run_id=run_id))
    # manifest.json is invalid against ModelRun, but must be skipped.
    (run_subdir / "manifest.json").write_text(
        json.dumps({"config": "rag_on", "run_count": 1}), encoding="utf-8"
    )

    run_schema_validation_gate1(runs_dir=runs_dir, results_dir=results_dir)

    report = _latest_report(results_dir)
    assert report["summary"]["total"] == 1
    assert report["summary"]["passed"] == 1
    assert all(r["file"] != "manifest.json" for r in report["results"])


def test_empty_runs_dir_exits_0(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    results_dir = tmp_path / "results"

    with pytest.raises(SystemExit) as exc_info:
        run_schema_validation_gate1(runs_dir=runs_dir, results_dir=results_dir)
    assert exc_info.value.code == 0


def test_run_dir_with_no_files_exits_0(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    (runs_dir / "rag_on_abc12345_20260618_143022").mkdir(parents=True)
    results_dir = tmp_path / "results"

    with pytest.raises(SystemExit) as exc_info:
        run_schema_validation_gate1(runs_dir=runs_dir, results_dir=results_dir)
    assert exc_info.value.code == 0


def test_run_id_filter_only_processes_matching_run(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    results_dir = tmp_path / "results"
    for run_id, config in (
        ("rag_on_abc12345_20260618_143022", "rag_on"),
        ("control_abc12345_20260618_143022", "control"),
    ):
        _write_run(runs_dir / run_id, "IP_001", _make_run(run_id=run_id, config=config))

    run_schema_validation_gate1(
        runs_dir=runs_dir,
        results_dir=results_dir,
        run_id_filter="rag_on_abc12345_20260618_143022",
    )

    report = _latest_report(results_dir)
    assert report["summary"]["total"] == 1
    assert report["summary"]["passed"] == 1
    assert report["results"][0]["run_id"] == "rag_on_abc12345_20260618_143022"
