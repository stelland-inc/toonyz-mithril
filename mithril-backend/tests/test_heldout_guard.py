"""Tests for Gate 1 held-out leakage guards in import_examples, build_templates,
and the query_slot_examples retrieval guard.

No real data, no Firestore/ChromaDB connections required — all ChromaDB calls
are mocked via unittest.mock.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------

FIXTURE_SPLIT = {
    "version": "2026-01-01",
    "rationale": "fixture",
    "heldout_project_ids": ["IP_HELD_A", "IP_HELD_B"],
    "train_project_ids": ["IP_TRAIN_X"],
}

TRAIN_FILE_DATA = {
    "project_id": "IP_TRAIN_X",
    "genre": "fantasy",
    "tabs": {
        "10_VIDEO_STRUCTURE_MAP": {
            "data": [
                {
                    "reason_for_selection": "adaptation_priority=high hook_strength=5/5",
                    "selected_scene_id": "IP_TRAIN_X_ep01_s01",
                    "structure_slot": "HOOK",
                    "scene_summary": "hero stands",
                    "key_line": "I will win",
                    "transition_note": "",
                    "adaptation_action": "visualize",
                    "visual_focus": "",
                }
            ]
        }
    },
}

HELDOUT_FILE_DATA = {
    "project_id": "IP_HELD_A",
    "genre": "romance",
    "tabs": {
        "10_VIDEO_STRUCTURE_MAP": {
            "data": [
                {
                    "reason_for_selection": "adaptation_priority=high hook_strength=5/5",
                    "selected_scene_id": "IP_HELD_A_ep01_s01",
                    "structure_slot": "HOOK",
                    "scene_summary": "lovers meet",
                    "key_line": "I love you",
                    "transition_note": "",
                    "adaptation_action": "visualize",
                    "visual_focus": "",
                }
            ]
        }
    },
}


@pytest.fixture
def split_file(tmp_path: Path) -> Path:
    p = tmp_path / "heldout_split.json"
    p.write_text(json.dumps(FIXTURE_SPLIT), encoding="utf-8")
    return p


@pytest.fixture
def dataset_dir(tmp_path: Path) -> Path:
    d = tmp_path / "dataset"
    d.mkdir()
    (d / "train.json").write_text(json.dumps(TRAIN_FILE_DATA), encoding="utf-8")
    (d / "held.json").write_text(json.dumps(HELDOUT_FILE_DATA), encoding="utf-8")
    return d


# ---------------------------------------------------------------------------
# import_examples — held-out file skipped
# ---------------------------------------------------------------------------


def test_import_file_skips_heldout(tmp_path: Path) -> None:
    from scripts.import_examples import import_file

    f = tmp_path / "held.json"
    f.write_text(json.dumps(HELDOUT_FILE_DATA), encoding="utf-8")

    heldout: frozenset[str] = frozenset({"IP_HELD_A", "IP_HELD_B"})
    imported, skipped = import_file(f, heldout)
    assert imported == 0
    assert skipped == 0  # not even processed — returned (0,0) immediately


def test_import_file_processes_train(tmp_path: Path) -> None:
    from scripts.import_examples import import_file

    f = tmp_path / "train.json"
    f.write_text(json.dumps(TRAIN_FILE_DATA), encoding="utf-8")

    heldout: frozenset[str] = frozenset({"IP_HELD_A", "IP_HELD_B"})
    with patch("scripts.import_examples.add_example") as mock_add:
        imported, skipped = import_file(f, heldout)
    assert imported == 1
    assert mock_add.call_count == 1
    # project_id forwarded to add_example
    call_kwargs = mock_add.call_args.kwargs
    assert call_kwargs["project_id"] == "IP_TRAIN_X"


def test_import_run_filters_heldout_dir(dataset_dir: Path, split_file: Path) -> None:
    from scripts.import_examples import run

    with patch("scripts.import_examples.add_example") as mock_add:
        run(str(dataset_dir), heldout_split=str(split_file))

    added_project_ids = [c.kwargs["project_id"] for c in mock_add.call_args_list]
    assert "IP_HELD_A" not in added_project_ids
    assert "IP_TRAIN_X" in added_project_ids


# ---------------------------------------------------------------------------
# build_templates — held-out file excluded from collect_rows
# ---------------------------------------------------------------------------


def test_collect_rows_excludes_heldout(dataset_dir: Path) -> None:
    from scripts.build_templates import collect_rows

    heldout: frozenset[str] = frozenset({"IP_HELD_A", "IP_HELD_B"})
    by_genre = collect_rows(dataset_dir, genre_filter=None, heldout=heldout)

    # romance rows came from IP_HELD_A — must be absent
    assert "romance" not in by_genre
    # fantasy rows from IP_TRAIN_X — must be present
    assert "fantasy" in by_genre


def test_collect_rows_empty_heldout_keeps_all(dataset_dir: Path) -> None:
    from scripts.build_templates import collect_rows

    by_genre = collect_rows(dataset_dir, genre_filter=None, heldout=None)
    genres = set(by_genre.keys())
    assert "fantasy" in genres
    assert "romance" in genres


# ---------------------------------------------------------------------------
# examples.py — retrieval guard in _base_query
# ---------------------------------------------------------------------------


def _make_chroma_result(project_ids: list[str]) -> dict:
    """Build a fake chromadb query() return value."""
    docs = [f"doc_{i}" for i in range(len(project_ids))]
    metas = [
        {
            "project_id": pid,
            "structure_slot": "HOOK",
            "adaptation_action": "visualize",
            "key_line": "line",
            "transition_note": "",
            "hook_strength": "5",
        }
        for pid in project_ids
    ]
    return {"documents": [docs], "metadatas": [metas]}


def test_base_query_strips_heldout_rows() -> None:
    from app.services.examples import _base_query

    chroma_result = _make_chroma_result(["IP_HELD_A", "IP_TRAIN_X", "IP_HELD_B"])

    with (
        patch("app.services.examples.get_collection") as mock_col,
        patch("app.services.examples.query", return_value=chroma_result),
    ):
        examples = _base_query(
            genre=None,
            source_text="test",
            api_key="fake",
            n_results=5,
            heldout_project_ids=frozenset({"IP_HELD_A", "IP_HELD_B"}),
        )

    project_ids = [e["project_id"] for e in examples]
    assert "IP_HELD_A" not in project_ids
    assert "IP_HELD_B" not in project_ids
    assert "IP_TRAIN_X" in project_ids


def test_base_query_no_guard_returns_all() -> None:
    from app.services.examples import _base_query

    chroma_result = _make_chroma_result(["IP_HELD_A", "IP_TRAIN_X"])

    with (
        patch("app.services.examples.get_collection"),
        patch("app.services.examples.query", return_value=chroma_result),
    ):
        examples = _base_query(
            genre=None,
            source_text="test",
            api_key="fake",
            n_results=5,
            heldout_project_ids=None,
        )

    assert len(examples) == 2


def test_base_query_empty_heldout_is_noop() -> None:
    from app.services.examples import _base_query

    chroma_result = _make_chroma_result(["IP_HELD_A", "IP_TRAIN_X"])

    with (
        patch("app.services.examples.get_collection"),
        patch("app.services.examples.query", return_value=chroma_result),
    ):
        examples = _base_query(
            genre=None,
            source_text="test",
            api_key="fake",
            n_results=5,
            heldout_project_ids=frozenset(),  # empty = no-op
        )

    assert len(examples) == 2


# ---------------------------------------------------------------------------
# query_slot_examples — guard propagated through slot path
# ---------------------------------------------------------------------------


def test_query_slot_examples_guard_propagated() -> None:
    from app.services.examples import query_slot_examples

    chroma_result = _make_chroma_result(["IP_HELD_A", "IP_TRAIN_X"])

    with (
        patch("app.services.examples.get_collection"),
        patch("app.services.examples.query", return_value=chroma_result),
    ):
        ctx = query_slot_examples(
            template_slot=None,
            source_text="test",
            api_key="fake",
            heldout_project_ids=frozenset({"IP_HELD_A"}),
        )

    # The RAG context should not mention the held-out project's data
    # (key_line "line" appears for both but project_id guard removes IP_HELD_A row)
    assert isinstance(ctx, str)
    # Only one example should remain — check the format contains exactly one entry
    assert ctx.count("[사례") == 1
