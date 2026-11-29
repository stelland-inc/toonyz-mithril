"""Whole campaigns on toy repositories: results, guard kills, copies, worktree proof, lock, diff scope, cache policy
and invalidation, the register, parallel copies, and aborts. Real pytest processes, so marked slow (a few seconds
each)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from scripts.mutation.__main__ import main
from scripts.mutation.cache import CachePolicyError
from scripts.mutation.campaign import CampaignError, Options, run_campaign
from scripts.mutation.operators import sites
from scripts.mutation.scope import scope_hashes
from scripts.mutation.target import load_target

from .toyrepo import CALC, commit, make_repo, target_file, write

pytestmark = pytest.mark.slow
TIMEOUT = 4


def _options(root: Path, repo: Path, commit_sha: str, spec: Path, name: str, **kw) -> Options:
    return Options(repo=repo, commit=commit_sha, target=load_target(spec), out_dir=root / "out" / name,
                   work_dir=root / "work", worktree_checks=(repo,), lock_path=root / "heavy-test.lock", quiet=None,
                   log=lambda m: None, **kw)


def _outcomes(evidence: dict) -> list[tuple[str, str, str | None]]:
    return [(m["label"], m["outcome"], m["by"]) for m in evidence["mutants"]]


@pytest.fixture(scope="module")
def full_run(tmp_path_factory):
    root = tmp_path_factory.mktemp("full")
    repo, head = make_repo(root)
    tree = ast.parse(CALC)
    count_up = scope_hashes(tree)["count_up"]
    (start,) = [s for s in sites(tree) if s.scope == "count_up" and s.detail.endswith("constant 0")]
    register = root / "register.json"
    register.write_text(json.dumps({"schema": "mithril-equivalence-register/v1", "module": "app/calc.py", "entries": [
        {"scope": "count_up", "scope_sha256": count_up, "kind": "const", "local": start.local, "detail": start.detail,
         "reason": "starting at 1 still counts up to n for every n >= 1 the tests use (a test gap, kept as an example)",
         "checked_by": "test", "date": "2026-11-28"}]}))
    spec = target_file(root, timeout=TIMEOUT, register=str(register))
    evidence = run_campaign(_options(root, repo, head, spec, "full"))
    return {"root": root, "repo": repo, "head": head, "spec": spec, "evidence": evidence}


def test_a_full_campaign_completes_with_a_result_for_every_site(full_run):
    e = full_run["evidence"]
    assert e["result"] == "complete", e["abort_reason"]
    c = e["counts"]
    assert c["sites"] == c["in_scope"] == len(e["mutants"]) > 15
    assert c["killed"] + c["survived"] + c["not_written"] == c["sites"]
    assert c["killed"] == (c["killed_by_tests"] + c["killed_by_collection_error"] + c["killed_by_guard_timeout"]
                           + c["killed_by_guard_memory"])
    assert e["guard"]["baseline_run"]["code"] == 0
    assert e["environment"]["profile"] == "hermetic-v2"
    assert e["register"]["sha256"] and e["register"]["entries"] == 1  # pinned (review L-7)


def test_the_endless_loop_mutant_is_killed_by_the_guard_with_its_reason(full_run):
    e = full_run["evidence"]
    (loop,) = [m for m in e["mutants"] if m["label"].endswith("While test -> True")]
    assert (loop["outcome"], loop["by"]) == ("killed", "guard:timeout")
    assert loop["seconds"] >= TIMEOUT
    assert [k["n"] for k in e["guard"]["kills"]] == [loop["n"]]
    assert e["guard"]["kills"][0]["reason"] == "timeout"
    assert e["counts"]["killed_by_guard_timeout"] == 1


def test_a_survivor_is_never_called_equivalent_and_a_register_entry_only_marks_it(full_run):
    e = full_run["evidence"]
    survivors = {s["label"]: s for s in e["survivors"]}
    assert survivors, "the toy tests leave known gaps"
    marked = [s for s in survivors.values() if s["register_entry"]]
    assert len(marked) == 1 and marked[0]["scope"] == "count_up"
    assert e["counts"]["survived"] == len(survivors)
    assert e["counts"]["survived_register"] == 1
    assert all(s["status"] in ("unclassified", "register entry (reviewer-checked)") for s in survivors.values())
    assert "equivalent" not in json.dumps(e["survivors"]).replace("reviewer-checked", "")


def test_the_worktree_and_the_copy_are_unchanged_and_the_copies_are_removed(full_run):
    e = full_run["evidence"]
    (w,) = e["worktrees"]
    assert w["unchanged"] is True
    assert e["source"]["copies_unchanged"] is True
    assert e["source"]["copy"]["blob_check"]["matching"] == e["source"]["copy"]["files"]
    assert not list((full_run["root"] / "work").glob("campaign-*"))


def test_the_lock_was_taken_and_released(full_run):
    e = full_run["evidence"]
    lock = e["machine"]["lock"]
    assert lock["lock_dir"] == str(full_run["root"]) and lock["released"]
    assert lock["class"] == e["machine"]["lock_class"] == "shared"  # not a phase-end campaign (TH-1)
    for slot in ("heavy-test.shared-1", "heavy-test.shared-2"):
        p = full_run["root"] / slot
        assert not p.exists() or p.read_text() == "", "the holder record is cleared on release"


def test_the_evidence_files_are_written(full_run):
    out = full_run["root"] / "out" / "full"
    for name in ("evidence.json", "summary.txt", "results.txt", "survivors.txt", "run-output.txt",
                 "baseline-output.txt"):
        assert (out / name).is_file(), name
    lines = (out / "results.txt").read_text().splitlines()
    assert len(lines) == full_run["evidence"]["counts"]["sites"]
    assert all(line.startswith(("KILLED   ", "SURVIVED ", "NOT WRITTEN ")) for line in lines)
    assert "mutants killed" in (out / "summary.txt").read_text()


def test_two_parallel_copies_give_the_same_result(full_run):
    root = full_run["root"]
    e2 = run_campaign(_options(root, full_run["repo"], full_run["head"], full_run["spec"], "jobs2", jobs=2))
    assert e2["result"] == "complete"
    assert _outcomes(e2) == _outcomes(full_run["evidence"])
    assert len(e2["source"]["copy"]["dirs"]) == 2


def test_the_memory_cap_kills_a_growing_mutant(tmp_path):
    repo, head = make_repo(tmp_path)
    spec = target_file(tmp_path, mem=150, timeout=20, module="app/grow.py", tests="tests/test_grow.py")
    e = run_campaign(_options(tmp_path, repo, head, spec, "grow"))
    assert e["result"] == "complete", e["abort_reason"]
    (grow,) = [m for m in e["mutants"] if m["label"].endswith("While test -> True")]
    assert (grow["outcome"], grow["by"]) == ("killed", "guard:memory cap")
    assert 150 <= grow["peak_mb"] < 600  # review L-4


def test_an_original_that_fails_its_tests_aborts_the_campaign(tmp_path):
    repo, _ = make_repo(tmp_path)
    write(repo, {"mithril-backend/tests/test_calc.py": "def test_broken():\n    assert False\n"})
    head = commit(repo, "broken test")
    e = run_campaign(_options(tmp_path, repo, head, target_file(tmp_path, timeout=TIMEOUT), "broken"))
    assert e["result"] == "aborted"
    assert "unparsed original does not pass" in e["abort_reason"]
    assert (tmp_path / "out/broken/evidence.json").is_file()
    assert e["worktrees"][0]["unchanged"] is True


def test_phase_end_with_a_cache_is_refused_before_anything_runs(tmp_path):
    repo, head = make_repo(tmp_path)
    spec = target_file(tmp_path, timeout=TIMEOUT)
    with pytest.raises(CachePolicyError):
        run_campaign(_options(tmp_path, repo, head, spec, "x", phase_end=True, cache_dir=tmp_path / "cache"))
    with pytest.raises(CachePolicyError):
        run_campaign(_options(tmp_path, repo, head, spec, "y", cache_dir=tmp_path / "cache"))
    assert not (tmp_path / "out").exists()
    code = main(["run", "--target", str(spec), "--commit", head, "--repo", str(repo), "--out", str(tmp_path / "o"),
                 "--work-dir", str(tmp_path / "w"), "--phase-end", "--cache-dir", str(tmp_path / "cache"),
                 "--lock-path", str(tmp_path / "l.lock")])
    assert code == 2


def test_copies_inside_a_worktree_are_refused(tmp_path):
    repo, head = make_repo(tmp_path)
    spec = target_file(tmp_path, timeout=TIMEOUT)
    opts = _options(tmp_path, repo, head, spec, "z")
    opts.work_dir = repo / "ignored" / "work"
    with pytest.raises(CampaignError, match="outside every worktree"):
        run_campaign(opts)


def test_diff_scope_mutates_only_the_changed_function(tmp_path):
    repo, base = make_repo(tmp_path)
    write(repo, {"mithril-backend/app/calc.py": CALC.replace("return a + b", "return b + a")})
    head = commit(repo, "change add")
    e = run_campaign(_options(tmp_path, repo, head, target_file(tmp_path, timeout=TIMEOUT), "diff",
                              scope="diff", since=base))
    assert e["result"] == "complete", e["abort_reason"]
    assert e["mode"]["diff"]["changed"] == ["add"]
    assert {m["scope"] for m in e["mutants"]} == {"add"}
    assert e["counts"]["out_of_scope"] == e["counts"]["sites"] - e["counts"]["in_scope"] > 0


CHANGES = {
    "selected test file": ("mithril-backend/tests/test_calc.py", lambda s: s + "\n# changed\n"),
    "fixture": ("mithril-backend/tests/fixtures/data.json", lambda s: s.replace("}", ', "note": 1}')),
    "helper": ("mithril-backend/tests/helpers.py", lambda s: s + "\n# changed\n"),
    "conftest.py": ("mithril-backend/tests/conftest.py", lambda s: s + "\n# changed\n"),
    "imported app module": ("mithril-backend/app/limits.py", lambda s: s + "# changed\n"),
    "dependency file": ("mithril-backend/requirements.txt", lambda s: s + "pytest-xdist\n"),
    "module source": ("mithril-backend/app/calc.py", lambda s: s.replace("return name", "return name  # c\n")),
}


def test_the_cache_hits_only_while_nothing_relevant_changes(tmp_path):
    repo, base = make_repo(tmp_path)
    write(repo, {"mithril-backend/app/calc.py": CALC.replace("return a + b", "return b + a")})
    head = commit(repo, "change add")
    spec = target_file(tmp_path, timeout=TIMEOUT)
    cache = tmp_path / "cache"

    def campaign(sha: str, name: str) -> dict:
        e = run_campaign(_options(tmp_path, repo, sha, spec, name, scope="diff", since=base, cache_dir=cache))
        assert e["result"] == "complete", e["abort_reason"]
        return e

    first = campaign(head, "first")
    assert first["counts"]["cached"] == 0 and first["mode"]["cache"]["writes"] == first["counts"]["ran"] > 0
    again = campaign(head, "again")
    assert again["counts"]["cached"] == again["counts"]["ran"]
    assert _outcomes(again) == _outcomes(first)
    write(repo, {"mithril-backend/tests/test_other.py": "def test_other():\n    assert 1 == 1\n"})
    unrelated = campaign(commit(repo, "unselected test changed"), "unrelated")
    assert unrelated["counts"]["cached"] == unrelated["counts"]["ran"], "an unselected test file does not key"
    misses = {}
    for what, (path, change) in CHANGES.items():
        full = repo / path
        full.write_text(change(full.read_text()))
        e = campaign(commit(repo, what), what.replace(" ", "-"))
        misses[what] = (e["counts"]["cached"], e["counts"]["ran"])
    assert all(cached == 0 and ran > 0 for cached, ran in misses.values()), misses
