"""The lock is never held while waiting for a quiet machine; a busy recheck releases it and queues again
(the owner's instruction of 2026-11-28, after a waiting campaign deadlocked with another session's lock waiter)."""

from __future__ import annotations

import contextlib
import fcntl
import os

from scripts.mutation import campaign as C
from scripts.mutation.machine import QuietConfig


def _held_by_someone(path) -> bool:
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(fd)


def test_the_lock_is_free_while_waiting_and_released_when_busy_again(tmp_path, monkeypatch):
    lock = tmp_path / "heavy-test.lock"
    seen: list[tuple[str, bool]] = []
    rechecks = iter([[{"pid": 1, "pattern": "x", "command": "busy"}], []])

    def fake_wait(cfg, log):
        seen.append(("waiting", _held_by_someone(lock)))
        return {"waited_s": 0.0}

    def fake_heavy(patterns, lock_path=None):
        seen.append(("recheck", _held_by_someone(lock)))
        return next(rechecks)

    monkeypatch.setattr(C, "wait_until_quiet", fake_wait)
    monkeypatch.setattr(C, "heavy_processes", fake_heavy)
    monkeypatch.setattr(C, "load_1min", lambda: 0.5)
    opts = C.Options(repo=tmp_path, commit="x", target=None, out_dir=tmp_path / "o", work_dir=tmp_path / "w",
                     lock_path=lock, quiet=QuietConfig(samples=1, interval_s=0), log=lambda m: None)
    record: dict = {}
    with contextlib.ExitStack() as stack:
        held, gate = C._lock_when_quiet(stack, opts, "test", record, lambda m: None)
        assert _held_by_someone(lock), "held for the campaign"
        assert gate["attempts"] == 2
    assert not _held_by_someone(lock), "released when the campaign ends"
    assert seen == [("waiting", False), ("recheck", True), ("waiting", False), ("recheck", True)]
    assert len(record["gate_attempts"]) == 2
    assert record["gate_attempts"][0]["recheck_blockers"]
