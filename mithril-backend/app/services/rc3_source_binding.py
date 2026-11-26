"""Step 3 M1, unit U3: the binding writer. When a script run starts, bind it to the original text it was tagged from, once.

The owner's decisions it follows (``docs/audit/m1-identity-foundation/M1_U3_BINDING_WRITER_PLAN_2026-11-26.md``, approved
2026-11-26, with the four open questions answered):

- **Where and when.** The script worker calls ``bind_run`` right after it records the run's ``source.*`` and before any
  model call, only while ``rc3_source_binding_enabled`` is on (off by default, in no profile). It is the earliest moment
  the run holds everything a binding needs, and the closest to the submit, so a new upload is unlikely to have replaced a
  one-file story's original yet (condition C5 of D-1 (b)).
- **What.** U1's ``rc3_step3_text_context.bind``, unchanged, from server reads only: the run's own copy of its tagged text,
  the run document, the conversion job the story names (``batchJobId``), its chunks and tag reports, and the original **the
  conversion job itself names** (``source_key``, or ``chapter_sources`` in conversion order). Only a **finished** conversion
  is used: the job document of that ID, of this project, an ID-converter batch, completed. While the story names none, or a
  conversion that is not finished, nothing is decided and nothing is written. No other conversion or original is ever put
  in place of a missing one. ``bind`` recomputes every digest from that content, so a digest field a browser can write is
  never trusted alone.
- **Where it is kept.** ``projects/{p}/rc3Runs/{runId}/textBinding/v1``, created once (Firestore ``create``). An equal
  document already there is left as it is; a different one is kept and the conflict logged, never overwritten. The run
  document is never written here.
- **What is written.** Every verdict made from complete reads of a finished conversion, verified or refused
  (``NOT_SPAN_TAGGED``, ``REPAIR_MODE``, ``STORY_CHANGED``, ``ORIGINAL_DIGEST``, ``PART_NOT_FOUND``, ``AMBIGUOUS_PART`` …):
  facts that will not change. An object
  S3 says does not exist (``NoSuchKey``), or one whose content cannot be read as text or JSON, is a missing input and goes
  to ``bind`` as missing. A binding larger than ``MAX_BYTES`` is written as ``unverified`` / ``TOO_LARGE`` with its size,
  without its map and fingerprints (owner decision 2), never cut.
- **What is not written.** Any other S3 error (network, permission, throttling), any Firestore error, a story that names
  no finished conversion, and a run past its time. They leave no document.
- **Time.** The whole of it has ``TIMEOUT_SECONDS`` (``asyncio.timeout``, the same on Python 3.11 and 3.12). Reads and the
  binding stop at ``TIMEOUT_SECONDS - WRITE_RESERVE``; a write is begun only with at least ``MIN_WRITE_SECONDS`` left, and
  is stopped at the limit. A write Firestore has already applied cannot be undone by the client: a commit sent in time can
  land just after it, with the same content. The binding itself runs in a thread, so a slow one cannot hold the worker past
  its limit; its result is then dropped, and a thread never writes. Threads already started (the binding, and S3 reads in
  ``app.services.s3``) run on to their end in the shared default executor after a timeout, writing nothing.
- **Fail-open.** Nothing here fails or holds up a run beyond its limit: every error is logged and the run goes on.
  Cancellation of the worker itself is not caught.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import time
from typing import Any

from botocore.exceptions import ClientError

from app.config import get_settings
from app.core import rc3_step3_text_context as text_context
from app.models.job import JobStatus, JobType
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.services.s3 import (
    download_json_object,
    download_text_object,
    get_id_converter_chunk_key,
)

logger = logging.getLogger(__name__)
settings = get_settings()

COLLECTION, DOCUMENT = "textBinding", "v1"
WRITER = "script:rc3-source-binding"
TIMEOUT_SECONDS = 20.0
WRITE_RESERVE = 5.0  # of TIMEOUT_SECONDS, kept for the write: reads and the binding stop before it
MIN_WRITE_SECONDS = 1.0  # a write is never begun with less time left than this
MAX_BYTES = 900_000  # Firestore's limit is 1 MiB a document; the binding's JSON size, measured, must stay below this
TOO_LARGE = "TOO_LARGE"
READS_AT_ONCE = 8

# What ``bind_run`` did, for logs and tests.
WRITTEN, EQUAL, CONFLICT, SKIPPED, TIMED_OUT, FAILED = "written", "equal", "conflict", "skipped", "timed_out", "failed"


def _clock() -> float:
    """The worker's own clock for the limit (``time.monotonic``), one place for tests to move."""
    return time.monotonic()


class _Temporary(Exception):
    """A read that failed for a reason other than the object not being there: nothing is written."""


def binding_ref(db: Any, project_id: str, run_id: str) -> Any:
    return (db.collection("projects").document(project_id).collection("rc3Runs").document(run_id)
            .collection(COLLECTION).document(DOCUMENT))


def _missing(exc: BaseException) -> bool:
    """Whether S3 said the object does not exist. Nothing else counts as missing: not a 403, not a timeout."""
    return isinstance(exc, ClientError) and (exc.response.get("Error") or {}).get("Code") == "NoSuchKey"


async def _stop(tasks: list[asyncio.Task]) -> None:
    """Cancel ``tasks`` and wait until each has ended."""
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def _all(coros: list[Any]) -> list[Any]:
    """Every result, in order. The first failure stops the others (no read goes on alone) and is raised.

    Unlike ``asyncio.TaskGroup``, a failing read never cancels the task that waits here (the worker's own), so the worker's
    own cancellation always comes through as ``CancelledError``, even in the very step a read fails.
    """
    tasks = [asyncio.ensure_future(c) for c in coros]
    if not tasks:
        return []
    try:
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
    except BaseException:  # the worker's own cancellation: stop every read, then let it through
        await _stop(tasks)
        raise
    await _stop(list(pending))
    # Every task has ended, done or stopped. Every failure is taken (none left for asyncio to log as never retrieved),
    # and the first in order is raised.
    failures = [task.exception() for task in tasks if not task.cancelled() and task.exception() is not None]
    if failures:
        raise failures[0]
    return [task.result() for task in tasks]


async def _read(read: Any, key: Any, gate: asyncio.Semaphore) -> Any:
    """An object's content, or None when it does not exist or cannot be read as what it should be."""
    if not isinstance(key, str) or not key:
        return None  # no address: nothing to read, and nothing read in its place
    if not settings.pictures_bucket:
        # The conversion job keeps its objects there; S3's default bucket in its place would answer "missing" for all.
        raise _Temporary("PICTURES_BUCKET is not configured")
    async with gate:
        try:
            return await read(key, bucket=settings.pictures_bucket)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None  # it is there, and it is not a text or a report: a missing input, as far as a binding goes
        except Exception as exc:
            if _missing(exc):
                return None
            raise _Temporary(f"{key}: {type(exc).__name__}") from exc


def _report_key(chunk_key: str) -> str:
    """The tag report of a chunk, where the conversion job writes it (``id_converter_generation._tag_report_key``)."""
    return chunk_key.rsplit(".", 1)[0] + ".tags.json"


def _not_usable(conversion_job: Any, batch_job_id: str, project_id: str) -> str | None:
    """Why ``conversion_job`` is not the finished conversion of this project the story names; None when it is."""
    if conversion_job is None:
        return "no such job"
    if getattr(conversion_job, "id", None) != batch_job_id:
        return "the job document is another job's"
    if getattr(conversion_job, "project_id", None) != project_id:
        return "another project's job"
    if getattr(conversion_job, "type", None) != JobType.ID_CONVERTER_BATCH:
        return "not a conversion"
    if getattr(conversion_job, "status", None) != JobStatus.COMPLETED:
        return f"not finished ({getattr(conversion_job, 'status', None)})"
    return None


async def _conversion(job: Any, gate: asyncio.Semaphore) -> dict[str, Any]:
    """The conversion as ``bind`` takes it, chunks and reports read for a span-tagged one only."""
    mode = getattr(job, "tagging_mode", None)
    total = getattr(job, "total_chunks", None)
    if mode != text_context.SPAN_MODE or type(total) is not int:
        return {"mode": mode, "chunks": []}

    async def one(index: int) -> dict[str, Any]:
        key = get_id_converter_chunk_key(job.project_id, job.id, index)
        text, report = await _all([_read(download_text_object, key, gate), _read(download_json_object, _report_key(key), gate)])
        return {"text": text, "report": report}

    return {"mode": mode, "chunks": await _all([one(i) for i in range(total)])}


async def _origin(job: Any, gate: asyncio.Semaphore) -> dict[str, Any] | None:
    """The original the conversion job read: its chapters in their order, its uploaded file, or (old jobs) its own text."""
    chapters = getattr(job, "chapter_sources", None)
    if chapters:
        entries = [c if isinstance(c, dict) else {} for c in chapters]
        texts = await _all([_read(download_text_object, c.get("key"), gate) for c in entries])
        return {"kind": text_context.CHAPTERS, "chapters": [{"id": c.get("id"), "text": t} for c, t in zip(entries, texts)]}
    if getattr(job, "source_key", None):
        return {"kind": text_context.FILE, "text": await _read(download_text_object, job.source_key, gate)}
    if getattr(job, "original_text", None):
        return {"kind": text_context.FILE, "text": job.original_text}
    return None


async def _prepare(job: Any, text: str, split: str, id_converter_doc: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """``(document, conversion)`` to write, or None when there is nothing to bind (no run document)."""
    run = await get_rc3_run_service().get_run(job.project_id, job.id)
    if not run:
        logger.warning(f"[RC3-BINDING] {job.id}: no run document; nothing is bound")
        return None
    source = run.get("source") or {}
    batch_job_id = id_converter_doc.get("batchJobId")
    if not isinstance(batch_job_id, str) or not batch_job_id:
        # No conversion named (none yet, or Step 1 is being redone): nothing to decide now, and never another job.
        logger.warning(f"[RC3-BINDING] {job.id}: the story names no conversion; nothing is bound")
        return None
    conversion_job = await get_job_queue_service().get_job(batch_job_id)
    why = _not_usable(conversion_job, batch_job_id, job.project_id)
    if why:
        logger.warning(f"[RC3-BINDING] {job.id}: conversion {batch_job_id}: {why}; nothing is bound")
        return None
    gate = asyncio.Semaphore(READS_AT_ONCE)
    if conversion_job.tagging_mode == text_context.SPAN_MODE:
        conversion, origin = await _all([_conversion(conversion_job, gate), _origin(conversion_job, gate)])
    else:  # ``bind`` refuses it on its mode alone: no chunk and no original is read
        conversion, origin = {"mode": conversion_job.tagging_mode, "chunks": []}, None
    verdict = await asyncio.to_thread(
        text_context.bind, project_id=job.project_id, run_text=text, run_text_digest=source.get("textDigest"),
        run_source_revision=source.get("sourceRevision"), split=split, story_revision=id_converter_doc.get("sourceRevision"),
        conversion=conversion, origin=origin)
    meta = {"conversion": {"jobId": batch_job_id, "mode": conversion["mode"]}, "writer": WRITER}
    document = {**verdict, **meta}
    size = len(json.dumps(document, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    if size > MAX_BYTES:
        document = {"schema": text_context.SCHEMA, "status": text_context.UNVERIFIED, "reason": TOO_LARGE,
                    "detail": f"{size} bytes, over {MAX_BYTES}; the binding was {verdict['status']}"
                              f"{'' if verdict['reason'] is None else ' / ' + verdict['reason']}", **meta}
    return document, conversion


def _same(stored: dict[str, Any], document: dict[str, Any]) -> bool:
    """Whether a stored binding says what ``document`` says (``writtenAt`` aside)."""
    return {k: v for k, v in stored.items() if k != "writtenAt"} == document


async def _write(ref: Any, document: dict[str, Any], run_id: str) -> str:
    """Create the document once; an equal one already there is done, a different one is kept and logged.

    ``Aborted`` is contention: another writer held the document. What is stored then decides, as for ``AlreadyExists``;
    when nothing is stored, nothing was written by this attempt.
    """
    from google.api_core.exceptions import Aborted, AlreadyExists
    from google.cloud.firestore import SERVER_TIMESTAMP

    try:
        await ref.create({**copy.deepcopy(document), "writtenAt": SERVER_TIMESTAMP})
        return WRITTEN
    except (AlreadyExists, Aborted) as exc:
        snapshot = await ref.get()
        stored = snapshot.to_dict() if snapshot.exists else None
        if stored is None:
            logger.warning(f"[RC3-BINDING] {run_id}: the write was refused ({type(exc).__name__}) and nothing is stored "
                           "now; nothing is written")
            return FAILED
        if _same(stored, document):
            return EQUAL
        logger.warning(f"[RC3-BINDING] {run_id}: a different binding is already stored; it is kept as it is")
        return CONFLICT


async def bind_run(job: Any, *, text: str, split: str, id_converter_doc: dict[str, Any],
                   timeout: float = TIMEOUT_SECONDS, reserve: float = WRITE_RESERVE) -> str:
    """Bind the run of ``job`` and keep the binding once. Never raises, except the worker's own cancellation."""
    started = _clock()
    try:
        async with asyncio.timeout(max(0.0, timeout - reserve)):
            prepared = await _prepare(job, text, split, id_converter_doc)
    except TimeoutError:
        logger.warning(f"[RC3-BINDING] {job.id}: no binding within {timeout - reserve:.0f} s; nothing is written")
        return TIMED_OUT
    except Exception as exc:
        if isinstance(exc, _Temporary):
            logger.warning(f"[RC3-BINDING] {job.id}: a read failed ({str(exc)[:500]}); nothing is written")
            return SKIPPED
        logger.warning(f"[RC3-BINDING] {job.id}: the binding failed; nothing is written", exc_info=True)
        return FAILED
    if prepared is None:
        return SKIPPED
    left = timeout - (_clock() - started)
    if left < MIN_WRITE_SECONDS:  # the run has (almost) moved on: a write is never begun this late
        logger.warning(f"[RC3-BINDING] {job.id}: out of time before the write; nothing is written")
        return TIMED_OUT
    document, _ = prepared
    try:
        db = get_rc3_run_service().db
        async with asyncio.timeout(left):
            return await _write(binding_ref(db, job.project_id, job.id), document, job.id)
    except TimeoutError:
        logger.warning(f"[RC3-BINDING] {job.id}: the write did not finish in time; nothing more is sent (a create already "
                       "sent can only store this same binding)")
        return TIMED_OUT
    except Exception:
        logger.warning(f"[RC3-BINDING] {job.id}: the binding could not be stored; a later attempt may", exc_info=True)
        return FAILED
