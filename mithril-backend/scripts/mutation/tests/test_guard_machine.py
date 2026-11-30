"""The guard (process group, timeout, memory cap, leftovers) and the heavy-test lock and quiet gate."""

from __future__ import annotations

import os
import subprocess
import sys
import time

import pytest

from scripts.mutation import guard as G
from scripts.mutation.machine import HeavyLock, QuietConfig, heavy_processes, own_tree, wait_until_quiet

PY = sys.executable
ENV = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}


def _run(code: str, **kw):
    args = {"mem_cap_mb": 400, "timeout_s": 5, "poll_s": 0.05, **kw}
    return G.run_guarded([PY, "-c", code], cwd=os.getcwd(), env=ENV, **args)


def test_a_normal_run_keeps_its_exit_code():
    r = _run("raise SystemExit(3)")
    assert (r.code, r.reason, r.leftover) == (3, None, [])
    assert _run("pass").code == 0


def test_an_endless_loop_is_killed_by_the_timeout_with_its_reason():
    started = time.monotonic()
    r = _run("while True:\n    pass\n", timeout_s=1.5)
    assert r.reason == G.TIMEOUT
    assert r.code == -9
    assert 1.5 <= time.monotonic() - started < 6
    assert r.leftover == []


def test_the_whole_group_is_killed_children_included():
    code = ("import subprocess, sys, time\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
            "time.sleep(120)\n")
    r = _run(code, timeout_s=1.5)
    assert r.reason == G.TIMEOUT
    out = subprocess.run(["ps", "-A", "-o", "command="], capture_output=True, text=True).stdout
    assert "time.sleep(120)" not in out


def test_a_child_left_behind_after_a_normal_exit_is_killed_and_reported():
    code = ("import subprocess, sys\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n")
    r = _run(code)
    assert r.code == 0 and r.reason is None
    assert len(r.leftover) == 1
    out = subprocess.run(["ps", "-A", "-o", "command="], capture_output=True, text=True).stdout
    assert "time.sleep(120)" not in out


def test_growing_memory_is_killed_by_the_memory_cap():
    code = ("import time\nchunks = []\n"
            "while True:\n    chunks.append(bytes(range(256)) * 1024)\n    time.sleep(0.002)\n")
    r = _run(code, mem_cap_mb=120, timeout_s=30)
    assert r.reason == G.MEMORY
    assert 120 <= r.peak_mb < 400  # the kill happens past the cap; the record rounds to 0.1 MB (review L-4)


def test_own_tree_holds_descendants_and_ancestors_but_not_an_ancestors_other_children():
    table = [(1, 0, "launchd"), (10, 1, "app"), (20, 10, "me"), (21, 20, "my child"), (22, 21, "grandchild"),
             (30, 10, "another session"), (31, 30, "its pytest")]
    assert own_tree(table, 20) == {10, 20, 21, 22}


def _detached_python(marker: str) -> None:
    """A Python process that is not ours: started by a shell that exits at once, so it is reparented."""
    code = f"import time; time.sleep(30)  # {marker}"
    subprocess.run(["sh", "-c", f'"{PY}" -c "{code}" >/dev/null 2>&1 &'], check=True)
    time.sleep(0.3)


def _kill_marker(marker: str) -> None:
    subprocess.run(["pkill", "-f", marker], check=False)


def test_heavy_processes_see_an_unrelated_process_but_not_our_own():
    marker = "marker-31-57373"
    _detached_python(marker)
    mine = subprocess.Popen([PY, "-c", "import time; time.sleep(30)  # marker-32-57373"])
    try:
        time.sleep(0.3)
        found = heavy_processes((marker, "marker-32-57373"))
        assert [f["pattern"] for f in found] == [marker]
    finally:
        mine.kill()
        _kill_marker(marker)


def test_a_shell_that_only_mentions_a_pattern_is_not_heavy():
    # Another session's wait loop, e.g. `while ps ... | grep pytest; do sleep 3; done`, is a shell: not heavy.
    marker = "marker-34-57373"
    subprocess.run(["sh", "-c", f"sh -c 'sleep 30; echo {marker}' >/dev/null 2>&1 &"], check=True)
    try:
        time.sleep(0.3)
        assert heavy_processes((marker,)) == []
    finally:
        _kill_marker(marker)


def test_the_quiet_gate_waits_and_gives_up_when_asked():
    marker = "marker-33-57373"
    _detached_python(marker)
    try:
        with pytest.raises(TimeoutError):
            wait_until_quiet(QuietConfig(samples=2, interval_s=0.1, max_load=1000, max_wait_s=0.5,
                                         patterns=(marker,)), log=lambda m: None)
    finally:
        _kill_marker(marker)
        time.sleep(0.3)
    record = wait_until_quiet(QuietConfig(samples=2, interval_s=0.1, max_load=1000, patterns=(marker,)),
                              log=lambda m: None)
    assert record["checks"] >= 2


def test_the_lock_is_exclusive_names_its_holder_and_is_released(tmp_path):
    path = tmp_path / "heavy-test.lock"
    holder = subprocess.Popen([PY, "-c", (
        "import fcntl, os, sys, time\n"
        f"fd = os.open({str(path)!r}, os.O_RDWR | os.O_CREAT)\n"
        "fcntl.flock(fd, fcntl.LOCK_EX)\n"
        "os.write(fd, b'held by the test')\n"
        "print('locked', flush=True)\n"
        "time.sleep(30)\n")], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "locked"
        with pytest.raises(TimeoutError, match="held by the test"):
            with HeavyLock("test", path=path, max_wait_s=0.3, poll_s=0.1, log=lambda m: None):
                pass
    finally:
        holder.kill()
        holder.wait()
    with HeavyLock("test purpose", path=path, max_wait_s=5, poll_s=0.1, log=lambda m: None) as record:
        assert "test purpose" in path.read_text()
        assert record["pid"] == os.getpid()
    assert path.read_text() == ""
