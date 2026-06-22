"""Tests for Gate 1 coverage / omission module (issue #334)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from eval.gates.gate1.coverage import (
    _join_model_output,
    run_coverage_gate1,
    score_coverage,
)
from eval.gates.gate1.schema import ModelRun, ModelScene


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_scene(index: int, title: str = "Scene", text: str | None = None) -> ModelScene:
    return ModelScene(
        sceneIndex=index,
        sceneTitle=title,
        hookType="H01",
        adaptationAction=None,
        flattened_text=text or f"Scene {index} content covering the story beat.",
        clipCount=2,
    )


def _make_run(
    scenes: list[ModelScene] | None = None,
    project_id: str = "IP_001",
    run_id: str = "rag_on_abc12345_20260618_143022",
    config: str = "rag_on",
) -> ModelRun:
    if scenes is None:
        scenes = [
            _make_scene(0, "Opening"),
            _make_scene(1, "Climax"),
        ]
    return ModelRun(
        run_id=run_id,
        config=config,  # type: ignore[arg-type]
        model="gemini-2.5-pro",
        git_sha="abc12345",
        project_id=project_id,
        genre="fantasy",
        rag_skipped=config == "control",
        captured_at=datetime.now(tz=timezone.utc),
        scenes=scenes,
    )


def _mock_runner(scores: list[float]) -> MagicMock:
    runner = MagicMock()
    runner.score_sentences.return_value = scores
    return runner


# ---------------------------------------------------------------------------
# Unit tests: _join_model_output
# ---------------------------------------------------------------------------


def test_join_model_output_concatenates_scenes() -> None:
    scenes = [
        _make_scene(0, text="First scene text."),
        _make_scene(1, text="Second scene text."),
    ]
    run = _make_run(scenes=scenes)
    result = _join_model_output(run)
    assert "First scene text." in result
    assert "Second scene text." in result


def test_join_model_output_empty_scenes() -> None:
    run = _make_run(scenes=[])
    result = _join_model_output(run)
    assert result == ""


# ---------------------------------------------------------------------------
# Unit tests: score_coverage
# ---------------------------------------------------------------------------


def test_score_coverage_all_covered() -> None:
    run = _make_run()
    gold_beats = ["The hero entered the dungeon.", "He found the treasure."]
    runner = _mock_runner([0.85, 0.90])

    result = score_coverage(run, gold_beats, runner, threshold=0.50)

    assert result["n_gold_beats"] == 2
    assert result["n_scored"] == 2
    assert result["n_omitted"] == 0
    assert result["omitted_beats"] == []
    assert result["coverage_score"] == pytest.approx(0.875)


def test_score_coverage_partial_omission() -> None:
    run = _make_run()
    gold_beats = [
        "The hero won the battle.",
        "The villain escaped into the shadows.",
        "A child was rescued from danger.",
    ]
    runner = _mock_runner([0.88, 0.15, 0.79])  # second beat omitted

    result = score_coverage(run, gold_beats, runner, threshold=0.50)

    assert result["n_omitted"] == 1
    assert len(result["omitted_beats"]) == 1
    assert result["omitted_beats"][0]["sentence"] == "The villain escaped into the shadows."
    assert result["omitted_beats"][0]["nli_score"] == pytest.approx(0.15)


def test_score_coverage_all_omitted() -> None:
    run = _make_run()
    gold_beats = ["Beat one.", "Beat two.", "Beat three."]
    runner = _mock_runner([0.10, 0.20, 0.05])

    result = score_coverage(run, gold_beats, runner, threshold=0.50)

    assert result["n_omitted"] == 3
    assert len(result["omitted_beats"]) == 3
    assert result["coverage_score"] == pytest.approx((0.10 + 0.20 + 0.05) / 3)


def test_score_coverage_empty_gold_beats() -> None:
    run = _make_run()
    runner = _mock_runner([])

    result = score_coverage(run, [], runner, threshold=0.50)

    assert result["n_scored"] == 0
    assert result["coverage_score"] is None
    assert result["n_omitted"] == 0
    assert "warning" in result


def test_score_coverage_empty_model_output() -> None:
    run = _make_run(scenes=[])
    gold_beats = ["Some source beat."]
    runner = _mock_runner([])

    result = score_coverage(run, gold_beats, runner, threshold=0.50)

    assert result["n_scored"] == 0
    assert result["coverage_score"] is None
    assert "warning" in result


def test_score_coverage_metadata_fields() -> None:
    run = _make_run(run_id="control_abc12345_20260618_143022", config="control")
    gold_beats = ["Beat A."]
    runner = _mock_runner([0.70])

    result = score_coverage(run, gold_beats, runner, threshold=0.50)

    assert result["run_id"] == "control_abc12345_20260618_143022"
    assert result["project_id"] == "IP_001"
    assert result["config"] == "control"
    assert result["genre"] == "fantasy"


def test_score_coverage_at_threshold_boundary() -> None:
    """A score exactly at the threshold is NOT flagged (omitted means strictly below)."""
    run = _make_run()
    gold_beats = ["Border case beat."]
    runner = _mock_runner([0.50])

    result = score_coverage(run, gold_beats, runner, threshold=0.50)

    assert result["n_omitted"] == 0
    assert result["omitted_beats"] == []


# ---------------------------------------------------------------------------
# Integration: run_coverage_gate1 writes report
# ---------------------------------------------------------------------------


def test_run_coverage_gate1_writes_report(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    run_subdir = runs_dir / "rag_on_abc12345_20260618_143022"
    run_subdir.mkdir(parents=True)
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    run = _make_run(project_id="IP_001", run_id="rag_on_abc12345_20260618_143022")
    (run_subdir / "IP_001.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")

    episode_data = {
        "project_id": "IP_001",
        "source_text_en": "The hero entered the castle. He defeated the dragon. The kingdom was saved.",
        "genre": "fantasy",
    }
    (episodes_dir / "IP_001.json").write_text(json.dumps(episode_data), encoding="utf-8")

    mock_runner = _mock_runner([0.85, 0.30, 0.92])  # second beat omitted

    with patch("eval.gates.gate1.coverage.SummaCCoverageRunner", return_value=mock_runner):
        run_coverage_gate1(
            runs_dir=runs_dir,
            episodes_dir=episodes_dir,
            results_dir=results_dir,
            device="cpu",
        )

    report_files = list(results_dir.glob("gate1-coverage-*.json"))
    assert len(report_files) == 1

    report = json.loads(report_files[0].read_text(encoding="utf-8"))
    assert report["gate"] == "gate1"
    assert report["metric"] == "coverage_omission"
    assert report["summary"]["scored_runs"] == 1
    assert report["summary"]["total_omitted_beats"] == 1
    assert isinstance(report["runs"], list)
    assert len(report["runs"]) == 1
    assert len(report["omitted_beats"]) == 1


def test_run_coverage_gate1_no_summac_exits(tmp_path: Path) -> None:
    """When SummaC is unavailable, the runner exits with code 1."""
    runs_dir = tmp_path / "runs"
    run_subdir = runs_dir / "rag_on_abc12345_20260618_143022"
    run_subdir.mkdir(parents=True)
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    run = _make_run(project_id="IP_001")
    (run_subdir / "IP_001.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
    (episodes_dir / "IP_001.json").write_text(
        json.dumps({"project_id": "IP_001", "source_text_en": "text."}),
        encoding="utf-8",
    )

    with patch(
        "eval.gates.gate1.coverage.SummaCCoverageRunner.__init__",
        side_effect=ImportError("summac not installed"),
    ):
        with pytest.raises(SystemExit) as exc_info:
            run_coverage_gate1(
                runs_dir=runs_dir,
                episodes_dir=episodes_dir,
                results_dir=results_dir,
            )

    assert exc_info.value.code == 1


def test_run_coverage_gate1_no_runs_exits(tmp_path: Path) -> None:
    """Empty runs_dir exits with code 0 (nothing to score is not an error)."""
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    with pytest.raises(SystemExit) as exc_info:
        run_coverage_gate1(
            runs_dir=runs_dir,
            episodes_dir=episodes_dir,
            results_dir=results_dir,
        )

    assert exc_info.value.code == 0


def test_run_coverage_gate1_run_id_filter(tmp_path: Path) -> None:
    """run_id_filter restricts scoring to the matching run directory."""
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    for run_id in ("rag_on_abc12345_20260618_143022", "control_abc12345_20260618_143022"):
        subdir = runs_dir / run_id
        subdir.mkdir(parents=True)
        config = "rag_on" if run_id.startswith("rag_on") else "control"
        run = _make_run(project_id="IP_001", run_id=run_id, config=config)
        (subdir / "IP_001.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")

    (episodes_dir / "IP_001.json").write_text(
        json.dumps({"project_id": "IP_001", "source_text_en": "Beat one. Beat two."}),
        encoding="utf-8",
    )

    mock_runner = _mock_runner([0.9, 0.8])

    with patch("eval.gates.gate1.coverage.SummaCCoverageRunner", return_value=mock_runner):
        run_coverage_gate1(
            runs_dir=runs_dir,
            episodes_dir=episodes_dir,
            results_dir=results_dir,
            run_id_filter="rag_on_abc12345_20260618_143022",
        )

    report_files = list(results_dir.glob("gate1-coverage-*.json"))
    assert len(report_files) == 1
    report = json.loads(report_files[0].read_text(encoding="utf-8"))
    assert report["summary"]["scored_runs"] == 1
    assert report["runs"][0]["run_id"] == "rag_on_abc12345_20260618_143022"
