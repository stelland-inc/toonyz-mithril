"""M1 U3: the binding writer against a Firestore EMULATOR (``app.services.rc3_source_binding``).

What only Firestore itself can show: that ``create`` keeps the first binding against any number of writers at once, that a
binding reads back exactly as it was written (so an equal rewrite is seen as equal), that a different binding already
there is never overwritten, and that nothing is written outside ``projects/{p}/rc3Runs/{runId}/textBinding/v1`` (the run
document included: its content and its update time stay as they were). **An emulator is not Firestore**: nothing here is
evidence of a real Firestore's behaviour, nor of the security rules (which are not in this repository).

S3 stays faked (``tests/test_rc3_source_binding.py``'s ``world``); the run document is read from the emulator. Skipped
unless ``FIRESTORE_EMULATOR_HOST`` names this machine; each test builds its own client with anonymous credentials and a
``demo-`` project of its own, never through ``get_db``, so it can never reach a real project.

    /opt/homebrew/opt/openjdk@21/bin/java -jar ~/.cache/firebase/emulators/cloud-firestore-emulator-v1.22.0.jar \\
        --host 127.0.0.1 --port 8096 &
    FIRESTORE_EMULATOR_HOST=127.0.0.1:8096 python -m pytest -q -rs tests/test_rc3_source_binding_emulator.py

(A run that skips proves nothing: every test must PASS.)
"""

from __future__ import annotations

import asyncio
import contextvars
import copy
import json
import os
import uuid
from datetime import datetime

import pytest

from app.core import rc3_step3_text_context as tc
from app.services import rc3_source_binding as sb
from tests.test_rc3_source_binding import BINDING, PROJECT, RUN, _client_error, chunk_key, fresh_pool, world  # noqa: F401
from tests.test_rc3_step3_text_context import WORDS, tag

HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
LOCAL = HOST.rsplit(":", 1)[0] in ("localhost", "127.0.0.1", "[::1]")
pytestmark = pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)")
RUN_PATH = f"projects/{PROJECT}/rc3Runs/{RUN}"


def make_client(project: str | None = None):
    from google.auth.credentials import AnonymousCredentials
    from google.cloud import firestore

    assert os.environ.get("FIRESTORE_EMULATOR_HOST") == HOST, "the emulator host changed since these tests were collected"
    project = project or f"demo-rc3b-{uuid.uuid4().hex[:8]}"
    assert project.startswith("demo-")
    return firestore.AsyncClient(project=project, credentials=AnonymousCredentials())


class EmulatorRuns:
    """The run service as the binding writer uses it: the run document, read from the emulator, and the client."""

    def __init__(self, client) -> None:
        self.db = client

    async def get_run(self, project_id: str, run_id: str):
        snapshot = await self.db.document(f"projects/{project_id}/rc3Runs/{run_id}").get()
        return snapshot.to_dict() if snapshot.exists else None


async def everything(client) -> dict[str, tuple[dict, datetime]]:
    """Every document of the demo project, with its update time."""
    out: dict[str, tuple[dict, datetime]] = {}

    async def walk(collection) -> None:
        async for ref in collection.list_documents():
            snapshot = await ref.get()
            if snapshot.exists:
                out[ref.path] = (snapshot.to_dict(), snapshot.update_time)
            async for sub in ref.collections():
                await walk(sub)

    async for collection in client.collections():
        await walk(collection)
    return out


async def seed(client, w) -> None:
    """The run document and its neighbours, as the page and the worker would have left them."""
    await client.document(f"projects/{PROJECT}").set({"title": "synthetic", "ownerId": "u1"})
    await client.document(RUN_PATH).set({**w.run, "model": {"provider": "gemini"}, "calls": [{"stage": "x", "n": 1}]})
    await client.document(f"{RUN_PATH}/calls/c1").set({"stage": "rc3_story_understanding"})
    await client.document(f"projects/{PROJECT}/rc3Runs/run-2").set({"source": {"textDigest": "0" * 64}})
    await client.document(f"projects/{PROJECT}/rc3Runs/run-2/textBinding/v1").set({"status": "unverified", "reason": "X"})


@pytest.fixture
def emu(monkeypatch):
    def make(**kwargs):
        w = world(monkeypatch, **kwargs)
        w.client = make_client()
        monkeypatch.setattr(sb, "get_rc3_run_service", lambda: EmulatorRuns(w.client))
        return w
    return make


def only_binding_added(before, after) -> dict:
    assert set(after) - set(before) == {BINDING}, sorted(set(after) ^ set(before))
    assert {p: after[p] for p in before} == before  # every other document, its content and its update time, untouched
    return after[BINDING][0]


# --- first creation ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["verified", "not_span_tagged", "chapters", "too_large"])
async def test_the_first_binding_is_created_and_reads_back_exactly(emu, monkeypatch, case):
    if case == "chapters":
        one = "나린은 웃었다.\n그녀는 걸었다.\n"
        t1, s1 = tag(one, WORDS)
        w = emu(chapters=[("c1", one, s1)], text=t1)
    else:
        w = emu(mode=None if case == "not_span_tagged" else "span")
    expected = w.expected()
    if case == "too_large":
        size = len(json.dumps(expected, ensure_ascii=False, sort_keys=True).encode("utf-8"))
        monkeypatch.setattr(sb, "MAX_BYTES", size - 1)
        expected = {"schema": tc.SCHEMA, "status": tc.UNVERIFIED, "reason": sb.TOO_LARGE,
                    "detail": f"{size} bytes, over {size - 1}; the binding was verified",
                    "conversion": expected["conversion"], "writer": sb.WRITER}
    await seed(w.client, w)
    before = await everything(w.client)
    assert await w.bind() == sb.WRITTEN
    stored = only_binding_added(before, await everything(w.client))
    assert isinstance(stored.pop("writtenAt"), datetime)  # the server's time, not the worker's
    assert stored == expected  # every field, every kind (no number turned into another kind, nothing added or dropped)
    assert json.dumps(stored, sort_keys=True, ensure_ascii=False) == json.dumps(expected, sort_keys=True, ensure_ascii=False)
    if case == "verified":
        assert stored["status"] == tc.VERIFIED and type(stored["paragraphs"]) is int


# --- written once ------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_identical_rewrite_changes_nothing(emu):
    w = emu()
    await seed(w.client, w)
    assert await w.bind() == sb.WRITTEN
    first = await everything(w.client)
    for _ in range(3):
        assert await w.bind() == sb.EQUAL
    assert await everything(w.client) == first  # the binding's update time too: it was never written again


@pytest.mark.asyncio
async def test_a_different_binding_already_stored_is_kept_and_never_overwritten(emu):
    w = emu()
    await seed(w.client, w)
    # H-1: the run document's digest is no longer read, so tampering with it binds as usual (below). A conversion job
    # that names fewer chunks (a job document changed before rules R1) gives the first, different binding instead.
    await w.client.document(RUN_PATH).update({"source.textDigest": tc.text_digest("another text")})
    chunks = w.conversion_job.total_chunks
    w.conversion_job.total_chunks = 1
    assert await w.bind() == sb.WRITTEN
    refused = await everything(w.client)
    assert refused[BINDING][0]["status"] == tc.UNVERIFIED
    w.conversion_job.total_chunks = chunks  # the job says the right thing again
    after_fix = await everything(w.client)
    assert await w.bind() == sb.CONFLICT  # it would now verify, and still never replaces what was kept
    assert await everything(w.client) == after_fix


@pytest.mark.asyncio
async def test_a_conflicting_document_put_there_by_another_writer_is_never_touched(emu):
    w = emu()
    await seed(w.client, w)
    await w.client.document(BINDING).set({"schema": tc.SCHEMA, "status": "verified", "reason": None, "writer": "someone else"})
    before = await everything(w.client)
    assert await w.bind() == sb.CONFLICT
    assert await everything(w.client) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("writers", [2, 8])
async def test_writers_at_once_leave_exactly_one_binding(emu, monkeypatch, writers):
    # Separate workers have a U3 pool each; here they share this process's, so it is given room for every writer's reads
    # (with the real 16, a seventh writer at the same instant may be skipped for capacity: by design, not this test's).
    monkeypatch.setattr(sb, "S3_THREADS", writers * sb.READS_AT_ONCE + sb.S3_KEEP_FREE)
    w = emu()
    await seed(w.client, w)
    before = await everything(w.client)
    current: contextvars.ContextVar = contextvars.ContextVar("runs")
    monkeypatch.setattr(sb, "get_rc3_run_service", lambda: current.get())
    start = asyncio.Event()

    async def writer() -> str:
        current.set(EmulatorRuns(make_client(w.client.project)))  # each writer its own client, as separate workers have
        await start.wait()
        return await w.bind()

    tasks = [asyncio.create_task(writer()) for _ in range(writers)]
    await asyncio.sleep(0)
    start.set()
    outcomes = await asyncio.gather(*tasks)
    # One creates it; the others find it equal. A writer the emulator aborted for contention (``Transaction lock
    # timeout``) reads what is stored like the others, or reports a failure when nothing is: never a conflict.
    assert outcomes.count(sb.WRITTEN) == 1 and set(outcomes) <= {sb.WRITTEN, sb.EQUAL, sb.FAILED}, outcomes
    stored = dict(only_binding_added(before, after := await everything(w.client)))
    stored.pop("writtenAt")
    assert stored == w.expected()
    current.set(EmulatorRuns(w.client))
    assert await w.bind() == sb.EQUAL and await everything(w.client) == after
    print(f"{writers} writers: {sorted(outcomes)}")


@pytest.mark.asyncio
async def test_two_different_writers_at_once_keep_one_and_report_the_other(emu, monkeypatch):
    """Two runs of one story can never share a binding path; still, should two different bindings race, one is kept
    whole and the other reports the conflict."""
    w = emu()
    await seed(w.client, w)
    current: contextvars.ContextVar = contextvars.ContextVar("text")
    real_bind = sb.text_context.bind
    monkeypatch.setattr(sb.text_context, "bind", lambda **kw: real_bind(**{**kw, "run_text": current.get()}))
    start = asyncio.Event()

    async def writer(text: str) -> str:
        current.set(text)
        await start.wait()
        return await w.bind()

    tasks = [asyncio.create_task(writer(w.text)), asyncio.create_task(writer(w.text + "\n덧붙인 줄"))]
    await asyncio.sleep(0)
    start.set()
    outcomes = await asyncio.gather(*tasks)
    assert sorted(outcomes) == sorted([sb.WRITTEN, sb.CONFLICT])
    stored = (await everything(w.client))[BINDING][0]
    # The second writer's text is not the one the run's digest names: its binding is a refusal (TAGGED_DIGEST).
    assert stored["reason"] == (None if outcomes[0] == sb.WRITTEN else tc.TAGGED_DIGEST)
    assert stored["status"] == (tc.VERIFIED if outcomes[0] == sb.WRITTEN else tc.UNVERIFIED)


# --- nothing else is written ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_read_writes_nothing_anywhere(emu):
    w = emu()
    await seed(w.client, w)
    w.s3.fails[chunk_key(2)] = _client_error("AccessDenied")
    before = await everything(w.client)
    assert await w.bind() == sb.SKIPPED
    assert await everything(w.client) == before


@pytest.mark.asyncio
async def test_a_conversion_still_under_way_writes_nothing_anywhere(emu):
    from app.models.job import JobStatus

    w = emu()
    await seed(w.client, w)
    w.conversion_job.status = JobStatus.GENERATING
    before = await everything(w.client)
    assert await w.bind() == sb.SKIPPED
    assert await everything(w.client) == before


@pytest.mark.asyncio
async def test_a_run_without_its_document_writes_nothing_anywhere(emu):
    w = emu()
    await seed(w.client, w)
    await w.client.document(RUN_PATH).delete()
    before = await everything(w.client)
    assert await w.bind() == sb.SKIPPED
    assert await everything(w.client) == before


# --- the size limit leaves room for Firestore's ---------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("offset", [0, 900_000], ids=["small_offsets", "large_offsets"])
async def test_a_binding_just_under_the_limit_is_accepted(offset):
    """The limit is measured as JSON; a binding just under it, made of map entries (the part that grows), fits a
    Firestore document with ``writtenAt`` added, whether its numbers are short or long."""
    client = make_client()
    entry = {"start": offset, "end": offset + 2, "form": "나린", "id": "C_NARIN_PRESENT"}
    document = {"schema": tc.SCHEMA, "status": tc.VERIFIED, "reason": None, "map": [], "writer": sb.WRITER}
    one = len(json.dumps(entry, ensure_ascii=False).encode("utf-8")) + 2
    document["map"] = [copy.deepcopy(entry) for _ in range((sb.MAX_BYTES - 200) // one)]
    size = len(json.dumps(document, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    assert sb.MAX_BYTES - 400 < size <= sb.MAX_BYTES
    ref = sb.binding_ref(client, PROJECT, RUN)
    assert await sb._write(ref, document, RUN) == sb.WRITTEN
    stored = (await ref.get()).to_dict()
    stored.pop("writtenAt")
    assert stored == document
