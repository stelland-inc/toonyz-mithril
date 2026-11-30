"""The heavy-test lock and the quiet-machine gate (testing policy D; master plan section 7.4; X-D D3 requirement 1).

Only one heavy run on this Mac at a time. Two layers:

1. **The lock**: an advisory ``flock`` on ``~/.mithril/heavy-test.lock`` (created on the owner's word, 2026-11-27). The
   kernel releases it when the holding process dies, so a crash never leaves a stale lock. While held, the file names
   its holder (pid, purpose, start time, working directory). Every heavy run of this tool and of the phase-gate runner
   takes it.
2. **The quiet gate**: wait until, for ``samples`` consecutive checks ``interval_s`` apart, no other heavy process runs
   and the 1-minute load average stays below ``max_load``. Sessions that do not take the lock (yet) are still seen here.
   - Never counted: this process's own tree; shells and small utilities (``LIGHT_EXECUTABLES``); and processes that
     only **wait** for the heavy-test lock, i.e. have the lock file open without being its holder (review M-2).
   - M1-5's rule "any ``Python.framework`` process is heavy" is gone (review M-2). It made an idle Python, another
     instance of this tool, or another session's lock waiter block the gate. A heavy job is always a test process of
     its own (``pytest``, ``vitest``, ...), and the load threshold covers the rest.
   - The CLI bounds the whole wait (``--max-wait``, default 3600 s) and aborts with a clear reason. TH-1 condition 2
     (count only locked jobs, plus the load) replaces this rule once the shared lock tool exists.

Both outcomes are recorded in the campaign evidence.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

DEFAULT_LOCK = Path.home() / ".mithril" / "heavy-test.lock"

# What counts as another heavy process: the heavy jobs the policy names.
HEAVY_PATTERNS = ("pytest", "vitest", "jest", "stryker", "playwright", "cloud-firestore-emulator", "next build",
                  "mithril-sandbox-api:latest")

# Processes that never do heavy work themselves, whatever their command text says: shells (another session's wait loop
# is a shell whose script mentions "pytest"; counting it made two sessions wait on each other, 2026-11-28), and the
# small tools such loops run. A heavy job they start is a process of its own and is still seen.
LIGHT_EXECUTABLES = frozenset({"sh", "bash", "zsh", "dash", "fish", "ksh", "tcsh", "csh", "login", "grep", "egrep",
                               "fgrep", "rg", "pgrep", "pkill", "ps", "sleep", "tail", "head", "cat", "less", "awk",
                               "sed", "timeout", "nohup", "xargs", "watch", "tee", "wc"})


def _executable(command: str) -> str:
    first = command.split(None, 1)[0] if command.strip() else ""
    return os.path.basename(first).lstrip("-")


@dataclass(frozen=True)
class QuietConfig:
    samples: int = 6
    interval_s: float = 10.0
    max_load: float = 4.0
    max_wait_s: float | None = None  # None: wait as long as it takes (the CLI always sets a bound)
    patterns: tuple[str, ...] = HEAVY_PATTERNS
    lock_path: Path = DEFAULT_LOCK  # its waiters are not counted

    def is_standard(self) -> bool:
        d = QuietConfig()
        return (self.samples, self.interval_s, self.max_load, self.patterns) == (d.samples, d.interval_s,
                                                                                  d.max_load, d.patterns)


def load_1min() -> float:
    return os.getloadavg()[0]


def process_table() -> list[tuple[int, int, str]]:
    """(pid, ppid, command) of every process."""
    out = subprocess.run(["ps", "-A", "-ww", "-o", "pid=,ppid=,command="], capture_output=True, text=True,
                         check=False).stdout
    rows = []
    for line in out.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            rows.append((int(parts[0]), int(parts[1]), parts[2]))
    return rows


def own_tree(table: list[tuple[int, int, str]], pid: int | None = None) -> set[int]:
    """This process, its ancestors and its descendants."""
    pid = pid or os.getpid()
    parent = {p: pp for p, pp, _ in table}
    descendants = {pid}
    grew = True
    while grew:  # only this process's own children, grandchildren, ... (never an ancestor's other children)
        grew = False
        for p, pp, _ in table:
            if pp in descendants and p not in descendants:
                descendants.add(p)
                grew = True
    ancestors = set()
    p = pid
    while p in parent and parent[p] not in (0, 1) and parent[p] not in ancestors:
        p = parent[p]
        ancestors.add(p)
    return descendants | ancestors


def lock_waiters(lock_path: Path = DEFAULT_LOCK) -> set[int]:
    """Processes that have the lock file open but do not hold the lock: they are waiting, not working."""
    if not Path(lock_path).exists():
        return set()
    out = subprocess.run(["lsof", "-t", str(lock_path)], capture_output=True, text=True, check=False).stdout
    pids = {int(x) for x in out.split() if x.isdigit()}
    try:
        holder = int(json.loads(Path(lock_path).read_text(encoding="utf-8") or "{}").get("pid", 0))
    except (ValueError, OSError, AttributeError):
        holder = 0
    return pids - {holder}


def heavy_processes(patterns: tuple[str, ...] = HEAVY_PATTERNS, lock_path: Path = DEFAULT_LOCK) -> list[dict]:
    table = process_table()
    mine = own_tree(table)
    waiting = lock_waiters(lock_path)
    found = []
    for pid, _, command in table:
        if pid in mine or pid in waiting or _executable(command) in LIGHT_EXECUTABLES:
            continue
        hit = next((p for p in patterns if p in command), None)
        if hit:
            found.append({"pid": pid, "pattern": hit, "command": command[:160]})
    return found


def wait_until_quiet(cfg: QuietConfig, log=print) -> dict:
    """Block until the machine is quiet. Returns the record of the wait."""
    started = time.time()
    quiet_in_a_row = 0
    checks = 0
    last_blockers: list[dict] = []
    load = load_1min()
    log(f"quiet gate: waiting for {cfg.samples} quiet checks {cfg.interval_s:g} s apart (load < {cfg.max_load:g}, "
        f"no other heavy process); load now {load:.2f}")
    while quiet_in_a_row < cfg.samples:
        if cfg.max_wait_s is not None and time.time() - started > cfg.max_wait_s:
            raise TimeoutError(f"the machine did not become quiet within {cfg.max_wait_s:g} s; "
                               f"last blockers: {last_blockers}, load {load:.2f}")
        load = load_1min()
        blockers = heavy_processes(cfg.patterns, cfg.lock_path)
        checks += 1
        if blockers or load >= cfg.max_load:
            if quiet_in_a_row or checks == 1 or checks % 30 == 0:
                log(f"quiet gate: busy (load {load:.2f}; {len(blockers)} heavy: "
                    f"{', '.join(str(b['pid']) + ' ' + b['pattern'] for b in blockers[:4])})")
            quiet_in_a_row = 0
            last_blockers = blockers
        else:
            quiet_in_a_row += 1
        if quiet_in_a_row < cfg.samples:
            time.sleep(cfg.interval_s)
    record = {"samples": cfg.samples, "interval_s": cfg.interval_s, "max_load": cfg.max_load, "checks": checks,
              "waited_s": round(time.time() - started, 1), "load_at_start": round(load_1min(), 2),
              "patterns": list(cfg.patterns), "light_executables_ignored": sorted(LIGHT_EXECUTABLES),
              "last_blockers": last_blockers}
    log(f"quiet gate: quiet after {record['waited_s']} s (load {record['load_at_start']})")
    return record


class HeavyLock:
    """``with HeavyLock(purpose=...) as record:`` holds the heavy-test lock for the block."""

    def __init__(self, purpose: str, path: Path = DEFAULT_LOCK, max_wait_s: float | None = None,
                 poll_s: float = 10.0, log=print):
        self.purpose, self.path, self.max_wait_s, self.poll_s, self.log = purpose, Path(path), max_wait_s, poll_s, log
        self._fd: int | None = None
        self.record: dict = {}

    def holder(self) -> str:
        try:
            return self.path.read_text(encoding="utf-8").strip()[:300]
        except OSError:
            return ""

    def __enter__(self) -> dict:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        started = time.time()
        announced = False
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if self.max_wait_s is not None and time.time() - started > self.max_wait_s:
                    os.close(fd)
                    raise TimeoutError(f"the heavy-test lock {self.path} is held: {self.holder()}") from None
                if not announced:
                    self.log(f"heavy-test lock: held by {self.holder() or 'another process'}; waiting")
                    announced = True
                time.sleep(self.poll_s)
        self._fd = fd
        info = {"pid": os.getpid(), "purpose": self.purpose, "since": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "cwd": os.getcwd()}
        os.ftruncate(fd, 0)
        os.pwrite(fd, (json.dumps(info) + "\n").encode("utf-8"), 0)
        self.record = {"path": str(self.path), "waited_s": round(time.time() - started, 1), **info}
        self.log(f"heavy-test lock: taken ({self.path})")
        return self.record

    def __exit__(self, *exc) -> None:
        if self._fd is not None:
            try:
                os.ftruncate(self._fd, 0)
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            finally:
                os.close(self._fd)
                self._fd = None
            self.record["released"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
