"""Tests for eval/eval/gates/gate1/generate.py.

All HTTP calls are mocked via unittest.mock — no real network traffic.
Filesystem I/O uses pytest's tmp_path fixture.
"""
from __future__ import annotations

import json
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from eval.gates.gate1.generate import load_episode_text, run_generation


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

_MINIMAL_ADAPTATION_RESULT = {
    "projectId": "test_proj",
    "adaptedScenes": [
        {
            "sceneTitle": "Opening",
            "narrativeBeat": "Hero enters the scene.",
            "hookType": "H01",
            "clips": [
                {
                    "clipIndex": 0,
                    "action": "Hero walks forward.",
                    "emotionalBeat": "determined",
                    "shotType": "medium",
                    "cameraMovement": "static",
                    "transitionOut": "cut",
                    "colorPalette": ["blue"],
                    "lightingMood": "bright",
                    "atmosphere": "tense",
                    "estimatedDurationSeconds": 3.0,
                }
            ],
        }
    ],
    "genre": "action",
    "adaptationNotes": "Short adaptation.",
    "estimatedTotalDuration": "30s",
    "ragSkipped": False,
}


def _make_heldout_split(tmp_path: Path, heldout_ids: list[str], train_ids: list[str] | None = None) -> Path:
    split = {
        "heldout_project_ids": heldout_ids,
        "train_project_ids": train_ids or [],
    }
    p = tmp_path / "heldout_split.json"
    p.write_text(json.dumps(split), encoding="utf-8")
    return p


def _make_episode_file(episodes_dir: Path, project_id: str, *, en: str | None = None, ko: str | None = None, genre: str = "action") -> None:
    data: dict = {"project_id": project_id, "genre": genre}
    if en is not None:
        data["source_text_en"] = en
    if ko is not None:
        data["source_text_ko"] = ko
    (episodes_dir / f"{project_id}.json").write_text(json.dumps(data), encoding="utf-8")


def _mock_submit_response(job_id: str = "job_abc") -> MagicMock:
    m = MagicMock()
    m.__enter__ = lambda s: s
    m.__exit__ = MagicMock(return_value=False)
    m.read.return_value = json.dumps({"job_id": job_id}).encode()
    return m


def _mock_status_response(status: str = "completed") -> MagicMock:
    m = MagicMock()
    m.__enter__ = lambda s: s
    m.__exit__ = MagicMock(return_value=False)
    payload = {"status": status, "result": _MINIMAL_ADAPTATION_RESULT}
    m.read.return_value = json.dumps(payload).encode()
    return m


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_run_generation_rag_on_writes_files(tmp_path: Path) -> None:
    """rag_on config: project JSON and manifest are written, success_count == 1."""
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    _make_episode_file(episodes_dir, "proj_001", en="Once upon a time.", genre="fantasy")

    runs_dir = tmp_path / "runs"
    split_path = _make_heldout_split(tmp_path, heldout_ids=["proj_001"])

    call_count = 0

    def fake_urlopen(req):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return _mock_submit_response("job_x1")
        return _mock_status_response("completed")

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        manifest = run_generation(
            config="rag_on",
            backend_url="http://localhost:8000",
            internal_secret="test-secret",
            model="gemini-2.5-pro",
            git_sha="abc12345abcdef",
            runs_dir=runs_dir,
            episodes_dir=episodes_dir,
            heldout_split_path=split_path,
            poll_interval=0.0,
            timeout_seconds=30.0,
        )

    assert manifest["success_count"] == 1
    assert manifest["fail_count"] == 0
    assert manifest["config"] == "rag_on"

    # locate the run dir and check project file exists
    run_dirs = list(runs_dir.iterdir())
    assert len(run_dirs) == 1
    run_dir = run_dirs[0]
    assert (run_dir / "proj_001.json").exists()
    assert (run_dir / "manifest.json").exists()


def test_run_generation_control_uses_skip_rag(tmp_path: Path) -> None:
    """control config: the POST payload must have skip_rag=True."""
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    _make_episode_file(episodes_dir, "proj_002", en="Some text.", genre="romance")

    runs_dir = tmp_path / "runs"
    split_path = _make_heldout_split(tmp_path, heldout_ids=["proj_002"])

    posted_payloads: list[dict] = []
    call_count = 0

    def fake_urlopen(req):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # capture the POST body
            body = req.data
            posted_payloads.append(json.loads(body.decode()))
            return _mock_submit_response("job_ctrl")
        return _mock_status_response("completed")

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        manifest = run_generation(
            config="control",
            backend_url="http://localhost:8000",
            internal_secret="test-secret",
            model="gemini-2.5-pro",
            git_sha="deadbeef",
            runs_dir=runs_dir,
            episodes_dir=episodes_dir,
            heldout_split_path=split_path,
            poll_interval=0.0,
            timeout_seconds=30.0,
        )

    assert manifest["config"] == "control"
    assert len(posted_payloads) == 1
    assert posted_payloads[0]["skip_rag"] is True


def test_run_generation_handles_failed_job(tmp_path: Path) -> None:
    """A failed job status increments fail_count and does NOT write a project JSON."""
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    _make_episode_file(episodes_dir, "proj_003", en="Sad story.", genre="thriller")

    runs_dir = tmp_path / "runs"
    split_path = _make_heldout_split(tmp_path, heldout_ids=["proj_003"])

    call_count = 0

    def fake_urlopen(req):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return _mock_submit_response("job_fail")
        return _mock_status_response("failed")

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        manifest = run_generation(
            config="rag_on",
            backend_url="http://localhost:8000",
            internal_secret="test-secret",
            model="gemini-2.5-pro",
            git_sha="cafebabe",
            runs_dir=runs_dir,
            episodes_dir=episodes_dir,
            heldout_split_path=split_path,
            poll_interval=0.0,
            timeout_seconds=30.0,
        )

    assert manifest["fail_count"] == 1
    assert manifest["success_count"] == 0

    run_dirs = list(runs_dir.iterdir())
    assert len(run_dirs) == 1
    run_dir = run_dirs[0]
    # project JSON should NOT exist for a failed job
    assert not (run_dir / "proj_003.json").exists()
    # manifest is always written
    assert (run_dir / "manifest.json").exists()


def test_load_episode_text_uses_en_over_ko(tmp_path: Path) -> None:
    """source_text_en is preferred when both fields are present."""
    ep = {
        "project_id": "proj_en",
        "source_text_en": "English text.",
        "source_text_ko": "Korean text.",
        "genre": "action",
    }
    (tmp_path / "proj_en.json").write_text(json.dumps(ep), encoding="utf-8")

    text, genre = load_episode_text("proj_en", tmp_path)
    assert text == "English text."
    assert genre == "action"


def test_load_episode_text_falls_back_to_ko(tmp_path: Path) -> None:
    """When source_text_en is absent, source_text_ko is used."""
    ep = {
        "project_id": "proj_ko",
        "source_text_ko": "한국어 텍스트.",
        "genre": "romance",
    }
    (tmp_path / "proj_ko.json").write_text(json.dumps(ep), encoding="utf-8")

    text, genre = load_episode_text("proj_ko", tmp_path)
    assert text == "한국어 텍스트."
    assert genre == "romance"
