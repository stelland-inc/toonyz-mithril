"""S-1 (CD-88, 2026-12-07): the shared completion guard (``app/workers/completion_guard.py``), on fakes and a fake
sleep. The handlers' use of it is tested end to end in ``test_s1_terminal_guard.py``."""

from __future__ import annotations

import asyncio
import importlib
from unittest.mock import AsyncMock

import pytest

from app.core.errors import NON_RETRYABLE_ERRORS, RETRYABLE_ERRORS, VideoJobError
from app.core.state_machine import InvalidStateTransition, JobStateMachine
from app.models.job import JobStatus


def _guard(monkeypatch=None, sleeps: list | None = None):
    guard = importlib.import_module("app.workers.completion_guard")
    if monkeypatch is not None:
        async def fake_sleep(delay):
            sleeps.append(delay)

        monkeypatch.setattr(guard, "_sleep", fake_sleep)
    return guard


class Flaky:
    """A write that fails ``fails`` times (-1: always), then returns ``"ok"``."""

    def __init__(self, fails: int):
        self.fails = fails
        self.calls = 0
        self.raised: list[Exception] = []

    async def __call__(self):
        self.calls += 1
        if self.fails:
            self.fails -= 1 if self.fails > 0 else 0
            exc = RuntimeError(f"store down #{self.calls}")
            self.raised.append(exc)
            raise exc
        return "ok"


def _uploading() -> JobStateMachine:
    machine = JobStateMachine("job-1", JobStatus.PENDING)
    for status in (JobStatus.PREPARING, JobStatus.GENERATING, JobStatus.UPLOADING):
        machine.transition_to(status)
    return machine


OUTPUT = {"image_url": "https://cdn/out.png", "s3_file_name": "out.png"}


# --- the codes -------------------------------------------------------------------------------------------------------


def test_the_two_codes_are_not_retryable_and_readable_by_the_status_routes():
    from app.core.errors import ErrorCode
    from app.models.job import ErrorCode as StoredCode

    for code in (ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED, ErrorCode.OUTPUT_SAVED_RECORD_WRITE_FAILED):
        assert code in NON_RETRYABLE_ERRORS and code not in RETRYABLE_ERRORS
        assert VideoJobError(code, "m").retryable is False
        assert StoredCode(code.value).value == code.value
    assert ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED.value == "output_saved_job_write_failed"
    assert ErrorCode.OUTPUT_SAVED_RECORD_WRITE_FAILED.value == "output_saved_record_write_failed"


def test_the_retry_window_is_three_tries_half_a_second_then_one_and_a_half():
    guard = _guard()
    assert guard.WRITE_ATTEMPTS == 3 and guard.WRITE_RETRY_DELAYS == (0.5, 1.5)
    assert guard._sleep is asyncio.sleep


# --- write_with_retry ------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_write_that_lands_first_is_called_once_and_never_sleeps(monkeypatch):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    write = Flaky(0)
    assert await guard.write_with_retry(write, job_id="j", what="x") == "ok"
    assert write.calls == 1 and sleeps == []


@pytest.mark.asyncio
async def test_a_write_that_fails_twice_lands_on_the_third_try(monkeypatch):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    write = Flaky(2)
    assert await guard.write_with_retry(write, job_id="j", what="x") == "ok"
    assert write.calls == 3 and sleeps == [0.5, 1.5]


@pytest.mark.asyncio
async def test_a_write_that_always_fails_raises_its_last_error_after_three_tries(monkeypatch):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    write = Flaky(-1)
    with pytest.raises(RuntimeError) as caught:
        await guard.write_with_retry(write, job_id="j", what="x")
    assert caught.value is write.raised[-1] and write.calls == 3 and sleeps == [0.5, 1.5]


@pytest.mark.asyncio
async def test_a_cancelled_write_is_not_retried(monkeypatch):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    write = AsyncMock(side_effect=asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        await guard.write_with_retry(write, job_id="j", what="x")
    assert write.await_count == 1 and sleeps == []


# --- complete_job ----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_completed_in_memory_only_after_the_write_lands(monkeypatch):
    guard = _guard(monkeypatch, [])
    machine = _uploading()
    seen = []

    async def write():
        seen.append(machine.status)

    await guard.complete_job("job-1", machine, write, output=OUTPUT)
    assert seen == [JobStatus.UPLOADING] and machine.status is JobStatus.COMPLETED


@pytest.mark.asyncio
async def test_an_invalid_transition_still_raises_before_any_write(monkeypatch):
    guard = _guard(monkeypatch, [])
    machine = JobStateMachine("job-1", JobStatus.PENDING)
    write = Flaky(0)
    with pytest.raises(InvalidStateTransition):
        await guard.complete_job("job-1", machine, write, output=OUTPUT)
    assert write.calls == 0 and machine.status is JobStatus.PENDING


@pytest.mark.asyncio
async def test_a_completed_write_that_never_lands_raises_the_saved_output_error(monkeypatch):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    from app.core.errors import ErrorCode

    machine = _uploading()
    write = Flaky(-1)
    output = dict(OUTPUT)
    with pytest.raises(guard.OutputSavedWriteFailed) as caught:
        await guard.complete_job("job-1", machine, write, output=output)
    error = caught.value
    assert machine.status is JobStatus.UPLOADING  # so _handle_error can move it to FAILED
    assert write.calls == 3 and sleeps == [0.5, 1.5]
    assert error.code is ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED and error.retryable is False
    assert error.output == OUTPUT and error.output is not output
    assert error.what == "the job's completed status" and error.job_id == "job-1"
    assert error.cause is write.raised[-1] and error.__cause__ is write.raised[-1]
    assert error.message == (
        "The result was made and saved (image_url: https://cdn/out.png; s3_file_name: out.png), but saving the job's "
        "completed status failed after 3 tries (RuntimeError: store down #3). It was not made again."
    )


@pytest.mark.asyncio
async def test_a_record_write_that_never_lands_raises_the_record_code(monkeypatch):
    guard = _guard(monkeypatch, [])
    from app.core.errors import ErrorCode

    write = Flaky(-1)
    with pytest.raises(guard.OutputSavedWriteFailed) as caught:
        await guard.write_record("job-1", write, output=OUTPUT, what="image frame f1")
    assert caught.value.code is ErrorCode.OUTPUT_SAVED_RECORD_WRITE_FAILED and write.calls == 3
    assert caught.value.what == "image frame f1" and "saving image frame f1 failed" in caught.value.message


@pytest.mark.asyncio
async def test_a_record_write_that_lands_is_called_once(monkeypatch):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    write = Flaky(0)
    await guard.write_record("job-1", write, output=OUTPUT, what="r")
    assert write.calls == 1 and sleeps == []


def test_the_message_counts_lists_and_leaves_out_empty_values():
    guard = _guard()
    assert guard._describe({"panel_count": 0, "panel_urls": ["a", "b"], "audio_url": None, "x": "", "y": {}}) == (
        "panel_count: 0; panel_urls: 2 item(s)")
    assert guard._describe({"urls": []}) == "no address recorded"
    assert guard._describe({"pair": ("a",)}) == "pair: 1 item(s)"


def test_saved_output_fields_only_for_the_saved_output_error():
    guard = _guard()
    from app.core.errors import ErrorCode

    error = guard.OutputSavedWriteFailed(ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED, job_id="j", output=OUTPUT,
                                         what="w", cause=RuntimeError("x"))
    assert guard.saved_output_fields(error) == {"saved_output": OUTPUT}
    assert guard.saved_output_fields(VideoJobError.internal("x")) == {}


# --- settle_after_terminal ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_running_job_is_left_to_handle_error(monkeypatch):
    guard = _guard(monkeypatch, [])
    queue = AsyncMock()
    assert await guard.settle_after_terminal(queue, "job-1", VideoJobError.internal("x"), _uploading()) is None
    queue.update_job.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_completed_job_gets_a_mark_and_keeps_its_status(monkeypatch):
    guard = _guard(monkeypatch, [])
    queue = AsyncMock()
    machine = _uploading()
    machine.transition_to(JobStatus.COMPLETED)
    result = await guard.settle_after_terminal(queue, "job-1", VideoJobError.internal("late"), machine)
    fields = {"post_completion_error_code": "internal_error", "post_completion_error_message": "late"}
    queue.update_job.assert_awaited_once_with("job-1", **fields)
    assert result == {"job_id": "job-1", "status": "completed", **fields}
    assert machine.status is JobStatus.COMPLETED


@pytest.mark.asyncio
async def test_a_record_failure_marks_which_record(monkeypatch):
    guard = _guard(monkeypatch, [])
    from app.core.errors import ErrorCode

    queue = AsyncMock()
    machine = _uploading()
    machine.transition_to(JobStatus.COMPLETED)
    error = guard.OutputSavedWriteFailed(ErrorCode.OUTPUT_SAVED_RECORD_WRITE_FAILED, job_id="job-1", output=OUTPUT,
                                         what="image frame f1", cause=RuntimeError("down"))
    result = await guard.settle_after_terminal(queue, "job-1", error, machine)
    assert queue.update_job.await_args.kwargs == {
        "post_completion_error_code": "output_saved_record_write_failed",
        "post_completion_error_message": error.message, "record_write_failed": "image frame f1"}
    assert result["record_write_failed"] == "image frame f1"


@pytest.mark.asyncio
async def test_a_job_write_failure_on_a_terminal_job_is_not_called_a_record_failure(monkeypatch):
    guard = _guard(monkeypatch, [])
    from app.core.errors import ErrorCode

    queue = AsyncMock()
    machine = JobStateMachine("job-1", JobStatus.CANCELLED)
    error = guard.OutputSavedWriteFailed(ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED, job_id="job-1", output=OUTPUT,
                                         what="w", cause=RuntimeError("down"))
    result = await guard.settle_after_terminal(queue, "job-1", error, machine)
    assert "record_write_failed" not in queue.update_job.await_args.kwargs
    assert result["status"] == "cancelled"


@pytest.mark.asyncio
async def test_a_mark_that_cannot_be_written_is_tried_three_times_and_never_raises(monkeypatch):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    queue = AsyncMock()
    queue.update_job.side_effect = RuntimeError("down")
    machine = _uploading()
    machine.transition_to(JobStatus.COMPLETED)
    result = await guard.settle_after_terminal(queue, "job-1", VideoJobError.internal("late"), machine)
    assert queue.update_job.await_count == 3 and sleeps == [0.5, 1.5]
    assert result["status"] == "completed"


@pytest.mark.asyncio
async def test_each_failed_try_and_a_late_error_are_logged(monkeypatch, caplog):
    """The retry and the post-completion error are visible in the worker log, naming the job and what was written."""
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    caplog.set_level("WARNING", logger=guard.__name__)
    queue = AsyncMock()
    queue.update_job.side_effect = RuntimeError("down")
    machine = _uploading()
    machine.transition_to(JobStatus.COMPLETED)
    await guard.settle_after_terminal(queue, "job-9", VideoJobError.internal("late"), machine)
    records = [(r.levelname, r.getMessage()) for r in caplog.records]
    assert records[0] == ("ERROR", "[job-9] error after the job was completed (kept completed, no retry): "
                                   "internal_error - late")
    assert records[1] == ("WARNING", "[job-9] writing the post-completion mark failed (try 1/3, RuntimeError: down); "
                                     "trying again in 0.5s")
    assert records[2][1].startswith("[job-9] writing the post-completion mark failed (try 2/3")
    assert records[3] == ("ERROR", "[job-9] the post-completion mark could not be written either")
    assert len(records) == 4
