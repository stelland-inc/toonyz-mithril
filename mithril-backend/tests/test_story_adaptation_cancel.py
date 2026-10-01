"""Cancellation must interrupt an in-flight generation call, not just gate boundaries."""

import asyncio
from types import SimpleNamespace

import pytest

from app.workers.handlers.story_adaptation_generation import _run_cancellable


class _FakeQueue:
    def __init__(self, cancel_after_polls: int | None = None) -> None:
        self.polls = 0
        self.cancel_after_polls = cancel_after_polls

    async def get_job(self, job_id: str):
        self.polls += 1
        flag = self.cancel_after_polls is not None and self.polls >= self.cancel_after_polls
        return SimpleNamespace(cancellation_requested=flag)


@pytest.mark.asyncio
async def test_pending_call_is_interrupted_when_cancellation_flips() -> None:
    started = asyncio.Event()
    was_cancelled = False

    async def long_call():
        nonlocal was_cancelled
        started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            was_cancelled = True
            raise

    queue = _FakeQueue(cancel_after_polls=2)
    cancelled, result = await asyncio.wait_for(
        _run_cancellable(long_call(), queue, "job-1", poll_interval=0.01), timeout=5
    )
    assert started.is_set()
    assert cancelled is True and result is None
    assert was_cancelled is True
    assert queue.polls == 2


@pytest.mark.asyncio
async def test_completed_call_returns_result_without_cancel() -> None:
    async def quick():
        await asyncio.sleep(0.03)
        return {"ok": 1}

    cancelled, result = await _run_cancellable(quick(), _FakeQueue(), "job-1", poll_interval=0.01)
    assert cancelled is False and result == {"ok": 1}


@pytest.mark.asyncio
async def test_task_exception_propagates() -> None:
    async def boom():
        await asyncio.sleep(0.02)
        raise ValueError("boom")

    with pytest.raises(ValueError):
        await _run_cancellable(boom(), _FakeQueue(), "job-1", poll_interval=0.01)
