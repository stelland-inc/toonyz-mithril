"""Tests for Gate 0 coverage / omission check (issue #310)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from eval.gates.gate0.coverage import (
    DEFAULT_COVERAGE_THRESHOLD,
    _score_episode_coverage,
    _score_scene_coverage,
    _split_sentences,
)
from eval.gates.gate0.schema import (
    AdaptationAction,
    AdaptationPriority,
    CliffhangerType,
    Emotion,
    EpisodeLabel,
    FormatRole,
    Genre,
    HookType,
    LabelerStatus,
    MediaGrammar,
    MediaType,
    PDDecision,
    SceneLabel,
    ScenePurpose,
    SpoilerLevel,
    TargetFormat,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_scene(
    scene_id: str = "SC_001",
    source_text_en: str | None = None,
    adapted_text: str | None = None,
) -> SceneLabel:
    return SceneLabel(
        scene_id=scene_id,
        source_range="char:1-500",
        source_text_en=source_text_en,
        adapted_text=adapted_text,
        scene_order=1,
        scene_summary="test",
        scene_purpose=ScenePurpose.intro,
        main_emotion=Emotion.desire,
        hook_strength_score=3,
        visual_potential_score=3,
        hook_type=HookType.H01,
        cliffhanger_type=CliffhangerType.none,
        media_grammar=MediaGrammar.MG_N01,
        shortform_bracket="15s:0-3s",
        viewer_question="q",
        must_keep_element="m",
        evidence="e",
        adaptation_action=AdaptationAction.keep,
        target_format=TargetFormat.s15,
        format_role=FormatRole.hook,
        adaptation_priority=AdaptationPriority.high,
        spoiler_level=SpoilerLevel.none,
        ai_confidence=3,
        labeler_status=LabelerStatus.ai_draft,
        pd_decision=PDDecision.pending,
    )


def _make_episode(scenes: list[SceneLabel]) -> EpisodeLabel:
    return EpisodeLabel(
        project_id="TEST",
        episode_id="EP_TEST",
        episode_no=1,
        title="test",
        media_type=MediaType.webnovel,
        genre=Genre.fantasy,
        scenes=scenes,
    )


def _mock_runner(scores: list[float]) -> MagicMock:
    runner = MagicMock()
    runner.score_sentences.return_value = scores
    return runner


# ---------------------------------------------------------------------------
# Unit tests
# ---------------------------------------------------------------------------


def test_split_sentences_basic() -> None:
    text = "The hero entered. He drew his sword. The enemy fell."
    sentences = _split_sentences(text)
    assert len(sentences) == 3
    assert sentences[0] == "The hero entered."


def test_split_sentences_single() -> None:
    assert _split_sentences("No period") == ["No period"]


def test_split_sentences_empty() -> None:
    assert _split_sentences("") == []


def test_score_scene_no_sentences() -> None:
    runner = _mock_runner([])
    result = _score_scene_coverage("SC_001", 1, "", "some adaptation", runner, 0.5)
    assert result["coverage_score"] is None
    assert "warning" in result
    assert result["omitted_beats"] == []


def test_score_scene_full_coverage() -> None:
    source = "The hero won the battle. He returned home safely."
    adaptation = "The hero won the battle. He returned home safely."
    runner = _mock_runner([0.95, 0.90])
    result = _score_scene_coverage("SC_001", 1, source, adaptation, runner, 0.50)
    assert result["coverage_score"] == pytest.approx(0.925)
    assert result["n_omitted"] == 0
    assert result["omitted_beats"] == []


def test_score_scene_partial_omission() -> None:
    source = "The hero won. The villain escaped. A child was saved."
    runner = _mock_runner([0.90, 0.20, 0.85])  # middle sentence omitted
    result = _score_scene_coverage("SC_001", 1, source, "some adaptation", runner, 0.50)
    assert result["n_omitted"] == 1
    assert len(result["omitted_beats"]) == 1
    assert result["omitted_beats"][0]["nli_score"] == pytest.approx(0.20)


def test_score_episode_no_scoreable() -> None:
    ep = _make_episode([_make_scene()])
    runner = _mock_runner([])
    result = _score_episode_coverage(ep, runner, DEFAULT_COVERAGE_THRESHOLD)
    assert result["n_scored"] == 0
    assert result["coverage_mean"] is None
    assert "warning" in result


def test_score_episode_aggregates_mean() -> None:
    scenes = [
        _make_scene("SC_001", source_text_en="A. B.", adapted_text="X."),
        _make_scene("SC_002", source_text_en="C. D.", adapted_text="Y."),
    ]
    ep = _make_episode(scenes)

    runner = MagicMock()
    # First call: 2 sentences scored [0.8, 0.6] -> mean 0.7
    # Second call: 2 sentences scored [0.5, 0.9] -> mean 0.7
    runner.score_sentences.side_effect = [[0.8, 0.6], [0.5, 0.9]]

    result = _score_episode_coverage(ep, runner, DEFAULT_COVERAGE_THRESHOLD)
    assert result["n_scored"] == 2
    assert result["coverage_mean"] == pytest.approx(0.7)


def test_cli_coverage_no_summac(tmp_path: Path) -> None:
    """CLI exits 1 when SummaC is not installed (mocked via sys.modules)."""
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()

    ep_data = {
        "project_id": "P1",
        "episode_id": "EP_001",
        "episode_no": 1,
        "title": "t",
        "media_type": "webnovel",
        "genre": "fantasy",
        "scenes": [
            {
                "scene_id": "SC_001",
                "source_range": "char:1-100",
                "source_text_en": "The hero won.",
                "adapted_text": "The protagonist was victorious.",
                "scene_order": 1,
                "scene_summary": "s",
                "scene_purpose": "intro",
                "main_emotion": "desire",
                "hook_strength_score": 3,
                "visual_potential_score": 3,
                "hook_type": "H01",
                "cliffhanger_type": "none",
                "media_grammar": "MG_N01",
                "shortform_bracket": "15s:0-3s",
                "viewer_question": "q",
                "must_keep_element": "m",
                "evidence": "e",
                "adaptation_action": "keep",
                "target_format": "15s",
                "format_role": "hook",
                "adaptation_priority": "high",
                "spoiler_level": "none",
                "ai_confidence": 3,
                "labeler_status": "ai_draft",
                "pd_decision": "pending",
            }
        ],
    }
    (episodes_dir / "ep01.json").write_text(json.dumps(ep_data), encoding="utf-8")

    # Pass SUMMAC_UNAVAILABLE env var; coverage.py checks for summac import failure.
    # We rely on summac actually not being installed in the test env.
    # If summac IS installed, this test should be skipped.
    try:
        import summac  # type: ignore[import-untyped]  # noqa: F401

        pytest.skip("summac is installed — cannot test import-error path")
    except ImportError:
        pass

    result = subprocess.run(
        [
            sys.executable, "-m", "eval", "coverage",
            "--dataset-dir", str(episodes_dir),
            "--results-dir", str(tmp_path / "results"),
        ],
        capture_output=True,
        text=True,
        cwd=Path(__file__).parent.parent,
        env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 1
    assert "SummaC is not installed" in result.stdout
