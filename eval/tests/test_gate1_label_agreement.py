"""Tests for Gate 1 categorical label-agreement module (issue #337, G1-6b).

Uses synthetic aligned gold/model pairs. Where alignment is required, the model
scene's ``flattened_text`` and the gold scene's ``align_text`` share enough tokens
to align under token-Jaccard (``align_scene_to_gold_beat``).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from eval.gates.gate1.label_agreement import (
    compute_field_metrics,
    load_gold_scene_labels,
    run_label_agreement_gate1,
    score_label_agreement,
)
from eval.gates.gate1.schema import ModelRun, ModelScene


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_scene(
    index: int,
    *,
    text: str,
    hook_type: str = "H01",
    adaptation_action: str | None = "keep",
    scene_purpose: str | None = "intro",
    title: str = "Scene",
) -> ModelScene:
    return ModelScene(
        sceneIndex=index,
        sceneTitle=title,
        hookType=hook_type,
        adaptationAction=adaptation_action,
        scenePurpose=scene_purpose,
        flattened_text=text,
        clipCount=2,
    )


def _make_run(
    scenes: list[ModelScene],
    *,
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
        scenes=scenes,
    )


def _make_episode_file(
    episodes_dir: Path,
    project_id: str,
    scenes: list[dict],
) -> None:
    """Write a raw episode JSON with the given scene dicts (partial fixtures ok)."""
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


def _gold_scene(
    order: int,
    *,
    summary: str,
    hook_type: str | None = "H01",
    adaptation_action: str | None = "keep",
    scene_purpose: str | None = "intro",
) -> dict:
    scene: dict = {"scene_order": order, "scene_summary": summary}
    if hook_type is not None:
        scene["hook_type"] = hook_type
    if adaptation_action is not None:
        scene["adaptation_action"] = adaptation_action
    if scene_purpose is not None:
        scene["scene_purpose"] = scene_purpose
    return scene


# ---------------------------------------------------------------------------
# compute_field_metrics — verified macro-F1 math
# ---------------------------------------------------------------------------


def test_compute_field_metrics_empty() -> None:
    m = compute_field_metrics([])
    assert m["accuracy"] is None
    assert m["macro_f1"] is None
    assert m["n"] == 0
    assert m["per_class"] == {}


def test_compute_field_metrics_perfect() -> None:
    pairs = [("h01", "h01"), ("h02", "h02"), ("h01", "h01")]
    m = compute_field_metrics(pairs)
    assert m["accuracy"] == pytest.approx(1.0)
    assert m["macro_f1"] == pytest.approx(1.0)
    assert m["n"] == 3


def test_compute_field_metrics_partial_macro_f1_by_hand() -> None:
    # gold=[h01,h01,h02], model=[h01,h02,h02]
    # accuracy = 2/3
    # h01: TP=1 FP=0 FN=1 -> P=1.0 R=0.5 F1=0.6667
    # h02: TP=1 FP=1 FN=0 -> P=0.5 R=1.0 F1=0.6667
    # macro_f1 = 0.6667
    pairs = [("h01", "h01"), ("h01", "h02"), ("h02", "h02")]
    m = compute_field_metrics(pairs)
    assert m["accuracy"] == pytest.approx(2 / 3)
    assert m["macro_f1"] == pytest.approx(2 / 3)
    assert m["per_class"]["h01"]["precision"] == pytest.approx(1.0)
    assert m["per_class"]["h01"]["recall"] == pytest.approx(0.5)
    assert m["per_class"]["h01"]["f1"] == pytest.approx(2 / 3)
    assert m["per_class"]["h02"]["precision"] == pytest.approx(0.5)
    assert m["per_class"]["h02"]["recall"] == pytest.approx(1.0)
    assert m["per_class"]["h02"]["f1"] == pytest.approx(2 / 3)


def test_compute_field_metrics_class_with_no_predictions_f1_zero() -> None:
    # gold=[h01,h02], model=[h01,h01]: h02 never predicted -> its F1=0
    # h01: TP=1 FP=1 FN=0 -> P=0.5 R=1.0 F1=0.6667
    # h02: TP=0 FP=0 FN=1 -> P=0 R=0 F1=0
    # macro_f1 = (0.6667 + 0) / 2 = 0.3333
    pairs = [("h01", "h01"), ("h02", "h01")]
    m = compute_field_metrics(pairs)
    assert m["accuracy"] == pytest.approx(0.5)
    assert m["macro_f1"] == pytest.approx((2 / 3) / 2)
    assert m["per_class"]["h02"]["f1"] == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# load_gold_scene_labels
# ---------------------------------------------------------------------------


def test_load_gold_scene_labels_basic(tmp_path: Path) -> None:
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    _make_episode_file(
        episodes_dir,
        "IP_001",
        [
            _gold_scene(1, summary="Second summary", hook_type="H02"),
            _gold_scene(0, summary="First summary", hook_type="H01"),
        ],
    )

    gold = load_gold_scene_labels("IP_001", episodes_dir)

    # Sorted by scene_order
    assert [g["align_text"] for g in gold] == ["First summary", "Second summary"]
    assert gold[0]["hook_type"] == "H01"
    assert gold[1]["hook_type"] == "H02"


def test_load_gold_scene_labels_align_text_fallback(tmp_path: Path) -> None:
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    # No scene_summary -> falls back to must_keep_element
    _make_episode_file(
        episodes_dir,
        "IP_001",
        [{"scene_order": 0, "must_keep_element": "The reveal moment", "hook_type": "H01"}],
    )

    gold = load_gold_scene_labels("IP_001", episodes_dir)
    assert gold[0]["align_text"] == "The reveal moment"


def test_load_gold_scene_labels_missing_file(tmp_path: Path) -> None:
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    assert load_gold_scene_labels("NONEXISTENT", episodes_dir) == []


# ---------------------------------------------------------------------------
# score_label_agreement
# ---------------------------------------------------------------------------


def test_score_label_agreement_perfect(tmp_path: Path) -> None:
    gold = [
        {"align_text": "dragon attacks the northern village at dawn", "hook_type": "H01",
         "adaptation_action": "keep", "scene_purpose": "danger"},
        {"align_text": "hero confesses love beneath the cherry blossom tree", "hook_type": "H02",
         "adaptation_action": "visualize", "scene_purpose": "confession"},
    ]
    scenes = [
        _make_scene(0, text="dragon attacks the northern village at dawn",
                    hook_type="H01", adaptation_action="keep", scene_purpose="danger"),
        _make_scene(1, text="hero confesses love beneath the cherry blossom tree",
                    hook_type="H02", adaptation_action="visualize", scene_purpose="confession"),
    ]
    run = _make_run(scenes)

    result = score_label_agreement(run, gold)

    assert result["n_model_scenes"] == 2
    assert result["n_gold_scenes"] == 2
    assert result["n_aligned"] == 2
    for field in ("hook_type", "adaptation_action", "scene_purpose"):
        assert result["fields"][field]["accuracy"] == pytest.approx(1.0)
        assert result["fields"][field]["macro_f1"] == pytest.approx(1.0)
        assert result["fields"][field]["n"] == 2
        assert result["fields"][field]["n_skipped"] == 0


def test_score_label_agreement_partial_mismatch(tmp_path: Path) -> None:
    # hook_type: gold=[H01,H01,H02] model=[H01,H02,H02] -> acc 2/3, macro_f1 2/3
    gold = [
        {"align_text": "alpha bravo charlie delta echo", "hook_type": "H01",
         "adaptation_action": "keep", "scene_purpose": "intro"},
        {"align_text": "foxtrot golf hotel india juliet", "hook_type": "H01",
         "adaptation_action": "keep", "scene_purpose": "intro"},
        {"align_text": "kilo lima mike november oscar", "hook_type": "H02",
         "adaptation_action": "keep", "scene_purpose": "intro"},
    ]
    scenes = [
        _make_scene(0, text="alpha bravo charlie delta echo", hook_type="H01"),
        _make_scene(1, text="foxtrot golf hotel india juliet", hook_type="H02"),
        _make_scene(2, text="kilo lima mike november oscar", hook_type="H02"),
    ]
    run = _make_run(scenes)

    result = score_label_agreement(run, gold)

    assert result["n_aligned"] == 3
    ht = result["fields"]["hook_type"]
    assert ht["accuracy"] == pytest.approx(2 / 3)
    assert ht["macro_f1"] == pytest.approx(2 / 3)
    assert ht["n"] == 3
    # adaptation_action / scene_purpose are all matching -> perfect
    assert result["fields"]["adaptation_action"]["accuracy"] == pytest.approx(1.0)
    assert result["fields"]["scene_purpose"]["accuracy"] == pytest.approx(1.0)


def test_score_label_agreement_optional_field_missing_is_skipped(tmp_path: Path) -> None:
    gold = [
        {"align_text": "alpha bravo charlie delta echo", "hook_type": "H01",
         "adaptation_action": "keep", "scene_purpose": "intro"},
    ]
    # Model scene has adaptationAction=None -> skipped for that field, not a mismatch.
    scenes = [
        _make_scene(0, text="alpha bravo charlie delta echo", hook_type="H01",
                    adaptation_action=None, scene_purpose="intro"),
    ]
    run = _make_run(scenes)

    result = score_label_agreement(run, gold)

    assert result["n_aligned"] == 1
    aa = result["fields"]["adaptation_action"]
    assert aa["n_skipped"] == 1
    assert aa["n"] == 0
    assert aa["accuracy"] is None
    assert aa["macro_f1"] is None
    # hook_type still scored normally
    assert result["fields"]["hook_type"]["accuracy"] == pytest.approx(1.0)


def test_score_label_agreement_missing_gold_field_is_skipped(tmp_path: Path) -> None:
    gold = [
        {"align_text": "alpha bravo charlie delta echo", "hook_type": "H01",
         "adaptation_action": None, "scene_purpose": "intro"},
    ]
    scenes = [
        _make_scene(0, text="alpha bravo charlie delta echo", hook_type="H01",
                    adaptation_action="keep", scene_purpose="intro"),
    ]
    run = _make_run(scenes)

    result = score_label_agreement(run, gold)
    assert result["fields"]["adaptation_action"]["n_skipped"] == 1
    assert result["fields"]["adaptation_action"]["n"] == 0


def test_score_label_agreement_no_gold_overlap_not_aligned(tmp_path: Path) -> None:
    gold = [
        {"align_text": "alpha bravo charlie delta echo", "hook_type": "H01",
         "adaptation_action": "keep", "scene_purpose": "intro"},
    ]
    # Disjoint tokens -> no Jaccard overlap -> not aligned, excluded.
    scenes = [
        _make_scene(0, text="zulu yankee xray whiskey victor", hook_type="H02"),
    ]
    run = _make_run(scenes)

    result = score_label_agreement(run, gold)
    assert result["n_aligned"] == 0
    assert result["fields"]["hook_type"]["n"] == 0
    assert result["fields"]["hook_type"]["accuracy"] is None


def test_score_label_agreement_empty_gold_graceful() -> None:
    scenes = [_make_scene(0, text="alpha bravo charlie", hook_type="H01")]
    run = _make_run(scenes)

    result = score_label_agreement(run, [])
    assert result["n_aligned"] == 0
    assert result["n_gold_scenes"] == 0
    for field in ("hook_type", "adaptation_action", "scene_purpose"):
        assert result["fields"][field]["n"] == 0
        assert result["fields"][field]["accuracy"] is None


# ---------------------------------------------------------------------------
# run_label_agreement_gate1 integration
# ---------------------------------------------------------------------------


def _write_run(runs_dir: Path, run: ModelRun) -> Path:
    subdir = runs_dir / run.run_id
    subdir.mkdir(parents=True, exist_ok=True)
    fpath = subdir / f"{run.project_id}.json"
    fpath.write_text(run.model_dump_json(indent=2), encoding="utf-8")
    return fpath


def test_run_label_agreement_gate1_writes_report(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    scenes = [
        _make_scene(0, text="alpha bravo charlie delta echo", hook_type="H01",
                    adaptation_action="keep", scene_purpose="intro"),
        _make_scene(1, text="kilo lima mike november oscar", hook_type="H02",
                    adaptation_action="visualize", scene_purpose="danger"),
    ]
    run = _make_run(scenes, project_id="IP_001")
    _write_run(runs_dir, run)

    _make_episode_file(
        episodes_dir,
        "IP_001",
        [
            _gold_scene(0, summary="alpha bravo charlie delta echo", hook_type="H01",
                        adaptation_action="keep", scene_purpose="intro"),
            _gold_scene(1, summary="kilo lima mike november oscar", hook_type="H02",
                        adaptation_action="visualize", scene_purpose="danger"),
        ],
    )

    run_label_agreement_gate1(
        runs_dir=runs_dir, episodes_dir=episodes_dir, results_dir=results_dir
    )

    report_files = list(results_dir.glob("gate1-label-agreement-*.json"))
    assert len(report_files) == 1
    report = json.loads(report_files[0].read_text(encoding="utf-8"))
    assert report["gate"] == "gate1"
    assert report["metric"] == "label_agreement"
    assert report["summary"]["scored_runs"] == 1
    assert report["summary"]["total_aligned_scenes"] == 2
    corpus = report["summary"]["corpus_fields"]
    assert corpus["hook_type"]["accuracy"] == pytest.approx(1.0)
    assert corpus["hook_type"]["macro_f1"] == pytest.approx(1.0)
    assert corpus["scene_purpose"]["accuracy"] == pytest.approx(1.0)
    assert len(report["runs"]) == 1


def test_run_label_agreement_gate1_excludes_manifest(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    run = _make_run(
        [_make_scene(0, text="alpha bravo charlie", hook_type="H01")],
        project_id="IP_001",
    )
    subdir = runs_dir / run.run_id
    subdir.mkdir(parents=True)
    (subdir / "IP_001.json").write_text(run.model_dump_json(), encoding="utf-8")
    # manifest.json is malformed but must be ignored (not a parse error).
    (subdir / "manifest.json").write_text("not valid json {{{", encoding="utf-8")

    _make_episode_file(
        episodes_dir, "IP_001",
        [_gold_scene(0, summary="alpha bravo charlie", hook_type="H01")],
    )

    run_label_agreement_gate1(
        runs_dir=runs_dir, episodes_dir=episodes_dir, results_dir=results_dir
    )

    report = json.loads(
        list(results_dir.glob("gate1-label-agreement-*.json"))[0].read_text(encoding="utf-8")
    )
    assert report["summary"]["parse_errors"] == 0
    assert report["summary"]["scored_runs"] == 1


def test_run_label_agreement_gate1_no_runs_exits_0(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    with pytest.raises(SystemExit) as exc_info:
        run_label_agreement_gate1(
            runs_dir=runs_dir, episodes_dir=episodes_dir, results_dir=results_dir
        )
    assert exc_info.value.code == 0


def test_run_label_agreement_gate1_parse_error_exits_1(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    subdir = runs_dir / "rag_on_abc12345_20260618_143022"
    subdir.mkdir(parents=True)
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    (subdir / "IP_001.json").write_text("this is not valid json {{{{", encoding="utf-8")
    _make_episode_file(
        episodes_dir, "IP_001",
        [_gold_scene(0, summary="alpha bravo charlie", hook_type="H01")],
    )

    with pytest.raises(SystemExit) as exc_info:
        run_label_agreement_gate1(
            runs_dir=runs_dir, episodes_dir=episodes_dir, results_dir=results_dir
        )
    assert exc_info.value.code == 1

    report = json.loads(
        list(results_dir.glob("gate1-label-agreement-*.json"))[0].read_text(encoding="utf-8")
    )
    assert report["summary"]["parse_errors"] == 1
    assert len(report["errors"]) == 1


def test_run_label_agreement_gate1_run_id_filter(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    for run_id, config in (
        ("rag_on_abc12345_20260618_143022", "rag_on"),
        ("control_abc12345_20260618_143022", "control"),
    ):
        run = _make_run(
            [_make_scene(0, text="alpha bravo charlie", hook_type="H01")],
            project_id="IP_001",
            run_id=run_id,
            config=config,
        )
        _write_run(runs_dir, run)

    _make_episode_file(
        episodes_dir, "IP_001",
        [_gold_scene(0, summary="alpha bravo charlie", hook_type="H01")],
    )

    run_label_agreement_gate1(
        runs_dir=runs_dir,
        episodes_dir=episodes_dir,
        results_dir=results_dir,
        run_id_filter="rag_on_abc12345_20260618_143022",
    )

    report = json.loads(
        list(results_dir.glob("gate1-label-agreement-*.json"))[0].read_text(encoding="utf-8")
    )
    assert report["summary"]["scored_runs"] == 1
    assert report["runs"][0]["run_id"] == "rag_on_abc12345_20260618_143022"
