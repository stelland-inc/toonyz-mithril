"""Tests for eval.gates.gate0.review_queue (issue #311).

All tests use synthetic JSON payloads that match the faithfulness and
coverage report schemas — no SummaC / AlignScore models are loaded.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval.gates.gate0.review_queue import (
    _P1,
    _P2,
    _P3,
    _build_queue,
    _parse_coverage_report,
    _parse_faithfulness_report,
    run_review_queue,
)


# ---------------------------------------------------------------------------
# Fixtures — minimal synthetic reports
# ---------------------------------------------------------------------------

FAITH_REPORT = {
    "run_at": "2026-06-18T00:00:00+00:00",
    "episodes": [
        {
            "episode_id": "ep01",
            "title": "Episode 1",
            "n_scenes": 2,
            "n_scored": 2,
            "scenes": [
                {
                    "scene_id": "ep01-s01",
                    "scene_order": 1,
                    "alignscore": 0.60,
                    "summac": 0.40,
                    "flagged": True,
                    "flag_reasons": ["alignscore_below_threshold", "summac_below_threshold"],
                },
                {
                    "scene_id": "ep01-s02",
                    "scene_order": 2,
                    "alignscore": 0.90,
                    "summac": 0.70,
                    "flagged": False,
                    "flag_reasons": [],
                },
            ],
        }
    ],
    "low_score_flags": [],
}

COV_REPORT = {
    "run_at": "2026-06-18T00:00:00+00:00",
    "episodes": [
        {
            "episode_id": "ep01",
            "title": "Episode 1",
            "n_scenes": 2,
            "n_scored": 2,
            "scenes": [
                {
                    "scene_id": "ep01-s01",
                    "scene_order": 1,
                    "coverage_score": 0.45,
                    "n_source_sentences": 3,
                    "n_omitted": 2,
                    "omitted_beats": [
                        {"sentence": "Beat A", "nli_score": 0.30},
                        {"sentence": "Beat B", "nli_score": 0.40},
                    ],
                },
                {
                    "scene_id": "ep01-s02",
                    "scene_order": 2,
                    "coverage_score": 0.80,
                    "n_source_sentences": 2,
                    "n_omitted": 0,
                    "omitted_beats": [],
                },
            ],
        }
    ],
    "omitted_beats": [],
}


# ---------------------------------------------------------------------------
# Unit tests — parse helpers
# ---------------------------------------------------------------------------


def test_parse_faithfulness_report_indexes_by_key() -> None:
    idx = _parse_faithfulness_report(FAITH_REPORT)
    assert ("ep01", "ep01-s01") in idx
    assert ("ep01", "ep01-s02") in idx


def test_parse_faithfulness_report_flag_bit() -> None:
    idx = _parse_faithfulness_report(FAITH_REPORT)
    assert idx[("ep01", "ep01-s01")]["flagged"] is True
    assert idx[("ep01", "ep01-s02")]["flagged"] is False


def test_parse_faithfulness_report_scores() -> None:
    idx = _parse_faithfulness_report(FAITH_REPORT)
    scene = idx[("ep01", "ep01-s01")]
    assert scene["alignscore"] == pytest.approx(0.60)
    assert scene["summac"] == pytest.approx(0.40)


def test_parse_coverage_report_indexes_by_key() -> None:
    idx = _parse_coverage_report(COV_REPORT)
    assert ("ep01", "ep01-s01") in idx
    assert ("ep01", "ep01-s02") in idx


def test_parse_coverage_report_flag_bit() -> None:
    idx = _parse_coverage_report(COV_REPORT)
    assert idx[("ep01", "ep01-s01")]["flagged"] is True   # n_omitted=2
    assert idx[("ep01", "ep01-s02")]["flagged"] is False  # n_omitted=0


def test_parse_coverage_report_n_omitted() -> None:
    idx = _parse_coverage_report(COV_REPORT)
    assert idx[("ep01", "ep01-s01")]["n_omitted"] == 2


# ---------------------------------------------------------------------------
# Unit tests — _build_queue priority assignment
# ---------------------------------------------------------------------------


def test_build_queue_p1_when_both_flagged() -> None:
    faith_idx = {("ep01", "s01"): {"flagged": True, "alignscore": 0.5, "summac": 0.3, "flag_reasons": ["a"], "scene_order": 1}}
    cov_idx   = {("ep01", "s01"): {"flagged": True, "coverage_score": 0.4, "n_omitted": 1, "scene_order": 1}}
    queue = _build_queue(faith_idx, cov_idx)
    assert len(queue) == 1
    assert queue[0]["priority"] == _P1


def test_build_queue_p2_faithfulness_only() -> None:
    faith_idx = {("ep01", "s01"): {"flagged": True, "alignscore": 0.5, "summac": 0.3, "flag_reasons": ["a"], "scene_order": 1}}
    cov_idx   = {("ep01", "s01"): {"flagged": False, "coverage_score": 0.8, "n_omitted": 0, "scene_order": 1}}
    queue = _build_queue(faith_idx, cov_idx)
    assert queue[0]["priority"] == _P2


def test_build_queue_p3_coverage_only() -> None:
    faith_idx = {("ep01", "s01"): {"flagged": False, "alignscore": 0.9, "summac": 0.7, "flag_reasons": [], "scene_order": 1}}
    cov_idx   = {("ep01", "s01"): {"flagged": True, "coverage_score": 0.3, "n_omitted": 2, "scene_order": 1}}
    queue = _build_queue(faith_idx, cov_idx)
    assert queue[0]["priority"] == _P3


def test_build_queue_excludes_unflagged_scenes() -> None:
    faith_idx = {("ep01", "s01"): {"flagged": False, "alignscore": 0.9, "summac": 0.7, "flag_reasons": [], "scene_order": 1}}
    cov_idx   = {("ep01", "s01"): {"flagged": False, "coverage_score": 0.8, "n_omitted": 0, "scene_order": 1}}
    queue = _build_queue(faith_idx, cov_idx)
    assert queue == []


def test_build_queue_sort_order() -> None:
    """P1 items appear before P2, which appear before P3."""
    faith_idx = {
        ("ep01", "s01"): {"flagged": True, "alignscore": 0.5, "summac": 0.3, "flag_reasons": ["a"], "scene_order": 1},
        ("ep01", "s02"): {"flagged": True, "alignscore": 0.5, "summac": 0.3, "flag_reasons": ["a"], "scene_order": 2},
    }
    cov_idx = {
        ("ep01", "s01"): {"flagged": False, "coverage_score": 0.8, "n_omitted": 0, "scene_order": 1},
        ("ep01", "s02"): {"flagged": True,  "coverage_score": 0.3, "n_omitted": 2, "scene_order": 2},
    }
    queue = _build_queue(faith_idx, cov_idx)
    priorities = [r["priority"] for r in queue]
    assert priorities == [_P1, _P2]


def test_build_queue_only_faithfulness_report() -> None:
    """Works fine when no coverage data is available."""
    faith_idx = {("ep01", "s01"): {"flagged": True, "alignscore": 0.5, "summac": 0.3, "flag_reasons": ["a"], "scene_order": 1}}
    queue = _build_queue(faith_idx, {})
    assert len(queue) == 1
    assert queue[0]["priority"] == _P2
    assert queue[0]["coverage_score"] is None


def test_build_queue_only_coverage_report() -> None:
    """Works fine when no faithfulness data is available."""
    cov_idx = {("ep01", "s01"): {"flagged": True, "coverage_score": 0.3, "n_omitted": 1, "scene_order": 1}}
    queue = _build_queue({}, cov_idx)
    assert len(queue) == 1
    assert queue[0]["priority"] == _P3
    assert queue[0]["alignscore"] is None


# ---------------------------------------------------------------------------
# Integration tests — run_review_queue with synthetic report files
# ---------------------------------------------------------------------------


def test_run_review_queue_produces_json_and_csv(tmp_path: Path) -> None:
    results = tmp_path / "results"
    results.mkdir()

    (results / "faithfulness-20260618T000001.json").write_text(
        json.dumps(FAITH_REPORT), encoding="utf-8"
    )
    (results / "coverage-20260618T000002.json").write_text(
        json.dumps(COV_REPORT), encoding="utf-8"
    )

    run_review_queue(results_dir=results)

    json_files = list(results.glob("review-queue-*.json"))
    csv_files  = list(results.glob("review-queue-*.csv"))
    assert len(json_files) == 1
    assert len(csv_files) == 1


def test_run_review_queue_json_content(tmp_path: Path) -> None:
    results = tmp_path / "results"
    results.mkdir()

    (results / "faithfulness-20260618T000001.json").write_text(
        json.dumps(FAITH_REPORT), encoding="utf-8"
    )
    (results / "coverage-20260618T000002.json").write_text(
        json.dumps(COV_REPORT), encoding="utf-8"
    )

    run_review_queue(results_dir=results)

    out = json.loads(next(results.glob("review-queue-*.json")).read_text(encoding="utf-8"))
    assert "review_queue" in out
    assert "summary" in out
    queue = out["review_queue"]
    # ep01-s01 is flagged by both metrics → P1
    assert any(r["scene_id"] == "ep01-s01" and r["priority"] == _P1 for r in queue)
    # ep01-s02 is not flagged → not in queue
    assert not any(r["scene_id"] == "ep01-s02" for r in queue)


def test_run_review_queue_csv_content(tmp_path: Path) -> None:
    import csv as _csv

    results = tmp_path / "results"
    results.mkdir()

    (results / "faithfulness-20260618T000001.json").write_text(
        json.dumps(FAITH_REPORT), encoding="utf-8"
    )
    (results / "coverage-20260618T000002.json").write_text(
        json.dumps(COV_REPORT), encoding="utf-8"
    )

    run_review_queue(results_dir=results)

    csv_path = next(results.glob("review-queue-*.csv"))
    with csv_path.open(encoding="utf-8") as fh:
        rows = list(_csv.DictReader(fh))

    assert len(rows) == 1  # only ep01-s01 is flagged
    assert rows[0]["priority"] == _P1
    assert rows[0]["episode_id"] == "ep01"
    assert rows[0]["scene_id"] == "ep01-s01"


def test_run_review_queue_no_csv(tmp_path: Path) -> None:
    results = tmp_path / "results"
    results.mkdir()

    (results / "faithfulness-20260618T000001.json").write_text(
        json.dumps(FAITH_REPORT), encoding="utf-8"
    )

    run_review_queue(results_dir=results, output_csv=False)

    assert len(list(results.glob("review-queue-*.csv"))) == 0
    assert len(list(results.glob("review-queue-*.json"))) == 1


def test_run_review_queue_explicit_paths(tmp_path: Path) -> None:
    results = tmp_path / "results"
    other   = tmp_path / "other"
    results.mkdir()
    other.mkdir()

    faith_path = other / "faith.json"
    cov_path   = other / "cov.json"
    faith_path.write_text(json.dumps(FAITH_REPORT), encoding="utf-8")
    cov_path.write_text(json.dumps(COV_REPORT), encoding="utf-8")

    run_review_queue(
        results_dir=results,
        faithfulness_report=faith_path,
        coverage_report=cov_path,
    )

    assert len(list(results.glob("review-queue-*.json"))) == 1


def test_run_review_queue_exits_when_no_reports(tmp_path: Path) -> None:
    results = tmp_path / "empty_results"
    results.mkdir()

    with pytest.raises(SystemExit) as exc_info:
        run_review_queue(results_dir=results)

    assert exc_info.value.code == 1
