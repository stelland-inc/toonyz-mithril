"""The archive copy and its checks, the worktree proof, and the files that key the cache."""

from __future__ import annotations

import os

import pytest

from scripts.mutation.sandbox import (CopyError, blob_check, make_copy, manifest, same_state, sha256_file,
                                      worktree_state)
from scripts.mutation.support import support_files

from .toyrepo import commit, git, make_repo, write


def test_the_copy_is_the_commit_byte_for_byte(tmp_path):
    repo, head = make_repo(tmp_path)
    write(repo, {"mithril-backend/app/calc.py": "# uncommitted change\n"})  # the worktree is not what is copied
    rec = make_copy(repo, head, ["mithril-backend"], tmp_path / "copy")
    assert rec["blob_check"]["checked"] == rec["blob_check"]["matching"] == rec["files"]
    assert "uncommitted" not in (tmp_path / "copy/mithril-backend/app/calc.py").read_text()
    assert rec["manifest_sha256"]


def test_a_copy_needs_an_empty_folder_and_a_tampered_copy_fails_the_blob_check(tmp_path):
    repo, head = make_repo(tmp_path)
    make_copy(repo, head, ["mithril-backend"], tmp_path / "copy")
    with pytest.raises(CopyError):
        make_copy(repo, head, ["mithril-backend"], tmp_path / "copy")
    (tmp_path / "copy/mithril-backend/app/limits.py").write_text("LOW = 1\n")
    check = blob_check(repo, head, ["mithril-backend"], tmp_path / "copy")
    assert check["mismatched"] == ["mithril-backend/app/limits.py"]


def test_overlay_files_are_copied_and_hashed(tmp_path):
    repo, head = make_repo(tmp_path)
    write(repo, {"mithril-backend/app/new.py": "Y = 1\n"})
    rec = make_copy(repo, head, ["mithril-backend"], tmp_path / "copy", overlay_root=repo,
                    overlays=("mithril-backend/app/new.py",))
    (applied,) = rec["overlays"]
    assert applied["in_commit"] is False
    assert applied["sha256"] == sha256_file(tmp_path / "copy/mithril-backend/app/new.py")


def test_a_symlink_out_of_the_copy_is_refused(tmp_path):
    repo, _ = make_repo(tmp_path)
    os.symlink("../../../outside", repo / "mithril-backend/app/escape")  # leaves the copy's root
    head = commit(repo, "symlink")
    with pytest.raises(CopyError, match="symlink"):
        make_copy(repo, head, ["mithril-backend"], tmp_path / "copy")


@pytest.mark.parametrize("change", ["tracked", "untracked", "ignored-deep"])
def test_the_worktree_proof_sees_every_kind_of_change(tmp_path, change):
    repo, _ = make_repo(tmp_path)
    (repo / "ignored").mkdir()
    before = worktree_state(repo, ("mithril-backend/app", "ignored"))
    assert same_state(before, worktree_state(repo, ("mithril-backend/app", "ignored")))
    if change == "tracked":
        (repo / "mithril-backend/app/limits.py").write_text("LOW = 9\n")
    elif change == "untracked":
        (repo / "mithril-backend/new.txt").write_text("x")
    else:
        (repo / "ignored/cache.pyc").write_text("x")
    assert not same_state(before, worktree_state(repo, ("mithril-backend/app", "ignored")))


def test_manifest_hashes_every_file(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a/b.txt").write_text("1")
    (tmp_path / "c.txt").write_text("2")
    assert set(manifest(tmp_path)) == {"a/b.txt", "c.txt"}


def test_support_files_cover_conftest_helpers_fixtures_and_imports_but_not_other_tests(tmp_path):
    repo, _ = make_repo(tmp_path)
    backend = repo / "mithril-backend"
    files = support_files(backend, "app/calc.py", ("tests/test_calc.py",))
    assert {"tests/conftest.py", "tests/helpers.py", "tests/fixtures/data.json", "tests/__init__.py",
            "app/limits.py", "app/__init__.py", "pyproject.toml"} <= set(files)
    assert "tests/test_other.py" not in files
    assert "app/calc.py" not in files and "tests/test_calc.py" not in files
    assert "app/grow.py" not in files  # not imported by the module or its tests
