"""A pytest plugin the phase gate mounts read-only into each Python 3.11 container part (coordinator decision CD-1,
2026-11-29): it records the memory of every test file, so a part that the 2 GB cap kills names the file that was
running and how much memory each file reached.

Standard library only. It reads memory and writes one JSON line per event to ``$MITHRIL_GATE_RSS_DIR/<pid>.jsonl``;
it changes no test, fixture or result. Each line is flushed at once, so a part killed by the memory cap keeps
every line written before the kill.

Lines:
- ``{"event": "start", "file": …, "hwm_mib": …}`` when the first test of a file starts;
- ``{"event": "end", "file": …, "tests": n, "max_rss_mib": …, "hwm_mib": …}`` after its last test;
  ``max_rss_mib`` is the largest resident size seen after any of its tests (``/proc/self/statm``; ``null`` where
  there is no ``/proc``), ``hwm_mib`` the process's high-water mark so far (``ru_maxrss``).

A ``start`` without its ``end`` is the file that was running when the process died.
"""

from __future__ import annotations

import json
import os
import resource
import sys

ENV = "MITHRIL_GATE_RSS_DIR"


def hwm_mib() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / (1024 * 1024 if sys.platform == "darwin" else 1024), 1)  # bytes on macOS, KiB on Linux


def rss_mib() -> float | None:
    try:
        with open("/proc/self/statm", encoding="ascii") as fh:
            pages = int(fh.read().split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return round(pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024), 1)


class _Recorder:
    def __init__(self, directory: str):
        os.makedirs(directory, exist_ok=True)
        self.fh = open(os.path.join(directory, f"{os.getpid()}.jsonl"), "a", encoding="utf-8")  # noqa: SIM115
        self.file: str | None = None
        self.tests = 0
        self.max_rss: float | None = None

    def write(self, rec: dict) -> None:
        self.fh.write(json.dumps(rec) + "\n")
        self.fh.flush()

    def end(self) -> None:
        if self.file is not None:
            self.write({"event": "end", "file": self.file, "tests": self.tests, "max_rss_mib": self.max_rss,
                        "hwm_mib": hwm_mib()})
        self.file = None

    def started(self, nodeid: str) -> None:
        file = nodeid.split("::", 1)[0]
        if file != self.file:
            self.end()
            self.file, self.tests, self.max_rss = file, 0, None
            self.write({"event": "start", "file": file, "hwm_mib": hwm_mib()})

    def finished(self) -> None:
        self.tests += 1
        now = rss_mib()
        if now is not None and (self.max_rss is None or now > self.max_rss):
            self.max_rss = now


_REC: _Recorder | None = None


def pytest_configure(config) -> None:  # noqa: ARG001 - pytest's hook signature
    global _REC
    directory = os.environ.get(ENV)
    if directory and _REC is None:
        _REC = _Recorder(directory)


def pytest_runtest_logstart(nodeid, location) -> None:  # noqa: ARG001
    if _REC is not None:
        _REC.started(nodeid)


def pytest_runtest_logfinish(nodeid, location) -> None:  # noqa: ARG001
    if _REC is not None:
        _REC.finished()


def pytest_unconfigure(config) -> None:  # noqa: ARG001
    global _REC
    if _REC is not None:
        _REC.end()
        _REC.fh.close()
        _REC = None


def read(directory) -> dict:
    """The gate's view of one part's lines: the peak, the heaviest files and the file running at a kill."""
    from pathlib import Path
    files: dict[str, dict] = {}
    open_files: list[str] = []
    for path in sorted(Path(directory).glob("*.jsonl")):
        started = None
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue  # a line cut by the kill
            if rec.get("event") == "start":
                started = rec["file"]
                files.setdefault(rec["file"], {"file": rec["file"], "hwm_before_mib": rec.get("hwm_mib")})
            elif rec.get("event") == "end":
                started = None
                files.setdefault(rec["file"], {"file": rec["file"]}).update(
                    tests=rec.get("tests"), max_rss_mib=rec.get("max_rss_mib"), hwm_mib=rec.get("hwm_mib"))
        if started is not None:
            open_files.append(started)
    peaks = [v.get("hwm_mib") or 0 for v in files.values()]
    heaviest = sorted(files.values(), key=lambda v: -(v.get("max_rss_mib") or v.get("hwm_mib") or 0))[:5]
    return {"files_seen": len(files), "peak_hwm_mib": max(peaks) if peaks else None, "heaviest": heaviest,
            "running_at_end": open_files}
