"""The TypeScript engine (X-E stage 2): the target spec, the package links, the lockfile check, the outcome rules, and
real vitest campaigns on a toy repository (killed, survived, guard timeout, a mutant that breaks the module).

The toy campaigns run real vitest from this checkout's ``node_modules`` through the copy's own package links; they
take no heavy-test lock (``lock_path=None``, recorded as such). Run this file under the shared class of the lock tool.
In a copy without ``node_modules`` beside ``mithril-backend``, set ``MITHRIL_TS_NODE_MODULES`` to an installed folder.
"""

from __future__ import annotations

import json
import os
import subprocess
import textwrap
from pathlib import Path

import pytest

from scripts.mutation import ts_campaign as C
from scripts.mutation.sandbox import sha256_file
from scripts.mutation.target import Guard, TargetError
from scripts.mutation.ts_target import Mutant, TsTarget, load_ts_target

CHECKOUT = Path(__file__).resolve().parents[4]
# A reviewer running these tests in a `git archive` copy points this at an installed node_modules folder.
NODE_MODULES = Path(os.environ.get("MITHRIL_TS_NODE_MODULES") or CHECKOUT / "node_modules")
needs_vitest = pytest.mark.skipif(not (NODE_MODULES / "vitest" / "vitest.mjs").is_file(),
                                  reason="no vitest in this checkout's node_modules")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


ADD = "export function add(a: number, b: number): number {\n  return a + b;\n}\n"
TEST = textwrap.dedent("""
    import { expect, test } from "vitest";
    import { add } from "./add";

    test("adds", () => {
      expect(add(1, 2)).toBe(3);
      expect(add(-1, 1)).toBe(0);
    });
""")


def toy_repo(root: Path) -> tuple[Path, str]:
    repo = root / "repo"
    (repo / "src").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "package.json").write_text('{"name": "toy", "private": true, "type": "module"}\n')
    (repo / "package-lock.json").write_text('{"name": "toy", "lockfileVersion": 3, "packages": {"": {"name": "toy"}}}\n')
    (repo / "src" / "add.ts").write_text(ADD)
    (repo / "src" / "add.test.ts").write_text(TEST)
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "toy")
    return repo, git(repo, "rev-parse", "HEAD")


def target(mutants: list[Mutant], timeout_s: float = 30.0) -> TsTarget:
    return TsTarget(name="toy", paths=("src", "package.json", "package-lock.json"), tests=("src/add.test.ts",),
                    mutants=tuple(mutants), runner_args=("--maxWorkers=1",),
                    guard=Guard(mem_cap_mb=2048, timeout_s=timeout_s, poll_s=0.1))


def options(root: Path, repo: Path, commit: str, t: TsTarget, **kw) -> C.TsOptions:
    return C.TsOptions(repo=repo, commit=commit, target=t, out_dir=root / "out", work_dir=root / "work",
                       node_modules=NODE_MODULES, worktree_checks=(repo,), lock_path=None, quiet=None,
                       log=lambda m: None, **kw)


# --- the target spec ------------------------------------------------------------------------------------------------

SPEC = """
[target]
name = "x"
engine = "typescript"
paths = ["src", "package.json"]
tests = ["src/a.test.ts"]
runner_args = ["--maxWorkers=2"]

[[mutant]]
label = "one"
file = "src/a.ts"
old = "a + b"
new = "a - b"
"""


def test_a_spec_loads_and_records_itself(tmp_path):
    p = tmp_path / "t.toml"
    p.write_text(SPEC)
    t = load_ts_target(p)
    assert t.files == ("src/a.ts",) and t.max_workers() == 2 and t.guard.timeout_s == 240
    assert t.as_record()["engine"] == "typescript" and len(t.spec_sha256) == 64


@pytest.mark.parametrize("change, why", [
    ('engine = "typescript"', "engine"),
    ('old = "a + b"\nnew = "a - b"', "same text"),
    ('file = "src/a.ts"', "not inside the archived paths"),
    ('file = "src/a.ts"', "mutates a test file"),
    ('label = "one"', "duplicate mutant labels"),
    ('label = "one"', "unknown keys"),
])
def test_a_bad_spec_is_refused(tmp_path, change, why):
    text = SPEC
    if why == "engine":
        text = text.replace(change, 'engine = "python"')
    elif why == "same text":
        text = text.replace(change, 'old = "a + b"\nnew = "a + b"')
    elif why == "not inside the archived paths":
        text = text.replace(change, 'file = "lib/a.ts"')
    elif why == "mutates a test file":
        text = text.replace(change, 'file = "src/a.test.ts"')
    elif why == "duplicate mutant labels":
        text += '\n[[mutant]]\nlabel = "one"\nfile = "src/a.ts"\nold = "x"\nnew = "y"\n'
    else:
        text = text.replace(change, 'label = "one"\nweight = 2')
    p = tmp_path / "t.toml"
    p.write_text(text)
    with pytest.raises(TargetError, match=why):
        load_ts_target(p)


def test_the_r1_acceptance_spec_is_the_historical_list():
    t = load_ts_target(Path(C.__file__).parent / "acceptance" / "r1_video_routes.toml")
    assert len(t.mutants) == 32 and len({m.label for m in t.mutants}) == 32
    assert t.tests == ("src/app/api/mithril/s3/video/route.test.ts", "src/app/api/video/delete/route.test.ts",
                       "src/lib/videoFileAccess.test.ts", "src/lib/s3Writers.test.ts")
    assert t.max_workers() == 2 and t.guard.mem_cap_mb == 3072 and t.guard.timeout_s == 240


# --- packages and lockfile ------------------------------------------------------------------------------------------

def test_package_links_leave_out_the_caches_and_the_self_link(tmp_path):
    source = tmp_path / "nm"
    for name in ("left-pad", ".bin", ".vite", ".cache", "node_modules"):
        (source / name).mkdir(parents=True)
    (source / "left-pad" / "index.js").write_text("x")
    copy = tmp_path / "copy"
    copy.mkdir()
    rec = C.make_package_links(copy, source)
    names = sorted(os.listdir(copy / "node_modules"))
    assert names == [".bin", "left-pad"] and all((copy / "node_modules" / n).is_symlink() for n in names)
    assert sorted(rec["not_linked"]) == [".cache", ".vite", "node_modules"]
    (copy / "node_modules" / ".vite").mkdir()  # what vitest creates: inside the copy, not in the source
    assert not any((source / ".vite").iterdir())


def _lock(path: Path, packages: dict) -> None:
    path.write_text(json.dumps({"packages": {"": {}, **packages}}))


def test_the_lockfile_check_refuses_a_version_difference_and_a_missing_package(tmp_path):
    copy, source = tmp_path / "c", tmp_path / "s"
    copy.mkdir()
    source.mkdir()
    _lock(copy / "package-lock.json", {"node_modules/a": {"version": "1.0.0"},
                                       "node_modules/b": {"version": "2.0.0", "optional": True}})
    _lock(source / ".package-lock.json", {"node_modules/a": {"version": "1.0.0"}})
    assert C.check_lockfile(copy, source)["missing_optional"] == 1  # an optional platform build may be absent
    _lock(source / ".package-lock.json", {"node_modules/a": {"version": "1.0.1"}})
    with pytest.raises(C.CampaignError, match="versions differ"):
        C.check_lockfile(copy, source)
    _lock(source / ".package-lock.json", {})
    with pytest.raises(C.CampaignError, match="non-optional missing"):
        C.check_lockfile(copy, source)


# --- outcome rules --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("code, reason, output, expected", [
    (0, None, " Tests  2 passed (2)", ("survived", "tests")),
    (1, None, " FAIL  src/a.test.ts > adds\n Tests  1 failed (1)", ("killed", "tests")),
    (1, None, " FAIL  src/a.test.ts [ src/a.test.ts ]\nError: Transform failed", ("killed", "collection")),
    (1, None, " FAIL  src/a.test.ts [ src/a.test.ts ]\n Tests  no tests", ("killed", "collection")),
    (1, None, " FAIL  src/a.test.ts > adds\n Tests  1 failed | 1 passed (2)", ("killed", "tests")),
    (1, None, " ×  adds 3ms\n Tests  1 failed | 1 passed (2)", ("killed", "tests")),
    (None, "timeout", "", ("killed", "guard:timeout")),
    (None, "memory cap", "", ("killed", "guard:memory cap")),
    (1, None, "No test files found, exiting with code 1", ("infrastructure",)),
    (130, None, "", ("infrastructure",)),
    (-9, None, "", ("infrastructure",)),
])
def test_outcomes(code, reason, output, expected):
    got = C.classify_ts(code, reason, output)
    assert got[:len(expected)] == expected


def test_a_kill_with_fewer_tests_than_the_baseline_is_a_load_error():
    """M-1: one of two test files did not load, while the other reported a failure."""
    out = " ×  adds 3ms\n Tests  1 failed | 1 passed (2)"
    assert C.classify_ts(1, None, out, baseline_tests=2) == ("killed", "tests")
    assert C.classify_ts(1, None, out, baseline_tests=5) == ("killed", "collection")


@pytest.mark.parametrize("args, cls, expected", [
    ((), "exclusive", ("--maxWorkers=4",)),                       # no flag: the cap is injected
    (("--maxWorkers=3",), "exclusive", ("--maxWorkers=3",)),
    (("--maxWorkers", "3", "--reporter=default"), "exclusive", ("--reporter=default", "--maxWorkers=3")),
    (("--max-workers=2",), "shared", ("--maxWorkers=2",)),
    (("--maxWorkers", "1"), "shared", ("--maxWorkers=1",)),
    (("--maxWorkers=8",), "exclusive", "at most 4"),
    (("--maxWorkers", "8"), "exclusive", "at most 4"),             # the space form (the review's probe)
    (("--max-workers", "5"), "exclusive", "at most 4"),
    (("--maxWorkers=50%",), "exclusive", "positive whole number"),
    (("--maxWorkers=2", "--maxWorkers=3"), "exclusive", "more than one"),
    (("--poolOptions.threads.maxThreads=8",), "exclusive", "changes the worker pool"),
    (("--maxWorkers",), "exclusive", "has no value"),
    ((), "shared", "at most 2 workers"),
    (("--maxWorkers=3",), "shared", "at most 2"),
])
def test_the_worker_limit_in_every_form(args, cls, expected):
    """M-2: testing policy D (at most 4) and TH-1 (shared: at most 2), whatever form the flag takes."""
    if isinstance(expected, tuple):
        got, n = C.effective_runner_args(args, cls)
        assert got == expected and n == int(expected[-1].split("=")[1])
    else:
        with pytest.raises(C.CampaignError, match=expected):
            C.effective_runner_args(args, cls)


def test_compare_with_a_historical_result(tmp_path):
    hist = tmp_path / "h.json"
    hist.write_text(json.dumps({"results": [{"label": "a", "verdict": "KILLED"}, {"label": "b", "verdict": "KILLED"}]}))
    ev = {"result": "complete", "mutants": [{"label": "a", "outcome": "killed"}, {"label": "b", "outcome": "survived"}]}
    r = C.compare_ts_historical(ev, hist)
    assert not r["identical"] and r["differ"] == [{"label": "b", "historical": "KILLED", "now": "SURVIVED"}]
    ev["mutants"][1]["outcome"] = "killed"
    assert C.compare_ts_historical(ev, hist)["identical"]


# --- validation -----------------------------------------------------------------------------------------------------

def test_the_copies_folder_must_be_outside_every_checkout(tmp_path):
    repo, commit = toy_repo(tmp_path)
    o = options(tmp_path, repo, commit, target([Mutant("m", "src/add.ts", "a + b", "a - b")]))
    o.work_dir = repo / "scratch"
    with pytest.raises(C.CampaignError, match="outside every worktree"):
        C.run_ts_campaign(o)


def test_a_phase_end_campaign_refuses_eight_workers_in_the_space_form(tmp_path):
    repo, commit = toy_repo(tmp_path)
    t = target([Mutant("m", "src/add.ts", "a + b", "a - b")])
    o = options(tmp_path, repo, commit, TsTarget(**{**t.__dict__, "runner_args": ("--maxWorkers", "8")}),
                phase_end=True)
    with pytest.raises(C.CampaignError, match="at most 4"):
        C.run_ts_campaign(o)


def test_a_shared_campaign_needs_at_most_two_workers(tmp_path):
    repo, commit = toy_repo(tmp_path)
    t = target([Mutant("m", "src/add.ts", "a + b", "a - b")])
    o = options(tmp_path, repo, commit, TsTarget(**{**t.__dict__, "runner_args": ()}))
    with pytest.raises(C.CampaignError, match="at most 2 workers"):
        C.run_ts_campaign(o)


# --- real campaigns on the toy repository ---------------------------------------------------------------------------

@needs_vitest
def test_a_mutant_whose_text_is_not_in_the_commit_stops_the_campaign_before_any_run(tmp_path):
    repo, commit = toy_repo(tmp_path)
    e = C.run_ts_campaign(options(tmp_path, repo, commit, target([Mutant("gone", "src/add.ts", "a * b", "a / b")])))
    assert e["result"] == "aborted" and "not in src/add.ts" in e["abort_reason"]
    assert "baseline_run" not in e["guard"] and e["mutants"] == []


@needs_vitest
@pytest.mark.slow
def test_a_real_campaign_in_a_verified_copy(tmp_path):
    repo, commit = toy_repo(tmp_path)
    module_before = sha256_file(repo / "src" / "add.ts")
    mutants = [
        Mutant("sum becomes a difference", "src/add.ts", "a + b", "a - b"),
        Mutant("operands swapped (equivalent)", "src/add.ts", "a + b", "b + a"),
        Mutant("never returns", "src/add.ts", "  return a + b;", "  while (true) {}\n  return a + b;"),
        Mutant("syntax broken", "src/add.ts", "return a + b;", "return a + ;"),
    ]
    e = C.run_ts_campaign(options(tmp_path, repo, commit, target(mutants, timeout_s=20)))
    assert e["result"] == "complete", e["abort_reason"] or e["unverified_reasons"]
    got = {m["label"]: (m["outcome"], m["by"]) for m in e["mutants"]}
    assert got == {"sum becomes a difference": ("killed", "tests"),
                   "operands swapped (equivalent)": ("survived", "tests"),
                   "never returns": ("killed", "guard:timeout"),
                   "syntax broken": ("killed", "collection")}, got  # M-1: a load error, not a test kill
    # never classified: the surviving mutant is listed as unclassified
    assert [(s["label"], s["status"]) for s in e["survivors"]] == [("operands swapped (equivalent)", "unclassified")]
    assert e["source"]["copies_unchanged"] is True and e["source"]["copy"]["blob_check"]["mismatched"] == []
    assert e["source"]["node_modules_unchanged"] is True
    assert all(w["unchanged"] for w in e["worktrees"])
    assert sha256_file(repo / "src" / "add.ts") == module_before  # the worktree's file was never touched
    assert e["engine"] == "typescript" and e["schema"] == "mithril-mutation-evidence/v1"
    c = e["counts"]
    assert (c["killed"], c["killed_by_tests"], c["killed_by_collection_error"], c["killed_by_guard_timeout"],
            c["survived"]) == (3, 1, 1, 1, 1)
    summary = (Path(tmp_path / "out") / "summary.txt").read_text()
    assert "collection error 1" in summary and "not by a test (1): syntax broken" in summary
    assert e["environment"]["workers"] == {"max": 1, "runner_args_declared": ["--maxWorkers=1"],
                                           "runner_args_effective": ["--maxWorkers=1"]}
    assert e["guard"]["kills"] and e["guard"]["kills"][0]["reason"] == "timeout"
    assert not (tmp_path / "work").exists() or not any((tmp_path / "work").iterdir())  # the copy was removed
    assert (NODE_MODULES / "vitest" / "vitest.mjs").is_file()  # removing the links removed nothing they point to
    assert (Path(tmp_path / "out") / "results.txt").read_text().count("KILLED") == 3


@needs_vitest
def test_a_baseline_that_fails_proves_nothing(tmp_path):
    repo, commit = toy_repo(tmp_path)
    (repo / "src" / "add.ts").write_text(ADD.replace("a + b", "a * b"))  # a broken module, committed
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-am", "broken")
    commit = git(repo, "rev-parse", "HEAD")
    e = C.run_ts_campaign(options(tmp_path, repo, commit, target([Mutant("m", "src/add.ts", "a * b", "a - b")])))
    assert e["result"] == "aborted" and "does not pass its tests" in e["abort_reason"] and e["mutants"] == []


# --- review XE-stage2 L-1, L-3, L-4 ------------------------------------------------------------------------------------

@needs_vitest
def test_a_copy_without_a_lockfile_is_refused(tmp_path):
    repo, commit = toy_repo(tmp_path)
    t = target([Mutant("m", "src/add.ts", "a + b", "a - b")])
    o = options(tmp_path, repo, commit, TsTarget(**{**t.__dict__, "paths": ("src", "package.json")}))
    e = C.run_ts_campaign(o)
    assert e["result"] == "aborted" and "no package-lock.json" in e["abort_reason"] and e["mutants"] == []


@needs_vitest
@pytest.mark.parametrize("mutant, expected", [
    (Mutant("twice", "src/add.ts", "a", "c"), "occurs"),                      # "a" occurs more than once
    (Mutant("third of two", "src/add.ts", "a + b", "x", occurrence=3), "occurrence 3 of"),
])
def test_an_ambiguous_mutant_is_refused_before_any_run(tmp_path, mutant, expected):
    repo, commit = toy_repo(tmp_path)
    e = C.run_ts_campaign(options(tmp_path, repo, commit, target([mutant])))
    assert e["result"] == "aborted" and expected in e["abort_reason"] and "baseline_run" not in e["guard"]


@needs_vitest
def test_an_overlapping_text_counts_every_match(tmp_path):
    """L-3: "aa" occurs twice in "aaa" (overlapping); it must not pass as unique."""
    repo, commit = toy_repo(tmp_path)
    (repo / "src" / "add.ts").write_text(ADD + "export const s = 'aaa';\n")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-am", "aaa")
    commit = git(repo, "rev-parse", "HEAD")
    assert "aaa".count("aa") == 1  # what the old rule (str.count) saw
    e = C.run_ts_campaign(options(tmp_path, repo, commit, target([Mutant("overlap", "src/add.ts", "aa", "b")])))
    assert e["result"] == "aborted" and "occurs 2 times" in e["abort_reason"] and "baseline_run" not in e["guard"]


@needs_vitest
def test_the_second_occurrence_is_the_one_mutated(tmp_path):
    repo, commit = toy_repo(tmp_path)
    (repo / "src" / "add.ts").write_text(ADD + "export function add2(a: number, b: number): number {\n  return a + b;\n}\n")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-am", "two")
    commit = git(repo, "rev-parse", "HEAD")
    e = C.run_ts_campaign(options(tmp_path, repo, commit,
                                  target([Mutant("second", "src/add.ts", "a + b", "a - b", occurrence=2)])))
    assert e["result"] == "complete", e["abort_reason"]
    (m,) = e["mutants"]
    assert m["line"] == 5 and m["outcome"] == "survived"  # add2 has no test: the change in add2 survives


@needs_vitest
def test_a_run_that_changes_the_copy_stops_the_campaign(tmp_path, monkeypatch):
    repo, commit = toy_repo(tmp_path)
    real = C.run_guarded

    def run_and_leave_a_file(cmd, **kw):
        r = real(cmd, **kw)
        (Path(kw["cwd"]) / "src" / "stray.ts").write_text("x")  # a run that writes into the tree
        return r

    monkeypatch.setattr(C, "run_guarded", run_and_leave_a_file)
    e = C.run_ts_campaign(options(tmp_path, repo, commit, target([Mutant("m", "src/add.ts", "a + b", "a - b")])))
    assert e["result"] == "aborted" and "the copy changed after" in e["abort_reason"]


@needs_vitest
def test_a_changed_source_node_modules_makes_the_result_unverified(tmp_path, monkeypatch):
    repo, commit = toy_repo(tmp_path)
    source = tmp_path / "source-nm"  # a stand-in source: links to the real packages, plus its own files
    source.mkdir()
    for e in os.scandir(NODE_MODULES):
        if e.name not in C.FARM_EXCLUDE and e.name != ".package-lock.json":
            os.symlink(Path(e.path).resolve(), source / e.name)
    (source / ".package-lock.json").write_bytes((NODE_MODULES / ".package-lock.json").read_bytes())
    real = C.run_guarded

    def run_and_touch_the_source(cmd, **kw):
        r = real(cmd, **kw)
        (source / ".vite").mkdir(exist_ok=True)
        (source / ".vite" / "written-by-a-run").write_text("x")
        return r

    monkeypatch.setattr(C, "run_guarded", run_and_touch_the_source)
    o = options(tmp_path, repo, commit, target([Mutant("m", "src/add.ts", "a + b", "a - b")]))
    o.node_modules = source
    e = C.run_ts_campaign(o)
    assert e["result"] == "unverified" and "the source node_modules changed during the campaign" in e["unverified_reasons"]
    assert e["source"]["node_modules_unchanged"] is False


@needs_vitest
def test_a_campaign_with_the_lock_records_its_class(tmp_path):
    """L-4: the lock-class path (shared, a temporary lock folder), not only lock_path=None."""
    repo, commit = toy_repo(tmp_path)
    o = options(tmp_path, repo, commit, target([Mutant("m", "src/add.ts", "a + b", "a - b")]))
    o.lock_path = tmp_path / "locks" / "heavy-test.lock"
    e = C.run_ts_campaign(o)
    assert e["result"] == "complete", e["abort_reason"]
    assert e["machine"]["lock_class"] == "shared" and e["machine"]["lock"]["class"] == "shared"
    assert e["machine"]["lock_standard"] is False  # a temporary lock folder is marked non-standard
    from scripts.phase_gate.lock import status
    st = status(tmp_path / "locks")
    assert st["heavy-test.lock"] is None and st["heavy-test.shared-1"] is None  # released


def test_compare_refuses_a_relabelled_file(tmp_path):
    """L-2: the comparison checks each mutant's file as well as its label."""
    hist = tmp_path / "h.json"
    hist.write_text(json.dumps({"results": [{"label": "a", "verdict": "KILLED", "file": "src/x.ts"}]}))
    ev = {"result": "complete", "mutants": [{"label": "a", "outcome": "killed", "file": "src/y.ts"}]}
    r = C.compare_ts_historical(ev, hist)
    assert not r["identical"] and r["file_differs"] == [{"label": "a", "historical": "src/x.ts", "now": "src/y.ts"}]
