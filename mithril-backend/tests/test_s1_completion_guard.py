"""S-1 (CD-88, 2026-12-07): the shared completion guard (``app/workers/completion_guard.py``), on fakes and a fake
sleep. The handlers' use of it is tested end to end in ``test_s1_terminal_guard.py``."""

from __future__ import annotations

import asyncio
import importlib
from functools import partial
from types import SimpleNamespace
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


# S-1 fix pass (review 04-review.md S1R-M-1, S1R-M-2, S1R-L-3, S1R-L-2): written before the change, strict xfail on
# e2cf583f3 (logs/07-xfail-first-fix-pass.log).
JOB_MESSAGE = "The result was made and saved, but its status could not be updated. It has not been made again."
RECORD_MESSAGE = ("The result was made and saved, but this item could not be updated to show it. "
                  "It has not been made again.")
LATE_MESSAGE = "The result was saved, but a step after it did not finish. The result is kept."


@pytest.mark.asyncio
async def test_a_completed_write_that_never_lands_raises_the_saved_output_error(monkeypatch):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    from app.core.errors import ErrorCode

    machine = _uploading()
    write = Flaky(-1)
    output = dict(OUTPUT)
    record, record_failed = AsyncMock(), AsyncMock()
    with pytest.raises(guard.OutputSavedWriteFailed) as caught:
        await guard.complete_job("job-1", machine, write, output=output, record=record, record_failed=record_failed,
                                 record_what="image frame f1")
    error = caught.value
    assert machine.status is JobStatus.UPLOADING  # so _handle_error can move it to FAILED
    assert write.calls == 3 and sleeps == [0.5, 1.5]
    assert error.code is ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED and error.retryable is False
    assert error.output == OUTPUT and error.output is not output
    assert error.what == "the job's completed status" and error.job_id == "job-1"
    assert error.cause is write.raised[-1] and error.__cause__ is write.raised[-1]
    assert (error.record, error.record_failed, error.record_what) == (record, record_failed, "image frame f1")
    record.assert_not_awaited()
    assert error.message == JOB_MESSAGE  # plain words only: no address, no exception text (L-3)
    assert error.detail == (
        "saving the job's completed status failed after 3 tries (RuntimeError: store down #3); saved output: "
        "image_url: https://cdn/out.png; s3_file_name: out.png"
    )


@pytest.mark.asyncio
async def test_a_record_write_that_never_lands_raises_the_record_code(monkeypatch):
    guard = _guard(monkeypatch, [])
    from app.core.errors import ErrorCode

    write = Flaky(-1)
    with pytest.raises(guard.OutputSavedWriteFailed) as caught:
        await guard.write_record("job-1", write, output=OUTPUT, what="image frame f1")
    assert caught.value.code is ErrorCode.OUTPUT_SAVED_RECORD_WRITE_FAILED and write.calls == 3
    assert caught.value.what == "image frame f1" and caught.value.message == RECORD_MESSAGE
    assert caught.value.detail.startswith("saving image frame f1 failed after 3 tries (RuntimeError: store down #3)")
    assert caught.value.record is None and caught.value.record_failed is None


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


# --- settle_error: a terminal job ------------------------------------------------------------------------------------


def _job_doc(job_id="job-1"):
    return SimpleNamespace(id=job_id, max_retries=3, retry_count=0)


@pytest.mark.asyncio
async def test_a_running_job_with_another_error_is_left_to_handle_error(monkeypatch):
    guard = _guard(monkeypatch, [])
    queue = AsyncMock()
    assert await guard.settle_error(queue, _job_doc(), VideoJobError.internal("x"), _uploading()) is None
    assert queue.mock_calls == []


@pytest.mark.asyncio
async def test_a_completed_job_gets_a_plain_mark_and_keeps_its_status(monkeypatch):
    guard = _guard(monkeypatch, [])
    queue = AsyncMock()
    machine = _uploading()
    machine.transition_to(JobStatus.COMPLETED)
    result = await guard.settle_error(queue, _job_doc(), VideoJobError.internal("late"), machine)
    fields = {"post_completion_error_code": "internal_error", "post_completion_error_message": LATE_MESSAGE,
              "post_completion_error_detail": "late"}
    queue.update_job.assert_awaited_once_with("job-1", **fields)
    assert result == {"job_id": "job-1", "status": "completed", **fields}
    assert machine.status is JobStatus.COMPLETED


@pytest.mark.asyncio
async def test_a_record_failure_marks_which_record_and_logs_the_saved_output(monkeypatch, caplog):
    guard = _guard(monkeypatch, [])
    from app.core.errors import ErrorCode

    caplog.set_level("ERROR", logger=guard.__name__)
    queue = AsyncMock()
    machine = _uploading()
    machine.transition_to(JobStatus.COMPLETED)
    error = guard.OutputSavedWriteFailed(ErrorCode.OUTPUT_SAVED_RECORD_WRITE_FAILED, job_id="job-1", output=OUTPUT,
                                         what="image frame f1", cause=RuntimeError("down"))
    result = await guard.settle_error(queue, _job_doc(), error, machine)
    assert queue.update_job.await_args.kwargs == {
        "post_completion_error_code": "output_saved_record_write_failed",
        "post_completion_error_message": RECORD_MESSAGE, "post_completion_error_detail": error.detail,
        "record_write_failed": "image frame f1"}
    assert result["record_write_failed"] == "image frame f1"
    assert ("ERROR", 'S1_SAVED_OUTPUT job=job-1 output={"image_url": "https://cdn/out.png", "s3_file_name": "out.png"}'
            ) in [(r.levelname, r.getMessage()) for r in caplog.records]


@pytest.mark.asyncio
async def test_a_job_write_failure_on_a_terminal_job_is_not_called_a_record_failure(monkeypatch):
    guard = _guard(monkeypatch, [])
    from app.core.errors import ErrorCode

    queue = AsyncMock()
    machine = JobStateMachine("job-1", JobStatus.CANCELLED)
    error = guard.OutputSavedWriteFailed(ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED, job_id="job-1", output=OUTPUT,
                                         what="w", cause=RuntimeError("down"))
    result = await guard.settle_error(queue, _job_doc(), error, machine)
    assert "record_write_failed" not in queue.update_job.await_args.kwargs
    assert result["status"] == "cancelled" and queue.move_to_dlq.await_count == 0


@pytest.mark.asyncio
async def test_a_mark_that_cannot_be_written_is_tried_three_times_and_never_raises(monkeypatch):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    queue = AsyncMock()
    queue.update_job.side_effect = RuntimeError("down")
    machine = _uploading()
    machine.transition_to(JobStatus.COMPLETED)
    result = await guard.settle_error(queue, _job_doc(), VideoJobError.internal("late"), machine)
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
    await guard.settle_error(queue, _job_doc("job-9"), VideoJobError.internal("late"), machine)
    records = [(r.levelname, r.getMessage()) for r in caplog.records]
    assert records[0] == ("ERROR", "[job-9] error after the job was completed (kept completed, no retry): "
                                   "internal_error - late")
    assert records[1] == ("WARNING", "[job-9] writing the post-completion mark failed (try 1/3, RuntimeError: down); "
                                     "trying again in 0.5s")
    assert records[2][1].startswith("[job-9] writing the post-completion mark failed (try 2/3")
    assert records[3] == ("ERROR", "[job-9] the post-completion mark could not be written either")
    assert len(records) == 4


# --- settle_error: the job's COMPLETED write never landed (S1R-M-1, S1R-M-2) --------------------------------------


class Store:
    """A job queue and a record whose writes fail as told; every call is recorded in order."""

    def __init__(self, fail: dict[str, int] | None = None):
        self.fail = dict(fail or {})
        self.calls: list[tuple] = []

    def _hit(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        left = self.fail.get(name, 0)
        if left:
            self.fail[name] = left - 1 if left > 0 else left
            raise RuntimeError(f"{name} down")

    async def update_job_status(self, job_id, status, **kwargs):
        self._hit(f"status:{status.value}", job_id, **kwargs)

    async def move_to_dlq(self, job_id, code, message, history):
        self._hit("dlq", job_id, code, message, history)

    async def update_job(self, job_id, **kwargs):
        self._hit("update_job", job_id, **kwargs)

    async def record_completed(self, **kwargs):
        self._hit("record:completed", **kwargs)

    async def record_failed(self, **kwargs):
        self._hit("record:failed", **kwargs)

    def tries(self, name):
        return sum(1 for c in self.calls if c[0] == name)


def _saved_error(guard, store, *, record=True, record_failed=True):
    from app.core.errors import ErrorCode

    return guard.OutputSavedWriteFailed(
        ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED, job_id="job-1", output=OUTPUT, what="the job's completed status",
        cause=RuntimeError("down"),
        record=partial(store.record_completed, imageRef="https://cdn/out.png") if record else None,
        record_failed=partial(store.record_failed, imageRef="https://cdn/out.png") if record_failed else None,
        record_what="image frame f1")


@pytest.mark.asyncio
async def test_a_saved_output_job_is_failed_dlqed_and_its_record_shows_the_result(monkeypatch, caplog):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    caplog.set_level("ERROR", logger=guard.__name__)
    store = Store()
    machine = _uploading()
    error = _saved_error(guard, store)

    result = await guard.settle_error(store, _job_doc(), error, machine)

    assert machine.status is JobStatus.FAILED
    assert [c[0] for c in store.calls] == ["status:failed", "dlq", "record:completed"]
    assert store.calls[0][2] == {"error_code": "output_saved_job_write_failed", "error_message": JOB_MESSAGE,
                                 "error_detail": error.detail, "error_retryable": False, "saved_output": OUTPUT}
    assert store.calls[1][1][:3] == ("job-1", "output_saved_job_write_failed", error.detail)
    assert store.calls[1][1][3][0]["error_code"] == "output_saved_job_write_failed"
    assert store.calls[2][2] == {"imageRef": "https://cdn/out.png"}
    assert result == {"job_id": "job-1", "status": "failed", "error_code": "output_saved_job_write_failed",
                      "error_message": JOB_MESSAGE, "moved_to_dlq": True, "record_restored": True}
    assert sleeps == []
    assert caplog.records[0].getMessage() == (
        'S1_SAVED_OUTPUT job=job-1 output={"image_url": "https://cdn/out.png", "s3_file_name": "out.png"}')


@pytest.mark.asyncio
async def test_the_saved_output_is_logged_before_any_write(monkeypatch, caplog):
    guard = _guard(monkeypatch, [])
    caplog.set_level("ERROR", logger=guard.__name__)
    store = Store()
    seen = []
    original = store.update_job_status

    async def first_write(*args, **kwargs):
        seen.append([r.getMessage() for r in caplog.records])
        await original(*args, **kwargs)

    store.update_job_status = first_write
    await guard.settle_error(store, _job_doc(), _saved_error(guard, store), _uploading())
    assert any(m.startswith("S1_SAVED_OUTPUT job=job-1 ") for m in seen[0])


@pytest.mark.asyncio
async def test_an_outage_past_the_completed_retries_still_records_the_failure(monkeypatch):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    store = Store({"status:failed": 2, "dlq": 2})
    result = await guard.settle_error(store, _job_doc(), _saved_error(guard, store), _uploading())
    assert store.tries("status:failed") == 3 and store.tries("dlq") == 3 and store.tries("record:completed") == 1
    assert sleeps == [0.5, 1.5, 0.5, 1.5]
    assert result["moved_to_dlq"] is True and result["record_restored"] is True


@pytest.mark.asyncio
async def test_a_record_that_cannot_show_the_result_is_failed_with_its_address(monkeypatch):
    guard = _guard(monkeypatch, [])
    store = Store({"record:completed": -1})
    result = await guard.settle_error(store, _job_doc(), _saved_error(guard, store), _uploading())
    assert store.tries("record:completed") == 3 and store.tries("record:failed") == 1
    assert store.calls[-1][2] == {"imageRef": "https://cdn/out.png", "error": JOB_MESSAGE}
    assert result["record_restored"] is False


@pytest.mark.asyncio
async def test_a_job_with_no_record_writes_only_the_job_and_the_dlq(monkeypatch):
    guard = _guard(monkeypatch, [])
    store = Store()
    result = await guard.settle_error(store, _job_doc(), _saved_error(guard, store, record=False, record_failed=False),
                                      _uploading())
    assert [c[0] for c in store.calls] == ["status:failed", "dlq"] and result["record_restored"] is False


@pytest.mark.asyncio
async def test_a_record_with_no_failed_form_is_left_when_it_cannot_be_restored(monkeypatch):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    store = Store({"record:completed": -1})
    result = await guard.settle_error(store, _job_doc(), _saved_error(guard, store, record_failed=False), _uploading())
    assert store.tries("record:completed") == 3 and store.tries("record:failed") == 0
    assert result["record_restored"] is False and sleeps == [0.5, 1.5]  # nothing else is tried


@pytest.mark.asyncio
async def test_a_total_outage_never_raises(monkeypatch, caplog):
    sleeps: list = []
    guard = _guard(monkeypatch, sleeps)
    caplog.set_level("ERROR", logger=guard.__name__)
    store = Store({"status:failed": -1, "dlq": -1, "record:completed": -1, "record:failed": -1})
    machine = _uploading()
    result = await guard.settle_error(store, _job_doc(), _saved_error(guard, store), machine)
    assert result == {"job_id": "job-1", "status": "failed", "error_code": "output_saved_job_write_failed",
                      "error_message": JOB_MESSAGE, "moved_to_dlq": False, "record_restored": False}
    assert [store.tries(n) for n in ("status:failed", "dlq", "record:completed", "record:failed")] == [3, 3, 3, 3]
    assert machine.status is JobStatus.FAILED
    messages = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert messages[0].startswith("S1_SAVED_OUTPUT job=job-1 ")
    assert "[job-1] the job's failed status could not be written" in messages
    assert "[job-1] the DLQ entry could not be written" in messages
    assert "[job-1] image frame f1 could not be written" in messages
    assert "[job-1] image frame f1 (failed) could not be written" in messages


# --- the terminal health metric (S1R-L-2) ------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [0, 1])
async def test_the_terminal_metric_is_emitted_only_for_a_write_that_lands(monkeypatch, fails):
    from app.services.firestore import JobQueueService

    service = JobQueueService.__new__(JobQueueService)
    service.update_job = AsyncMock(side_effect=[RuntimeError("down")] * fails + [None])
    emitted = []
    monkeypatch.setattr(service, "_emit_terminal_health_metrics", lambda status, code: emitted.append(status))
    if fails:
        with pytest.raises(RuntimeError):
            await service.update_job_status("job-1", JobStatus.COMPLETED)
    await service.update_job_status("job-1", JobStatus.COMPLETED)
    assert emitted == [JobStatus.COMPLETED]


@pytest.mark.asyncio
async def test_the_saved_output_line_keeps_non_ascii_text_readable(monkeypatch, caplog):
    guard = _guard(monkeypatch, [])
    caplog.set_level("ERROR", logger=guard.__name__)
    from app.core.errors import ErrorCode

    error = guard.OutputSavedWriteFailed(ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED, job_id="job-1",
                                         output={"saved_on": "프로젝트 문서"}, what="w", cause=RuntimeError("down"))
    await guard.settle_error(Store(), _job_doc(), error, _uploading())
    assert caplog.records[0].getMessage() == 'S1_SAVED_OUTPUT job=job-1 output={"saved_on": "프로젝트 문서"}'


@pytest.mark.asyncio
async def test_a_status_that_is_not_terminal_emits_no_terminal_metric(monkeypatch):
    from app.services.firestore import JobQueueService

    service = JobQueueService.__new__(JobQueueService)
    service.update_job = AsyncMock()
    emitted = []
    monkeypatch.setattr(service, "_emit_terminal_health_metrics", lambda status, code: emitted.append(status))
    await service.update_job_status("job-1", JobStatus.GENERATING, progress=0.3)
    assert emitted == [] and service.update_job.await_count == 1
