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
   COMPLETED, so ``_handle_error`` can record the job FAILED, with the saved output's address in ``saved_output``, move
   it to the DLQ, and never queue a retry (a retry runs the whole handler again, provider call included).
2. ``write_record``: the domain-record write after the job's COMPLETED write (frame, angle, prop, clip, ID-converter
   step) gets the same bounded retry. If every try fails, ``OutputSavedWriteFailed`` (code
   ``output_saved_record_write_failed``) is raised; the job is COMPLETED in memory and in Firestore by then.
3. ``settle_after_terminal``: the first step of every such ``_handle_error``. When the in-memory state is terminal it
   does not transition, retry or move to the DLQ; it writes a post-completion mark on the job (the status is left as it
   is, because the stored job is complete) and returns the handler's result. It never raises.

On the success path nothing changes: each write is called once, with the same arguments, in the same order.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.errors import ErrorCode, VideoJobError
from app.core.state_machine import JobStateMachine
from app.models.job import JobStatus

logger = logging.getLogger(__name__)

# Three tries, 0.5 s then 1.5 s apart: a short Firestore blip is ridden out, a real outage ends in a recorded failure
# about two seconds later. Tests replace ``_sleep``; nothing here reads a clock.
WRITE_ATTEMPTS = 3
WRITE_RETRY_DELAYS: tuple[float, ...] = (0.5, 1.5)
_sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep

JOB_STATUS = "the job's completed status"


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
    result's addresses, so a recovery (or a person) can re-write the job or the record from it.
    """

    def __init__(self, code: ErrorCode, *, job_id: str, output: dict[str, Any], what: str, cause: BaseException):
        self.job_id = job_id
        self.output = dict(output)
        self.what = what
        self.cause = cause
        message = (
            f"The result was made and saved ({_describe(self.output)}), but saving {what} failed after "
            f"{WRITE_ATTEMPTS} tries ({type(cause).__name__}: {cause}). It was not made again."
        )
        super().__init__(code, message)


async def write_with_retry(write: Callable[[], Awaitable[Any]], *, job_id: str, what: str) -> Any:
    """Await ``write()`` up to ``WRITE_ATTEMPTS`` times; the last failure is raised as it is."""
    for attempt in range(1, WRITE_ATTEMPTS):
        try:
            return await write()
        except Exception as exc:
            delay = WRITE_RETRY_DELAYS[attempt - 1]
            logger.warning(
                "[%s] writing %s failed (try %d/%d, %s: %s); trying again in %.1fs",
                job_id, what, attempt, WRITE_ATTEMPTS, type(exc).__name__, exc, delay,
            )
            await _sleep(delay)
    return await write()  # the last try: its failure is the caller's


async def complete_job(
    job_id: str,
    state_machine: JobStateMachine,
    write: Callable[[], Awaitable[Any]],
    *,
    output: dict[str, Any],
) -> None:
    """Write the job's COMPLETED status (bounded retry), then mark it COMPLETED in memory.

    An invalid transition still raises ``InvalidStateTransition`` before any write, as ``transition_to`` did.
    """
    if not state_machine.can_transition_to(JobStatus.COMPLETED):
        state_machine.transition_to(JobStatus.COMPLETED)  # raises InvalidStateTransition, before any write
    try:
        await write_with_retry(write, job_id=job_id, what=JOB_STATUS)
    except Exception as exc:
        raise OutputSavedWriteFailed(
            ErrorCode.OUTPUT_SAVED_JOB_WRITE_FAILED, job_id=job_id, output=output, what=JOB_STATUS, cause=exc,
        ) from exc
    state_machine.transition_to(JobStatus.COMPLETED)


async def write_record(
    job_id: str,
    write: Callable[[], Awaitable[Any]],
    *,
    output: dict[str, Any],
    what: str,
) -> None:
    """Write the domain record after the job's COMPLETED write (bounded retry)."""
    try:
        await write_with_retry(write, job_id=job_id, what=what)
    except Exception as exc:
        raise OutputSavedWriteFailed(
            ErrorCode.OUTPUT_SAVED_RECORD_WRITE_FAILED, job_id=job_id, output=output, what=what, cause=exc,
        ) from exc


def saved_output_fields(error: VideoJobError) -> dict[str, Any]:
    """Extra fields for the FAILED write: the saved output's addresses when the error carries them, else nothing."""
    if isinstance(error, OutputSavedWriteFailed):
        return {"saved_output": error.output}
    return {}


async def settle_after_terminal(
    job_queue_service: Any,
    job_id: str,
    error: VideoJobError,
    state_machine: JobStateMachine,
) -> dict | None:
    """``None`` when the in-memory state is not terminal (``_handle_error`` goes on as before).

    Otherwise the error came after the job's terminal write had landed: the stored job keeps its status, gets a
    post-completion mark, and the handler's result is returned. Never raises, never retries, never moves to the DLQ.
    """
    if not state_machine.is_terminal:
        return None
    status = state_machine.status.value
    fields: dict[str, Any] = {
        "post_completion_error_code": error.code.value,
        "post_completion_error_message": error.message,
    }
    if isinstance(error, OutputSavedWriteFailed) and error.code is ErrorCode.OUTPUT_SAVED_RECORD_WRITE_FAILED:
        fields["record_write_failed"] = error.what
    logger.error(
        "[%s] error after the job was %s (kept %s, no retry): %s - %s",
        job_id, status, status, error.code.value, error.message,
    )
    try:
        await write_with_retry(
            lambda: job_queue_service.update_job(job_id, **fields), job_id=job_id, what="the post-completion mark",
        )
    except Exception:
        logger.exception("[%s] the post-completion mark could not be written either", job_id)
    return {"job_id": job_id, "status": status, **fields}
