"""S-1 (CD-88, 2026-12-07): a failed Firestore write after a paid generation never loses the result, never leaves the
job stuck without a record, and never makes the provider run again.

Before this module, a handler moved its in-memory state machine to COMPLETED *before* writing COMPLETED to Firestore.
When that write (or the domain-record write after it) raised, the handler's ``_handle_error`` started with
``transition_to(FAILED)``, which raises ``InvalidStateTransition`` from COMPLETED, so nothing was written: the job stayed
``uploading``, its record stayed ``generating``, no failure, retry or DLQ entry was recorded (review PV1-D1, S-1).

The rules, used by every ``JobStateMachine`` handler that has a retry/DLQ ``_handle_error``:

1. ``complete_job``: the job's COMPLETED write is tried up to ``WRITE_ATTEMPTS`` times (``WRITE_RETRY_DELAYS`` apart).
   The in-memory state becomes COMPLETED only after the write lands. If every try fails, ``OutputSavedWriteFailed``
   (code ``output_saved_job_write_failed``, not retryable) is raised while the in-memory state is still the one before
   COMPLETED. It carries the saved output and, for a handler with a record, the record's write as on success and its
   failed form.
2. ``write_record``: the domain-record write after the job's COMPLETED write (frame, angle, prop, clip, ID-converter
   step) gets the same bounded retry. If every try fails, ``OutputSavedWriteFailed`` (code
   ``output_saved_record_write_failed``) is raised; the job is COMPLETED in memory and in Firestore by then.
3. ``settle_error``: the first step of every such ``_handle_error``; it never raises.
   - The in-memory state is terminal (the job's terminal write landed): it writes a post-completion mark on the job,
     leaves its status, and returns. No transition, retry or DLQ.
   - The job's COMPLETED write never landed (review S1R-M-1, S1R-M-2): it logs the saved output once
     (``S1_SAVED_OUTPUT job=<id> output=<json>``, before any write, so the result can be found even if every write
     fails), moves the job to FAILED with ``saved_output`` and the DLQ, each write with the same bounded retry, then
     writes the record as on success so the page shows the result; only if that cannot land, the record's failed form
     with the saved address. No retry is queued: a retry runs the whole handler again, provider call included.
   - Any other error: ``None``; ``_handle_error`` goes on as before.
4. ``fail_after_paid`` (CD-101): for a handler whose own retry loop wraps the paid call, any failure after the paid
   output exists (other than the provider's own steps) ends the loop here: the saved output is logged
   (``S1_SAVED_OUTPUT``), the job is FAILED, not retryable, with the saved output, the FAILED write retried; it never
   raises and never queues a retry. An ``OutputSavedWriteFailed`` keeps its code, message, detail and output.

The words a page shows (``error_message``, ``post_completion_error_message``, a record's ``error``) are plain; the
addresses and the exception are in ``error_detail`` / ``post_completion_error_detail`` and ``saved_output`` (S1R-L-3).

On the success path nothing changes: each write is called once, with the same arguments, in the same order.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.errors import ErrorCode, VideoJobError, classify_exception
from app.core.retry import RetryState
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus

logger = logging.getLogger(__name__)

# Three tries, 0.5 s then 1.5 s apart: a short Firestore blip is ridden out, a real outage ends in a recorded failure
# about two seconds later. Tests replace ``_sleep``; nothing here reads a clock.
WRITE_ATTEMPTS = 3
WRITE_RETRY_DELAYS: tuple[float, ...] = (0.5, 1.5)
_sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep

JOB_STATUS = "the job's completed status"
SAVED_OUTPUT_MARKER = "S1_SAVED_OUTPUT"

# The words a page shows. No address, no exception text: those are in the *_detail fields and ``saved_output``.
JOB_MESSAGE = "The result was made and saved, but its status could not be updated. It has not been made again."
RECORD_MESSAGE = ("The result was made and saved, but this item could not be updated to show it. "
                  "It has not been made again.")
LATE_MESSAGE = "The result was saved, but a step after it did not finish. The result is kept."
PAID_MESSAGE = "The result was made, but a step after it did not finish. It has not been made again."

Write = Callable[[], Awaitable[Any]]


def _describe(output: dict[str, Any]) -> str:
    """The saved output in a few words: a list is counted, anything else is shown as it is; empty values are left out."""
    parts = []
    for key, value in output.items():
        if value is None or value == "" or value == [] or value == {}:
            continue
        parts.append(f"{key}: {len(value)} item(s)" if isinstance(value, (list, tuple)) else f"{key}: {value}")
    return "; ".join(parts) or "no address recorded"


class OutputSavedWriteFailed(VideoJobError):
    """The result exists (in S3 or on its record), but a Firestore write about it failed after every try.

    Not retryable: a retry would run the provider again for a result that is already saved. ``output`` holds the
    result's addresses, so a recovery (or a person) can re-write the job or the record from it. ``message`` is the
    plain sentence a page shows; ``detail`` says what failed, how, and where the output is.
    """

    def __init__(
        self,
        code: ErrorCode,
        *,
        job_id: str,
        output: dict[str, Any],
        what: str,
        cause: BaseException,
        record: Write | None = None,
        record_failed: Callable[..., Awaitable[Any]] | None = None,
        record_what: str | None = None,
    ):
        self.job_id = job_id
        self.output = dict(output)
        self.what = what
        self.cause = cause
        self.record = record
        self.record_failed = record_failed
        self.record_what = record_what
        self.detail = (
            f"saving {what} failed after {WRITE_ATTEMPTS} tries ({type(cause).__name__}: {cause}); "
            f"saved output: {_describe(self.output)}"
        )
        job_write = code is ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED
        super().__init__(code, JOB_MESSAGE if job_write else RECORD_MESSAGE)


async def _with_retry(call: Write, *, job_id: str, what: str, verb: str) -> Any:
    """Await ``call()`` up to ``WRITE_ATTEMPTS`` times; the last failure is raised as it is."""
    for attempt in range(1, WRITE_ATTEMPTS):
        try:
            return await call()
        except Exception as exc:
            delay = WRITE_RETRY_DELAYS[attempt - 1]
            logger.warning(
                "[%s] %s %s failed (try %d/%d, %s: %s); trying again in %.1fs",
                job_id, verb, what, attempt, WRITE_ATTEMPTS, type(exc).__name__, exc, delay,
            )
            await _sleep(delay)
    return await call()  # the last try: its failure is the caller's


async def write_with_retry(write: Write, *, job_id: str, what: str) -> Any:
    """Await ``write()`` up to ``WRITE_ATTEMPTS`` times; the last failure is raised as it is."""
    return await _with_retry(write, job_id=job_id, what=what, verb="writing")


async def fetch_with_retry(fetch: Write, *, job_id: str, what: str) -> Any:
    """CD-101 fix pass (CDR-Medium-1): download a finished, paid result with the same bounded retry, so a failed
    download is never answered by running the provider again. The last failure is raised as it is."""
    return await _with_retry(fetch, job_id=job_id, what=what, verb="fetching")


async def _try_write(write: Write, *, job_id: str, what: str) -> bool:
    """``write_with_retry`` that never raises: ``True`` when the write landed."""
    try:
        await write_with_retry(write, job_id=job_id, what=what)
    except Exception:
        logger.exception("[%s] %s could not be written", job_id, what)
        return False
    return True


async def complete_job(
    job_id: str,
    state_machine: JobStateMachine,
    write: Write,
    *,
    output: dict[str, Any],
    record: Write | None = None,
    record_failed: Callable[..., Awaitable[Any]] | None = None,
    record_what: str | None = None,
) -> None:
    """Write the job's COMPLETED status (bounded retry), then mark it COMPLETED in memory.

    An invalid transition still raises ``InvalidStateTransition`` before any write, as ``transition_to`` did.
    ``record`` (the record's write as on success) and ``record_failed`` (its failed form, called with ``error=``) are
    carried by the error, for ``settle_error``; they are not called here.
    """
    if not state_machine.can_transition_to(JobStatus.COMPLETED):
        state_machine.transition_to(JobStatus.COMPLETED)  # raises InvalidStateTransition, before any write
    try:
        await write_with_retry(write, job_id=job_id, what=JOB_STATUS)
    except Exception as exc:
        raise OutputSavedWriteFailed(
            ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED, job_id=job_id, output=output, what=JOB_STATUS, cause=exc,
            record=record, record_failed=record_failed, record_what=record_what,
        ) from exc
    state_machine.transition_to(JobStatus.COMPLETED)


async def write_record(job_id: str, write: Write, *, output: dict[str, Any], what: str) -> None:
    """Write the domain record after the job's COMPLETED write (bounded retry)."""
    try:
        await write_with_retry(write, job_id=job_id, what=what)
    except Exception as exc:
        raise OutputSavedWriteFailed(
            ErrorCode.OUTPUT_SAVED_RECORD_WRITE_FAILED, job_id=job_id, output=output, what=what, cause=exc,
        ) from exc


def _log_saved_output(job_id: str, output: dict[str, Any]) -> None:
    """One greppable line with the saved output, so it can be recovered from the log even if no write lands."""
    logger.error(
        "%s job=%s output=%s", SAVED_OUTPUT_MARKER, job_id,
        json.dumps(output, sort_keys=True, ensure_ascii=False, default=str),
    )


async def settle_error(
    job_queue_service: Any,
    job: Any,
    error: VideoJobError,
    state_machine: JobStateMachine,
) -> dict | None:
    """The first step of a handler's ``_handle_error``; never raises.

    A terminal job gets a post-completion mark; a job whose COMPLETED write never landed is failed with its saved
    output (``_fail_with_saved_output``); any other error returns ``None`` and ``_handle_error`` goes on as before.
    """
    saved = isinstance(error, OutputSavedWriteFailed)
    if state_machine.is_terminal:
        return await _mark_after_terminal(job_queue_service, job.id, error, state_machine)
    if saved and error.code is ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED:
        return await _fail_with_saved_output(job_queue_service, job, error, state_machine)
    return None


async def _mark_after_terminal(
    job_queue_service: Any, job_id: str, error: VideoJobError, state_machine: JobStateMachine,
) -> dict:
    """The error came after the job's terminal write had landed: the stored job keeps its status and gets a mark."""
    status = state_machine.status.value
    saved = isinstance(error, OutputSavedWriteFailed)
    fields: dict[str, Any] = {
        "post_completion_error_code": error.code.value,
        "post_completion_error_message": error.message if saved else LATE_MESSAGE,
        "post_completion_error_detail": error.detail if saved else error.message,
    }
    if saved and error.code is ErrorCode.OUTPUT_SAVED_RECORD_WRITE_FAILED:
        fields["record_write_failed"] = error.what
    if saved:
        _log_saved_output(job_id, error.output)
    logger.error(
        "[%s] error after the job was %s (kept %s, no retry): %s - %s",
        job_id, status, status, error.code.value, fields["post_completion_error_detail"],
    )
    try:
        await write_with_retry(
            lambda: job_queue_service.update_job(job_id, **fields), job_id=job_id, what="the post-completion mark",
        )
    except Exception:
        logger.exception("[%s] the post-completion mark could not be written either", job_id)
    return {"job_id": job_id, "status": status, **fields}


async def _fail_with_saved_output(
    job_queue_service: Any, job: Any, error: OutputSavedWriteFailed, state_machine: JobStateMachine,
) -> dict:
    """The job's COMPLETED write never landed: fail it with its saved output, then let the record show the result."""
    _log_saved_output(job.id, error.output)
    code = error.code.value
    state_machine.transition_to(JobStatus.FAILED)
    retry_state = RetryState(max_retries=job.max_retries, retry_count=job.retry_count)
    retry_state.record_failure(code, error.detail)
    await _try_write(
        lambda: job_queue_service.update_job_status(
            job.id, JobStatus.FAILED, error_code=code, error_message=error.message, error_detail=error.detail,
            error_retryable=False, saved_output=error.output,
        ),
        job_id=job.id, what="the job's failed status",
    )
    moved = await _try_write(
        lambda: job_queue_service.move_to_dlq(job.id, code, error.detail, retry_state.failure_history),
        job_id=job.id, what="the DLQ entry",
    )
    restored = False
    if error.record is not None:
        restored = await _try_write(error.record, job_id=job.id, what=error.record_what)
        if not restored and error.record_failed is not None:
            await _try_write(
                lambda: error.record_failed(error=error.message), job_id=job.id, what=f"{error.record_what} (failed)",
            )
    return {"job_id": job.id, "status": "failed", "error_code": code, "error_message": error.message,
            "moved_to_dlq": moved, "record_restored": restored}


async def fail_after_paid(
    job_queue_service: Any,
    job_id: str,
    error: BaseException,
    *,
    output: dict[str, Any] | None = None,
    state_machine: JobStateMachine | None = None,
    **fields: Any,
) -> dict:
    """CD-101: a failure after the paid call, in a handler whose own loop would run the provider again. Never raises.

    The job is FAILED, not retryable, with ``saved_output`` when there is one; the FAILED write gets the bounded retry.
    ``fields`` are written with it (a handler's own ``progress=0.0``). No retry is queued and no DLQ entry is written.
    """
    if isinstance(error, OutputSavedWriteFailed):
        code, message, detail, output = error.code.value, error.message, error.detail, error.output
    else:
        code = (error if isinstance(error, VideoJobError) else classify_exception(error)).code.value
        message = PAID_MESSAGE
        detail = (f"a step after the paid call failed ({type(error).__name__}: {error}); "
                  f"saved output: {_describe(output or {})}")
    if output:
        _log_saved_output(job_id, output)
    logger.error("[%s] failed after the paid call, not retried: %s - %s", job_id, code, detail)
    if state_machine is not None and state_machine.can_transition_to(JobStatus.FAILED):
        state_machine.transition_to(JobStatus.FAILED)
    saved = {"saved_output": output} if output else {}
    landed = await _try_write(
        lambda: job_queue_service.update_job_status(
            job_id, JobStatus.FAILED, error_code=code, error_message=message, error_detail=detail,
            error_retryable=False, **saved, **fields,
        ),
        job_id=job_id, what="the job's failed status",
    )
    return {"job_id": job_id, "status": "failed", "error_code": code, "error_message": message,
            "failed_status_written": landed}
