"""Tests for Gate 1 BERTScore module (issue #335)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from eval.gates.gate1.bertscore import (
    BERTScoreRunner,
    load_gold_adapted_text,
    run_bertscore_gate1,
    score_run_bertscore,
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


def _make_episode_file(
    episodes_dir: Path,
    project_id: str,
    adapted_texts: list[str | None],
    source_texts_en: list[str | None] | None = None,
) -> None:
    """Write a minimal valid SceneBatch JSON for the given project_id.

    adapted_texts[i] and source_texts_en[i] are set on scene i (None means the field is absent).
    """
    if source_texts_en is None:
        source_texts_en = [None] * len(adapted_texts)

    scenes = []
    for i, (at, ste) in enumerate(zip(adapted_texts, source_texts_en)):
        scene: dict = {
            "scene_id": f"s{i:03d}",
            "source_range": f"{i * 100}-{(i + 1) * 100}",
            "scene_order": i,
            "scene_summary": f"Summary of scene {i}.",
            "scene_purpose": "intro",
            "main_emotion": "curiosity",
            "hook_strength_score": 3,
            "visual_potential_score": 3,
            "hook_type": "H01",
            "cliffhanger_type": "none",
            "media_grammar": "MG_N01",
            "shortform_bracket": "15s",
            "viewer_question": "What happens next?",
            "must_keep_element": "The reveal.",
            "evidence": "Scene text.",
            "adaptation_action": "keep",
            "target_format": "15s",
            "format_role": "hook",
            "adaptation_priority": "high",
            "spoiler_level": "none",
            "ai_confidence": 3,
            "labeler_status": "ai_draft",
            "pd_decision": "pending",
        }
        if at is not None:
            scene["adapted_text"] = at
        if ste is not None:
            scene["source_text_en"] = ste
        scenes.append(scene)

    batch = {
        "project_id": project_id,
        "title": f"Test Title {project_id}",
        "media_type": "webnovel",
        "genre": "fantasy",
        "scenes": scenes,
    }
    (episodes_dir / f"{project_id}.json").write_text(
        json.dumps(batch), encoding="utf-8"
    )


def _mock_runner(
    precision: list[float],
    recall: list[float],
    f1: list[float],
) -> MagicMock:
    runner = MagicMock(spec=BERTScoreRunner)
    runner.score.return_value = (precision, recall, f1)
    return runner


# ---------------------------------------------------------------------------
# load_gold_adapted_text
# ---------------------------------------------------------------------------


def test_load_gold_adapted_text_joins_scenes(tmp_path: Path) -> None:
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    _make_episode_file(
        episodes_dir,
        "IP_001",
        adapted_texts=["First adapted scene.", "Second adapted scene."],
    )

    result = load_gold_adapted_text("IP_001", episodes_dir)

    assert "First adapted scene." in result
    assert "Second adapted scene." in result
    assert result == "First adapted scene.\n\nSecond adapted scene."


def test_load_gold_adapted_text_missing_file(tmp_path: Path) -> None:
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()

    result = load_gold_adapted_text("NONEXISTENT", episodes_dir)

    assert result == ""


def test_load_gold_adapted_text_no_adapted_text_falls_back_to_source_text_en(
    tmp_path: Path,
) -> None:
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    _make_episode_file(
        episodes_dir,
        "IP_002",
        adapted_texts=[None, None],
        source_texts_en=["Source scene one.", "Source scene two."],
    )

    result = load_gold_adapted_text("IP_002", episodes_dir)

    assert result == "Source scene one.\n\nSource scene two."


def test_load_gold_adapted_text_all_empty_returns_empty_string(tmp_path: Path) -> None:
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    _make_episode_file(
        episodes_dir,
        "IP_003",
        adapted_texts=[None, None],
        source_texts_en=[None, None],
    )

    result = load_gold_adapted_text("IP_003", episodes_dir)

    assert result == ""


# ---------------------------------------------------------------------------
# score_run_bertscore
# ---------------------------------------------------------------------------


def test_score_run_bertscore_normal() -> None:
    run = _make_run(scenes=[_make_scene(0, text="Model output for the episode.")])
    gold_text = "Gold adapted text for the episode."
    runner = _mock_runner([0.9], [0.85], [0.875])

    result = score_run_bertscore(run, gold_text, runner=runner)

    assert result["skipped"] is False
    assert result["skip_reason"] is None
    assert result["bertscore_precision"] == pytest.approx(0.9)
    assert result["bertscore_recall"] == pytest.approx(0.85)
    assert result["bertscore_f1"] == pytest.approx(0.875)
    assert result["run_id"] == run.run_id
    assert result["project_id"] == run.project_id


def test_score_run_bertscore_skipped_no_gold() -> None:
    run = _make_run()
    runner = _mock_runner([], [], [])

    result = score_run_bertscore(run, gold_text="", runner=runner)

    assert result["skipped"] is True
    assert result["skip_reason"] is not None
    assert "IP_001" in result["skip_reason"]
    assert result["bertscore_precision"] is None
    assert result["bertscore_recall"] is None
    assert result["bertscore_f1"] is None
    runner.score.assert_not_called()


def test_score_run_bertscore_skipped_no_model_output() -> None:
    run = _make_run(scenes=[])
    gold_text = "Some gold text."
    runner = _mock_runner([], [], [])

    result = score_run_bertscore(run, gold_text, runner=runner)

    assert result["skipped"] is True
    assert result["bertscore_precision"] is None
    assert result["bertscore_recall"] is None
    assert result["bertscore_f1"] is None
    runner.score.assert_not_called()


# ---------------------------------------------------------------------------
# run_bertscore_gate1 integration tests
# ---------------------------------------------------------------------------


def test_run_bertscore_gate1_writes_report(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    run_subdir = runs_dir / "rag_on_abc12345_20260618_143022"
    run_subdir.mkdir(parents=True)
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    run = _make_run(project_id="IP_001", run_id="rag_on_abc12345_20260618_143022")
    (run_subdir / "IP_001.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")

    _make_episode_file(
        episodes_dir,
        "IP_001",
        adapted_texts=["Gold episode text for scene one.", "Gold episode text for scene two."],
    )

    mock_runner_instance = _mock_runner([0.88], [0.85], [0.865])

    with patch(
        "eval.gates.gate1.bertscore.BERTScoreRunner",
        return_value=mock_runner_instance,
    ):
        run_bertscore_gate1(
            runs_dir=runs_dir,
            episodes_dir=episodes_dir,
            results_dir=results_dir,
        )

    report_files = list(results_dir.glob("gate1-bertscore-*.json"))
    assert len(report_files) == 1

    report = json.loads(report_files[0].read_text(encoding="utf-8"))
    assert report["gate"] == "gate1"
    assert report["metric"] == "bertscore"
    assert "threshold" not in report
    assert report["summary"]["scored_runs"] == 1
    assert report["summary"]["corpus_f1_mean"] == pytest.approx(0.865)
    assert isinstance(report["runs"], list)
    assert len(report["runs"]) == 1
    assert report["runs"][0]["skipped"] is False


def test_run_bertscore_gate1_skips_run_with_no_gold(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    run_subdir = runs_dir / "rag_on_abc12345_20260618_143022"
    run_subdir.mkdir(parents=True)
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    run = _make_run(project_id="IP_001", run_id="rag_on_abc12345_20260618_143022")
    (run_subdir / "IP_001.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")

    # Episode file with no adapted_text or source_text_en
    _make_episode_file(
        episodes_dir,
        "IP_001",
        adapted_texts=[None],
        source_texts_en=[None],
    )

    mock_runner_instance = _mock_runner([], [], [])

    with patch(
        "eval.gates.gate1.bertscore.BERTScoreRunner",
        return_value=mock_runner_instance,
    ):
        run_bertscore_gate1(
            runs_dir=runs_dir,
            episodes_dir=episodes_dir,
            results_dir=results_dir,
        )

    report_files = list(results_dir.glob("gate1-bertscore-*.json"))
    assert len(report_files) == 1
    report = json.loads(report_files[0].read_text(encoding="utf-8"))
    assert report["summary"]["skipped_runs"] == 1
    assert report["summary"]["scored_runs"] == 0
    assert report["summary"]["corpus_f1_mean"] is None


def test_run_bertscore_gate1_no_runs_exits_0(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    with pytest.raises(SystemExit) as exc_info:
        run_bertscore_gate1(
            runs_dir=runs_dir,
            episodes_dir=episodes_dir,
            results_dir=results_dir,
        )

    assert exc_info.value.code == 0


def test_run_bertscore_gate1_import_error_exits_1(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    run_subdir = runs_dir / "rag_on_abc12345_20260618_143022"
    run_subdir.mkdir(parents=True)
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    run = _make_run(project_id="IP_001")
    (run_subdir / "IP_001.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
    _make_episode_file(episodes_dir, "IP_001", adapted_texts=["Gold text."])

    with patch(
        "eval.gates.gate1.bertscore.BERTScoreRunner.__init__",
        side_effect=ImportError("bert-score is not installed. Run: pip install bert-score"),
    ):
        with pytest.raises(SystemExit) as exc_info:
            run_bertscore_gate1(
                runs_dir=runs_dir,
                episodes_dir=episodes_dir,
                results_dir=results_dir,
            )

    assert exc_info.value.code == 1


def test_run_bertscore_gate1_run_id_filter(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    for run_id, config in (
        ("rag_on_abc12345_20260618_143022", "rag_on"),
        ("control_abc12345_20260618_143022", "control"),
    ):
        subdir = runs_dir / run_id
        subdir.mkdir(parents=True)
        run = _make_run(project_id="IP_001", run_id=run_id, config=config)
        (subdir / "IP_001.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")

    _make_episode_file(episodes_dir, "IP_001", adapted_texts=["Gold text."])

    mock_runner_instance = _mock_runner([0.9], [0.88], [0.89])

    with patch(
        "eval.gates.gate1.bertscore.BERTScoreRunner",
        return_value=mock_runner_instance,
    ):
        run_bertscore_gate1(
            runs_dir=runs_dir,
            episodes_dir=episodes_dir,
            results_dir=results_dir,
            run_id_filter="rag_on_abc12345_20260618_143022",
        )

    report_files = list(results_dir.glob("gate1-bertscore-*.json"))
    assert len(report_files) == 1
    report = json.loads(report_files[0].read_text(encoding="utf-8"))
    assert report["summary"]["scored_runs"] == 1
    assert report["runs"][0]["run_id"] == "rag_on_abc12345_20260618_143022"


def test_run_bertscore_gate1_parse_error_in_run_file(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    run_subdir = runs_dir / "rag_on_abc12345_20260618_143022"
    run_subdir.mkdir(parents=True)
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    (run_subdir / "IP_001.json").write_text("this is not valid json {{{{", encoding="utf-8")
    _make_episode_file(episodes_dir, "IP_001", adapted_texts=["Gold text."])

    mock_runner_instance = _mock_runner([], [], [])

    with patch(
        "eval.gates.gate1.bertscore.BERTScoreRunner",
        return_value=mock_runner_instance,
    ):
        with pytest.raises(SystemExit) as exc_info:
            run_bertscore_gate1(
                runs_dir=runs_dir,
                episodes_dir=episodes_dir,
                results_dir=results_dir,
            )

    assert exc_info.value.code == 1

    report_files = list(results_dir.glob("gate1-bertscore-*.json"))
    assert len(report_files) == 1
    report = json.loads(report_files[0].read_text(encoding="utf-8"))
    assert report["summary"]["parse_errors"] == 1
    assert len(report["errors"]) == 1
