"""Whole-campaign tests for the review's findings: H-1 (signals during the baseline and during a mutant), H-2 (a run
that changes the copy, a campaign that changes a checked worktree), M-1 (a signal from outside the guard), M-3 (the
environment in the cache key), L-3 (an unhandled error), L-5 (a baseline too slow for the guard), L-7 (the register
pinned). Toy repositories, real pytest processes, a temporary lock: slow, seconds each."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from scripts.mutation import campaign as C
from scripts.mutation.guard import GuardResult
from scripts.mutation.target import load_target

from .toyrepo import CALC, commit, make_repo, target_file, write

pytestmark = pytest.mark.slow
PY = sys.executable
BACKEND = Path(__file__).resolve().parents[3]


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def _wait_for(path: Path, seconds: float = 30) -> int:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.exists() and path.read_text().strip():
            return int(path.read_text())
        time.sleep(0.05)
    raise AssertionError(f"{path} never written")


def _opts(root: Path, repo: Path, sha: str, spec: Path, name: str, **kw) -> C.Options:
    return C.Options(repo=repo, commit=sha, target=load_target(spec), out_dir=root / "out" / name,
                     work_dir=root / "work", worktree_checks=(repo,), lock_path=root / "heavy-test.lock", quiet=None,
                     log=lambda m: None, **kw)


def _repo_with_test(root: Path, test_source: str) -> tuple[Path, str]:
    repo, _ = make_repo(root)
    write(repo, {"mithril-backend/tests/test_calc.py": textwrap.dedent(test_source)})
    return repo, commit(repo, "custom test")


def _driver(root: Path, repo: Path, sha: str, spec: Path) -> subprocess.Popen:
    code = textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {str(BACKEND)!r})
        from pathlib import Path
        from scripts.mutation.campaign import Options, run_campaign
        from scripts.mutation.target import load_target
        root = Path({str(root)!r})
        run_campaign(Options(repo=Path({str(repo)!r}), commit={sha!r}, target=load_target({str(spec)!r}),
                             out_dir=root / "out" / "driver", work_dir=root / "work",
                             worktree_checks=(Path({str(repo)!r}),), lock_path=root / "heavy-test.lock", quiet=None,
                             log=lambda m: None))
    """)
    return subprocess.Popen([PY, "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _lock_free(path: Path) -> bool:
    import fcntl
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return True
    except BlockingIOError:
        return False
    finally:
        os.close(fd)


# --- H-1 ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP])
def test_a_signal_during_the_baseline_kills_it_and_aborts(tmp_path, sig):
    pid_file = tmp_path / "pid"
    repo, sha = _repo_with_test(tmp_path, f"""
        import os, time
        from app import calc

        def test_slow():
            open({str(pid_file)!r}, "w").write(str(os.getpid()))
            time.sleep(40)
            assert calc.add(1, 2) == 3
    """)
    driver = _driver(tmp_path, repo, sha, target_file(tmp_path, timeout=200))
    baseline = _wait_for(pid_file)
    os.kill(driver.pid, sig)
    driver.wait(timeout=30)
    time.sleep(0.5)
    assert not _alive(baseline)
    e = json.loads((tmp_path / "out/driver/evidence.json").read_text())
    assert e["result"] == "aborted" and "interrupted" in e["abort_reason"]
    assert _lock_free(tmp_path / "heavy-test.lock")
    assert not list((tmp_path / "work").glob("campaign-*"))


def test_a_killed_campaign_takes_its_running_mutant_with_it(tmp_path):
    pid_file = tmp_path / "pid"
    repo, sha = _repo_with_test(tmp_path, f"""
        import os, time
        from app import calc

        def test_add():
            if calc.add(2, 2) != 4:  # only a mutant of add gets here
                open({str(pid_file)!r}, "w").write(str(os.getpid()))
                time.sleep(40)
            assert calc.add(2, 2) == 4
    """)
    driver = _driver(tmp_path, repo, sha, target_file(tmp_path, timeout=60))
    mutant_run = _wait_for(pid_file, 60)
    os.kill(driver.pid, signal.SIGKILL)  # no handler can run: only the launcher's parent-death watch acts
    driver.wait(timeout=10)
    end = time.monotonic() + 3
    while _alive(mutant_run) and time.monotonic() < end:
        time.sleep(0.05)
    assert not _alive(mutant_run)
    assert _lock_free(tmp_path / "heavy-test.lock")


# --- H-2 ---------------------------------------------------------------------------------------------------------

def test_a_run_that_writes_into_the_copy_aborts_the_campaign(tmp_path):
    repo, sha = _repo_with_test(tmp_path, """
        from pathlib import Path
        from app import calc

        def test_writes():
            Path(__file__).with_name("junk.txt").write_text("x")
            assert calc.add(1, 2) == 3
    """)
    e = C.run_campaign(_opts(tmp_path, repo, sha, target_file(tmp_path), "copy"))
    assert e["result"] == "aborted"
    assert "changed after the baseline run" in e["abort_reason"] and "junk.txt" in e["abort_reason"]


def test_a_changed_worktree_makes_the_result_unverified(tmp_path):
    repo, _ = make_repo(tmp_path)
    outside = repo / "mithril-backend" / "stray.txt"
    write(repo, {"mithril-backend/tests/test_calc.py": textwrap.dedent(f"""
        from pathlib import Path
        from app import calc

        def test_touches_the_worktree():
            Path({str(outside)!r}).write_text("x")
            assert calc.add(1, 2) == 3
    """)})
    sha = commit(repo, "touching test")
    e = C.run_campaign(_opts(tmp_path, repo, sha, target_file(tmp_path), "worktree"))
    assert e["result"] == "unverified"
    assert any("changed during the campaign" in r for r in e["unverified_reasons"])
    summary = (tmp_path / "out/worktree/summary.txt").read_text().splitlines()[0]
    assert "UNVERIFIED" in summary and "NOT usable as evidence" in summary


# --- M-1 ---------------------------------------------------------------------------------------------------------

def _diff_repo(root: Path) -> tuple[Path, str, str]:
    repo, base = make_repo(root)
    write(repo, {"mithril-backend/app/calc.py": CALC.replace("return a + b", "return b + a")})
    return repo, base, commit(repo, "change add")


@pytest.mark.parametrize("always", [False, True])
def test_a_signal_from_outside_the_guard_is_re_run_and_never_a_kill(tmp_path, monkeypatch, always):
    repo, base, head = _diff_repo(tmp_path)
    real = C.run_guarded
    hit = {"n": 0}

    def flaky(*args, **kwargs):
        if not str(kwargs.get("stdout_path") or "").endswith("baseline-output.txt"):  # a mutant run, not the baseline
            hit["n"] += 1
            if always or hit["n"] == 1:
                return GuardResult(code=-15, reason=None, peak_mb=10.0, seconds=0.1)
        return real(*args, **kwargs)

    monkeypatch.setattr(C, "run_guarded", flaky)
    e = C.run_campaign(_opts(tmp_path, repo, head, target_file(tmp_path), f"ext-{always}", scope="diff", since=base,
                             cache_dir=tmp_path / "cache"))
    if always:
        assert e["result"] == "aborted" and "two infrastructure results" in e["abort_reason"]
        return
    assert e["result"] == "complete", e["abort_reason"]
    first = e["mutants"][0]
    assert first["infrastructure_attempts"][0]["code"] == -15
    assert first["by"] in ("tests", "collection") and first["exit_code"] in (0, 1, 2)
    assert e["counts"]["infrastructure_reruns"] == 1
    assert e["mode"]["cache"]["writes"] == e["counts"]["ran"] - 1, "the re-run result is not cached"


# --- M-3 ---------------------------------------------------------------------------------------------------------

def test_inherited_flags_do_not_reach_the_tests_and_the_environment_keys_the_cache(tmp_path):
    repo, base = make_repo(tmp_path)
    write(repo, {"mithril-backend/app/calc.py": CALC.replace("return a + b", "return b + a"),
                 "mithril-backend/tests/test_calc.py": textwrap.dedent("""
        import os
        from app import calc

        def test_add_and_no_flag():
            assert os.environ.get("PROBE_STRICT") is None
            assert calc.add(2, 3) == 5
    """)})
    head = commit(repo, "flag test")
    env1 = {**os.environ, "PROBE_STRICT": "1"}
    spec = target_file(tmp_path)
    e1 = C.run_campaign(_opts(tmp_path, repo, head, spec, "env1", scope="diff", since=base,
                              cache_dir=tmp_path / "cache", base_env=env1))
    assert e1["result"] == "complete", e1["abort_reason"]
    assert "PROBE_STRICT" in e1["environment"]["dropped"]
    e2 = C.run_campaign(_opts(tmp_path, repo, head, spec, "env2", scope="diff", since=base,
                              cache_dir=tmp_path / "cache", base_env=env1))
    assert e2["counts"]["cached"] == e2["counts"]["ran"] > 0
    env3 = {**env1, "PATH": env1["PATH"] + ":/nonexistent-extra"}
    e3 = C.run_campaign(_opts(tmp_path, repo, head, spec, "env3", scope="diff", since=base,
                              cache_dir=tmp_path / "cache", base_env=env3))
    assert e3["environment"]["env_sha256"] != e1["environment"]["env_sha256"]
    assert e3["counts"]["cached"] == 0


# --- L-3, L-5, L-7 -----------------------------------------------------------------------------------------------

def test_an_unhandled_error_still_ends_as_aborted_with_its_reason(tmp_path):
    repo, head = make_repo(tmp_path)
    register = tmp_path / "register.json"
    register.write_text(json.dumps({"schema": "mithril-equivalence-register/v1", "entries": [
        {"scope": "add", "scope_sha256": "x", "kind": "bin", "local": 0, "reason": "r", "checked_by": ""}]}))
    e = C.run_campaign(_opts(tmp_path, repo, head, target_file(tmp_path, register=str(register)), "register"))
    assert e["result"] == "aborted" and "RegisterError" in e["abort_reason"]


def test_a_baseline_too_slow_for_the_guard_is_refused(tmp_path):
    repo, sha = _repo_with_test(tmp_path, """
        import time
        from app import calc

        def test_slowish():
            time.sleep(1.5)
            assert calc.add(1, 2) == 3
    """)
    e = C.run_campaign(_opts(tmp_path, repo, sha, target_file(tmp_path, timeout=3), "slow"))
    assert e["result"] == "aborted" and "more than a third of the guard timeout" in e["abort_reason"]


def test_the_register_is_pinned_in_the_evidence(tmp_path):
    repo, head = make_repo(tmp_path)
    register = tmp_path / "register.json"
    register.write_text(json.dumps({"schema": "mithril-equivalence-register/v1", "entries": []}))
    # A diff campaign against its own commit has nothing in scope: only the baseline runs.
    e = C.run_campaign(_opts(tmp_path, repo, head, target_file(tmp_path, register=str(register)), "pinned",
                             scope="diff", since=head))
    assert e["result"] == "complete", e["abort_reason"]
    assert e["register"]["sha256"] and e["register"]["git_state"] == "outside git"


# --- Re-review N-1 and N-2 (conditions C-1, C-2) -------------------------------------------------------------------

@pytest.mark.parametrize("sig,code", [(signal.SIGKILL, -9), (signal.SIGINT, 2)])
def test_an_outside_signal_to_the_test_process_alone_is_re_run_and_never_cached(tmp_path, sig, code):
    """Probes I2 (SIGKILL, review N-1) and I4 (SIGINT, review N-2): the test process alone gets the signal, once."""
    flag = tmp_path / "flag"
    repo, base = make_repo(tmp_path)
    write(repo, {"mithril-backend/app/calc.py": CALC.replace("return a + b", "return b + a"),
                 "mithril-backend/tests/test_calc.py": textwrap.dedent(f"""
        import os, signal
        from pathlib import Path
        from app import calc

        def test_add_is_not_asserted():
            # Only add's mutants reach the kill, once: as another session's `kill -{sig.name}` would hit it.
            if calc.add(2, 2) != 4 and not Path({str(flag)!r}).exists():
                Path({str(flag)!r}).write_text("x")
                os.kill(os.getpid(), signal.{sig.name})
    """)})
    head = commit(repo, "signal test")
    e = C.run_campaign(_opts(tmp_path, repo, head, target_file(tmp_path), sig.name, scope="diff", since=base,
                             cache_dir=tmp_path / "cache"))
    assert e["result"] == "complete", e["abort_reason"]
    hit = [m for m in e["mutants"] if m.get("infrastructure_attempts")]
    assert len(hit) == 1 and hit[0]["infrastructure_attempts"][0]["code"] == code
    assert all(m["outcome"] == "survived" for m in e["mutants"]), "an outside signal never counts as a kill"
    assert e["counts"]["infrastructure_reruns"] == 1
    assert e["mode"]["cache"]["writes"] == e["counts"]["ran"] - 1, "the re-run mutant is not cached"


def test_a_real_collection_error_is_a_kill_by_collection(tmp_path):
    repo, _ = make_repo(tmp_path)
    write(repo, {"mithril-backend/app/version.py": textwrap.dedent('''
        VERSION = "v1"
        if VERSION != "v1":
            raise ImportError("unexpected version")


        def get():
            return VERSION
    '''), "mithril-backend/tests/test_version.py": textwrap.dedent('''
        from app import version


        def test_get():
            assert version.get() == "v1"
    ''')})
    head = commit(repo, "version module")
    spec = target_file(tmp_path, module="app/version.py", tests="tests/test_version.py", name="version")
    e = C.run_campaign(_opts(tmp_path, repo, head, spec, "collection"))
    assert e["result"] == "complete", e["abort_reason"]
    collected = [m for m in e["mutants"] if m["by"] == "collection"]
    # the summary line is pytest's last line ("1 error in 0.05s"); the classification read the whole output tail
    assert collected and all(m["exit_code"] == 2 and "error" in m["summary"] for m in collected)
    assert e["counts"]["killed_by_collection_error"] == len(collected)
    assert all(m.get("summary") for m in e["mutants"] if m["outcome"] != "not_written")
