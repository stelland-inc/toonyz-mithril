"""Tests for Gate 0 faithfulness module — no real model inference required."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from eval.gates.gate0.faithfulness import (
    DEFAULT_ALIGNSCORE_THRESHOLD,
    DEFAULT_SUMMAC_THRESHOLD,
    _score_episode,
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


def _make_episode(scenes: list[SceneLabel]) -> EpisodeLabel:
    return EpisodeLabel(
        project_id="TEST",
        episode_id="EP_TEST",
        episode_no=1,
        title="test episode",
        media_type=MediaType.webnovel,
        genre=Genre.fantasy,
        scenes=scenes,
    )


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
        scene_summary="test summary",
        scene_purpose=ScenePurpose.intro,
        main_emotion=Emotion.desire,
        hook_strength_score=3,
        visual_potential_score=3,
        hook_type=HookType.H01,
        cliffhanger_type=CliffhangerType.none,
        media_grammar=MediaGrammar.MG_N01,
        shortform_bracket="15s:0-3s",
        viewer_question="What happens?",
        must_keep_element="protagonist goal",
        evidence="test evidence",
        adaptation_action=AdaptationAction.keep,
        target_format=TargetFormat.s15,
        format_role=FormatRole.hook,
        adaptation_priority=AdaptationPriority.high,
        spoiler_level=SpoilerLevel.none,
        ai_confidence=3,
        labeler_status=LabelerStatus.ai_draft,
        pd_decision=PDDecision.pending,
    )


def test_score_episode_no_scoreable_scenes() -> None:
    """Episodes with no source_text_en/adapted_text produce a warning, not an error."""
    ep = _make_episode([_make_scene()])
    result = _score_episode(ep, None, None, DEFAULT_ALIGNSCORE_THRESHOLD, DEFAULT_SUMMAC_THRESHOLD)
    assert result["n_scored"] == 0
    assert "warning" in result
    assert result["alignscore_mean"] is None
    assert result["summac_mean"] is None


def test_score_episode_no_runners_with_data() -> None:
    """With scoreable scenes but no runners, scores are all null and no flags raised."""
    scene = _make_scene(
        source_text_en="The hero entered the dungeon.",
        adapted_text="A brave warrior stepped into the dark cave.",
    )
    ep = _make_episode([scene])
    result = _score_episode(ep, None, None, DEFAULT_ALIGNSCORE_THRESHOLD, DEFAULT_SUMMAC_THRESHOLD)
    assert result["n_scored"] == 1
    assert result["alignscore_mean"] is None
    assert result["summac_mean"] is None
    assert result["scenes"][0]["alignscore"] is None
    assert result["scenes"][0]["summac"] is None
    assert result["scenes"][0]["flagged"] is False


def test_flag_logic_below_threshold() -> None:
    """Scenes where mock scores are below threshold are flagged correctly."""
    from unittest.mock import MagicMock

    scene = _make_scene(
        source_text_en="The king died.",
        adapted_text="The king was very much alive.",
    )
    ep = _make_episode([scene])

    mock_align = MagicMock()
    mock_align.score.return_value = [0.30]  # below 0.80 threshold

    mock_summac = MagicMock()
    mock_summac.score.return_value = [0.20]  # below 0.50 threshold

    result = _score_episode(ep, mock_align, mock_summac, 0.80, 0.50)
    assert result["scenes"][0]["flagged"] is True
    assert "alignscore_below_threshold" in result["scenes"][0]["flag_reasons"]
    assert "summac_below_threshold" in result["scenes"][0]["flag_reasons"]
    assert abs(result["alignscore_mean"] - 0.30) < 1e-9
    assert abs(result["summac_mean"] - 0.20) < 1e-9


def test_flag_logic_above_threshold() -> None:
    """Scenes above both thresholds are not flagged."""
    from unittest.mock import MagicMock

    scene = _make_scene(
        source_text_en="The hero won.",
        adapted_text="The protagonist emerged victorious.",
    )
    ep = _make_episode([scene])

    mock_align = MagicMock()
    mock_align.score.return_value = [0.92]

    mock_summac = MagicMock()
    mock_summac.score.return_value = [0.75]

    result = _score_episode(ep, mock_align, mock_summac, 0.80, 0.50)
    assert result["scenes"][0]["flagged"] is False
    assert result["scenes"][0]["flag_reasons"] == []


def test_cli_faithfulness_no_runners(tmp_path: Path) -> None:
    """CLI exits 1 when neither metric library is available (no ckpt, no summac)."""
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
                "source_text_en": "Hello",
                "adapted_text": "Hi",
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

    result = subprocess.run(
        [
            sys.executable, "-m", "eval", "faithfulness",
            "--dataset-dir", str(episodes_dir),
            "--results-dir", str(tmp_path / "results"),
        ],
        capture_output=True,
        text=True,
        cwd=Path(__file__).parent.parent,
        env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert result.returncode == 1
    assert "Neither AlignScore nor SummaC" in result.stdout
