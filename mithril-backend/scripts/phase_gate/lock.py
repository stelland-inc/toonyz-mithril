"""The shared heavy-test lock tool: job classes free, shared and exclusive (TH-1 (b); built with D3 on the owner's
word, 2026-11-28). One tool for every session, in place of per-session copies of lock scripts.

**Classes:**

| Class | Jobs | How it is held |
|---|---|---|
| free | Targeted tests in one process (TH-0) | No lock, no wait |
| shared, at most 2 at once | Diff-scoped mutation runs, small acceptance campaigns, single-process checks such as `tsc`; each at most 2 parallel processes under a memory cap (``SHARED_MEM_CAP_MB``; two stay below 8 GB) | A shared ``flock`` on ``heavy-test.lock`` plus one of two slot files |
| exclusive | The full suite at any seed, phase-end full campaigns, the emulator suite, Python 3.11, anything with ``-n``, frontend builds, the Store timing tests until X-B2's fake clock lands | An exclusive ``flock`` on ``heavy-test.lock``, then the quiet check |

- **Compatible with the older tools:** the stage-1 mutation tool and the per-session lock scripts take an exclusive
  ``flock`` on the same file, so every holder still excludes the others.
- **Exclusive jobs are never starved:** a waiting exclusive job first takes ``heavy-test.intent`` exclusively. A new
  shared job must pass a shared hold on ``intent`` to start, so it waits while an exclusive job waits or runs.
- **Quiet check, exclusive only (TH-1 condition 2):**
  - it counts locked jobs, which the lock itself rules out, plus the one-minute load (below ``max_load`` for
    ``samples`` checks ``interval_s`` apart);
  - **transitionally** (owner decision D3-b), it also waits for clear exclusive-class processes that hold no lock: a
    ``pytest`` with ``-n``, a whole ``pytest tests``, the Firestore emulator, a ``docker run`` of the API image;
  - a free-class targeted run never resets it.
- **The heavy-test lock is never held while waiting for quiet:** an exclusive job takes only ``heavy-test.intent``,
  waits for quiet, then takes ``heavy-test.lock`` and checks once more; if the machine is busy, it releases
  ``heavy-test.lock`` and waits for quiet again. Keeping the intent lock while it waits is what keeps new shared jobs
  out (TH-1 (b)); it blocks no running job and no older tool. The whole wait is bounded.
- **Evidence for every hold (condition 3):** class, purpose, waits, attempts, load at start and end.
- A crash releases every hold: the kernel drops ``flock``s.

Command line: ``python -B -m scripts.phase_gate.lock run --class shared --purpose "…" --log out.txt -- <command>``,
or ``… lock status``.
"""

from __future__ import annotations

import argparse
import fcntl
import subprocess
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from scripts.mutation.machine import (LIGHT_EXECUTABLES, _executable, load_1min, lock_waiters, own_tree,
                                      process_table)

LOCK_DIR = Path.home() / ".mithril"
MAIN, INTENT, SLOTS = "heavy-test.lock", "heavy-test.intent", ("heavy-test.shared-1", "heavy-test.shared-2")
CLASSES = ("shared", "exclusive")
SHARED_MEM_CAP_MB = 3584
SHARED_MAX_PROCESSES = 2


class LockTimeout(TimeoutError):
    pass


@dataclass(frozen=True)
class Quiet:
    samples: int = 6
    interval_s: float = 10.0
    max_load: float = 4.0


def lock_folder_users(lock_dir: Path = LOCK_DIR) -> set[int]:
    """Every process that has a file of the lock folder open: holders and waiters of ``heavy-test.lock``, of
    ``heavy-test.intent`` and of the shared slots. A waiting ``ClassLock`` keeps its files open while it sleeps, so a
    queued job is always seen here (review finding H-1)."""
    files = [str(lock_dir / n) for n in (MAIN, INTENT, *SLOTS) if (lock_dir / n).exists()]
    if not files:
        return set()
    out = subprocess.run(["lsof", "-t", *files], capture_output=True, text=True, check=False).stdout
    return {int(x) for x in out.split() if x.isdigit()}


def unlocked_exclusive_jobs(lock_dir: Path = LOCK_DIR) -> list[dict]:
    """Exclusive-class processes that hold no lock and wait for none (the transitional part of the quiet check,
    D3-b). A process with any file of the lock folder open holds or waits for a class lock: it is never counted here,
    otherwise a job waiting for quiet and a job queued behind it would wait for each other (H-1)."""
    table = process_table()
    mine = own_tree(table)
    waiting = lock_folder_users(lock_dir) | lock_waiters(lock_dir / MAIN)
    found = []
    for pid, _, command in table:
        if pid in mine or pid in waiting or _executable(command) in LIGHT_EXECUTABLES:
            continue
        tokens = command.split()
        reason = None
        if "pytest" in command and any(t in ("-n", "--numprocesses") or t.startswith("--numprocesses=") or
                                       (t.startswith("-n") and t[2:].isdigit()) for t in tokens):
            reason = "pytest with workers"
        elif "pytest" in command and "tests" in tokens and not any(t.startswith("tests/") for t in tokens):
            reason = "whole pytest suite"
        elif "cloud-firestore-emulator" in command:
            reason = "Firestore emulator"
        elif "docker" in _executable(command) and "run" in tokens and "mithril-sandbox-api" in command:
            reason = "Python 3.11 container"
        if reason:
            found.append({"pid": pid, "reason": reason, "command": command[:400]})
    return found


def _try(fd: int, mode: int) -> bool:
    try:
        fcntl.flock(fd, mode | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


class ClassLock:
    """``with ClassLock("exclusive", "full suite seed 0") as record:`` holds the lock for the block."""

    def __init__(self, cls: str, purpose: str, *, lock_dir: Path = LOCK_DIR, max_wait_s: float = 3600.0,
                 poll_s: float = 2.0, quiet: Quiet | None = Quiet(), transitional_scan: bool = True, log=print):
        if cls not in CLASSES:
            raise ValueError(f"unknown lock class {cls!r}; free-class jobs take no lock")
        self.cls, self.purpose, self.dir = cls, purpose, Path(lock_dir)
        self.max_wait_s, self.poll_s, self.quiet, self.scan, self.log = max_wait_s, poll_s, quiet, \
            transitional_scan, log
        self.fds: dict[str, int] = {}
        self.record: dict = {}

    # --- files ---
    def _open(self, name: str) -> int:
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        return os.open(self.dir / name, os.O_RDWR | os.O_CREAT, 0o600)

    def _hold(self, name: str, mode: int) -> bool:
        fd = self.fds.get(name)
        if fd is None:
            fd = self.fds[name] = self._open(name)
        return _try(fd, mode)

    def _unlock(self, name: str) -> None:
        """Give up a hold but keep the file open, so a waiting job stays visible to ``lock_folder_users`` (H-1)."""
        fd = self.fds.get(name)
        if fd is not None:
            fcntl.flock(fd, fcntl.LOCK_UN)

    def _drop(self, name: str) -> None:
        fd = self.fds.pop(name, None)
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def _write_holder(self, name: str, info: dict) -> None:
        fd = self.fds[name]
        os.ftruncate(fd, 0)
        os.pwrite(fd, (json.dumps(info) + "\n").encode(), 0)

    # --- waiting ---
    def _deadline_check(self, started: float) -> None:
        if time.monotonic() - started > self.max_wait_s:
            raise LockTimeout(f"{self.cls} lock for {self.purpose!r} not obtained within {self.max_wait_s:g} s")

    def _quiet_now(self) -> tuple[bool, float, list[dict]]:
        load = load_1min()
        blockers = unlocked_exclusive_jobs(self.dir) if self.scan else []
        return (load < self.quiet.max_load and not blockers), load, blockers

    def _wait_quiet(self, started: float) -> dict:
        in_a_row, checks, last = 0, 0, []
        t0 = time.monotonic()
        while in_a_row < self.quiet.samples:
            self._deadline_check(started)
            ok, load, blockers = self._quiet_now()
            checks += 1
            in_a_row = in_a_row + 1 if ok else 0
            last = blockers or last
            if in_a_row < self.quiet.samples:
                time.sleep(self.quiet.interval_s)
        return {"checks": checks, "waited_s": round(time.monotonic() - t0, 1), "last_blockers": last[:6]}

    def __enter__(self) -> dict:
        try:
            return self._enter()
        except BaseException:
            for name in list(self.fds):  # a timeout or an interrupt while queueing leaves nothing held
                self._drop(name)
            raise

    def _enter(self) -> dict:
        started = time.monotonic()
        attempts: list[dict] = []
        info = {"pid": os.getpid(), "class": self.cls, "purpose": self.purpose,
                "since": None, "cwd": os.getcwd()}
        if self.cls == "exclusive":
            # The intent lock first, and kept while waiting for quiet (TH-1 (b): "No new shared job starts while an
            # exclusive job is waiting"). It holds nothing else: running jobs and older tools that flock the main
            # lock are never blocked by a job that waits for quiet (gate 20261129T024548 waited 465 s while a new
            # shared campaign started; D3-F2).
            t_intent = time.monotonic()
            while not self._hold(INTENT, fcntl.LOCK_EX):  # queue behind another exclusive job
                self._deadline_check(started)
                time.sleep(self.poll_s)
            intent_waited = round(time.monotonic() - t_intent, 1)
            while True:
                gate = self._wait_quiet(started) if self.quiet else None  # only the intent lock is held
                t_lock = time.monotonic()
                while not self._hold(MAIN, fcntl.LOCK_EX):  # wait for running shared or older-tool holders
                    self._deadline_check(started)
                    time.sleep(self.poll_s)
                ok, load, blockers = self._quiet_now() if self.quiet else (True, load_1min(), [])
                attempts.append({"intent_waited_s": intent_waited if not attempts else 0.0, "gate": gate,
                                 "lock_waited_s": round(time.monotonic() - t_lock, 1),
                                 "recheck_load": round(load, 2), "recheck_blockers": blockers[:6]})
                if ok:
                    break
                self._unlock(MAIN)  # the intent lock stays: no new shared job starts while this one waits again
                self.log(f"lock: busy after taking the exclusive lock (load {load:.2f}, {len(blockers)} unlocked "
                         "heavy jobs): main lock released, waiting for quiet again")
            info["since"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            self._write_holder(MAIN, info)
        else:
            slot = None
            while slot is None:
                self._deadline_check(started)
                if not self._hold(INTENT, fcntl.LOCK_SH):  # an exclusive job waits or runs
                    time.sleep(self.poll_s)
                    continue
                if not self._hold(MAIN, fcntl.LOCK_SH):  # an exclusive holder (this tool's or an older one)
                    self._unlock(INTENT)  # files stay open while it waits (H-1)
                    time.sleep(self.poll_s)
                    continue
                for name in SLOTS:
                    if self._hold(name, fcntl.LOCK_EX):
                        slot = name
                        break
                    self._unlock(name)
                if slot is None:  # two shared jobs already run
                    self._unlock(INTENT)
                    self._unlock(MAIN)
                    time.sleep(self.poll_s)
                    continue
                for name in SLOTS:  # the slot is held: the other slot file and the intent lock are not needed
                    if name != slot:
                        self._drop(name)
                self._drop(INTENT)
            info["since"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            info["slot"] = slot
            self._write_holder(slot, info)
            attempts.append({"slot": slot})
        self.record = {"class": self.cls, "purpose": self.purpose, "lock_dir": str(self.dir),
                       "waited_s": round(time.monotonic() - started, 1), "attempts": attempts,
                       "load_at_start": round(load_1min(), 2), "pid": os.getpid(), "since": info["since"],
                       "quiet": None if self.quiet is None else self.quiet.__dict__,
                       "transitional_scan": self.scan}
        self.log(f"lock: {self.cls} taken for {self.purpose!r} after {self.record['waited_s']} s")
        return self.record

    def __exit__(self, *exc) -> None:
        self.record["load_at_end"] = round(load_1min(), 2)
        self.record["released"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        for name in [*SLOTS, MAIN]:
            fd = self.fds.get(name)
            if fd is not None and (name != MAIN or self.cls == "exclusive"):
                try:
                    os.ftruncate(fd, 0)
                except OSError:
                    pass
        for name in list(self.fds):
            self._drop(name)


def status(lock_dir: Path = LOCK_DIR) -> dict:
    """Who holds what, read without taking anything."""
    out: dict = {}
    for name in (MAIN, *SLOTS):
        p = lock_dir / name
        text = p.read_text(encoding="utf-8").strip() if p.exists() else ""
        out[name] = text or None
    out["waiters"] = sorted(lock_waiters(lock_dir / MAIN))
    intent = lock_dir / INTENT
    out["heavy-test.intent users"] = sorted(lock_folder_users_of(intent)) if intent.exists() else []  # L-6
    return out


def lock_folder_users_of(path: Path) -> set[int]:
    out = subprocess.run(["lsof", "-t", str(path)], capture_output=True, text=True, check=False).stdout
    return {int(x) for x in out.split() if x.isdigit()}


def main(argv: list[str] | None = None) -> int:
    from scripts.mutation.guard import run_guarded  # the guarded launcher: group kill, backstops

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="run a command under a class lock (and the guard)")
    r.add_argument("--class", dest="cls", choices=CLASSES, required=True)
    r.add_argument("--purpose", required=True)
    r.add_argument("--log", required=True, help="the command's output goes here")
    r.add_argument("--evidence", help="append one JSON line about the hold here")
    r.add_argument("--max-wait", type=float, default=3600.0)
    r.add_argument("--timeout", type=float, default=4 * 3600.0, help="the guard's timeout for the command")
    r.add_argument("--mem-cap-mb", type=float, default=None,
                   help=f"the guard's memory cap (shared: at most {SHARED_MEM_CAP_MB})")
    r.add_argument("command", nargs=argparse.REMAINDER)
    sub.add_parser("status", help="show the holders")
    a = p.parse_args(argv)
    if a.command == "status":
        print(json.dumps(status(), indent=1))
        return 0
    cmd = a.command[1:] if a.command and a.command[0] == "--" else a.command
    if not cmd:
        p.error("give the command after --")
    cap = a.mem_cap_mb or (SHARED_MEM_CAP_MB if a.cls == "shared" else 12288)
    if a.cls == "shared" and cap > SHARED_MEM_CAP_MB:
        p.error(f"a shared job's memory cap is at most {SHARED_MEM_CAP_MB} MB (TH-1)")
    try:
        with ClassLock(a.cls, a.purpose, max_wait_s=a.max_wait) as record:
            started = time.monotonic()
            res = run_guarded(cmd, cwd=os.getcwd(), env=dict(os.environ), mem_cap_mb=cap, timeout_s=a.timeout,
                              stdout_path=a.log, max_output_mb=1024)
            record.update(command=cmd, exit_code=res.code, guard_reason=res.reason, seconds=round(
                time.monotonic() - started, 1), peak_mb=res.peak_mb, mem_cap_mb=cap)
    except LockTimeout as err:
        print(f"error: {err}", file=sys.stderr)
        return 3
    if a.evidence:
        with open(a.evidence, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    print(json.dumps(record))
    return res.code if isinstance(res.code, int) and res.code >= 0 else 3


if __name__ == "__main__":
    raise SystemExit(main())
