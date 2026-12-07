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
5. The paid-output marker (CD-102): a handler whose ``_handle_error`` requeues (a retry runs the whole handler again,
   provider call included) calls ``mark_paid_output`` right after the paid provider output exists in the run. From then
   on ``settle_error`` settles every error itself (``fail_after_paid``: FAILED, not retryable, with the saved output; a
   DLQ entry; the record's failed form), so no step after the paid call can pay for it again, except a genuine
   provider failure after a paid submit (``provider_failure``), which is retried as before. Before the marker,
   ``_handle_error`` runs exactly as before. ``skippable_write`` (a progress or status write), ``cancel_check`` (a
   cancellation read) and ``upload_with_retry`` (the upload of the paid output) let such a run finish instead of
   failing: they behave as before until the marker is set. ``resumable_failure`` (CD-102 R-2): a handler that resumes
   from what it saved (the ID converter batch) tags a save of its paid output that never landed; while the job has
   retries left it is requeued as before (the resume pays only for the unsaved part again), then it fails as above.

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
from weakref import WeakKeyDictionary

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
# CD-102 fix pass (CDR Low-4): what a failed job's saved_output field keeps of its paid output. Addresses, ids and
# counts are kept whole; a list keeps its first SAVED_LIST_CAP items and its count; an output still over
# SAVED_CHARS_CAP characters keeps only its scalars and the count of each list, far under Firestore's 1 MiB. The
# S1_SAVED_OUTPUT log line always carries the whole output: it is the recovery copy (spot-check FP-Medium-1).
SAVED_LIST_CAP = 50
SAVED_CHARS_CAP = 100_000
SAVED_OUTPUT_MARKER = "S1_SAVED_OUTPUT"

# The words a page shows. No address, no exception text: those are in the *_detail fields and ``saved_output``.
JOB_MESSAGE = "The result was made and saved, but its status could not be updated. It has not been made again."
RECORD_MESSAGE = ("The result was made and saved, but this item could not be updated to show it. "
                  "It has not been made again.")
LATE_MESSAGE = "The result was saved, but a step after it did not finish. The result is kept."
PAID_MESSAGE = "The result was made, but a step after it did not finish. It has not been made again."

Write = Callable[[], Awaitable[Any]]


def _capped(output: dict[str, Any]) -> dict[str, Any]:
    """The output a failed job keeps: long lists cut to ``SAVED_LIST_CAP`` items with their count, and an output still
    over ``SAVED_CHARS_CAP`` characters reduced to its scalars and the count of each list or map."""
    capped: dict[str, Any] = {}
    for key, value in output.items():
        if isinstance(value, (list, tuple)) and len(value) > SAVED_LIST_CAP:
            capped[key] = list(value[:SAVED_LIST_CAP])
            capped[f"{key}_count"] = len(value)
        else:
            capped[key] = value
    if len(json.dumps(capped, ensure_ascii=False, default=str)) <= SAVED_CHARS_CAP:
        return capped
    return {key: f"{len(value)} item(s), not kept: too large" if isinstance(value, (list, tuple, dict)) else value
            for key, value in capped.items()}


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


async def upload_with_retry(upload: Write, *, job_id: str, what: str) -> Any:
    """CD-102: upload the paid output with the same bounded retry; the last failure is raised as it is."""
    return await _with_retry(upload, job_id=job_id, what=what, verb="uploading")


# CD-102: the paid output of a run, per state machine (one per run; gone with it).
_paid: WeakKeyDictionary[JobStateMachine, dict[str, Any]] = WeakKeyDictionary()
# CD-102 spot-check (FP-Medium-2): the writes skippable_write left out in a run, by their ``what``.
_left_out: WeakKeyDictionary[JobStateMachine, set[str]] = WeakKeyDictionary()


def mark_paid_output(state_machine: JobStateMachine, **output: Any) -> None:
    """CD-102: the paid provider output of this run exists (and passed the handler's own check of the answer).

    ``output`` is what refers to it (a provider id, a size, later the S3 address); a later call adds to it.
    """
    _paid.setdefault(state_machine, {}).update(output)


def paid_output(state_machine: JobStateMachine) -> dict[str, Any] | None:
    """The run's paid output, or ``None`` before it exists."""
    return _paid.get(state_machine)


def clear_paid_output(state_machine: JobStateMachine) -> None:
    """CD-102, for a handler that resumes (the ID converter batch): the paid output is saved where a retry reads it
    back, so a retry no longer pays for it again."""
    _paid.pop(state_machine, None)


def provider_failure(error: VideoJobError) -> VideoJobError:
    """CD-102: a genuine provider failure after a paid submit (a failed poll, a render the provider reports failed or
    timed out). ``settle_error`` lets it be retried as before."""
    error.provider_failure = True
    return error


def resumable_failure(error: VideoJobError) -> VideoJobError:
    """CD-102 R-2: a save of the paid output that never landed, in a handler that resumes from what it saved. While the
    job has retries left, ``settle_error`` leaves it to the requeue (the resume pays only for the unsaved part again);
    once they are spent, the job fails with its saved output."""
    error.resumable = True
    return error


def _may_resume(job: Any, error: VideoJobError) -> bool:
    if not (getattr(error, "resumable", False) and error.retryable):
        return False
    retry_state = RetryState(max_retries=job.max_retries, retry_count=job.retry_count)
    retry_state.record_failure(error.code.value, error.message)  # as _handle_error counts this failure
    return retry_state.can_retry()


async def skippable_write(state_machine: JobStateMachine, write: Write, *, job_id: str, what: str) -> None:
    """CD-102: a progress or status write (never COMPLETED). Before the paid output: one call, its failure raised as
    before. After it: the bounded retry, and a write that never lands is left out (COMPLETED follows)."""
    if state_machine not in _paid:
        await write()
        return
    try:
        await write_with_retry(write, job_id=job_id, what=what)
    except Exception:
        logger.warning("[%s] %s could not be written after the paid output; left out, going on", job_id, what,
                       exc_info=True)
        _left_out.setdefault(state_machine, set()).add(what)


def resend_if_left_out(state_machine: JobStateMachine, what: str, *keys: str) -> dict[str, Any]:
    """CD-102 spot-check (FP-Medium-2): the paid output's ``keys`` (a provider's job id), to be written again with a
    later status write while the write ``what`` that carried them was left out; ``{}`` otherwise."""
    if what not in _left_out.get(state_machine, ()):
        return {}
    paid = _paid.get(state_machine, {})
    return {key: paid[key] for key in keys if key in paid}


async def cancel_check(
    state_machine: JobStateMachine, check: Write, *, job_id: str, cancelled: type[BaseException],
) -> None:
    """CD-102: a cancellation read. Before the paid output: as before. After it, a failed read is not a cancellation
    (as CD-101 CDR-High-1); a real cancellation still raises ``cancelled``."""
    try:
        await check()
    except cancelled:
        raise
    except Exception:
        if state_machine not in _paid:
            raise
        logger.warning("[%s] cancellation check failed after the paid output; not a cancellation, going on", job_id,
                       exc_info=True)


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
    *,
    record_failed: Callable[..., Awaitable[Any]] | None = None,
    record_fields: dict[str, str] | None = None,
) -> dict | None:
    """The first step of a handler's ``_handle_error``; never raises.

    A terminal job gets a post-completion mark; a job whose COMPLETED write never landed is failed with its saved
    output (``_fail_with_saved_output``); a run with a paid output is failed, not retried (CD-102,
    ``_fail_with_paid_output``; ``record_failed`` is the record's failed form, called with ``error=`` and, mapped by
    ``record_fields`` (the output's key -> the record's field), the saved address with ``jobId``), unless the error
    is a tagged provider failure or a resumable one with retries left; any other error returns ``None`` and
    ``_handle_error`` goes on as before.
    """
    saved = isinstance(error, OutputSavedWriteFailed)
    if state_machine.is_terminal:
        return await _mark_after_terminal(job_queue_service, job.id, error, state_machine)
    if saved and error.code is ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED:
        return await _fail_with_saved_output(job_queue_service, job, error, state_machine)
    paid = _paid.get(state_machine)
    if paid is not None and not getattr(error, "provider_failure", False) and not _may_resume(job, error):
        return await _fail_with_paid_output(job_queue_service, job, error, state_machine, paid, record_failed,
                                            record_fields)
    return None


async def requeue_or_fail(
    job_queue_service: Any, job: Any, error: VideoJobError, state_machine: JobStateMachine, write: Write,
    queue: Write,
) -> dict | None:
    """CD-102 fix pass (CDR Medium-2): ``_handle_error``'s requeue: ``write`` (PENDING), then ``queue`` (the retry).

    Without a paid output: each called once, a failure raised, as before. With one (a resumable failure, R-2): the
    PENDING write gets the bounded retry, the retry is queued once (spot-check FP-Low-1: never two resumes); if either
    never lands, the job fails with its saved output (``_fail_with_paid_output``), never raises. ``None`` when queued.
    """
    paid = _paid.get(state_machine)
    if paid is None:
        await write()
        await queue()
        return None
    try:
        await write_with_retry(write, job_id=job.id, what="the requeue")
    except Exception:
        logger.exception("[%s] the requeue could not be written; the job fails with its saved output", job.id)
        return await _fail_with_paid_output(job_queue_service, job, error, state_machine, paid, None, None)
    try:
        await queue()
    except Exception:
        logger.exception("[%s] the resume could not be queued; the job fails with its saved output", job.id)
        return await _fail_with_paid_output(job_queue_service, job, error, state_machine, paid, None, None)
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


async def _fail_with_paid_output(
    job_queue_service: Any,
    job: Any,
    error: VideoJobError,
    state_machine: JobStateMachine,
    output: dict[str, Any],
    record_failed: Callable[..., Awaitable[Any]] | None,
    record_fields: dict[str, str] | None,
) -> dict:
    """CD-102: an error after the run's paid output: FAILED, not retryable, with it (``fail_after_paid``), a DLQ entry,
    the record's failed form with the saved address (as S-1's). A verdict that is never retried (``style_drift``,
    ...) keeps its own words."""
    message = PAID_MESSAGE if error.retryable else error.message
    result = await fail_after_paid(job_queue_service, job.id, error, output=output, state_machine=state_machine,
                                   message=message)
    code, detail = result["error_code"], _paid_detail(error, _capped(output))
    retry_state = RetryState(max_retries=job.max_retries, retry_count=job.retry_count)
    retry_state.record_failure(code, detail)
    moved = await _try_write(
        lambda: job_queue_service.move_to_dlq(job.id, code, detail, retry_state.failure_history),
        job_id=job.id, what="the DLQ entry",
    )
    if record_failed is not None:
        address = {field: output[key] for key, field in (record_fields or {}).items() if output.get(key)}
        if address:
            address["jobId"] = job.id
        await _try_write(lambda: record_failed(error=message, **address), job_id=job.id,
                         what="the record's failed status")
    return {**result, "moved_to_dlq": moved}


def _paid_detail(error: BaseException, output: dict[str, Any] | None) -> str:
    return (f"a step after the paid call failed ({type(error).__name__}: {error}); "
            f"saved output: {_describe(output or {})}")


async def fail_after_paid(
    job_queue_service: Any,
    job_id: str,
    error: BaseException,
    *,
    output: dict[str, Any] | None = None,
    state_machine: JobStateMachine | None = None,
    message: str | None = None,
    **fields: Any,
) -> dict:
    """CD-101: a failure after the paid call, in a handler whose own loop would run the provider again. Never raises.

    The job is FAILED, not retryable, with ``saved_output`` when there is one; the FAILED write gets the bounded retry.
    ``fields`` are written with it (a handler's own ``progress=0.0``). No retry is queued and no DLQ entry is written.
    ``message`` replaces the plain ``PAID_MESSAGE`` (CD-102: a verdict's own words).
    """
    if isinstance(error, OutputSavedWriteFailed):
        code, message, detail, output = error.code.value, error.message, error.detail, error.output
    else:
        code = (error if isinstance(error, VideoJobError) else classify_exception(error)).code.value
        message = message or PAID_MESSAGE
        detail = _paid_detail(error, _capped(output or {}))
    if output:
        _log_saved_output(job_id, output)  # whole: the recovery copy (spot-check FP-Medium-1)
    logger.error("[%s] failed after the paid call, not retried: %s - %s", job_id, code, detail)
    if state_machine is not None and state_machine.can_transition_to(JobStatus.FAILED):
        state_machine.transition_to(JobStatus.FAILED)
    saved = {"saved_output": _capped(output)} if output else {}
    landed = await _try_write(
        lambda: job_queue_service.update_job_status(
            job_id, JobStatus.FAILED, error_code=code, error_message=message, error_detail=detail,
            error_retryable=False, **saved, **fields,
        ),
        job_id=job_id, what="the job's failed status",
    )
    return {"job_id": job_id, "status": "failed", "error_code": code, "error_message": message,
            "failed_status_written": landed}
