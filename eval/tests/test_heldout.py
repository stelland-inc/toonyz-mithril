"""Gate 1 held-out split filter tests (no real data required).

Covers:
- HeldoutFilter loading and membership
- filter_files helper
- Empty split is a no-op
- load_heldout_ids convenience function
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval.gates.gate1.heldout import HeldoutFilter, load_heldout_ids

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

FIXTURE_SPLIT = {
    "version": "2026-01-01",
    "rationale": "fixture for unit tests",
    "heldout_project_ids": ["IP_HELD_A", "IP_HELD_B"],
    "train_project_ids": ["IP_TRAIN_X", "IP_TRAIN_Y"],
}


@pytest.fixture
def split_file(tmp_path: Path) -> Path:
    p = tmp_path / "heldout_split.json"
    p.write_text(json.dumps(FIXTURE_SPLIT), encoding="utf-8")
    return p


@pytest.fixture
def empty_split_file(tmp_path: Path) -> Path:
    p = tmp_path / "empty_split.json"
    p.write_text(
        json.dumps({"heldout_project_ids": [], "train_project_ids": ["IP_001"]}),
        encoding="utf-8",
    )
    return p


# ---------------------------------------------------------------------------
# HeldoutFilter — loading
# ---------------------------------------------------------------------------


def test_heldout_ids_loaded(split_file: Path) -> None:
    f = HeldoutFilter(split_file)
    assert f.heldout_ids == frozenset({"IP_HELD_A", "IP_HELD_B"})


def test_heldout_ids_is_frozenset(split_file: Path) -> None:
    f = HeldoutFilter(split_file)
    assert isinstance(f.heldout_ids, frozenset)


# ---------------------------------------------------------------------------
# HeldoutFilter — is_heldout membership
# ---------------------------------------------------------------------------


def test_is_heldout_true_for_held_titles(split_file: Path) -> None:
    f = HeldoutFilter(split_file)
    assert f.is_heldout("IP_HELD_A")
    assert f.is_heldout("IP_HELD_B")


def test_is_heldout_false_for_train_title(split_file: Path) -> None:
    f = HeldoutFilter(split_file)
    assert not f.is_heldout("IP_TRAIN_X")


def test_is_heldout_false_for_unknown_title(split_file: Path) -> None:
    f = HeldoutFilter(split_file)
    assert not f.is_heldout("IP_UNKNOWN")


def test_is_heldout_false_for_empty_string(split_file: Path) -> None:
    f = HeldoutFilter(split_file)
    assert not f.is_heldout("")


# ---------------------------------------------------------------------------
# HeldoutFilter — empty split is a no-op
# ---------------------------------------------------------------------------


def test_empty_split_noop_membership(empty_split_file: Path) -> None:
    f = HeldoutFilter(empty_split_file)
    assert f.heldout_ids == frozenset()
    assert not f.is_heldout("IP_001")
    assert not f.is_heldout("IP_ANYTHING")


# ---------------------------------------------------------------------------
# HeldoutFilter — filter_files
# ---------------------------------------------------------------------------


def test_filter_files_excludes_held_out(split_file: Path, tmp_path: Path) -> None:
    pids = ["IP_HELD_A", "IP_HELD_B", "IP_TRAIN_X", "IP_TRAIN_Y"]
    files = [tmp_path / f"{pid}.json" for pid in pids]
    for fi in files:
        fi.touch()

    f = HeldoutFilter(split_file)
    result = f.filter_files(files, project_id_fn=lambda p: p.stem)

    result_names = {p.stem for p in result}
    assert "IP_HELD_A" not in result_names
    assert "IP_HELD_B" not in result_names
    assert "IP_TRAIN_X" in result_names
    assert "IP_TRAIN_Y" in result_names


def test_filter_files_empty_heldout_keeps_all(empty_split_file: Path, tmp_path: Path) -> None:
    pids = ["IP_001", "IP_002", "IP_003"]
    files = [tmp_path / f"{pid}.json" for pid in pids]
    for fi in files:
        fi.touch()

    f = HeldoutFilter(empty_split_file)
    result = f.filter_files(files, project_id_fn=lambda p: p.stem)
    assert len(result) == len(files)


def test_filter_files_unknown_pid_passes_through(split_file: Path, tmp_path: Path) -> None:
    """Files where project_id_fn returns '' are not treated as held-out."""
    files = [tmp_path / "no_pid.json"]
    files[0].touch()

    f = HeldoutFilter(split_file)
    result = f.filter_files(files, project_id_fn=lambda _: "")
    assert len(result) == 1


# ---------------------------------------------------------------------------
# load_heldout_ids convenience function
# ---------------------------------------------------------------------------


def test_load_heldout_ids(split_file: Path) -> None:
    ids = load_heldout_ids(split_file)
    assert "IP_HELD_A" in ids
    assert "IP_HELD_B" in ids
    assert "IP_TRAIN_X" not in ids


def test_load_heldout_ids_empty(empty_split_file: Path) -> None:
    ids = load_heldout_ids(empty_split_file)
    assert ids == frozenset()
