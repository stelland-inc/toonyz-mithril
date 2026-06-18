"""Tests for Gate 1 faithfulness module — no real model inference required."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from eval.gates.gate1.faithfulness import (
    run_faithfulness_gate1,
    score_run,
)
from eval.gates.gate1.schema import ModelRun, ModelScene


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_run(
    scenes: list[ModelScene] | None = None,
    project_id: str = "IP_001",
    run_id: str = "rag_on_abc12345_20260618_143022",
) -> ModelRun:
    if scenes is None:
        scenes = [
            _make_scene(0, "Opening Clash", "H01"),
            _make_scene(1, "The Twist", "H02"),
        ]
    return ModelRun(
        run_id=run_id,
        config="rag_on",
        model="gemini-2.5-pro",
        git_sha="abc12345",
        project_id=project_id,
        genre="fantasy",
        rag_skipped=False,
        captured_at=datetime.now(tz=timezone.utc),
        scenes=scenes,
    )


def _make_scene(index: int, title: str, hook_type: str) -> ModelScene:
    return ModelScene(
        sceneIndex=index,
        sceneTitle=title,
        hookType=hook_type,
        adaptationAction=None,
        flattened_text=f"Scene {index} flattened content for testing purposes.",
        clipCount=3,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_score_run_no_runners() -> None:
    """With both runners None, scores are all null and nothing is flagged."""
    run = _make_run()
    result = score_run(
        run,
        "The hero entered the dungeon and defeated the boss.",
        align_runner=None,
        summac_runner=None,
        align_threshold=0.80,
        summac_threshold=0.50,
    )

    assert result["n_scored"] == 2
    assert result["alignscore_mean"] is None
    assert result["summac_mean"] is None
    for scene in result["scenes"]:
        assert scene["alignscore"] is None
        assert scene["summac"] is None
        assert scene["flagged"] is False
        assert scene["flag_reasons"] == []


def test_score_run_flagged_below_threshold() -> None:
    """Scenes with mock scores below both thresholds are flagged with correct reasons."""
    run = _make_run()

    mock_align = MagicMock()
    mock_align.score.return_value = [0.3, 0.3]

    mock_summac = MagicMock()
    mock_summac.score.return_value = [0.2, 0.2]

    result = score_run(
        run,
        "The king died in battle.",
        align_runner=mock_align,
        summac_runner=mock_summac,
        align_threshold=0.80,
        summac_threshold=0.50,
    )

    assert result["n_scored"] == 2
    assert abs(result["alignscore_mean"] - 0.3) < 1e-9
    assert abs(result["summac_mean"] - 0.2) < 1e-9

    for scene in result["scenes"]:
        assert scene["flagged"] is True
        assert "alignscore_below_threshold" in scene["flag_reasons"]
        assert "summac_below_threshold" in scene["flag_reasons"]


def test_score_run_above_threshold() -> None:
    """Scenes with mock scores above both thresholds are not flagged."""
    run = _make_run()

    mock_align = MagicMock()
    mock_align.score.return_value = [0.95, 0.92]

    mock_summac = MagicMock()
    mock_summac.score.return_value = [0.8, 0.75]

    result = score_run(
        run,
        "The hero emerged victorious.",
        align_runner=mock_align,
        summac_runner=mock_summac,
        align_threshold=0.80,
        summac_threshold=0.50,
    )

    for scene in result["scenes"]:
        assert scene["flagged"] is False
        assert scene["flag_reasons"] == []


def test_run_faithfulness_gate1_writes_report(tmp_path: Path) -> None:
    """Integration: writes a gate1-faithfulness-*.json report to results_dir."""
    runs_dir = tmp_path / "runs"
    run_subdir = runs_dir / "rag_on_abc12345_20260618_143022"
    run_subdir.mkdir(parents=True)
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    # Write a minimal ModelRun JSON
    run = _make_run(project_id="IP_001", run_id="rag_on_abc12345_20260618_143022")
    (run_subdir / "IP_001.json").write_text(
        run.model_dump_json(indent=2), encoding="utf-8"
    )

    # Write a minimal episode JSON
    episode_data = {
        "project_id": "IP_001",
        "source_text_en": "A brave hero entered the dungeon to save the kingdom.",
        "genre": "fantasy",
    }
    (episodes_dir / "IP_001.json").write_text(
        json.dumps(episode_data), encoding="utf-8"
    )

    mock_align = MagicMock()
    mock_align.score.return_value = [0.91, 0.88]

    mock_summac = MagicMock()
    mock_summac.score.return_value = [0.72, 0.65]

    with (
        patch(
            "eval.gates.gate1.faithfulness.AlignScoreRunner",
            return_value=mock_align,
        ),
        patch(
            "eval.gates.gate1.faithfulness.SummaCRunner",
            return_value=mock_summac,
        ),
    ):
        run_faithfulness_gate1(
            runs_dir=runs_dir,
            episodes_dir=episodes_dir,
            results_dir=results_dir,
            alignscore_ckpt="fake.ckpt",
            device="cpu",
        )

    report_files = list(results_dir.glob("gate1-faithfulness-*.json"))
    assert len(report_files) == 1, f"Expected 1 report file, got {report_files}"

    report = json.loads(report_files[0].read_text(encoding="utf-8"))
    assert report["gate"] == "gate1"
    assert isinstance(report["runs"], list)
    assert len(report["runs"]) == 1


def test_run_faithfulness_gate1_no_runners_exits(tmp_path: Path) -> None:
    """When neither metric library is importable, the function exits with code 1."""
    runs_dir = tmp_path / "runs"
    run_subdir = runs_dir / "rag_on_abc12345_20260618_143022"
    run_subdir.mkdir(parents=True)
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    run = _make_run(project_id="IP_001", run_id="rag_on_abc12345_20260618_143022")
    (run_subdir / "IP_001.json").write_text(
        run.model_dump_json(indent=2), encoding="utf-8"
    )

    (episodes_dir / "IP_001.json").write_text(
        json.dumps({"project_id": "IP_001", "source_text_en": "text"}),
        encoding="utf-8",
    )

    with (
        patch(
            "eval.gates.gate1.faithfulness.AlignScoreRunner.__init__",
            side_effect=ImportError("not installed"),
        ),
        patch(
            "eval.gates.gate1.faithfulness.SummaCRunner.__init__",
            side_effect=ImportError("not installed"),
        ),
    ):
        with pytest.raises(SystemExit) as exc_info:
            run_faithfulness_gate1(
                runs_dir=runs_dir,
                episodes_dir=episodes_dir,
                results_dir=results_dir,
                alignscore_ckpt="fake.ckpt",
                device="cpu",
            )

    assert exc_info.value.code == 1
