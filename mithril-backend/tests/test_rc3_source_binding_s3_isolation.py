"""M1 U3: S3 reads kept apart from the worker (``app.services.rc3_source_binding``: its own threads, client and limits).

Shown here, with the fakes of ``tests/test_rc3_source_binding.py`` and with real sockets on 127.0.0.1 (no AWS, no other
network):

- every S3 read runs in U3's own pool, never in the worker's shared default executor, and that executor stays free while
  S3 stalls;
- the pool is made once per process, never grows past ``S3_THREADS`` and never queues work: a binding that finds it full
  is skipped at once, before any read, and a stalled thread keeps its slot until it ends;
- with the real botocore client and U3's real configuration: a connection S3 never answers and a silence on an open
  connection end at U3's timeouts, and nothing is ever retried (throttling, server errors, a dropped connection, even with
  ``AWS_MAX_ATTEMPTS``/``AWS_RETRY_MODE`` set);
- concurrent script runs, repeated timeouts, cancellations (Python 3.11 and 3.12, the same file), no Firestore call after
  the time, and no error record (a Sentry event) during an outage.

The ``slow`` test runs U3's real limits (2 s and 5 s) against real sockets.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import functools
import gc
import http.server
import logging
import os
import random
import select
import socket
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import unquote, urlsplit

import boto3
import pytest
from botocore.exceptions import (
    ConnectTimeoutError,
    NoCredentialsError,
    PartialCredentialsError,
    ReadTimeoutError,
)

from app.core import rc3_step3_text_context as tc
from app.services import rc3_source_binding as sb
from tests.test_rc3_source_binding import (  # noqa: F401  (fresh_pool: the pool is new for each test, and checked after)
    BUCKET,
    PROJECT,
    _client_error,
    chunk_key,
    fresh_pool,
    report_key,
    stored_without_time,
    world,
)

REAL_GET_OBJECT = sb._get_object
REAL_NEW_CLIENT = sb._new_client
U3_LOGGER = "app.services.rc3_source_binding"


# --- helpers -------------------------------------------------------------------------------------------------------------


def many(monkeypatch, n: int, **kwargs: Any) -> SimpleNamespace:
    """One project (``world``) and ``n`` script runs on it, ``run-0`` ... , each with its own binding to write."""
    w = world(monkeypatch, **kwargs)
    run = w.run

    async def get_run(project_id: str, run_id: str) -> dict[str, Any]:
        assert project_id == PROJECT
        return copy.deepcopy(run)

    w.runs.get_run = get_run
    # Each run job carries the server's record of its source (H-1): here the same story's, as in ``world``.
    w.jobs = [SimpleNamespace(id=f"run-{i}", project_id=PROJECT, rc3_provenance=copy.deepcopy(w.job.rc3_provenance))
              for i in range(n)]
    return w


async def bind(w: Any, job: Any, **over: Any) -> str:
    return await sb.bind_run(job, text=w.text, split=w.split, id_converter_doc=w.id_doc, **over)


def binding_of(job: Any) -> str:
    return f"projects/{PROJECT}/rc3Runs/{job.id}/textBinding/v1"


def stored_of(w: Any, job: Any) -> dict[str, Any] | None:
    stored = w.db.docs.get(binding_of(job))
    return None if stored is None else {k: v for k, v in stored.items() if k != "writtenAt"}


async def until(condition: Any, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "the condition never came"
        await asyncio.sleep(0.005)


def watch_lanes(monkeypatch) -> list[Any]:
    """Every lane made from now on, with the most threads it ever had busy at once."""
    lanes: list[Any] = []
    real_init, real_take = sb._Lane.__init__, sb._Lane._take

    def init(self, pool):
        real_init(self, pool)
        self.most_busy = 0
        lanes.append(self)

    async def take(self):
        await real_take(self)
        self.most_busy = max(self.most_busy, self.busy)
        if not hasattr(self, "first_busy") and self.waiting:  # its first burst is over once a read had to wait
            self.first_busy = self.busy

    monkeypatch.setattr(sb._Lane, "__init__", init)
    monkeypatch.setattr(sb._Lane, "_take", take)
    return lanes


def slots_add_up(lanes: list[Any]) -> bool:
    with sb._LOCK:
        return sb._POOL.free + sum(lane.held for lane in lanes) == sb.S3_THREADS and all(
            0 <= lane.busy <= lane.held <= sb.READS_AT_ONCE for lane in lanes)


class Shared(ThreadPoolExecutor):
    """A stand-in for the worker's shared default executor that names what is handed to it."""

    def __init__(self, threads: int) -> None:
        super().__init__(max_workers=threads, thread_name_prefix="shared-default")
        self.names: list[str] = []

    def submit(self, fn, /, *args, **kwargs):
        inner = fn.args[0] if isinstance(fn, functools.partial) and fn.args else fn  # to_thread: partial(ctx.run, func)
        self.names.append(getattr(inner, "__name__", repr(inner)))
        return super().submit(fn, *args, **kwargs)


@contextlib.contextmanager
def default_executor(executor: ThreadPoolExecutor):
    """The running loop's default executor, for one test (the tests share one loop: it is put back after)."""
    loop = asyncio.get_running_loop()
    saved = loop._default_executor
    loop.set_default_executor(executor)
    try:
        yield executor
    finally:
        loop._default_executor = saved
        executor.shutdown(wait=True)


class _Http(http.server.ThreadingHTTPServer):
    # Eight connections at once must all be queued: with the default backlog of 5, Linux drops the extra handshakes and
    # a client retransmits them about a second later (review 3, R3-1).
    request_queue_size = 128
    daemon_threads = True


class LocalS3:
    """A small S3 on 127.0.0.1 for the real client: path-style GETs of ``objects`` (``NoSuchKey`` otherwise), or, by
    ``mode``: ``silent`` (reads the request, never answers), ``503`` (SlowDown), ``500`` (InternalError), ``drop`` (closes
    the connection without an answer). ``requests`` is every request that reached it, in order."""

    def __init__(self, objects: dict[str, bytes] | None = None, mode: str = "serve", latency: float = 0.0) -> None:
        self.objects, self.mode, self.latency = objects or {}, mode, latency
        self.requests: list[str] = []
        self.release = threading.Event()
        lock, outer = threading.Lock(), self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: Any) -> None:
                pass

            def _answer(self, code: int, body: bytes) -> None:
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                if code >= 400:
                    self.send_header("Content-Type", "application/xml")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                with lock:
                    outer.requests.append(self.path)
                if outer.latency:
                    time.sleep(outer.latency)
                if outer.mode == "silent":
                    outer.release.wait(30)
                    self.close_connection = True
                    return
                if outer.mode == "drop":
                    self.close_connection = True
                    self.connection.shutdown(socket.SHUT_RDWR)
                    return
                if outer.mode in ("503", "500"):
                    code, name = (503, "SlowDown") if outer.mode == "503" else (500, "InternalError")
                    return self._answer(code, f"<Error><Code>{name}</Code><Message>x</Message></Error>".encode())
                bucket, _, key = unquote(self.path.split("?", 1)[0].lstrip("/")).partition("/")
                body = outer.objects.get(key) if bucket == BUCKET else None
                if body is None:
                    return self._answer(404, b"<Error><Code>NoSuchKey</Code><Message>none</Message></Error>")
                return self._answer(200, body)

        self.server = _Http(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        self.release.set()
        self.server.shutdown()
        self.server.server_close()


@contextlib.contextmanager
def unanswered_endpoint():
    """An address that never answers a new connection, as S3 behind a firewall that drops packets: a listener that
    accepts nothing and whose queue is full (macOS queues about 128 first, Linux 1)."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(0)
    port = listener.getsockname()[1]
    filling: list[socket.socket] = []
    try:
        for _ in range(2048):
            s = socket.socket()
            s.setblocking(False)
            with contextlib.suppress(BlockingIOError):
                s.connect(("127.0.0.1", port))
            filling.append(s)
            _, writable, _ = select.select([], [s], [], 0.2)
            if not writable:
                break
        else:
            pytest.skip("the listener's queue never filled on this machine")
        yield f"http://127.0.0.1:{port}"
    finally:
        for s in filling:
            s.close()
        listener.close()


@pytest.fixture
def real_client(monkeypatch):
    """U3's real ``_get_object`` and ``_new_client`` (its real configuration), pointed at a local endpoint through the
    environment as botocore reads it (``AWS_ENDPOINT_URL_S3``). Returns ``use(url)``; ``sent`` lists every HTTP attempt
    the client made (botocore's ``before-send``, once for each attempt)."""
    sent: list[str] = []
    servers: list[LocalS3] = []
    for name in ("AWS_MAX_ATTEMPTS", "AWS_RETRY_MODE", "AWS_PROFILE", "AWS_CONFIG_FILE"):
        monkeypatch.delenv(name, raising=False)

    def new_client():
        client = REAL_NEW_CLIENT()
        client.meta.events.register("before-send.s3.GetObject", lambda request, **_: sent.append(request.url))
        return client

    def use(url: str) -> None:
        monkeypatch.setenv("AWS_ENDPOINT_URL_S3", url)
        monkeypatch.setattr(sb, "_get_object", REAL_GET_OBJECT)
        monkeypatch.setattr(sb, "_new_client", new_client)
        monkeypatch.setattr(sb.settings, "aws_access_key_id", "local-test")
        monkeypatch.setattr(sb.settings, "aws_secret_access_key", "local-test")

    def serve(**kwargs: Any) -> LocalS3:
        server = LocalS3(**kwargs)
        servers.append(server)
        use(server.url)
        return server

    yield SimpleNamespace(use=use, serve=serve, sent=sent)
    for server in servers:
        server.stop()


def objects_of(w: Any) -> dict[str, bytes]:
    return {key: value.encode("utf-8") for key, value in w.s3.objects.items()}


# --- the client and the limits --------------------------------------------------------------------------------------------


def test_u3_has_its_own_client_with_short_timeouts_and_one_attempt(monkeypatch):
    from app.services import s3 as shared_s3

    for name in ("AWS_MAX_ATTEMPTS", "AWS_RETRY_MODE"):
        monkeypatch.setenv(name, {"AWS_MAX_ATTEMPTS": "10", "AWS_RETRY_MODE": "legacy"}[name])  # explicit config wins
    client = sb._new_client()
    config = client.meta.config
    assert (config.connect_timeout, config.read_timeout) == (2.0, 5.0)
    assert config.retries == {"total_max_attempts": 1, "mode": "standard"}
    assert config.max_pool_connections == sb.S3_THREADS
    assert client.meta.region_name == sb.settings.aws_region
    assert client is not shared_s3._s3_client


def test_the_limits_fit_the_deadline():
    assert (sb.S3_THREADS, sb.S3_KEEP_FREE, sb.S3_CONNECT_TIMEOUT, sb.S3_READ_TIMEOUT, sb.S3_ATTEMPTS) == (16, 4, 2.0, 5.0, 1)
    assert sb.READS_AT_ONCE == 8 and sb.THREAD_NAME == "rc3-binding-s3" and sb.CONFIG_ERROR_EVERY_SECONDS == 3600.0
    # One attempt on one address that S3 never answers ends inside the reads' share of the deadline. Not a bound on a
    # read: the connect timeout is for each address in turn, the read timeout for each silence (the binding's own
    # deadline is the bound; test_with_u3s_real_limits_... shows both timeouts applied).
    assert sb.S3_CONNECT_TIMEOUT + sb.S3_READ_TIMEOUT < sb.TIMEOUT_SECONDS - sb.WRITE_RESERVE
    # Two bindings can read at full speed while S3_KEEP_FREE slots stay for others' first reads.
    assert sb.S3_THREADS >= sb.READS_AT_ONCE + sb.S3_KEEP_FREE


@pytest.mark.asyncio
async def test_the_client_is_made_once_in_a_pool_thread_and_kept(monkeypatch, real_client):
    w = world(monkeypatch)
    made: list[str] = []

    def new_client():
        made.append(threading.current_thread().name)
        return REAL_NEW_CLIENT()

    real_client.serve(objects=objects_of(w))
    monkeypatch.setattr(sb, "_new_client", new_client)
    assert await w.bind() == sb.WRITTEN
    w.db.docs.clear()
    assert await w.bind() == sb.WRITTEN
    assert len(made) == 1 and made[0].startswith(sb.THREAD_NAME)  # never on the event loop's thread


# --- dedicated executor, shared executor untouched --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_every_s3_read_runs_in_u3s_own_threads_and_none_in_the_default_executor(monkeypatch):
    w = world(monkeypatch)
    with default_executor(Shared(4)) as shared:
        assert await w.bind() == sb.WRITTEN
    assert w.s3.threads and all(name.startswith(sb.THREAD_NAME + "_") for name in w.s3.threads)
    assert shared.names == ["bind"]  # the binding's computation (no I/O) is all the default executor ever ran
    assert stored_without_time(w) == w.expected()


@pytest.mark.asyncio
async def test_the_pool_is_made_once_for_the_process_not_for_each_run(monkeypatch):
    w = many(monkeypatch, 3)
    made: list[Any] = []
    real = sb.ThreadPoolExecutor

    def executor(*args, **kwargs):
        made.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(sb, "ThreadPoolExecutor", executor)
    for job in w.jobs:
        assert await bind(w, job) == sb.WRITTEN
    assert made == [{"max_workers": sb.S3_THREADS, "thread_name_prefix": sb.THREAD_NAME}]


@pytest.mark.asyncio
async def test_stalled_s3_reads_leave_the_default_executor_free(monkeypatch):
    w = many(monkeypatch, 3)
    loop = asyncio.get_running_loop()
    with default_executor(Shared(1)) as shared:  # one thread: a single S3 read in it would block it
        w.s3.stall.clear()
        tasks = [asyncio.create_task(bind(w, job, timeout=1.5, reserve=0.5)) for job in w.jobs]
        await until(lambda: w.s3.in_flight >= 3)
        started = time.monotonic()
        assert await asyncio.wait_for(loop.run_in_executor(None, lambda: "free"), 0.5) == "free"
        assert time.monotonic() - started < 0.2
        assert await asyncio.gather(*tasks) == [sb.TIMED_OUT] * 3
    assert shared.names == ["<lambda>"]  # no S3 read, and no binding (none got its reads) went there
    assert all(name.startswith(sb.THREAD_NAME) for name in w.s3.threads)


# --- capacity ------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_full_pool_skips_the_next_binding_at_once_and_it_reads_nothing(monkeypatch, caplog):
    w = many(monkeypatch, 7)
    lanes = watch_lanes(monkeypatch)
    w.s3.stall.clear()
    held = [8, 4, 1, 1, 1, 1]  # the first grows to READS_AT_ONCE, the second until S3_KEEP_FREE are left, then one each
    tasks = []
    for i, job in enumerate(w.jobs[:6]):
        tasks.append(asyncio.create_task(bind(w, job)))
        await until(lambda i=i: len(lanes) == i + 1 and lanes[i].held == held[i])
    assert sb._POOL.free == 0 and slots_add_up(lanes)
    attempts = len(w.s3.attempts)
    started = time.monotonic()
    assert await bind(w, w.jobs[6]) == sb.SKIPPED
    assert time.monotonic() - started < 0.5  # at once: no wait for a slot (a loose bound: the machine may be loaded)
    assert len(w.s3.attempts) == attempts and lanes[6].held == 0  # it began no read
    assert f"{w.jobs[6].id}: no S3 capacity (all 16 S3 threads are taken); skipped at once" in caplog.text
    w.s3.stall.set()
    assert await asyncio.gather(*tasks) == [sb.WRITTEN] * 6
    assert all(stored_of(w, job) == w.expected() for job in w.jobs[:6]) and stored_of(w, w.jobs[6]) is None
    await until(lambda: sb._POOL.free == sb.S3_THREADS)  # a thread gives its slot back just after its result
    assert [lane.held for lane in lanes] == [0] * 7


@pytest.mark.asyncio
async def test_a_binding_refused_once_begins_no_read_even_when_slots_free_up(monkeypatch):
    pool = sb._Pool(4)
    try:
        pool.free = 0
        lane = sb._Lane(pool)
        with pytest.raises(sb._NoCapacity):
            await lane._take()
        pool.free = 4
        with pytest.raises(sb._NoCapacity):
            await lane._take()
        assert (pool.free, lane.held, lane.busy) == (4, 0, 0)
        lane.close()
        assert pool.free == 4
    finally:
        pool.executor.shutdown()


@pytest.mark.asyncio
async def test_after_a_failed_read_no_read_of_the_binding_begins(monkeypatch):
    monkeypatch.setattr(sb, "S3_KEEP_FREE", 0)
    pool = sb._Pool(4)
    try:
        lane = sb._Lane(pool)
        await lane._take()
        lane.fail("chunk-0001: AccessDenied")
        with pytest.raises(sb._Temporary, match="chunk-0001: AccessDenied"):
            await lane._take()
        assert (pool.free, lane.held, lane.busy) == (3, 1, 1)
        lane._ended()
        lane.close()
        assert (pool.free, lane.held, lane.busy) == (4, 0, 0)
    finally:
        pool.executor.shutdown()


@pytest.mark.asyncio
async def test_a_binding_holding_slots_waits_for_its_own_instead_of_being_skipped(monkeypatch):
    pool = sb._Pool(sb.S3_THREADS)
    try:
        first, second = sb._Lane(pool), sb._Lane(pool)
        for _ in range(8):
            await first._take()
        for _ in range(4):
            await second._take()
        assert (first.held, second.held, pool.free) == (8, 4, sb.S3_KEEP_FREE)
        waiting = asyncio.create_task(second._take())  # it may not grow, and it is not refused: it waits
        await asyncio.sleep(0.05)
        assert not waiting.done()
        second._ended()  # one of its own threads ends: the waiting read takes that slot
        await asyncio.wait_for(waiting, 1)
        assert (second.held, second.busy, pool.free) == (4, 4, sb.S3_KEEP_FREE)
        for lane in (first, second):
            for _ in range(lane.busy):
                lane._ended()
            lane.close()
        assert pool.free == sb.S3_THREADS
    finally:
        pool.executor.shutdown()


@pytest.mark.asyncio
async def test_a_binding_reuses_its_own_ended_slot_before_taking_another(monkeypatch):
    monkeypatch.setattr(sb, "S3_KEEP_FREE", 0)
    pool = sb._Pool(4)
    try:
        lane = sb._Lane(pool)
        await lane._take()
        lane._ended()
        await asyncio.sleep(0)  # the slot's release reaches the loop
        await lane._take()
        assert (lane.held, lane.busy, pool.free) == (1, 1, 3)  # its own slot again, none more from the pool
        lane._ended()
        lane.close()
        assert pool.free == 4
    finally:
        pool.executor.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("with_an_ended_slot", [False, True])
async def test_a_closed_binding_begins_no_read(monkeypatch, with_an_ended_slot):
    monkeypatch.setattr(sb, "S3_KEEP_FREE", 0)
    pool = sb._Pool(4)
    try:
        lane = sb._Lane(pool)
        if with_an_ended_slot:  # the path through its own ended slot
            await lane._take()
            lane._ended()
            await asyncio.sleep(0)
        lane.close()
        with pytest.raises(sb._Temporary, match="the binding's reads are over"):
            await lane._take()
        assert (pool.free, lane.held, lane.busy) == (4, 0, 0)
    finally:
        pool.executor.shutdown()


def test_a_slot_is_never_given_back_twice_when_close_and_a_closed_loop_meet():
    """The thread's end finds the binding open, ``close`` runs before the thread reaches the loop, and the loop is closed:
    ``close`` gave the slot back already, so the thread must not."""
    pool = sb._Pool(2)
    try:
        lane = sb._Lane.__new__(sb._Lane)
        lane.pool, lane.held, lane.busy, lane.closed, lane.refused, lane.failure = pool, 1, 1, False, False, None
        lane.idle = SimpleNamespace(release=lambda: None)
        pool.free = 1

        def closing_then_closed(*_):
            lane.close()
            raise RuntimeError("Event loop is closed")

        lane.loop = SimpleNamespace(call_soon_threadsafe=closing_then_closed)
        lane._ended()
        assert (pool.free, lane.held, lane.busy) == (2, 0, 0)
    finally:
        pool.executor.shutdown()


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [_client_error("SlowDown"), ConnectTimeoutError(endpoint_url="https://s3")],
                         ids=["throttled", "connect_timeout"])
async def test_a_failing_read_that_ends_last_still_writes_nothing(monkeypatch, caplog, error):
    """No later read is left to carry the failure on: the read itself must make it a skip, never a missing input that
    would be written as a lasting refusal."""
    w = world(monkeypatch)
    key = f"mithril/{PROJECT}/id-converter/source.txt"
    w.s3.delays[key] = 0.3
    w.s3.fails[key] = error
    assert await w.bind() == sb.SKIPPED
    assert len(w.s3.reads) == 2 * len(w.chunks) + 1  # every other read had begun, and ended, before it failed
    assert w.stored() is None and w.db.writes == []
    assert f"a read failed ({key}: {type(error).__name__})" in caplog.text


def test_shutdown_stops_the_pool_without_waiting_for_a_stalled_read():
    pool = sb._pool()
    stalled = threading.Event()
    pool.executor.submit(stalled.wait, 5)  # a read that S3 never answers
    try:
        started = time.monotonic()
        sb.shutdown()
        assert time.monotonic() - started < 0.5  # the worker is never held by it
        assert sb._POOL is None and pool.executor._shutdown
        with pytest.raises(RuntimeError):
            pool.executor.submit(int)
        assert sb._pool() is not pool  # the next binding makes a new pool
    finally:
        stalled.set()
        sb.shutdown(wait=True)


# --- timeouts and attempts, real botocore against real sockets ------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_connection_s3_never_answers_ends_at_the_connect_timeout_after_one_attempt(monkeypatch, real_client, caplog):
    w = world(monkeypatch)
    monkeypatch.setattr(sb, "S3_CONNECT_TIMEOUT", 0.3)
    with unanswered_endpoint() as url:
        real_client.use(url)
        started = time.monotonic()
        assert await w.bind() == sb.SKIPPED
        elapsed = time.monotonic() - started
    assert 0.3 <= elapsed < 2.0
    assert "ConnectTimeoutError" in caplog.text and "nothing is written" in caplog.text
    assert 1 <= len(real_client.sent) <= sb.READS_AT_ONCE and len(set(real_client.sent)) == len(real_client.sent)
    assert w.stored() is None and w.db.writes == []


@pytest.mark.asyncio
async def test_s3_silent_on_an_open_connection_ends_at_the_read_timeout_after_one_attempt(monkeypatch, real_client, caplog):
    w = world(monkeypatch)
    monkeypatch.setattr(sb, "S3_READ_TIMEOUT", 0.3)
    server = real_client.serve(mode="silent")
    started = time.monotonic()
    assert await w.bind() == sb.SKIPPED
    elapsed = time.monotonic() - started
    sent = list(real_client.sent)  # every HTTP attempt the client made, by the time the binding returned
    assert 0.3 <= elapsed < 2.0
    assert "ReadTimeoutError" in caplog.text
    # One attempt for each object, by the client's own record: no retry, and at most one read for each slot.
    assert 1 <= len(sent) <= sb.READS_AT_ONCE and len(set(sent)) == len(sent)
    # No GET after the binding returned: once every work item of the pool is over, none can come, and none came.
    await until(lambda: sb._POOL.free == sb.S3_THREADS)
    assert real_client.sent == sent
    # Every attempt reached the server, exactly once (a connection can still be on its way when the binding returns).
    await until(lambda: len(server.requests) >= len(sent), timeout=3)
    assert sorted(server.requests) == sorted(urlsplit(url)._replace(scheme="", netloc="").geturl() for url in sent)
    assert len(set(server.requests)) == len(server.requests)
    assert w.stored() is None


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["503", "500", "drop"], ids=["throttled", "server_error", "connection_dropped"])
@pytest.mark.parametrize("environment", [{}, {"AWS_MAX_ATTEMPTS": "10", "AWS_RETRY_MODE": "legacy"}],
                         ids=["plain", "retries_asked_by_the_environment"])
async def test_nothing_is_ever_retried(monkeypatch, real_client, caplog, mode, environment):
    w = world(monkeypatch)
    server = real_client.serve(objects=objects_of(w), mode=mode)
    for name, value in environment.items():
        monkeypatch.setenv(name, value)
    assert await w.bind() == sb.SKIPPED
    assert server.requests and len(set(server.requests)) == len(server.requests)  # each object asked for once
    assert len(server.requests) <= sb.READS_AT_ONCE and w.stored() is None
    assert "a read failed" in caplog.text


def test_the_retry_counter_would_see_retries(monkeypatch):
    """Control: botocore's default client (as ``app.services.s3`` makes it) does retry the same 503 the U3 client never
    retries, so one request in the test above is U3's limit and not a blind counter."""
    server = LocalS3(mode="503")
    try:
        client = boto3.session.Session().client("s3", region_name="ap-northeast-2", aws_access_key_id="local-test",
                                                aws_secret_access_key="local-test", endpoint_url=server.url)
        with pytest.raises(Exception):
            client.get_object(Bucket=BUCKET, Key="mithril/p1/x.txt")
        assert len(server.requests) > 1
    finally:
        server.stop()


@pytest.mark.asyncio
async def test_with_a_working_s3_the_real_client_binds_exactly_as_the_fake(monkeypatch, real_client):
    w = world(monkeypatch)
    objects = objects_of(w)
    del objects[report_key(2)]  # a real 404 NoSuchKey: a missing input, as before
    objects[chunk_key(5)] = b"\xff\xfe"  # bytes that are not UTF-8: a missing input
    server = real_client.serve(objects=objects)
    assert await w.bind() == sb.WRITTEN
    assert stored_without_time(w)["reason"] == tc.REPORT_INCOMPLETE
    assert len(set(server.requests)) == len(server.requests) == 2 * len(w.chunks) + 1
    sb.shutdown(wait=True)  # a new pool, so a new client for the second server
    w2 = world(monkeypatch)
    server2 = real_client.serve(objects=objects_of(w2))
    assert await w2.bind() == sb.WRITTEN and stored_without_time(w2) == w2.expected()
    assert stored_without_time(w2)["status"] == tc.VERIFIED and len(server2.requests) == 2 * len(w2.chunks) + 1


@pytest.mark.slow
@pytest.mark.asyncio
async def test_with_u3s_real_limits_a_stalled_s3_is_given_up_well_inside_the_deadline(monkeypatch, real_client, caplog):
    """The real 2 s and 5 s, one attempt: silence on the connection ends at about 5 s, a connection never answered at
    about 2 s; both far inside the reads' 15 s, and every thread has ended by then (its slot back)."""
    w = world(monkeypatch)
    real_client.serve(mode="silent")
    started = time.monotonic()
    assert await w.bind() == sb.SKIPPED
    silent = time.monotonic() - started
    await until(lambda: sb._POOL.free == sb.S3_THREADS, timeout=2)
    w2 = world(monkeypatch)
    with unanswered_endpoint() as url:
        real_client.use(url)
        sb.shutdown(wait=True)  # a new pool, so a new client for the new endpoint
        started = time.monotonic()
        assert await w2.bind() == sb.SKIPPED
        unanswered = time.monotonic() - started
        await until(lambda: sb._POOL.free == sb.S3_THREADS, timeout=2)
    assert 5.0 <= silent < 7.0 and 2.0 <= unanswered < 4.0
    assert "ReadTimeoutError" in caplog.text and "ConnectTimeoutError" in caplog.text


# --- widening, giving back, stopping (review 1, F1 and F2) ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_binding_that_began_narrow_widens_once_others_finish(monkeypatch):
    """Review 1, F1 (P1): three runs at once on a slow but healthy S3. The third begins with one slot; when the first two
    are done it must take more, not read its 83 objects one by one."""
    w = many(monkeypatch, 3, size=200)  # 41 chunks: 83 reads each
    lanes = watch_lanes(monkeypatch)
    w.s3.delay = 0.04
    started = time.monotonic()
    assert await asyncio.gather(*(bind(w, job) for job in w.jobs)) == [sb.WRITTEN] * 3
    took = time.monotonic() - started
    narrow = min(lanes, key=lambda lane: lane.first_busy)
    assert narrow.first_busy == 1 and narrow.most_busy >= 4  # it began with one slot and widened
    assert took < 2.0  # one slot all along would take 83 x 0.04 = 3.3 s
    assert all(stored_of(w, job) == w.expected() for job in w.jobs)
    await until(lambda: sb._POOL.free == sb.S3_THREADS)


@pytest.mark.asyncio
async def test_a_waiting_read_that_wins_a_slot_takes_more_for_the_others_waiting(monkeypatch):
    pool = sb._Pool(sb.S3_THREADS)
    try:
        lane = sb._Lane(pool)
        await lane._take()
        pool.free = sb.S3_KEEP_FREE  # the others hold the rest: this one may not grow
        waiting = [asyncio.create_task(lane._take()) for _ in range(3)]
        await asyncio.sleep(0.01)
        assert lane.waiting == 3 and not any(t.done() for t in waiting)
        pool.free += 8  # the others finish
        lane._ended()  # this binding's read ends: the next waiting read wins its slot, and widens for the other two
        await asyncio.wait_for(asyncio.gather(*waiting), 1)
        assert (lane.held, lane.busy, lane.waiting, pool.free) == (3, 3, 0, sb.S3_KEEP_FREE + 8 - 2)
        for _ in range(3):
            lane._ended()
        lane.close()
        assert pool.free == sb.S3_KEEP_FREE + 8 + 1  # every slot it held is back
    finally:
        pool.executor.shutdown()


@pytest.mark.asyncio
async def test_a_slot_nobody_waits_for_goes_back_to_the_pool_except_the_last(monkeypatch):
    monkeypatch.setattr(sb, "S3_KEEP_FREE", 0)
    pool = sb._Pool(8)
    try:
        lane = sb._Lane(pool)
        for _ in range(3):
            await lane._take()
        assert (lane.held, pool.free) == (3, 5)
        for held in (2, 1, 1):
            lane._ended()
            await asyncio.sleep(0)  # the slot's return reaches the loop
            assert (lane.held, pool.free) == (held, 8 - held)
            assert lane.unclaimed == lane.held - lane.busy  # a permit for each of its free slots, no more
        assert not lane.idle.locked()  # the last one is kept, free, for the binding's next read
        lane.close()
        assert pool.free == 8
    finally:
        pool.executor.shutdown()


@pytest.mark.asyncio
async def test_no_read_begins_once_the_bindings_deadline_has_fired(monkeypatch):
    """Review 1, F2 (P7): reads stalled until the very moment of the deadline. A thread that ends then frees a slot, and
    a waiting read can wake before the cancellation reaches it: once the binding is being cancelled, none may begin."""
    fired: list[float] = []
    deadlines: list[float] = []

    class Aio:
        def __getattr__(self, name):
            return getattr(asyncio, name)

        def timeout(self, delay):
            deadlines.append(asyncio.get_running_loop().time() + delay)
            manager = asyncio.timeout(delay)
            real = manager._on_timeout

            def on_timeout():
                fired.append(time.monotonic())
                real()
            manager._on_timeout = on_timeout
            return manager

    monkeypatch.setattr(sb, "asyncio", Aio())
    loop = asyncio.get_running_loop()
    rng = random.Random(7)
    late: list[float] = []
    for _ in range(12):
        sb.shutdown(wait=True)
        w = world(monkeypatch)
        starts: list[float] = []
        stall = threading.Event()

        def get(client_of, bucket, key, starts=starts, stall=stall, w=w):
            starts.append(time.monotonic())
            stall.wait(5)
            return w.s3.objects[key].encode("utf-8")
        monkeypatch.setattr(sb, "_get_object", get)
        deadlines.clear()
        task = asyncio.create_task(w.bind(timeout=0.3, reserve=0.1))
        await asyncio.sleep(0.05)
        loop.call_at(deadlines[0] + rng.uniform(-0.001, 0.003), stall.set)
        assert await task == sb.TIMED_OUT
        await until(lambda: sb._POOL.free == sb.S3_THREADS)
        late += [start - fired[-1] for start in starts if start > fired[-1]]
        assert w.db.writes == [] and w.runs.db_used == 0
    assert late == []


class Stopping:
    """A binding task being cancelled, as ``_Lane.owner`` sees it."""

    def cancelling(self) -> int:
        return 1


@pytest.mark.asyncio
async def test_a_binding_being_stopped_begins_no_read(monkeypatch):
    monkeypatch.setattr(sb, "S3_KEEP_FREE", 0)
    pool = sb._Pool(4)
    try:
        lane = sb._Lane(pool)
        await lane._take()
        lane._ended()
        await asyncio.sleep(0)  # one free slot of its own, and three in the pool: both paths of _take
        lane.owner, lane.base = Stopping(), 0
        for _ in range(2):
            with pytest.raises(sb._Temporary, match="the binding is being stopped"):
                await lane._take()
        assert (lane.held, lane.busy, pool.free) == (1, 0, 3)
        lane.close()
        assert pool.free == 4
    finally:
        pool.executor.shutdown()


@pytest.mark.asyncio
async def test_a_work_item_reached_once_its_binding_is_being_stopped_makes_no_request():
    pool = sb._Pool(2)
    try:
        lane = sb._Lane(pool)
        await lane._take()
        lane.owner, lane.base = Stopping(), 0
        asked: list[Any] = []
        result = asyncio.get_running_loop().create_future()
        lane._call(result, lambda *args: asked.append(args) or b"x", ("bucket", "key"))
        with pytest.raises(sb._Temporary, match="the binding is being stopped"):
            await asyncio.wait_for(result, 1)  # settled, never left hanging
        assert asked == [] and lane.busy == 0
        lane.close()
        assert pool.free == 2
    finally:
        pool.executor.shutdown()


@pytest.mark.asyncio
async def test_a_cancellation_the_worker_swallowed_before_the_binding_does_not_stop_it(monkeypatch):
    """Review 2, N1: ``stopping`` counts only cancellations that come after the binding began."""
    w = world(monkeypatch)

    async def worker():
        try:
            asyncio.current_task().cancel()
            await asyncio.sleep(0)
        except asyncio.CancelledError:
            pass  # swallowed, without uncancel(): cancelling() stays 1
        assert asyncio.current_task().cancelling() == 1
        return await w.bind()

    assert await asyncio.create_task(worker()) == sb.WRITTEN
    assert stored_without_time(w) == w.expected()


@pytest.mark.asyncio
async def test_the_first_failure_and_its_cause_stop_every_later_read():
    pool = sb._Pool(2)
    try:
        lane = sb._Lane(pool)
        lane.fail("chunk-0001.txt: ClientError", "AccessDenied")
        lane.fail("chunk-0002.txt: ReadTimeoutError", None)  # a later one changes nothing
        with pytest.raises(sb._Temporary, match="chunk-0001.txt: ClientError") as raised:
            await lane._take()
        assert raised.value.code == "AccessDenied"  # so the binding is still reported as a set-up error
    finally:
        pool.executor.shutdown()


@pytest.mark.asyncio
async def test_a_slot_back_after_close_is_never_given_twice():
    pool = sb._Pool(4)
    try:
        lane = sb._Lane(pool)
        lane.held = lane.busy = 3
        pool.free = 1
        lane._ended()  # a thread's end: its slot's return is on its way to the loop
        lane.close()  # and the binding's reads end first: close gives back that slot
        assert (lane.held, pool.free) == (2, 2)
        await asyncio.sleep(0)  # the return reaches the loop: nothing more
        assert (lane.held, pool.free) == (2, 2)
        lane._ended()
        lane._ended()
        assert (lane.held, lane.busy, pool.free) == (0, 0, 4)
    finally:
        pool.executor.shutdown()


# --- what an outage, or a wrong set-up, reports ------------------------------------------------------------------------------


def errors_of(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]


@pytest.mark.asyncio
async def test_a_lasting_misconfiguration_is_an_error_once_an_hour(monkeypatch, caplog):
    clock = [1000.0]
    monkeypatch.setattr(sb, "_now", lambda: clock[0])
    w = many(monkeypatch, 4)
    for key in w.s3.objects:
        w.s3.fails[key] = _client_error("AccessDenied")
    assert [await bind(w, job) for job in w.jobs[:3]] == [sb.SKIPPED] * 3
    assert len(errors_of(caplog)) == 1 and "S3 says AccessDenied: U3's S3 set-up is wrong" in errors_of(caplog)[0]
    assert "a read failed (" in errors_of(caplog)[0]
    assert sum(r.levelno == logging.WARNING and r.name == U3_LOGGER for r in caplog.records) == 2  # the other two
    clock[0] += sb.CONFIG_ERROR_EVERY_SECONDS
    assert await bind(w, w.jobs[3]) == sb.SKIPPED
    assert len(errors_of(caplog)) == 2  # an hour later, once more


SET_UP_ERRORS = ["AccessDenied", "AllAccessDisabled", "AccountProblem", "InvalidAccessKeyId", "SignatureDoesNotMatch",
                 "InvalidToken", "ExpiredToken", "TokenRefreshRequired", "NoSuchBucket", "InvalidBucketName",
                 "PermanentRedirect", "AuthorizationHeaderMalformed"]


def test_the_set_up_errors_are_these():
    assert sb.CONFIG_ERRORS == frozenset(SET_UP_ERRORS + ["NoCredentialsError", "PartialCredentialsError", "PICTURES_BUCKET"])


@pytest.mark.asyncio
@pytest.mark.parametrize("error,code", [(_client_error(c), c) for c in SET_UP_ERRORS] + [
    (NoCredentialsError(), "NoCredentialsError"),
    (PartialCredentialsError(provider="env", cred_var="AWS_SECRET_ACCESS_KEY"), "PartialCredentialsError")])
async def test_every_set_up_error_is_reported(monkeypatch, caplog, error, code):
    w = world(monkeypatch)
    w.s3.fails[chunk_key(0)] = error
    assert await w.bind() == sb.SKIPPED
    assert [m.split("S3 says ")[1].split(":")[0] for m in errors_of(caplog)] == [code]


@pytest.mark.asyncio
@pytest.mark.parametrize("error,code", [
    (_client_error("NoSuchBucket"), "NoSuchBucket"), (_client_error("InvalidAccessKeyId"), "InvalidAccessKeyId"),
    (_client_error("SignatureDoesNotMatch"), "SignatureDoesNotMatch"), (NoCredentialsError(), "NoCredentialsError")])
async def test_each_kind_of_misconfiguration_is_reported_on_its_own(monkeypatch, caplog, error, code):
    w = many(monkeypatch, 2)
    for key in w.s3.objects:
        w.s3.fails[key] = _client_error("AccessDenied")
    assert await bind(w, w.jobs[0]) == sb.SKIPPED
    for key in w.s3.objects:
        w.s3.fails[key] = error
    assert await bind(w, w.jobs[1]) == sb.SKIPPED
    assert [m.split("S3 says ")[1].split(":")[0] for m in errors_of(caplog)] == ["AccessDenied", code]


@pytest.mark.asyncio
async def test_no_pictures_bucket_is_an_error_too(monkeypatch, caplog):
    w = world(monkeypatch)
    monkeypatch.setattr(sb.settings, "pictures_bucket", "")
    assert await w.bind() == sb.SKIPPED and await w.bind() == sb.SKIPPED
    assert len(errors_of(caplog)) == 1 and "PICTURES_BUCKET is not configured" in errors_of(caplog)[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [_client_error("SlowDown"), _client_error("InternalError"), _client_error("503"),
                                   ConnectTimeoutError(endpoint_url="https://s3"), ReadTimeoutError(endpoint_url="https://s3"),
                                   OSError("reset")], ids=["throttled", "s3_internal", "bare_503", "connect", "read", "os"])
async def test_an_outage_or_throttling_is_never_an_error(monkeypatch, caplog, error):
    w = many(monkeypatch, 3)
    for key in w.s3.objects:
        w.s3.fails[key] = error
    assert [await bind(w, job) for job in w.jobs] == [sb.SKIPPED] * 3
    assert errors_of(caplog) == []


@pytest.mark.asyncio
async def test_missing_objects_are_never_an_error(monkeypatch, caplog):
    w = world(monkeypatch)
    del w.s3.objects[report_key(1)], w.s3.objects[chunk_key(2)]
    assert await w.bind() == sb.WRITTEN and errors_of(caplog) == []


# --- several runs at once, repeated outages ------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_six_script_runs_at_once_each_bind_once_within_the_pool(monkeypatch):
    w = many(monkeypatch, 6, size=300)
    lanes = watch_lanes(monkeypatch)
    w.s3.delay = 0.01
    assert await asyncio.gather(*(bind(w, job) for job in w.jobs)) == [sb.WRITTEN] * 6
    assert all(stored_of(w, job) == w.expected() for job in w.jobs) and len(w.db.writes) == 6
    assert w.s3.most_in_flight <= sb.S3_THREADS and max(lane.most_busy for lane in lanes) <= sb.READS_AT_ONCE
    assert len(lanes) == 6 and slots_add_up(lanes)
    await until(lambda: sb._POOL.free == sb.S3_THREADS)


@pytest.mark.asyncio
async def test_two_runs_of_the_same_script_at_once_still_leave_one_binding(monkeypatch):
    w = world(monkeypatch)
    w.s3.delay = 0.01
    assert sorted(await asyncio.gather(w.bind(), w.bind())) == sorted([sb.WRITTEN, sb.EQUAL])
    assert stored_without_time(w) == w.expected() and len(w.db.writes) == 1


@pytest.mark.asyncio
async def test_repeated_timeouts_never_grow_the_pool_or_its_queue_and_later_runs_skip_at_once(monkeypatch):
    w = many(monkeypatch, 20)
    w.s3.stall.clear()  # S3 stalls for good: every read's thread stays on
    baseline = threading.active_count()
    outcomes, took = [], []
    for job in w.jobs:
        started = time.monotonic()
        outcomes.append(await bind(w, job, timeout=0.4, reserve=0.2))
        took.append(time.monotonic() - started)
        pool = sb._POOL
        assert len(pool.executor._threads) <= sb.S3_THREADS and pool.executor._work_queue.qsize() == 0
        assert threading.active_count() - baseline <= sb.S3_THREADS
    # 8 + 4 + 1 + 1 + 1 + 1 stalled threads fill the pool; from then on a run is skipped before any read.
    assert outcomes == [sb.TIMED_OUT] * 6 + [sb.SKIPPED] * 14
    assert max(took[6:]) < 0.5 and len(w.s3.reads) == sb.S3_THREADS  # at once and without a read (loose bound)
    w.s3.stall.set()
    await until(lambda: sb._POOL.free == sb.S3_THREADS)
    assert w.db.writes == [] and w.runs.db_used == 0
    after = SimpleNamespace(id="run-after", project_id=PROJECT, rc3_provenance=copy.deepcopy(w.job.rc3_provenance))
    assert await bind(w, after) == sb.WRITTEN  # capacity is back


@pytest.mark.asyncio
async def test_slots_always_add_up_under_random_delays_failures_timeouts_and_cancellations(monkeypatch):
    rng = random.Random(20261126)
    lanes = watch_lanes(monkeypatch)
    for _ in range(20):
        w = many(monkeypatch, 5, size=rng.choice([200, 500, 1000]))
        keys = list(w.s3.objects)
        for key in rng.sample(keys, rng.randint(0, 3)):
            w.s3.fails[key] = rng.choice([_client_error("SlowDown"), ReadTimeoutError(endpoint_url="https://s3"),
                                          ConnectTimeoutError(endpoint_url="https://s3")])
        for key in rng.sample(keys, rng.randint(0, len(keys))):
            w.s3.delays[key] = rng.choice([0.0, 0.002, 0.01, 0.05])
        tasks = [asyncio.create_task(bind(w, job, timeout=rng.choice([0.1, 0.3, 1.0]), reserve=0.05)) for job in w.jobs]
        for _ in range(rng.randint(0, 2)):
            await asyncio.sleep(rng.choice([0.0, 0.01, 0.05]))
            rng.choice(tasks).cancel()
            assert slots_add_up(lanes)
        results = await asyncio.gather(*tasks, return_exceptions=True)
        assert all(r in (sb.WRITTEN, sb.SKIPPED, sb.TIMED_OUT) or isinstance(r, asyncio.CancelledError) for r in results)
        assert slots_add_up(lanes)
    await until(lambda: sb._POOL.free == sb.S3_THREADS)
    assert all(lane.closed and lane.held == lane.busy == 0 for lane in lanes)


# --- cancellation, late results, the end of a loop or of the pool ------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_cancelled_binding_gives_back_every_slot_as_its_threads_end(monkeypatch):
    w = world(monkeypatch)
    lanes = watch_lanes(monkeypatch)
    w.s3.stall.clear()
    task = asyncio.create_task(w.bind())
    await until(lambda: lanes and lanes[0].busy == sb.READS_AT_ONCE)  # 8 threads stalled; the other reads wait their turn
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    lane = lanes[0]
    assert lane.closed and lane.held == lane.busy == sb.READS_AT_ONCE and sb._POOL.free == sb.S3_THREADS - sb.READS_AT_ONCE
    w.s3.stall.set()
    await until(lambda: sb._POOL.free == sb.S3_THREADS)
    assert lane.held == lane.busy == 0 and len(w.s3.reads) == sb.READS_AT_ONCE and w.stored() is None


@pytest.mark.asyncio
async def test_a_read_queued_when_its_binding_gives_up_keeps_its_slot_until_a_thread_passes_over_it(monkeypatch):
    """The case Python 3.11 showed: items waiting in the executor's queue (here behind one stalled thread) whose binding
    times out. None is cancelled from outside: each keeps its slot, so the queue never holds more items than there are
    slots, and once a thread reaches it, it makes no request and gives the slot back."""
    w = world(monkeypatch)
    pool = sb._pool()
    pool.executor.shutdown(wait=True)
    pool.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=sb.THREAD_NAME)  # one thread for eight slots
    w.s3.stall.clear()
    assert await w.bind(timeout=0.4, reserve=0.2) == sb.TIMED_OUT
    assert len(w.s3.attempts) == 1  # one read reached the stalled thread; seven wait in the queue
    assert pool.free == sb.S3_THREADS - sb.READS_AT_ONCE and pool.executor._work_queue.qsize() == sb.READS_AT_ONCE - 1
    w.s3.stall.set()
    await until(lambda: pool.free == sb.S3_THREADS)
    assert len(w.s3.attempts) == 1 and pool.executor._work_queue.qsize() == 0  # passed over: no request for them
    assert w.stored() is None and w.db.writes == []


@pytest.mark.asyncio
async def test_reads_that_end_after_the_time_never_lead_to_a_firestore_call(monkeypatch):
    w = world(monkeypatch)
    w.s3.stall.clear()
    assert await w.bind(timeout=0.6, reserve=0.3) == sb.TIMED_OUT
    w.s3.stall.set()  # the stalled reads now end, with good content
    await until(lambda: w.s3.in_flight == 0)
    await asyncio.sleep(0.1)
    assert w.s3.done == sb.READS_AT_ONCE  # they did end, with their content
    assert w.db.writes == [] and w.runs.db_used == 0 and w.stored() is None  # and nothing came of it


def test_a_thread_ending_after_its_loop_closed_gives_its_slot_back_once(monkeypatch):
    monkeypatch.setattr(sb, "S3_KEEP_FREE", 0)
    pool = sb._Pool(2)
    loop = asyncio.new_event_loop()
    try:
        async def two_reads():
            lane = sb._Lane(pool)
            await lane._take()
            await lane._take()
            return lane
        lane = loop.run_until_complete(two_reads())
    finally:
        loop.close()
    assert (pool.free, lane.held, lane.busy) == (0, 2, 2)
    lane._ended()  # a thread ends after the loop has closed: its slot cannot be used by the binding again
    assert (pool.free, lane.held, lane.busy) == (1, 1, 1)
    lane.close()
    lane.close()
    lane._ended()
    assert (pool.free, lane.held, lane.busy) == (2, 0, 0)  # every slot back, none twice
    pool.executor.shutdown()


@pytest.mark.asyncio
async def test_a_pool_shut_down_under_a_binding_skips_it_and_loses_no_slot(monkeypatch, caplog):
    w = world(monkeypatch)
    sb._pool().executor.shutdown(wait=True)  # as at the interpreter's end
    assert await w.bind() == sb.SKIPPED
    assert "RuntimeError" in caplog.text and w.s3.attempts == [] and w.stored() is None
    assert sb._POOL.free == sb.S3_THREADS


def test_a_forked_worker_process_starts_with_a_pool_of_its_own():
    # The module is run from ``sb.__file__`` (as this process has it), not imported anew, so the child runs this very code.
    script = (
        "import importlib, importlib.util, os, sys\n"
        "name, path = 'app.services.rc3_source_binding', sys.argv[1]\n"
        "importlib.import_module('app.services')\n"
        "spec = importlib.util.spec_from_file_location(name, path); sb = importlib.util.module_from_spec(spec)\n"
        "sys.modules[name] = sb; spec.loader.exec_module(sb)\n"
        "parent = sb._pool(); parent.executor.submit(int).result(); sb._REPORTED['AccessDenied'] = 1.0\n"
        "sb._LOCK.acquire()\n"  # held by the parent at the fork, as another thread could
        "pid = os.fork()\n"
        "if pid == 0:\n"
        "    ok = sb._POOL is None and not sb._LOCK.locked() and sb._REPORTED == {} and sb._pool() is not parent\n"
        "    ok = ok and sb._POOL.executor.submit(lambda: 7).result(timeout=5) == 7\n"
        "    os._exit(0 if ok else 3)\n"
        "_, status = os.waitpid(pid, 0)\n"
        "sys.exit(os.waitstatus_to_exitcode(status))\n"
    )
    root = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, "-c", script, sb.__file__], cwd=root, capture_output=True, text=True, timeout=60,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode == 0, done.stderr[-2000:]


# --- what an outage leaves in the logs --------------------------------------------------------------------------------------


class LoopClock:
    """The running event loop's clock, moved by the test alone (testing policy C, X-B2; GATE-FLAKE-1).

    ``asyncio.timeout``, a binding's deadline, reads the loop's clock: while this holds it, a deadline fires only when the
    test moves the clock, never because a slow or loaded machine let the real time run out first. The reads still run in
    U3's real pool threads against the fake S3. Nothing here may wait on the loop's own timers (``asyncio.sleep`` with a
    delay) until the clock is given back."""

    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.now = self.loop.time()

    def __enter__(self) -> LoopClock:
        self.loop.time = lambda: self.now  # an attribute of this loop only: ``_run_once`` and ``call_at`` read it
        return self

    def __exit__(self, *exc: Any) -> None:
        del self.loop.time  # the loop's own clock again

    def advance(self, seconds: float) -> None:
        self.now += seconds


async def begun(task: asyncio.Task, lanes: list[Any], first: int, s3: Any, reads: int) -> None:
    """Until the binding in ``task`` has ended, or every read it can begin has begun: each of its ``reads`` either holds a
    slot whose work item a pool thread has reached (it is in the fake S3, stalled) or waits for one of its binding's own
    slots. Only then may its deadline fire: what the binding holds no longer depends on how fast the machine was."""
    limit = time.monotonic() + 60  # a hang guard only; the outcome never depends on it
    while not task.done():
        mine = lanes[first:]
        if mine:
            lane = mine[0]
            with sb._LOCK:
                handed = sum(each.busy for each in lanes)  # every work item of every binding not yet over
            with s3.lock:
                running = s3.in_flight
            if lane.busy + lane.waiting == reads and running == handed:
                return
        assert time.monotonic() < limit, "the binding never settled"
        time.sleep(0.001)  # the threads' turn; the loop's own timers stay still
        await asyncio.sleep(0)


@pytest.mark.asyncio
@pytest.mark.parametrize("outage", ["stalled_then_failing", "every_read_failing"])
async def test_an_s3_outage_logs_one_warning_for_each_binding_and_no_error(monkeypatch, caplog, outage):
    """No record at ERROR or above (each would be an event in Sentry): not from U3, not from asyncio ("never retrieved"),
    not from concurrent.futures (a callback), not even after the stalled threads end, failing, long after their bindings."""
    caplog.set_level(logging.DEBUG)
    w = many(monkeypatch, 8)
    if outage == "stalled_then_failing":
        w.s3.stall.clear()
    else:
        for key in w.s3.objects:
            w.s3.fails[key] = ConnectTimeoutError(endpoint_url="https://s3.ap-northeast-2.amazonaws.com")
    # GATE-FLAKE-1: the deadline (0.4 - 0.2 s) fires on the loop clock, moved only once every read of the binding has
    # begun, so a loaded machine can no longer let a binding time out before it took its slots (one more binding then
    # found a free slot: 7 TIMED_OUT instead of 6).
    lanes, reads, outcomes = watch_lanes(monkeypatch), len(w.s3.objects), []
    with LoopClock() as clock:
        for job in w.jobs:
            first = len(lanes)
            task = asyncio.ensure_future(bind(w, job, timeout=0.4, reserve=0.2))
            await begun(task, lanes, first, w.s3, reads)
            clock.advance(0.4)  # past this binding's deadline
            outcomes.append(await task)
    if outage == "stalled_then_failing":
        assert outcomes == [sb.TIMED_OUT] * 6 + [sb.SKIPPED] * 2
        for key in w.s3.objects:
            w.s3.fails[key] = ReadTimeoutError(endpoint_url="https://s3")
        w.s3.stall.set()  # the stalled threads end now, each with an error nobody waits for any more
    else:
        assert outcomes == [sb.SKIPPED] * 8
    await until(lambda: sb._POOL.free == sb.S3_THREADS)
    await asyncio.sleep(0.05)
    gc.collect()
    await asyncio.sleep(0.05)
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []
    ours = [r for r in caplog.records if r.name == U3_LOGGER]
    assert len(ours) == len(w.jobs) and all(r.levelno == logging.WARNING for r in ours)
    assert all(r.exc_info is None for r in ours)  # an outage is expected: no stack trace for each run
