"""Tests for the independent review's findings (2026-11-28, verdict NOT READY): H-1 the guard never fails open,
M-1 exit-code classification, M-2 the gate, M-3 the environment, L-1, L-2. Fast: real processes, seconds each."""

from __future__ import annotations

import fcntl
import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from scripts.mutation import guard as G
from scripts.mutation.__main__ import main
from scripts.mutation.campaign import CampaignError, Options, _validate, classify
from scripts.mutation.envprofile import hermetic_env
from scripts.mutation.machine import HEAVY_PATTERNS, heavy_processes, lock_waiters
from scripts.mutation.sandbox import git_worktrees, quick_snapshot
from scripts.mutation.target import load_target

from .toyrepo import git, make_repo, target_file

PY = sys.executable
BACKEND = Path(__file__).resolve().parents[3]


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    out = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(out) and not out.startswith("Z")


def _wait_for(path: Path, seconds: float = 10) -> int:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if path.exists() and path.read_text().strip():
            return int(path.read_text())
        time.sleep(0.05)
    raise AssertionError(f"{path} never written")


def _sleeper(pid_file: Path, seconds: int = 60) -> list[str]:
    return [PY, "-c", f"import os, time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep({seconds})"]


# --- M-1: what an exit code means -------------------------------------------------------------------------------

@pytest.mark.parametrize("code,reason,expected", [
    (0, None, ("survived", "tests")),
    (1, None, ("killed", "tests")),
    (2, None, ("infrastructure", "exit 2 without a collection error (pytest was interrupted)")),  # review N-2
    (125, None, ("infrastructure", "exit 125")),  # the launcher's own error (review N-1)
    (-9, "timeout", ("killed", "guard:timeout")),
    (-9, "memory cap", ("killed", "guard:memory cap")),
    (-15, None, ("infrastructure", "exit -15")),  # a signal from outside the guard
    (3, None, ("infrastructure", "exit 3")),
    (4, None, ("infrastructure", "exit 4")),
    (5, None, ("infrastructure", "exit 5")),
])
def test_classify(code, reason, expected):
    assert classify(code, reason) == expected


@pytest.mark.parametrize("output,expected", [
    ("E   ImportError: bad\n!!!!!!!! Interrupted: 1 error during collection !!!!!!!!", ("killed", "collection")),
    ("!!!!!!!! Interrupted: 2 errors during collection !!!!!!!!", ("killed", "collection")),
    ("ERROR collecting tests/test_calc.py\n", ("killed", "collection")),
    ("!!!!!!!!!!!!!!!!!!!!!! KeyboardInterrupt !!!!!!!!!!!!!!!!!!!!!!\n1 passed in 0.1s", ("infrastructure",
                                                                                     "exit 2 without a collection error (pytest was interrupted)")),
])
def test_exit_2_is_a_kill_only_with_a_collection_error_in_the_output(output, expected):
    assert classify(2, None, output) == expected


@pytest.mark.parametrize("output,expected", [
    ("ImportError while loading conftest '/w/copy-0/mithril-backend/tests/conftest.py'.\ntests/conftest.py:3: in "
     "<module>\n    from app.job import Job\nE   pydantic.errors.PydanticUserError: Decorators defined with "
     "incorrect fields\n", ("killed", "import error")),
    ("ERROR: usage: python -m pytest [options] [file_or_dir]\npytest: error: unrecognized arguments: --bad\n",
     ("infrastructure", "exit 4")),
    ("", ("infrastructure", "exit 4")),
    ("    ImportError while loading conftest (quoted, not pytest's own line)\n", ("infrastructure", "exit 4")),
])
def test_exit_4_is_a_kill_only_when_a_conftest_failed_to_import(output, expected):
    assert classify(4, None, output) == expected


@pytest.mark.parametrize("code", [0, 1, 3, 5])
def test_the_conftest_import_line_changes_no_other_exit_code(code):
    output = "ImportError while loading conftest '/x/tests/conftest.py'.\n"
    assert classify(code, None, output) == classify(code, None, "")


def test_a_child_killed_by_sigkill_makes_the_launcher_die_by_sigkill():
    code = subprocess.run([PY, "-I", "-c", G.LAUNCHER, "60", "30", "--", PY, "-c",
                           "import os, signal; os.kill(os.getpid(), signal.SIGKILL)"]).returncode
    assert code == -signal.SIGKILL  # was 1 (review N-1): signal.signal(SIGKILL) raised inside the launcher


def test_a_launcher_error_exits_125_never_1_or_2():
    code = subprocess.run([PY, "-I", "-c", G.LAUNCHER, "60", "30", "--", "/nonexistent/command"]).returncode
    assert code == G.LAUNCHER_ERROR == 125


def test_endless_output_is_killed_by_the_output_cap(tmp_path):
    out = tmp_path / "out.txt"
    r = G.run_guarded([PY, "-c", "import sys\nwhile True:\n    sys.stdout.write('x' * 65536)"], cwd=str(tmp_path),
                      env=dict(os.environ), mem_cap_mb=500, timeout_s=30, poll_s=0.05, stdout_path=str(out),
                      max_output_mb=2)
    assert r.reason == G.OUTPUT
    assert out.stat().st_size < 200 * 1024 * 1024


# --- H-1: the guard never fails open -----------------------------------------------------------------------------

def test_the_launcher_passes_exit_codes_and_signals_through():
    run = lambda *cmd: subprocess.run([PY, "-I", "-c", G.LAUNCHER, "60", "30", "--", *cmd]).returncode  # noqa: E731
    assert run(PY, "-c", "raise SystemExit(3)") == 3
    assert run(PY, "-c", "import os, signal; os.kill(os.getpid(), signal.SIGTERM)") == -signal.SIGTERM


def test_the_kernel_cpu_limit_ends_a_busy_loop():
    started = time.monotonic()
    code = subprocess.run([PY, "-I", "-c", G.LAUNCHER, "1", "30", "--", PY, "-c", "while True: pass"]).returncode
    assert code == -signal.SIGXCPU
    assert time.monotonic() - started < 10


def test_the_wall_clock_backstop_ends_a_sleeper(tmp_path):
    pid_file = tmp_path / "pid"
    started = time.monotonic()
    subprocess.run([PY, "-I", "-c", G.LAUNCHER, "60", "1", "--", *_sleeper(pid_file)])
    assert time.monotonic() - started < 6
    assert not _alive(int(pid_file.read_text()))


def test_an_interrupt_inside_the_guard_kills_the_run(tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    calls = {"n": 0}
    real = G.group_rss_mb

    def interrupting(pgid):
        calls["n"] += 1
        if pid_file.exists() and pid_file.read_text().strip():
            raise KeyboardInterrupt
        return real(pgid)

    monkeypatch.setattr(G, "group_rss_mb", interrupting)
    with pytest.raises(KeyboardInterrupt):
        G.run_guarded(_sleeper(pid_file), cwd=str(tmp_path), env=dict(os.environ), mem_cap_mb=500, timeout_s=30,
                      poll_s=0.05)
    time.sleep(0.3)
    assert not _alive(int(pid_file.read_text()))
    assert G.kill_all_active() == []  # nothing left registered


@pytest.mark.parametrize("sig", [signal.SIGKILL, signal.SIGHUP])
def test_a_run_dies_with_the_process_that_guards_it(tmp_path, sig):
    pid_file = tmp_path / "pid"
    driver = textwrap.dedent(f"""
        import os, sys
        sys.path.insert(0, {str(BACKEND)!r})
        from scripts.mutation import guard
        guard.run_guarded({_sleeper(pid_file)!r}, cwd={str(tmp_path)!r}, env=dict(os.environ), mem_cap_mb=500,
                          timeout_s=60, poll_s=0.1)
    """)
    parent = subprocess.Popen([PY, "-c", driver])
    child = _wait_for(pid_file)
    assert _alive(child)
    os.kill(parent.pid, sig)  # SIGHUP has its default action here: the parent ends without cleanup
    parent.wait(timeout=10)
    end = time.monotonic() + 3
    while _alive(child) and time.monotonic() < end:
        time.sleep(0.05)
    assert not _alive(child), "the launcher's parent-death watch must end the run"


# --- M-2: the quiet gate -----------------------------------------------------------------------------------------

def test_python_framework_is_no_longer_a_heavy_pattern():
    assert "Python.framework" not in HEAVY_PATTERNS


def test_a_process_waiting_for_the_lock_is_not_heavy(tmp_path):
    lock = tmp_path / "heavy-test.lock"
    fd = os.open(lock, os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)
    os.write(fd, b'{"pid": %d}' % os.getpid())
    marker = "marker-waiter-pytest-57373"
    code = (f"import fcntl, os  # {marker}\n"
            f"fd = os.open({str(lock)!r}, os.O_RDWR)\n"
            "fcntl.flock(fd, fcntl.LOCK_EX)\n")
    subprocess.run(["sh", "-c", f'"{PY}" -c "$0" >/dev/null 2>&1 &', code], check=True)  # not our child
    try:
        time.sleep(0.5)
        waiting = lock_waiters(lock)
        assert waiting, "the waiter has the lock file open"
        assert heavy_processes((marker,), lock) == []
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
        subprocess.run(["pkill", "-f", marker], check=False)


# --- M-3: the environment ----------------------------------------------------------------------------------------

def test_the_environment_is_an_allowlist_and_its_hash_keys_the_cache(tmp_path):
    base = {"HOME": "/h", "PATH": "/bin", "LC_ALL": "C", "PROBE_STRICT": "1", "AWS_ACCESS_KEY_ID": "AKIA",
            "PYTHONPATH": "/x", "FIRESTORE_EMULATOR_HOST": "127.0.0.1:1", "RC3_FLAG": "on"}
    env, rec = hermetic_env(0, "/e", "/t1", base)
    assert set(env) & {"PROBE_STRICT", "AWS_ACCESS_KEY_ID", "PYTHONPATH", "FIRESTORE_EMULATOR_HOST", "RC3_FLAG"} == set()
    assert {"HOME", "PATH", "LC_ALL"} <= set(env) and env["TMPDIR"] == "/t1"
    assert "PROBE_STRICT" in rec["dropped"] and "AKIA" not in str(rec)
    same, rec2 = hermetic_env(0, "/e2", "/t2", base)
    assert rec2["env_sha256"] == rec["env_sha256"], "campaign-local paths do not key"
    _, rec3 = hermetic_env(0, "/e", "/t1", {**base, "PATH": "/usr/bin"})
    assert rec3["env_sha256"] != rec["env_sha256"]
    _, rec4 = hermetic_env(1, "/e", "/t1", base)
    assert rec4["env_sha256"] != rec["env_sha256"]


# --- H-2 helper, L-1, L-2 ----------------------------------------------------------------------------------------

def test_the_quick_snapshot_sees_added_and_changed_files(tmp_path):
    (tmp_path / "a.txt").write_text("1")
    (tmp_path / "m.py").write_text("x")
    snap = quick_snapshot(tmp_path, ("m.py",))
    (tmp_path / "m.py").write_text("changed but excluded")
    assert quick_snapshot(tmp_path, ("m.py",)) == snap
    (tmp_path / "b.txt").write_text("new")
    assert quick_snapshot(tmp_path, ("m.py",)) != snap
    (tmp_path / "b.txt").unlink()
    time.sleep(0.01)
    (tmp_path / "a.txt").write_text("22")
    assert quick_snapshot(tmp_path, ("m.py",)) != snap


def test_copies_inside_a_sibling_worktree_are_refused(tmp_path):
    repo, head = make_repo(tmp_path)
    sibling = tmp_path / "sibling"
    git(repo, "worktree", "add", "-q", str(sibling), "-b", "side")
    assert sibling.resolve() in {p.resolve() for p in git_worktrees(repo)}
    opts = Options(repo=repo, commit=head, target=load_target(target_file(tmp_path)), out_dir=tmp_path / "out",
                   work_dir=sibling / "scratch", worktree_checks=(repo,), lock_path=None, quiet=None)
    with pytest.raises(CampaignError, match="outside every worktree"):
        _validate(opts)


def test_the_cli_refuses_a_gate_without_samples(tmp_path):
    repo, head = make_repo(tmp_path)
    code = main(["run", "--target", str(target_file(tmp_path)), "--commit", head, "--repo", str(repo), "--out",
                 str(tmp_path / "o"), "--work-dir", str(tmp_path / "w"), "--quiet-samples", "0",
                 "--lock-path", str(tmp_path / "l.lock")])
    assert code == 2
    assert not (tmp_path / "o").exists()
