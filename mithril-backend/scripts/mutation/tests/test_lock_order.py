"""The mutation tool takes the shared lock tool's lock in its TH-1 class: a phase-end campaign is exclusive, every
other campaign is shared, at most 2 copies and 3.5 GB together."""

from __future__ import annotations

import contextlib

import pytest

from scripts.mutation import campaign as C
from scripts.mutation.target import load_target

from .toyrepo import make_repo, target_file


def _opts(tmp_path, **kw):
    tmp_path.mkdir(parents=True, exist_ok=True)
    repo, head = make_repo(tmp_path)
    return C.Options(repo=repo, commit=head, target=load_target(target_file(tmp_path)), out_dir=tmp_path / "o",
                     work_dir=tmp_path / "w", worktree_checks=(repo,), lock_path=tmp_path / "locks" / "heavy-test.lock",
                     quiet=None, log=lambda m: None, **kw)


def test_the_class_follows_the_campaign_kind(tmp_path):
    assert C.lock_class(_opts(tmp_path)) == "shared"
    assert C.lock_class(_opts(tmp_path / "b", phase_end=True)) == "exclusive"


def test_a_shared_campaign_runs_at_most_two_copies(tmp_path):
    with pytest.raises(C.CampaignError, match="at most 2 copies"):
        C._validate(_opts(tmp_path, jobs=3))
    C._validate(_opts(tmp_path / "b", jobs=4, phase_end=True))  # exclusive: up to the policy's four


def test_the_lock_record_names_its_class(tmp_path):
    opts = _opts(tmp_path, phase_end=True)
    record: dict = {}
    with contextlib.ExitStack() as stack:
        held, gate = C._lock_when_quiet(stack, opts, "test", record, lambda m: None)
        assert held["class"] == "exclusive" and record["lock_class"] == "exclusive"
        assert (tmp_path / "locks" / "heavy-test.lock").read_text().strip()  # the holder is recorded
    assert (tmp_path / "locks" / "heavy-test.lock").read_text() == ""  # released
