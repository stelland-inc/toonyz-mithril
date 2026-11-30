"""Step 3 M1, unit U3: the binding writer. When a script run starts, bind it to the original text it was tagged from, once.

The owner's decisions it follows (``docs/audit/m1-identity-foundation/M1_U3_BINDING_WRITER_PLAN_2026-11-26.md``, approved
2026-11-26, with the four open questions answered):

- **Where and when.** The script worker calls ``bind_run`` right after it records the run's ``source.*`` and before any
  model call, only while ``rc3_source_binding_enabled`` is on (off by default, in no profile). It is the earliest moment
  the run holds everything a binding needs, and the closest to the submit, so a new upload is unlikely to have replaced a
  one-file story's original yet (condition C5 of D-1 (b)).
- **What.** U1's ``rc3_step3_text_context.bind``, unchanged, from server reads only: the run's own copy of its tagged text,
  the run job's ``rc3_provenance`` (review H-1, option (i): the conversion, a copy of the original it recorded and the
  text's digest, fixed by the server at submit), the conversion job that record names, its chunks and tag reports, and
  the original **the conversion job itself names** (``source_key``, or ``chapter_sources`` in conversion order). Only a
  **finished** conversion is used: the job document of that ID, of this project, an ID-converter batch, completed, whose
  own ``rc3_original`` is the record's. ``idConverter/data`` and the run document's ``source``, which pages write, are
  never read for it. A run with no such record (submitted before H-1, or naming no usable conversion), a conversion not
  finished, and anything that does not agree with the record (the run's text, the conversion's record, the original read
  now) leave the run unbound, with nothing written. No other conversion or original is ever put in place of a missing
  one. ``bind`` recomputes every digest from that content. Which conversion the record names is still the page's choice
  at submit, from a field clients can write (blocker B; see ``BINDINGS_TRUSTED``).
- **Where it is kept.** ``projects/{p}/rc3Runs/{runId}/textBinding/v1``, created once (Firestore ``create``). An equal
  document already there is left as it is; a different one is kept and the conflict logged, never overwritten. The run
  document is never written here.
- **What is written.** Every verdict made from complete reads of a finished conversion that agree with the run's record,
  verified or refused (``NOT_SPAN_TAGGED``, ``REPAIR_MODE``, ``REPORT_INCOMPLETE``, ``RESTORE_FAILED``,
  ``ORIGINAL_MISMATCH``, ``PART_NOT_FOUND``, ``AMBIGUOUS_PART`` …): facts that will not change. Since H-1, ``bind`` is given
  the record's own revision and digest, so ``STORY_UNKNOWN``, ``STORY_CHANGED``, ``TAGGED_DIGEST``, ``ORIGINAL_DIGEST``
  and ``CHAPTERS_CHANGED`` are no longer reached. A chunk or tag report that S3 says does not exist (``NoSuchKey``), or
  whose content cannot be read as text or JSON, is a missing input and goes to ``bind`` as missing; an original that is
  missing or unreadable is not the recorded one, and leaves the run unbound. A binding larger than ``MAX_BYTES`` is written
  as ``unverified`` / ``TOO_LARGE`` with its size, without its map and fingerprints (owner decision 2), never cut.
- **What is not written.** Any other S3 error (network, permission, throttling), any Firestore error, a run with no
  whole server record or one that does not agree with it, a conversion not finished, and a run past its time. They leave
  no document.
- **Time.** The whole of it has ``TIMEOUT_SECONDS`` (``asyncio.timeout``, the same on Python 3.11 and 3.12). Reads and the
  binding stop at ``TIMEOUT_SECONDS - WRITE_RESERVE``; a write is begun only with at least ``MIN_WRITE_SECONDS`` left, and
  is stopped at the limit. A write Firestore has already applied cannot be undone by the client: a commit sent in time can
  land just after it, with the same content. The binding itself (``bind``: computation only, no I/O) runs in a thread of
  the default executor, so a slow one cannot hold the worker past its limit; its result is then dropped, and a thread never
  writes.
- **S3 reads, kept apart from the worker** (owner's approval of 2026-11-26, review question 1 of the security round). Every
  read runs in U3's own thread pool (``S3_THREADS`` threads per worker process, made once, on first use) with U3's own S3
  client: ``S3_CONNECT_TIMEOUT``, ``S3_READ_TIMEOUT`` and exactly one attempt (botocore retries nothing, and neither does
  this module). A read is handed to the pool only with a free slot, and the slot stays taken until a thread has run its
  work item (a stalled one included) or passed over it (its binding gave up first: no request is made); nothing cancels a
  work item from outside. So no more than ``S3_THREADS`` work items ever hold a slot (threads still returning from items
  whose slots they have handed on may let the executor hold a few more for a moment), and the pool never grows. A binding
  takes its first slot when one is free, and more, up to ``READS_AT_ONCE``, only while
  ``S3_KEEP_FREE`` stay free for other bindings (``_Lane``: when one of its reads ends and others have finished, it widens
  again; it gives back the slots it no longer needs, all but its last). One that finds no free slot for its first read is skipped at once, before any read
  (fail-open, nothing written). Once its binding is being cancelled (its deadline, or the worker), no read begins.
  After a timeout or a cancellation, threads already started run on to their end (one attempt, so about the two timeouts
  for each address S3's name gives, plus the name lookup), their results dropped, writing nothing. The worker's shared
  default executor never runs an S3 read of this module.
- **Logs.** One WARNING for each binding skipped, timed out or failed; never a stack trace for an outage. A skip whose
  cause is U3's set-up (``CONFIG_ERRORS``: credentials, permission, bucket, region, ``PICTURES_BUCKET``) is an ERROR, at
  most once an hour for each cause in a worker process, so a lasting misconfiguration reaches Sentry and an outage does
  not.
- **Fail-open.** Nothing here fails or holds up a run beyond its limit: every error is logged and the run goes on.
  Cancellation of the worker itself is not caught.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config import get_settings
from app.core import rc3_step3_text_context as text_context
from app.models.job import JobStatus, JobType, rc3_original_problem
from app.services.firestore import get_job_queue_service, get_rc3_run_service
from app.services.s3 import get_id_converter_chunk_key

logger = logging.getLogger(__name__)
settings = get_settings()

COLLECTION, DOCUMENT = "textBinding", "v1"
WRITER = "script:rc3-source-binding"
TIMEOUT_SECONDS = 20.0
WRITE_RESERVE = 5.0  # of TIMEOUT_SECONDS, kept for the write: reads and the binding stop before it
MIN_WRITE_SECONDS = 1.0  # a write is never begun with less time left than this
MAX_BYTES = 900_000  # Firestore's limit is 1 MiB a document; the binding's JSON size, measured, must stay below this
TOO_LARGE = "TOO_LARGE"
READS_AT_ONCE = 8  # a binding's S3 reads in threads at once, at most

# U3's own S3 reads (see the module's docstring). The two timeouts bound one attempt, not one read: the connect timeout
# applies to each address S3's name resolves to, in turn (after the name lookup, which no timeout here bounds), and the
# read timeout to each silence, so a body that keeps trickling keeps its read alive. With one address and a silent S3, an
# attempt ends after about S3_CONNECT_TIMEOUT + S3_READ_TIMEOUT (7 s), inside the reads' TIMEOUT_SECONDS - WRITE_RESERVE
# (15 s); in every case the binding itself stops at its deadline, and a read that runs on keeps its slot, so at most
# S3_THREADS threads. botocore's S3 region redirect (a bucket asked in a region not its own) re-sends a request whatever
# S3_ATTEMPTS says: AWS_REGION must be the pictures bucket's region.
S3_THREADS = 16  # per worker process: S3 reads in threads at once, stalled ones included, at most
S3_KEEP_FREE = 4  # a binding takes a slot beyond its first only while this many stay free for others' first reads
S3_CONNECT_TIMEOUT = 2.0  # seconds to open a connection to one address of S3 (TCP and TLS)
S3_READ_TIMEOUT = 5.0  # seconds S3 may stay silent on an open connection
S3_ATTEMPTS = 1  # in all, for each read: botocore's retries off, and none here
THREAD_NAME = "rc3-binding-s3"

# S3 answers that mean U3's set-up is wrong (credentials, permission, bucket, region), not that S3 is busy or away. They
# last until someone fixes them, so the binding they skip is reported at ERROR (a Sentry event), at most once each
# CONFIG_ERROR_EVERY_SECONDS per worker process; the other skips of that time, and every outage, at WARNING.
CONFIG_ERRORS = frozenset({
    "AccessDenied", "AllAccessDisabled", "AccountProblem", "InvalidAccessKeyId", "SignatureDoesNotMatch",
    "InvalidToken", "ExpiredToken", "TokenRefreshRequired", "NoSuchBucket", "InvalidBucketName", "PermanentRedirect",
    "AuthorizationHeaderMalformed", "NoCredentialsError", "PartialCredentialsError", "PICTURES_BUCKET"})
CONFIG_ERROR_EVERY_SECONDS = 3600.0

# What ``bind_run`` did, for logs and tests.
WRITTEN, EQUAL, CONFLICT, SKIPPED, TIMED_OUT, FAILED = "written", "equal", "conflict", "skipped", "timed_out", "failed"


def _clock() -> float:
    """The worker's own clock for the limit (``time.monotonic``), one place for tests to move."""
    return time.monotonic()


class _Temporary(Exception):
    """A read that failed for a reason other than the object not being there: nothing is written. ``code`` is set when
    the reason is U3's set-up (``CONFIG_ERRORS``)."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


class _NoCapacity(_Temporary):
    """Every thread of U3's pool is taken (S3 slow or stalled, or many bindings at once): skipped at once."""


# --- U3's own S3 threads and client ------------------------------------------------------------------------------------

_LOCK = threading.Lock()  # the pool's free slots and every lane's counts change under it only, from any thread
_POOL: _Pool | None = None
_REPORTED: dict[str, float] = {}  # when each CONFIG_ERRORS code was last reported at ERROR (event loop only)


def _now() -> float:
    return time.monotonic()


def _report_now(code: str) -> bool:
    """Whether a skip for ``code`` is reported at ERROR now: the first time, then once each CONFIG_ERROR_EVERY_SECONDS."""
    now, last = _now(), _REPORTED.get(code)
    if last is not None and now - last < CONFIG_ERROR_EVERY_SECONDS:
        return False
    _REPORTED[code] = now
    return True


def _client_config() -> Config:
    return Config(connect_timeout=S3_CONNECT_TIMEOUT, read_timeout=S3_READ_TIMEOUT,
                  retries={"total_max_attempts": S3_ATTEMPTS, "mode": "standard"}, max_pool_connections=S3_THREADS)


def _new_client() -> Any:
    """U3's own S3 client, with the same account and region as ``app.services.s3``'s, its own connections and limits."""
    return boto3.session.Session().client(
        "s3", aws_access_key_id=settings.aws_access_key_id, aws_secret_access_key=settings.aws_secret_access_key,
        region_name=settings.aws_region, config=_client_config())


class _Pool:
    """The worker process's threads for U3's S3 reads, and its client. ``free`` is the slots no binding holds."""

    def __init__(self, threads: int) -> None:
        self.threads = self.free = threads
        self.executor = ThreadPoolExecutor(max_workers=threads, thread_name_prefix=THREAD_NAME)
        self._client: Any = None
        self._client_lock = threading.Lock()

    def client(self) -> Any:
        """Made on first use, in a pool thread (making one takes a while; the event loop never waits for it)."""
        with self._client_lock:
            if self._client is None:
                self._client = _new_client()
            return self._client


def _pool() -> _Pool:
    global _POOL
    with _LOCK:
        if _POOL is None:
            _POOL = _Pool(S3_THREADS)
        return _POOL


def shutdown(wait: bool = False) -> None:
    """Drop the pool: for tests, and the end of a process, never while bindings read (theirs would keep the old pool's
    threads while the next binding makes a new pool: up to twice ``S3_THREADS`` for a while). Threads still reading end on
    their own, and items still queued are passed over by them (none is cancelled, so each gives its slot back)."""
    global _POOL
    with _LOCK:
        pool, _POOL = _POOL, None
    if pool is not None:
        pool.executor.shutdown(wait=wait)


def _after_fork() -> None:
    """A forked child has none of its parent's threads, and the lock may have been held at the fork: start afresh."""
    global _LOCK, _POOL
    _LOCK, _POOL = threading.Lock(), None
    _REPORTED.clear()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_after_fork)


class _Lane:
    """One binding's slots of the pool: ``held`` taken from it, ``busy`` of them with a work item still queued or running.

    A read takes one of the binding's own free slots (``idle``), else a new one from the pool (its first if any is free;
    more, up to ``READS_AT_ONCE``, while ``S3_KEEP_FREE`` stay free), else waits (``waiting``) for one of its own. A read
    that wins a slot after waiting also takes, for the reads still waiting, what the pool can give by the same rule, so a
    binding that began narrow widens once others finish. A slot whose work item is over goes to the next waiting read;
    with none waiting, back to the pool, except the binding's last (it is never refused once it has begun). ``close``
    gives back every slot without a work item; one whose item ends after that goes straight back to the pool.
    """

    def __init__(self, pool: _Pool) -> None:
        self.pool = pool
        self.loop = asyncio.get_running_loop()
        self.owner = asyncio.current_task()  # the binding's task: once it is being cancelled, no read begins
        self.base = self.owner.cancelling() if self.owner is not None else 0
        self.held = self.busy = 0
        self.waiting = 0  # reads of this binding waiting for one of its slots (event loop only, as ``unclaimed``)
        self.unclaimed = 0  # slots handed to ``idle`` and not yet taken by a read
        self.closed = self.refused = False
        self.failure: str | None = None  # a read of this binding failed: no other read of it begins after that
        self.failure_code: str | None = None
        self.idle = asyncio.Semaphore(0)  # slots of this binding without a work item, for its next reads

    def fail(self, why: str, code: str | None = None) -> None:
        if self.failure is None:
            self.failure, self.failure_code = why, code

    def stopping(self) -> bool:
        """Whether the binding's task is being cancelled (its deadline, or the worker's own cancellation). Also read from
        pool threads: a plain read of the task's count."""
        return self.owner is not None and self.owner.cancelling() > self.base

    def _refuse(self) -> None:
        """Under ``_LOCK``. Raises when no read of this binding may begin any more."""
        if self.closed:
            raise _Temporary("the binding's reads are over")
        if self.failure:
            raise _Temporary(self.failure, code=self.failure_code)
        if self.stopping():
            raise _Temporary("the binding is being stopped")

    def _may_grow(self) -> bool:
        """Under ``_LOCK``: whether one more slot may be taken from the pool."""
        return (not self.refused and self.held < READS_AT_ONCE
                and self.pool.free > (S3_KEEP_FREE if self.held else 0))

    async def _take(self) -> None:
        if self.idle.locked():
            with _LOCK:
                self._refuse()
                if self._may_grow():
                    self.pool.free -= 1
                    self.held += 1
                    self.busy += 1
                    return
                if not self.held:  # refused once, refused for good: no read of this binding begins after that
                    self.refused = True
                    raise _NoCapacity(f"all {self.pool.threads} S3 threads are taken")
        self.waiting += 1
        try:
            await self.idle.acquire()  # one of this binding's own slots
        finally:
            self.waiting -= 1
        self.unclaimed -= 1
        grown = 0
        with _LOCK:
            self._refuse()
            self.busy += 1
            while grown < self._unserved() and self._may_grow():  # widen for the reads still waiting
                self.pool.free -= 1
                self.held += 1
                grown += 1
        for _ in range(grown):
            self._release()

    def _unserved(self) -> int:
        """Reads waiting with no slot handed out for them yet."""
        return max(0, self.waiting - self.unclaimed)

    def _release(self) -> None:
        """In the event loop: one of this binding's slots is free for its next read."""
        self.unclaimed += 1
        self.idle.release()

    async def run(self, read: Callable[..., bytes], *args: Any) -> bytes:
        """``read(*args)`` in a pool thread, once a slot is taken for it. The slot is the work item's from the moment it
        is handed over until a thread has run it (or passed over it), so the executor's queue never holds more items than
        there are slots; nothing here ever cancels the item, which a thread then never reaches."""
        await self._take()
        result = self.loop.create_future()
        try:
            self.pool.executor.submit(self._call, result, read, args)
        except BaseException:  # the pool is shut down (the interpreter is ending)
            self._ended()
            raise
        return await result

    def _call(self, result: asyncio.Future, read: Callable[..., bytes], args: tuple) -> None:
        """In a pool thread."""
        try:
            if result.cancelled():  # its binding has given up on it (a plain read of the state): no request is made
                return
            if self.stopping():  # its binding is being cancelled, and the read not yet: no request either
                value, error = None, _Temporary("the binding is being stopped")
            else:
                try:
                    value, error = read(*args), None
                except Exception as exc:
                    value, error = None, exc
            try:
                self.loop.call_soon_threadsafe(_settle, result, value, error)
            except RuntimeError:  # the event loop is closed: nobody waits for it any more
                pass
        finally:
            # After the result: a failure reaches its read before the slot can begin another read of the binding.
            self._ended()

    def _ended(self) -> None:
        """A work item is over (in its thread), or a read was never handed over (here)."""
        with _LOCK:
            self.busy -= 1
            if self.closed:
                self.held -= 1
                self.pool.free += 1
                return
        try:
            self.loop.call_soon_threadsafe(self._slot_back)
        except RuntimeError:  # the event loop is closed: nothing of this binding can take the slot again
            with _LOCK:
                if not self.closed:  # ``close`` gives back only the slots without a work item
                    self.held -= 1
                    self.pool.free += 1

    def _slot_back(self) -> None:
        """In the event loop: a work item of this binding is over, and its slot is free."""
        with _LOCK:
            if self.closed:
                return  # ``close`` gave it back already
            if not self._unserved() and self.held > 1:  # nobody waits for it: other bindings may use it
                self.held -= 1
                self.pool.free += 1
                return
        self._release()

    def close(self) -> None:
        """The binding's reads are over: every slot without a thread goes back to the pool now, the others as they end."""
        with _LOCK:
            if self.closed:
                return
            self.closed = True
            back = self.held - self.busy
            self.held -= back
            self.pool.free += back


def _settle(result: asyncio.Future, value: Any, error: BaseException | None) -> None:
    """In the event loop: a read's outcome, unless its binding stopped waiting for it (then it is dropped, unseen)."""
    if result.done():
        return
    if error is not None:
        result.set_exception(error)
    else:
        result.set_result(value)


def _get_object(client_of: Callable[[], Any], bucket: str, key: str) -> bytes:
    """One GET, in a pool thread: the object's bytes, read whole."""
    return client_of().get_object(Bucket=bucket, Key=key)["Body"].read()


def binding_ref(db: Any, project_id: str, run_id: str) -> Any:
    return (db.collection("projects").document(project_id).collection("rc3Runs").document(run_id)
            .collection(COLLECTION).document(DOCUMENT))


# --- what a stored binding means to the code that reads it (U4, U5 and any later reader) --------------------------------
#
# The downstream contract (docs/audit/m1-identity-foundation/M1_U3_DEFAULT_ON_BLOCKERS_2026-11-27.md, section 5). A reader
# asks ``read_binding`` (or, holding a document U3 handed it, ``binding_trust``) and never touches the binding's place in
# Firestore itself: never from the document's existence, nor from its ``status``.

TRUSTED, UNKNOWN = "verified", "unknown"

# Whether any stored binding can be believed. False until the owner confirms, on the deployed projects, all of these:
# - clients can write no binding and no conversion job (Firestore rules);
# - identities cannot be forged;
# - a conversion's chunks and tag reports can come only from the backend;
# - the conversion and the story revision U3 binds a run against are fixed on the server for that run, not read from
#   documents a client can write (review 1 of the blockers round, H-1). Option (i) does this in code from the submit
#   on: U3 binds against the run job's ``rc3_provenance`` and the conversion job's ``rc3_original``, never
#   ``idConverter/data`` or the run's ``source``, and changing those after the submit changes nothing. Two things it
#   does not do (review of H-1, M-1):
#     - those two records are job documents, so this holds only once the rules above (R1) keep clients out of
#       ``job_queue``;
#     - which conversion a run names is still the page's choice, read from ``idConverter/data.batchJobId``, a field any
#       client can write until design B (or narrower rules) makes it owner- or server-only (blocker B). Changed before
#       the page submits, it can still name another conversion of the project: a false verified or a refusal kept for
#       that run, as C2 and C3 were, only earlier;
# - every binding written before the rules were closed has been deleted on that project: one planted earlier would
#   otherwise read as verified for good.
# Until then a binding may have been written, or steered, by anyone, so every binding reads as unknown.
BINDINGS_TRUSTED = False


def binding_trust(document: Any, *, project_id: Any) -> str:
    """``TRUSTED`` only for a binding of project ``project_id`` that this writer made, of this schema, saying verified,
    whole and well formed, while ``BINDINGS_TRUSTED`` is on. ``UNKNOWN`` for everything else: no document, unverified,
    refused, too large, another writer, another schema or none, another project's, malformed, or any binding at all while
    bindings cannot yet be trusted. Unknown is never a failure of the run: it is "not shown to be the original's".

    What ``TRUSTED`` covers: the run's tagged text whose SHA-256 is ``tagged.digest``, at that run's path. A consumer
    that works on a text compares its digest with ``tagged.digest``; the checks here are on the binding's shape, not on
    every entry of its ``map`` or ``fingerprints`` (which only U3 writes once the gate is on)."""
    if not BINDINGS_TRUSTED or not isinstance(document, dict):
        return UNKNOWN
    if (document.get("schema") != text_context.SCHEMA or document.get("writer") != WRITER
            or document.get("status") != text_context.VERIFIED or document.get("reason") is not None):
        return UNKNOWN
    conversion, origin, tagged = document.get("conversion"), document.get("origin"), document.get("tagged")
    paragraphs, fingerprints = document.get("paragraphs"), document.get("fingerprints")
    try:
        context = text_context.make_context(project_id, document.get("split"), document.get("digest"))
    except text_context.ContextError:
        return UNKNOWN
    whole = (
        document.get("context") == context
        and isinstance(conversion, dict) and conversion.get("mode") == text_context.SPAN_MODE
        and isinstance(conversion.get("jobId"), str) and bool(conversion["jobId"])
        and type(paragraphs) is int and paragraphs > 0
        and isinstance(fingerprints, list) and len(fingerprints) == paragraphs
        and isinstance(document.get("map"), list)
        and isinstance(origin, dict) and origin.get("kind") in (text_context.FILE, text_context.CHAPTERS)
        and isinstance(tagged, dict) and isinstance(tagged.get("digest"), str)
        and bool(text_context.DIGEST.fullmatch(tagged["digest"]))
        and type(tagged.get("chunks")) is int and tagged["chunks"] > 0
    )
    return TRUSTED if whole else UNKNOWN


async def read_binding(db: Any, project_id: str, run_id: str) -> str:
    """The one way for a consumer to ask what a run's binding says: ``binding_trust`` of the stored document. Any error
    reading it is ``UNKNOWN`` (logged), never verified; the worker's own cancellation is not caught. A project or run ID
    that is not one path segment (empty, not text, or with a ``/``) is ``UNKNOWN`` without a read."""
    if not all(isinstance(part, str) and part and "/" not in part for part in (project_id, run_id)):
        return UNKNOWN
    try:
        snapshot = await binding_ref(db, project_id, run_id).get()
        document = snapshot.to_dict() if snapshot.exists else None
    except Exception:
        logger.warning(f"[RC3-BINDING] {run_id}: the binding could not be read; it counts as unknown", exc_info=True)
        return UNKNOWN
    return binding_trust(document, project_id=project_id)


def _missing(exc: BaseException) -> bool:
    """Whether S3 said the object does not exist. Nothing else counts as missing: not a 403, not a timeout."""
    return isinstance(exc, ClientError) and (exc.response.get("Error") or {}).get("Code") == "NoSuchKey"


def _config_error(exc: BaseException) -> str | None:
    """The ``CONFIG_ERRORS`` code of a failed read, or None (an outage, throttling, anything else)."""
    if isinstance(exc, ClientError):
        code = (exc.response.get("Error") or {}).get("Code")
    else:
        code = type(exc).__name__  # botocore's NoCredentialsError, PartialCredentialsError
    return code if code in CONFIG_ERRORS else None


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


async def _read(key: Any, lane: _Lane, *, as_json: bool) -> Any:
    """An object's content (text, or a report's JSON), or None when it does not exist or cannot be read as what it
    should be."""
    if not isinstance(key, str) or not key:
        return None  # no address: nothing to read, and nothing read in its place
    if not settings.pictures_bucket:
        # The conversion job keeps its objects there; S3's default bucket in its place would answer "missing" for all.
        raise _Temporary("PICTURES_BUCKET is not configured", code="PICTURES_BUCKET")
    try:
        text = (await lane.run(_get_object, lane.pool.client, settings.pictures_bucket, key)).decode("utf-8")
        return json.loads(text) if as_json else text
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None  # it is there, and it is not a text or a report: a missing input, as far as a binding goes
    except _Temporary:
        raise
    except Exception as exc:
        if _missing(exc):
            return None
        why, code = f"{key}: {type(exc).__name__}", _config_error(exc)
        lane.fail(why, code)  # nothing is written now: no other read of this binding begins
        raise _Temporary(why, code=code) from exc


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


async def _conversion(job: Any, lane: _Lane) -> dict[str, Any]:
    """The conversion as ``bind`` takes it, chunks and reports read for a span-tagged one only."""
    mode = getattr(job, "tagging_mode", None)
    total = getattr(job, "total_chunks", None)
    if mode != text_context.SPAN_MODE or type(total) is not int:
        return {"mode": mode, "chunks": []}

    async def one(index: int) -> dict[str, Any]:
        key = get_id_converter_chunk_key(job.project_id, job.id, index)
        text, report = await _all([_read(key, lane, as_json=False), _read(_report_key(key), lane, as_json=True)])
        return {"text": text, "report": report}

    return {"mode": mode, "chunks": await _all([one(i) for i in range(total)])}


async def _origin(job: Any, lane: _Lane) -> dict[str, Any] | None:
    """The original the conversion job read: its chapters in their order, its uploaded file, or (old jobs) its own text."""
    chapters = getattr(job, "chapter_sources", None)
    if chapters:
        entries = [c if isinstance(c, dict) else {} for c in chapters]
        texts = await _all([_read(c.get("key"), lane, as_json=False) for c in entries])
        return {"kind": text_context.CHAPTERS, "chapters": [{"id": c.get("id"), "text": t} for c, t in zip(entries, texts)]}
    if getattr(job, "source_key", None):
        return {"kind": text_context.FILE, "text": await _read(job.source_key, lane, as_json=False)}
    if getattr(job, "original_text", None):
        return {"kind": text_context.FILE, "text": job.original_text}
    return None


def _is_digest(value: Any) -> bool:
    return isinstance(value, str) and bool(text_context.DIGEST.fullmatch(value))


def _original_problem(original: Any) -> str | None:
    """Why ``original`` is not a well-formed ``rc3_original`` (the conversion worker's record); None when it is. The one
    check the Script submit uses too (``app.models.job.rc3_original_problem``)."""
    return rc3_original_problem(original)


def _provenance_problem(provenance: Any) -> str | None:
    """Why ``provenance`` (the run job's ``rc3_provenance``, fixed by the server at submit) is not a whole record of the
    run's source; None when it is."""
    if not isinstance(provenance, dict):
        return "the run has no server record of its source"
    conversion_id = provenance.get("conversionJobId")
    if not isinstance(conversion_id, str) or not conversion_id:
        return "the run's record names no conversion"
    if not _is_digest(provenance.get("textDigest")):
        return "the run's record has no text digest"
    problem = _original_problem(provenance.get("original"))
    return f"the run's record has {problem}" if problem else None


def _revision(original: dict[str, Any]) -> str:
    """The story revision of a recorded original, as the page computes ``sourceRevision`` and as ``bind`` checks it."""
    if original["kind"] == text_context.FILE:
        return original["digest"]
    return text_context.text_digest("chapters:" + ",".join(c["id"] for c in original["chapters"]))


def _origin_problem(origin: Any, original: dict[str, Any]) -> str | None:
    """Why the original read now is not, text for text, the one the conversion recorded; None when it is."""
    if not isinstance(origin, dict) or origin.get("kind") != original["kind"]:
        return "the original read now is not of the recorded kind"
    if original["kind"] == text_context.FILE:
        text = origin.get("text")
        if not isinstance(text, str) or text_context.text_digest(text) != original["digest"]:
            return "the original read now is not the one the conversion read"
        return None
    chapters, recorded = origin.get("chapters"), original["chapters"]
    if not isinstance(chapters, list) or len(chapters) != len(recorded) or not all(
            isinstance(got, dict) and got.get("id") == want["id"] and isinstance(got.get("text"), str)
            and text_context.text_digest(got["text"]) == want["digest"] for got, want in zip(chapters, recorded)):
        return "the chapters read now are not the ones the conversion read"
    return None


async def _prepare(job: Any, text: str, split: str, id_converter_doc: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """``(document, conversion)`` to write, or None when there is nothing to bind.

    Review H-1, option (i): what the run is bound against is the run job's own record, fixed by the server at submit
    (``job.rc3_provenance``: the conversion, a copy of the original that conversion recorded, the text's digest), and the
    conversion job it names. Never ``id_converter_doc`` (``idConverter/data``) and never the run document's ``source``,
    which pages write: ``id_converter_doc`` stays in the signature for the worker and is not read here, and of the run
    document only its existence counts. A record that is missing, incomplete or malformed, or anything that does not
    agree with it (the run's text, the conversion's own record, the original read now), leaves the run unbound with
    nothing written, so no refusal can be planted through any of them.
    """
    run = await get_rc3_run_service().get_run(job.project_id, job.id)
    if not run:
        logger.warning(f"[RC3-BINDING] {job.id}: no run document; nothing is bound")
        return None
    provenance = getattr(job, "rc3_provenance", None)
    problem = _provenance_problem(provenance)
    if problem:
        # A run submitted before H-1, or by a page that named no usable conversion: never bound, and no other job used.
        logger.warning(f"[RC3-BINDING] {job.id}: {problem}; nothing is bound")
        return None
    batch_job_id, original = provenance["conversionJobId"], provenance["original"]
    if not isinstance(text, str) or text_context.text_digest(text) != provenance["textDigest"]:
        logger.warning(f"[RC3-BINDING] {job.id}: the run's text is not the one submitted; nothing is bound")
        return None
    conversion_job = await get_job_queue_service().get_job(batch_job_id)
    why = _not_usable(conversion_job, batch_job_id, job.project_id)
    if why:
        logger.warning(f"[RC3-BINDING] {job.id}: conversion {batch_job_id}: {why}; nothing is bound")
        return None
    if getattr(conversion_job, "rc3_original", None) != original:
        logger.warning(f"[RC3-BINDING] {job.id}: conversion {batch_job_id}: its record of the original is not the one "
                       "the run was submitted against; nothing is bound")
        return None
    if conversion_job.tagging_mode == text_context.SPAN_MODE:
        lane = _Lane(_pool())
        try:
            conversion, origin = await _all([_conversion(conversion_job, lane), _origin(conversion_job, lane)])
        finally:
            lane.close()
        problem = _origin_problem(origin, original)
        if problem:
            logger.warning(f"[RC3-BINDING] {job.id}: conversion {batch_job_id}: {problem}; nothing is bound")
            return None
    else:  # ``bind`` refuses it on its mode alone: no chunk and no original is read
        conversion, origin = {"mode": conversion_job.tagging_mode, "chunks": []}, None
    revision = _revision(original)
    verdict = await asyncio.to_thread(
        text_context.bind, project_id=job.project_id, run_text=text, run_text_digest=provenance["textDigest"],
        run_source_revision=revision, split=split, story_revision=revision, conversion=conversion, origin=origin)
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
        if isinstance(exc, _NoCapacity):
            logger.warning(f"[RC3-BINDING] {job.id}: no S3 capacity ({exc}); skipped at once, nothing is written")
            return SKIPPED
        if isinstance(exc, _Temporary):
            if exc.code in CONFIG_ERRORS and _report_now(exc.code):
                # One template (Sentry groups events by it), the details as arguments.
                logger.error("[RC3-BINDING] %s: a read failed (%s); nothing is written. S3 says %s: U3's S3 set-up is "
                             "wrong, and every binding is skipped until it is fixed (reported at most once an hour)",
                             job.id, str(exc)[:500], exc.code)
            else:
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
