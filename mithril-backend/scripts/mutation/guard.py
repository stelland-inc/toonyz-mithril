"""The guard around one test run: its own process group, a memory cap, a timeout, a recorded reason, and backstops
that hold even when this process dies.

From M1-5's ``full_undo_m15_guarded.py`` (2026-11-27): on that day an unguarded mutation run of U3 (round 7) let
mutants that never advance a loop fill the memory, and the Mac rebooted.

**What this process does for every run:**
- Starts it in a new session, so it leads its own process group.
- Watches it every ``poll_s`` seconds: the resident memory of the whole group (``ps``) and the elapsed time.
- Kills the group (SIGKILL) past ``mem_cap_mb`` or ``timeout_s``, and keeps the reason.
- **Kills the group on every way out of ``run_guarded``**, an exception or an interrupt included (review H-1).
- Leaves no process behind. After the run, any process still in the group is killed and named in ``leftover``. If one
  cannot be killed, ``GuardError`` stops the campaign: that is an infrastructure error, not a test result.

**What the run itself carries (review H-1):**
- The test command runs under a small launcher (``LAUNCHER``), which leads the group and backs up this process:
  - **Parent-death watch:** if this process dies (SIGKILL, SIGHUP, a closed terminal), the launcher sees itself
    reparented within 0.2 s and kills its whole group.
  - **Wall-clock backstop:** the launcher kills its group after ``2 × timeout_s + 10`` seconds whatever happens.
  - **Kernel CPU limit:** the launcher sets ``RLIMIT_CPU``, which its children inherit, to
    ``max(4 × timeout_s, timeout_s + 60)`` CPU seconds. macOS enforces it with SIGXCPU.
  - **Exit code:** the launcher exits with the test command's code. When the command was killed by a signal, the
    launcher dies by the same signal, so the code stays negative.

**Known limits:**
- Memory is sampled, not capped by the kernel: macOS does not enforce ``RLIMIT_AS``.
- RSS does not count compressed or swapped memory.
- A test process that calls ``setsid`` leaves the group. It is then neither measured nor killed by the group kill,
  but ``RLIMIT_CPU`` still bounds its CPU time.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import asdict, dataclass, field

TIMEOUT = "timeout"
MEMORY = "memory cap"
OUTPUT = "output cap"  # a run whose output file grows past max_output_mb (a mutant printing without end)

_ACTIVE: set[int] = set()
_ACTIVE_LOCK = threading.Lock()

LAUNCHER_ERROR = 125  # the launcher's own failure: never 0, 1 or 2, so it is never read as a test result (review N-1)

LAUNCHER = r"""
import os, resource, signal, subprocess, sys, time
INTERNAL = 125

def stop_group(*_):
    os.killpg(os.getpgrp(), signal.SIGKILL)

try:
    cpu_s, wall_s = int(sys.argv[1]), float(sys.argv[2])
    cmd = sys.argv[sys.argv.index("--") + 1:]
    if os.getpgrp() != os.getpid():
        os.setpgid(0, 0)  # lead a group of its own, so stop_group can never reach the caller's group
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s + 5))
    parent = os.getppid()
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, stop_group)
    child = subprocess.Popen(cmd)
    started = time.monotonic()
    while True:
        code = child.poll()
        if code is not None:
            break
        if os.getppid() != parent or time.monotonic() - started > wall_s:
            stop_group()
        time.sleep(0.2)
except BaseException:
    os._exit(INTERNAL)
if code < 0:
    # The test command died by a signal: die by the same signal, so the guard sees the same negative code.
    # SIGKILL and SIGSTOP cannot (and need not) be reset; resetting them raises.
    sig = -code
    try:
        if sig not in (signal.SIGKILL, signal.SIGSTOP):
            signal.signal(sig, signal.SIG_DFL)
        os.kill(os.getpid(), sig)
        time.sleep(1)
    except BaseException:
        pass
    os._exit(INTERNAL)
os._exit(code)
"""


class GuardError(RuntimeError):
    """The guard could not make sure a run's processes are gone. The campaign must stop."""


@dataclass
class GuardResult:
    code: int | None
    reason: str | None
    peak_mb: float
    seconds: float
    leftover: list[int] = field(default_factory=list)

    def as_record(self) -> dict:
        return asdict(self)


def backstops(timeout_s: float) -> dict:
    return {"cpu_s": int(max(4 * timeout_s, timeout_s + 60)), "wall_s": round(2 * timeout_s + 10, 1),
            "parent_death_watch_s": 0.2}


def launcher_command(cmd: list[str], timeout_s: float, python: str | None = None) -> list[str]:
    b = backstops(timeout_s)
    return [python or sys.executable, "-I", "-c", LAUNCHER, str(b["cpu_s"]), str(b["wall_s"]), "--", *cmd]


def _ps(columns: str) -> list[list[str]]:
    out = subprocess.run(["ps", "-A", "-o", columns], capture_output=True, text=True, check=False).stdout
    return [line.split() for line in out.splitlines() if line.strip()]


def group_rss_mb(pgid: int) -> float:
    """Resident memory of every process in the group, in MB (``ps`` reports KB)."""
    total = 0
    for parts in _ps("pgid=,rss="):
        if len(parts) == 2 and parts[0] == str(pgid):
            total += int(parts[1])
    return total / 1024


def group_pids(pgid: int) -> list[int]:
    return [int(p[0]) for p in _ps("pid=,pgid=,stat=")
            if len(p) >= 3 and p[1] == str(pgid) and not p[2].startswith("Z")]


def _kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def kill_all_active() -> list[int]:
    """Kill every guarded group still running (when the campaign itself is interrupted). Returns the groups."""
    with _ACTIVE_LOCK:
        groups = list(_ACTIVE)
    for pgid in groups:
        _kill_group(pgid)
    return groups


def run_guarded(cmd: list[str], *, cwd: str, env: dict[str, str], mem_cap_mb: float, timeout_s: float,
                poll_s: float = 0.1, stdout_path: str | None = None, python: str | None = None,
                max_output_mb: float = 64.0) -> GuardResult:
    """Run ``cmd`` (under the launcher) and guard it. ``python`` runs the launcher (default: this interpreter). With
    ``stdout_path``, the output file may grow to ``max_output_mb`` before the run is killed (reason ``output cap``)."""
    started = time.monotonic()
    out = open(stdout_path, "wb") if stdout_path else subprocess.DEVNULL  # noqa: SIM115 - closed below
    try:
        proc = subprocess.Popen(launcher_command(cmd, timeout_s, python), cwd=cwd, env=env,
                                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True)
        with _ACTIVE_LOCK:
            _ACTIVE.add(proc.pid)
        reason, peak = None, 0.0
        try:
            while proc.poll() is None:
                peak = max(peak, group_rss_mb(proc.pid))
                if peak > mem_cap_mb:
                    reason = MEMORY
                elif time.monotonic() - started > timeout_s:
                    reason = TIMEOUT
                elif stdout_path and os.path.getsize(stdout_path) > max_output_mb * 1024 * 1024:
                    reason = OUTPUT
                if reason:
                    _kill_group(proc.pid)
                    break
                time.sleep(poll_s)
            proc.wait()
        except BaseException:
            _kill_group(proc.pid)  # an interrupt or error here never leaves the run unguarded (review H-1)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            raise
        finally:
            seconds = round(time.monotonic() - started, 2)
            leftover: list[int] = []
            for attempt in range(50):
                alive = group_pids(proc.pid)
                if not alive:
                    break
                if reason is None or attempt > 0:  # after a guard kill, give the killed processes one poll to exit
                    leftover = sorted(set(leftover) | set(alive))
                _kill_group(proc.pid)
                time.sleep(0.1)
            else:
                raise GuardError(f"processes of group {proc.pid} survive SIGKILL: {group_pids(proc.pid)}")
            with _ACTIVE_LOCK:
                _ACTIVE.discard(proc.pid)
    finally:
        if stdout_path:
            out.close()
    return GuardResult(code=proc.returncode, reason=reason, peak_mb=round(peak, 1), seconds=seconds,
                       leftover=leftover)
