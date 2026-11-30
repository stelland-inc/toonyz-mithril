"""The shared lock tool (TH-1): classes, compatibility with older tools, writer priority, waiting without the main lock,
release on every path. Real ``flock``s across processes, in a temporary lock folder."""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from scripts.phase_gate import lock as L

PY = sys.executable
BACKEND = Path(__file__).resolve().parents[3]


def holder(lock_dir: Path, cls: str, seconds: float = 30, purpose: str = "holder") -> subprocess.Popen:
    """Another process that takes a class lock and holds it; it prints 'held' once it has it."""
    code = textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {str(BACKEND)!r})
        from pathlib import Path
        from scripts.phase_gate.lock import ClassLock
        with ClassLock({cls!r}, {purpose!r}, lock_dir=Path({str(lock_dir)!r}), quiet=None, poll_s=0.05,
                       log=lambda m: None):
            print("held", flush=True)
            time.sleep({seconds})
    """)
    p = subprocess.Popen([PY, "-c", code], stdout=subprocess.PIPE, text=True)
    return p


def wait_held(p: subprocess.Popen) -> None:
    assert p.stdout.readline().strip() == "held"


def try_lock(lock_dir: Path, cls: str, wait: float = 0.3) -> bool:
    try:
        with L.ClassLock(cls, "probe", lock_dir=lock_dir, quiet=None, poll_s=0.05, max_wait_s=wait,
                         log=lambda m: None):
            return True
    except L.LockTimeout:
        return False


def test_exclusive_excludes_everyone(tmp_path):
    p = holder(tmp_path, "exclusive")
    try:
        wait_held(p)
        assert not try_lock(tmp_path, "shared") and not try_lock(tmp_path, "exclusive")
        info = json.loads((tmp_path / L.MAIN).read_text())
        assert info["class"] == "exclusive" and info["pid"] == p.pid
    finally:
        p.kill()
        p.wait()
    assert try_lock(tmp_path, "exclusive")


def test_two_shared_jobs_run_together_a_third_waits_and_an_exclusive_waits(tmp_path):
    a, b = holder(tmp_path, "shared"), holder(tmp_path, "shared")
    try:
        wait_held(a)
        wait_held(b)
        assert not try_lock(tmp_path, "shared")
        assert not try_lock(tmp_path, "exclusive")
        slots = {json.loads((tmp_path / s).read_text())["pid"] for s in L.SLOTS}
        assert slots == {a.pid, b.pid}
    finally:
        for p in (a, b):
            p.kill()
            p.wait()


def test_a_waiting_exclusive_job_keeps_new_shared_jobs_out(tmp_path):
    first = holder(tmp_path, "shared", seconds=3)
    wait_held(first)
    waiting = holder(tmp_path, "exclusive", seconds=1, purpose="the exclusive job")
    time.sleep(0.5)  # it now holds the intent lock and waits for the shared job
    assert not try_lock(tmp_path, "shared", wait=1.0), "a new shared job must not overtake a waiting exclusive one"
    first.wait(timeout=10)
    wait_held(waiting)
    waiting.wait(timeout=10)


def test_an_older_tools_exclusive_flock_is_respected(tmp_path):
    fd = os.open(tmp_path / L.MAIN, os.O_RDWR | os.O_CREAT)
    fcntl.flock(fd, fcntl.LOCK_EX)  # what the stage-1 tool and the per-session lock scripts do
    try:
        assert not try_lock(tmp_path, "shared") and not try_lock(tmp_path, "exclusive")
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    assert try_lock(tmp_path, "shared")


def test_a_timeout_while_queueing_leaves_nothing_held(tmp_path):
    p = holder(tmp_path, "shared", seconds=5)
    try:
        wait_held(p)
        assert not try_lock(tmp_path, "exclusive", wait=0.5)  # it held the intent lock while waiting
        p.kill()
        p.wait()
        assert try_lock(tmp_path, "shared"), "the timed-out exclusive job released its intent lock"
    finally:
        p.kill()


def test_a_crashed_holder_releases_everything(tmp_path):
    p = holder(tmp_path, "exclusive", seconds=60)
    wait_held(p)
    os.kill(p.pid, 9)
    p.wait()
    assert try_lock(tmp_path, "exclusive")


def test_exclusive_waits_for_quiet_without_the_main_lock_and_requeues_when_busy(tmp_path, monkeypatch):
    seen = []
    rechecks = iter([(False, 9.0, [{"pid": 1, "reason": "x"}]), (True, 0.5, [])])

    def main_is_free() -> bool:  # what an older tool (or a running job's own flock) would see
        fd = os.open(tmp_path / L.MAIN, os.O_RDWR | os.O_CREAT)
        try:
            return L._try(fd, fcntl.LOCK_SH)
        finally:
            os.close(fd)

    def fake_wait(self, started):
        seen.append(("waiting: main lock free", main_is_free()))
        seen.append(("waiting: no new shared job", not try_lock(tmp_path, "shared", wait=0.1)))
        return {"checks": 1, "waited_s": 0.0, "last_blockers": []}

    def fake_now(self):
        seen.append(("recheck: main lock held", not main_is_free()))
        return next(rechecks)

    monkeypatch.setattr(L.ClassLock, "_wait_quiet", fake_wait)
    monkeypatch.setattr(L.ClassLock, "_quiet_now", fake_now)
    with L.ClassLock("exclusive", "t", lock_dir=tmp_path, quiet=L.Quiet(1, 0, 4), log=lambda m: None) as record:
        assert len(record["attempts"]) == 2
    assert all(ok for _, ok in seen) and len(seen) == 6, seen
    assert try_lock(tmp_path, "shared")  # everything released afterwards


def test_a_new_shared_job_cannot_start_while_an_exclusive_job_waits_for_quiet(tmp_path):
    """D3-F2: gate 20261129T024548's emulator step waited 465 s for quiet while a new shared campaign started."""
    code = textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {str(BACKEND)!r})
        from pathlib import Path
        from scripts.phase_gate import lock as L
        calls = []
        def busy(self):  # busy for the first checks, then quiet
            calls.append(1)
            return (len(calls) > 15, 9.0, [])
        L.ClassLock._quiet_now = busy
        print("waiting", flush=True)
        with L.ClassLock("exclusive", "x", lock_dir=Path({str(tmp_path)!r}), quiet=L.Quiet(1, 0.1, 4), poll_s=0.05,
                         log=lambda m: None):
            print("held", flush=True)
            time.sleep(0.5)
    """)
    p = subprocess.Popen([PY, "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "waiting"
        time.sleep(0.3)  # it now waits for quiet
        assert not try_lock(tmp_path, "shared", wait=0.5), "a shared job started while an exclusive job waited"
        assert p.stdout.readline().strip() == "held"
        p.wait(timeout=10)
        assert try_lock(tmp_path, "shared")
    finally:
        p.kill()


def test_unlocked_exclusive_class_jobs_are_seen_but_lock_waiters_and_targeted_runs_are_not(tmp_path):
    marker = "marker-th1-57373"
    cases = {"workers": f"{PY} -c 'import time; time.sleep(30)' pytest -n 4 {marker}",
             "targeted": f"{PY} -c 'import time; time.sleep(30)' pytest tests/test_one.py {marker}x"}
    procs = [subprocess.Popen(["sh", "-c", f"{cmd} >/dev/null 2>&1 &"]) for cmd in cases.values()]
    try:
        for p in procs:
            p.wait()
        time.sleep(0.4)
        found = [f for f in L.unlocked_exclusive_jobs(tmp_path) if marker in f["command"]]
        assert [f["reason"] for f in found] == ["pytest with workers"]
    finally:
        subprocess.run(["pkill", "-f", marker], check=False)


def test_the_status_reads_without_taking(tmp_path):
    p = holder(tmp_path, "shared")
    try:
        wait_held(p)
        st = L.status(tmp_path)
        assert st[L.SLOTS[0]] or st[L.SLOTS[1]]
    finally:
        p.kill()
        p.wait()


def test_free_class_takes_no_lock():
    with pytest.raises(ValueError, match="free-class"):
        L.ClassLock("free", "x")


def _waiter(lock_dir: Path, name: str, marker: str, samples: int, extra_args: str = "") -> subprocess.Popen:
    """A real exclusive waiter with the transitional scan on. Its scan sees only this test's processes (the marker),
    so other sessions' jobs on the machine cannot affect the result; the load threshold is disabled."""
    code = textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {str(BACKEND)!r})
        from pathlib import Path
        from scripts.phase_gate import lock as L
        real = L.process_table
        L.process_table = lambda: [row for row in real() if {marker!r} in row[2]]
        seen = []
        quiet_now = L.ClassLock._quiet_now
        def spy(self):
            ok, load, blockers = quiet_now(self)
            seen.append([b["reason"] for b in blockers])
            return ok, load, blockers
        L.ClassLock._quiet_now = spy
        try:
            with L.ClassLock("exclusive", {name!r}, lock_dir=Path({str(lock_dir)!r}), max_wait_s=20, poll_s=0.05,
                             quiet=L.Quiet({samples}, 0.2, 1e9), log=lambda m: None):
                print("held", sum(1 for s in seen if s), flush=True)
                time.sleep(0.3)
        except L.LockTimeout:
            print("timeout", sum(1 for s in seen if s), flush=True)
    """)
    return subprocess.Popen([PY, "-c", code, marker, *extra_args.split()], stdout=subprocess.PIPE, text=True)


def test_two_queued_exclusive_waiters_do_not_wait_for_each_other(tmp_path):
    """H-1 (review XD-D3-step-2026-11-29): A holds the intent lock and waits for quiet; B, queued behind it on the
    intent lock, has a command line that matches the exclusive patterns ("pytest -n 4 tests"). B holds no lock but
    waits for one, so A must not count it as an unlocked heavy job. Before the fix A timed out."""
    marker = f"marker-h1-{os.getpid()}"
    a = _waiter(tmp_path, "A", marker, samples=12)
    try:
        time.sleep(0.6)  # A now holds the intent lock and is in its quiet wait (12 samples, 0.2 s apart)
        b = _waiter(tmp_path, "B", marker, samples=2, extra_args="pytest -n 4 tests")
        try:
            out_a = a.communicate(timeout=40)[0].split()
            out_b = b.communicate(timeout=40)[0].split()
        finally:
            b.kill()
        assert out_a[0] == "held", f"A did not get the lock: {out_a}"
        assert out_a[1] == "0", f"A counted B as a blocker in {out_a[1]} samples"
        assert out_b[0] == "held", f"B did not get the lock after A: {out_b}"
    finally:
        a.kill()


def test_the_scan_still_sees_an_unlocked_heavy_job_next_to_a_waiter(tmp_path):
    """The H-1 exclusion covers lock-folder users only: an exclusive-pattern process that holds no lock file is
    still a blocker."""
    marker = f"marker-h1b-{os.getpid()}"
    heavy = subprocess.Popen(["sh", "-c", f"{PY} -c 'import time; time.sleep(30)' pytest -n 4 tests {marker} "
                                          ">/dev/null 2>&1 & echo $!"], stdout=subprocess.PIPE, text=True)
    pid = int(heavy.communicate()[0].strip())
    try:
        time.sleep(0.4)
        found = [f for f in L.unlocked_exclusive_jobs(tmp_path) if marker in f["command"]]
        assert [f["pid"] for f in found] == [pid] and found[0]["reason"] == "pytest with workers"
    finally:
        os.kill(pid, 9)


def test_a_sleeping_waiter_keeps_its_lock_files_open(tmp_path):
    """A shared job queued behind an exclusive holder sleeps between polls; its lock files stay open, so the
    quiet check of other waiters knows it is a waiter (H-1)."""
    p = holder(tmp_path, "exclusive", seconds=4)
    try:
        wait_held(p)
        q = holder(tmp_path, "shared", seconds=0.2, purpose="queued shared job")
        try:
            for _ in range(10):
                time.sleep(0.2)
                assert q.pid in L.lock_folder_users(tmp_path), "the waiting shared job closed its lock files"
        finally:
            q.kill()
    finally:
        p.kill()


def test_the_status_shows_who_uses_the_intent_lock(tmp_path):
    first = holder(tmp_path, "shared", seconds=3)
    wait_held(first)
    waiting = holder(tmp_path, "exclusive", seconds=0.1)
    try:
        time.sleep(0.5)
        assert waiting.pid in L.status(tmp_path)["heavy-test.intent users"]  # L-6
    finally:
        first.kill()
        waiting.kill()
