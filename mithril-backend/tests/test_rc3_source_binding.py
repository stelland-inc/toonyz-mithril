"""M1 U3: the binding writer (``app.services.rc3_source_binding``), with fakes for S3, Firestore, the run and the queue.

The stories are synthetic: U1's own test helpers make them (``tests/test_rc3_step3_text_context.py``), from the fixture runs
of 사방신 1화 with one word put back for each ID, or from made-up lines. No author manuscript is used.
"""

from __future__ import annotations

import asyncio
import copy
import json
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError, ParamValidationError
from google.api_core.exceptions import AlreadyExists
from google.cloud.firestore import SERVER_TIMESTAMP

from app.core import rc3_step3_text_context as tc
from app.models.job import JobStatus, JobType
from app.services import rc3_source_binding as sb
from app.services.s3 import get_id_converter_chunk_key
from tests.test_rc3_step3_text_context import A, NARIN, O_A, SPANS_A, WORDS, chunks_of, tag

PROJECT, RUN, CONVERSION, BUCKET = "p1", "run-1", "conv-1", "pics"
BINDING = f"projects/{PROJECT}/rc3Runs/{RUN}/textBinding/v1"


# --- fakes ---------------------------------------------------------------------------------------


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": code}}, "GetObject")


FAKES: list[FakeS3] = []


class FakeS3:
    """Objects by key, in bucket ``BUCKET``, answering as botocore's ``get_object`` would, in U3's own threads (it
    replaces ``_get_object``, the one call each pool thread makes): a key that is not a non-empty string is refused by
    botocore before any request, an object missing (or asked of another bucket) is ``NoSuchKey``, a key in ``fails`` raises
    that error, a key in ``undecodable`` holds bytes that are not UTF-8. ``delay`` and ``stall`` (cleared: every read waits
    for it to be set) hold the thread as a slow or stalled S3 would; a thread cannot be stopped from outside."""

    def __init__(self) -> None:
        self.objects: dict[str, Any] = {}
        self.fails: dict[str, BaseException] = {}
        self.undecodable: set[str] = set()
        self.reads: list[str] = []
        self.attempts: list[tuple[Any, Any]] = []
        self.threads: set[str] = set()
        self.delay = 0.0
        self.delays: dict[str, float] = {}  # by key, in place of ``delay``
        self.stall = threading.Event()
        self.stall.set()
        self.done = 0
        self.in_flight = self.most_in_flight = 0
        self.on_fail = None  # called (in the read's thread) as a failing read raises
        self.lock = threading.Lock()
        FAKES.append(self)

    def get(self, client_of: Any, bucket: str | None, key: str) -> bytes:
        with self.lock:
            self.attempts.append((bucket, key))
            self.threads.add(threading.current_thread().name)
        if not isinstance(key, str) or not key:
            raise ParamValidationError(report=f"Invalid type for parameter Key, value: {key!r}")
        with self.lock:
            self.reads.append(key)
            self.in_flight += 1
            self.most_in_flight = max(self.most_in_flight, self.in_flight)
        try:
            if self.delays.get(key, self.delay):
                time.sleep(self.delays.get(key, self.delay))
            self.stall.wait(30)
            if key in self.fails:
                if self.on_fail:
                    self.on_fail()
                raise self.fails[key]
            if bucket != BUCKET or key not in self.objects:  # the default bucket holds none of the conversion's objects
                raise _client_error("NoSuchKey")
            with self.lock:
                self.done += 1
            return b"\xff\xfe" if key in self.undecodable else self.objects[key].encode("utf-8")
        finally:
            with self.lock:
                self.in_flight -= 1


@pytest.fixture(autouse=True)
def fresh_pool():
    """Each test starts with a new U3 pool. After it, once every fake read's thread has ended, every slot must be back
    and the pool no larger than its size: a test that leaks a slot or a thread fails here."""
    sb.shutdown(wait=True)
    sb._REPORTED.clear()
    yield
    sb._REPORTED.clear()
    for fake in FAKES:
        fake.stall.set()
    FAKES.clear()
    pool = sb._POOL
    if pool is not None:
        deadline = time.monotonic() + 10
        while pool.free != pool.threads and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pool.free == pool.threads, f"U3's pool has {pool.free} of {pool.threads} slots back"
        assert len(pool.executor._threads) <= pool.threads
        assert pool.executor._shutdown or pool.executor._work_queue.qsize() == 0  # (shut down: only its wake-up sentinel)
    sb.shutdown(wait=True)


class Snapshot:
    def __init__(self, data: dict[str, Any] | None) -> None:
        self.exists = data is not None
        self._data = copy.deepcopy(data)

    def to_dict(self) -> dict[str, Any] | None:
        return copy.deepcopy(self._data)


class FakeRef:
    def __init__(self, db: FakeDb, path: str) -> None:
        self.db, self.path = db, path

    def collection(self, name: str) -> FakeRef:
        return FakeRef(self.db, f"{self.path}/{name}")

    def document(self, name: str) -> FakeRef:
        return FakeRef(self.db, f"{self.path}/{name}")

    async def create(self, data: dict[str, Any]) -> None:
        await asyncio.sleep(0)  # a request on its way: a cancellation can arrive here
        if self.db.create_error:
            raise self.db.create_error
        if self.path in self.db.docs:
            raise AlreadyExists("exists")
        if self.db.create_delay:
            await asyncio.sleep(self.db.create_delay)  # a write still on its way
            if self.path in self.db.docs:
                raise AlreadyExists("exists")
        self.db.docs[self.path] = copy.deepcopy(data)
        self.db.writes.append(self.path)

    async def get(self) -> Snapshot:
        return Snapshot(self.db.docs.get(self.path))


class FakeDb:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}
        self.writes: list[str] = []
        self.create_delay = 0.0
        self.create_error: BaseException | None = None

    def collection(self, name: str) -> FakeRef:
        return FakeRef(self, name)


class FakeRuns:
    def __init__(self, db: FakeDb, run: dict[str, Any] | None) -> None:
        self._db, self.run, self.updates = db, run, []
        self.error: BaseException | None = None
        self.db_used = 0

    @property
    def db(self) -> FakeDb:
        self.db_used += 1  # reaching for the client is where a write begins
        return self._db

    async def get_run(self, project_id: str, run_id: str) -> dict[str, Any] | None:
        assert (project_id, run_id) == (PROJECT, RUN)
        if self.error:
            raise self.error
        return copy.deepcopy(self.run)

    async def update_run(self, *args: Any) -> None:  # never called by the binding writer
        self.updates.append(args)


class FakeQueue:
    def __init__(self, jobs: dict[str, Any]) -> None:
        self.jobs, self.asked = jobs, []
        self.error: BaseException | None = None

    async def get_job(self, job_id: str) -> Any:
        self.asked.append(job_id)
        if self.error:
            raise self.error
        return self.jobs.get(job_id)


# --- worlds ----------------------------------------------------------------------------------------


def chunk_key(index: int, job_id: str = CONVERSION) -> str:
    return get_id_converter_chunk_key(PROJECT, job_id, index)


def report_key(index: int, job_id: str = CONVERSION) -> str:
    return chunk_key(index, job_id).rsplit(".", 1)[0] + ".tags.json"


class World(SimpleNamespace):
    async def bind(self, **over: Any) -> str:
        kwargs = {"text": self.text, "split": self.split, "id_converter_doc": self.id_doc, **over}
        return await sb.bind_run(self.job, **kwargs)

    def stored(self) -> dict[str, Any] | None:
        return self.db.docs.get(BINDING)

    def expected(self) -> dict[str, Any]:
        """What U1 says for the same inputs, as the writer must keep it: the run's server record and the conversion it
        names (review H-1, option (i)), never the story document or the run document's ``source``."""
        conversion = {"mode": self.conversion_job.tagging_mode if self.conversion_job else None,
                      "chunks": [{"text": c["text"], "report": c["report"]} for c in self.chunks]}
        if conversion["mode"] != tc.SPAN_MODE:
            conversion["chunks"] = []
        verdict = tc.bind(project_id=PROJECT, run_text=self.text, run_text_digest=self.job.rc3_provenance["textDigest"],
                          run_source_revision=self.revision, split=self.split, story_revision=self.revision,
                          conversion=conversion, origin=self.origin if conversion["mode"] == tc.SPAN_MODE else None)
        return {**verdict, "conversion": {"jobId": self.job.rc3_provenance["conversionJobId"], "mode": conversion["mode"]},
                "writer": sb.WRITER}


def world(monkeypatch, *, original: str = O_A, spans: list[dict] | None = None, chapters: list[tuple[str, str, list]] | None = None,
          text: str | None = None, mode: str | None = "span", split: str = "line", size: int = 500) -> World:
    """A project whose conversion job tagged ``original`` (or the ``chapters``: ``(id, text, spans)``), and a run on ``text``."""
    s3, db = FakeS3(), FakeDb()
    if chapters is None:
        spans = SPANS_A if spans is None else spans
        chunks = chunks_of(original, spans, size)
        source_key = f"mithril/{PROJECT}/id-converter/source.txt"
        s3.objects[source_key] = original
        origin = {"kind": "file", "text": original}
        revision = tc.text_digest(original)
        recorded = {"kind": "file", "digest": tc.text_digest(original)}  # as the conversion worker records it (H-1)
        conversion_job = SimpleNamespace(id=CONVERSION, project_id=PROJECT, tagging_mode=mode, total_chunks=len(chunks),
                                         source_key=source_key, chapter_sources=None, original_text=None,
                                         type=JobType.ID_CONVERTER_BATCH, status=JobStatus.COMPLETED,
                                         rc3_original=recorded)
        whole_tagged = "".join(c["text"] for c in chunks)
    else:
        chunks, sources = [], []
        for chapter_id, chapter_text, chapter_spans in chapters:
            chunks += chunks_of(chapter_text, chapter_spans, size, first_index=len(chunks))
            key = f"mithril/{PROJECT}/id-converter/chapters/{chapter_id}.txt"
            s3.objects[key] = chapter_text
            sources.append({"id": chapter_id, "key": key})
        origin = {"kind": "chapters", "chapters": [{"id": i, "text": t} for i, t, _ in chapters]}
        revision = tc.text_digest("chapters:" + ",".join(i for i, _, _ in chapters))
        recorded = {"kind": "chapters", "chapters": [{"id": i, "digest": tc.text_digest(t)} for i, t, _ in chapters]}
        conversion_job = SimpleNamespace(id=CONVERSION, project_id=PROJECT, tagging_mode=mode, total_chunks=len(chunks),
                                         source_key=None, chapter_sources=sources, original_text=None,
                                         type=JobType.ID_CONVERTER_BATCH, status=JobStatus.COMPLETED,
                                         rc3_original=recorded)
        whole_tagged = "".join(c["text"] for c in chunks)
    for index, chunk in enumerate(chunks):
        s3.objects[chunk_key(index)] = chunk["text"]
        s3.objects[report_key(index)] = json.dumps(chunk["report"], ensure_ascii=False)
    text = whole_tagged if text is None else text
    # What pages write: the run document's ``source`` and the story document. U3 never reads either for a binding (H-1);
    # they stay here, honest, so a test can tamper with them and see nothing change.
    run = {"source": {"textDigest": tc.text_digest(text), "sourceRevision": revision, "partIndex": 0}, "status": "running"}
    id_doc = {"sourceRevision": revision, "batchJobId": CONVERSION,
              "textFileUrl": "https://elsewhere/mithril/p1/id-converter/not-this-one.txt"}
    runs, queue = FakeRuns(db, run), FakeQueue({CONVERSION: conversion_job})
    monkeypatch.setattr(sb, "_get_object", s3.get)
    monkeypatch.setattr(sb, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(sb, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(sb.settings, "pictures_bucket", BUCKET)
    # The run job's record, as the submit fixes it (H-1): the conversion the page named, a copy of that conversion's
    # record of its original, and the submitted text's digest.
    provenance = {"conversionJobId": CONVERSION, "original": copy.deepcopy(recorded), "textDigest": tc.text_digest(text)}
    job = SimpleNamespace(id=RUN, project_id=PROJECT, rc3_provenance=provenance)
    return World(s3=s3, db=db, runs=runs, queue=queue, job=job, text=text, split=split, id_doc=id_doc, run=run,
                 chunks=chunks, origin=origin, conversion_job=conversion_job, revision=revision)


def stored_without_time(w: World) -> dict[str, Any]:
    stored = w.stored()
    assert stored["writtenAt"] is SERVER_TIMESTAMP
    return {k: v for k, v in stored.items() if k != "writtenAt"}


ORIGINAL_CHANGED = "the original read now is not the one the conversion read; nothing is bound"
CHAPTERS_CHANGED = "the chapters read now are not the ones the conversion read; nothing is bound"


def left_unbound(w: World) -> bool:
    """H-1: nothing kept for the run, and Firestore's client never reached for a write, so no refusal can stand."""
    return w.stored() is None and w.db.writes == [] and w.runs.db_used == 0


# --- what is read, and what is written ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_one_file_run_is_bound_and_kept_once(monkeypatch):
    w = world(monkeypatch)
    assert await w.bind() == sb.WRITTEN
    kept = stored_without_time(w)
    assert kept == w.expected() and kept["status"] == tc.VERIFIED and kept["paragraphs"] == 88
    assert kept["conversion"] == {"jobId": CONVERSION, "mode": "span"} and kept["writer"] == "script:rc3-source-binding"
    assert w.db.writes == [BINDING] and w.runs.updates == []  # the sub-document only, never the run document
    assert w.queue.asked == [CONVERSION]


@pytest.mark.asyncio
async def test_the_original_is_the_one_the_conversion_job_read(monkeypatch):
    w = world(monkeypatch)
    await w.bind()
    assert f"mithril/{PROJECT}/id-converter/source.txt" in w.s3.reads
    assert not any("not-this-one" in key for key in w.s3.reads)  # never the page's own upload address
    assert set(w.s3.reads) == {f"mithril/{PROJECT}/id-converter/source.txt"} | {chunk_key(i) for i in range(len(w.chunks))} | {
        report_key(i) for i in range(len(w.chunks))}


@pytest.mark.asyncio
async def test_a_single_chapter_run_is_bound_in_the_conversion_jobs_order(monkeypatch):
    one, two = "나린은 웃었다.\n그녀는 걸었다.\n", "나린의 핸드폰이 울렸다.\n"
    (t1, s1), (t2, s2) = tag(one, WORDS), tag(two, {**WORDS, "핸드폰": "I_PHONE"})
    w = world(monkeypatch, chapters=[("c9", two, s2), ("c1", one, s1)], text=t1)  # the job's order, not the IDs'
    assert await w.bind() == sb.WRITTEN
    kept = stored_without_time(w)
    assert kept == w.expected() and kept["status"] == tc.VERIFIED
    assert kept["origin"]["places"] == [{"kind": "chapter", "ref": "c1", "start": len(two), "end": len(two) + len(one)}]
    content = world(monkeypatch, chapters=[("c9", two, s2), ("c1", one, s1)], text=f"{t2}\n\n{t1}")
    assert await content.bind() == sb.WRITTEN and stored_without_time(content)["origin"]["places"][0]["kind"] == "chapterContent"


@pytest.mark.asyncio
async def test_a_chapter_without_an_address_or_object_leaves_the_run_unbound(monkeypatch, caplog):
    """H-1: a chapter that cannot be read now is not the chapter the conversion recorded, so the run is left unbound and
    nothing is written (before H-1 this kept an ``INPUT`` refusal for good)."""
    one = "나린은 웃었다.\n"
    t1, s1 = tag(one, WORDS)
    w = world(monkeypatch, chapters=[("c1", one, s1)], text=t1)
    w.conversion_job.chapter_sources = [{"id": "c1"}]
    assert await w.bind() == sb.SKIPPED and left_unbound(w) and CHAPTERS_CHANGED in caplog.text
    w = world(monkeypatch, chapters=[("c1", one, s1)], text=t1)
    del w.s3.objects[w.conversion_job.chapter_sources[0]["key"]]
    assert await w.bind() == sb.SKIPPED and left_unbound(w)


@pytest.mark.asyncio
@pytest.mark.parametrize("key", [123, "", None, ["k"]], ids=["number", "empty", "none", "list"])
async def test_a_chapter_key_that_is_no_address_is_never_asked_for(monkeypatch, key):
    one = "나린은 웃었다.\n"
    t1, s1 = tag(one, WORDS)
    w = world(monkeypatch, chapters=[("c1", one, s1)], text=t1)
    w.conversion_job.chapter_sources = [{"id": "c1", "key": key}]
    assert await w.bind() == sb.SKIPPED and left_unbound(w)  # H-1: not the chapter the conversion recorded
    assert all(isinstance(k, str) and k for _, k in w.s3.attempts)


@pytest.mark.asyncio
async def test_an_old_job_with_its_original_inline_is_bound_without_reading_an_original(monkeypatch):
    w = world(monkeypatch)
    source_key = w.conversion_job.source_key
    w.conversion_job.source_key, w.conversion_job.original_text = None, O_A
    assert await w.bind() == sb.WRITTEN
    kept = stored_without_time(w)
    assert kept == w.expected() and kept["status"] == tc.VERIFIED and kept["origin"]["places"][0]["kind"] == "file"
    assert source_key not in w.s3.reads


@pytest.mark.asyncio
async def test_a_job_naming_no_original_at_all_leaves_the_run_unbound(monkeypatch, caplog):
    """H-1: no original to read is not the original the conversion recorded (before H-1: an ``INPUT`` refusal)."""
    w = world(monkeypatch)
    w.conversion_job.source_key = None
    w.origin = None
    assert await w.bind() == sb.SKIPPED and left_unbound(w)
    assert "the original read now is not of the recorded kind; nothing is bound" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("total", [None, "3", 2.0, True, 0, -1], ids=["none", "text", "float", "bool", "zero", "negative"])
async def test_a_span_job_without_a_whole_chunk_count_reads_no_chunk_and_is_refused(monkeypatch, total):
    w = world(monkeypatch)
    w.conversion_job.total_chunks = total
    assert await w.bind() == sb.WRITTEN
    assert (stored_without_time(w)["status"], stored_without_time(w)["reason"]) == (tc.UNVERIFIED, tc.REPORT_INCOMPLETE)
    assert not any("chunk-" in key for key in w.s3.reads)


UNUSABLE = {
    # H-1: the conversion is the one the run job's server record names (``rc3_provenance``), never the story document's.
    "no_conversion_named": lambda w: w.job.rc3_provenance.pop("conversionJobId"),
    "conversion_reset_to_empty": lambda w: w.job.rc3_provenance.__setitem__("conversionJobId", ""),
    "id_not_text": lambda w: w.job.rc3_provenance.__setitem__("conversionJobId", 123),
    "id_a_list": lambda w: w.job.rc3_provenance.__setitem__("conversionJobId", [CONVERSION]),
    "no_such_job": lambda w: w.queue.jobs.clear(),
    "another_jobs_document": lambda w: setattr(w.conversion_job, "id", "conv-2"),
    "another_projects_job": lambda w: setattr(w.conversion_job, "project_id", "p2"),
    "not_a_conversion": lambda w: setattr(w.conversion_job, "type", JobType.RC3_SCRIPT),
    "glossary_job": lambda w: setattr(w.conversion_job, "type", JobType.ID_CONVERTER_GLOSSARY),
    **{f"conversion_{s.value}": (lambda w, s=s: setattr(w.conversion_job, "status", s))
       for s in JobStatus if s is not JobStatus.COMPLETED},
}


WHY = {"no_conversion_named": "the run's record names no conversion",
       "conversion_reset_to_empty": "the run's record names no conversion",
       "id_not_text": "the run's record names no conversion", "id_a_list": "the run's record names no conversion",
       "no_such_job": ": no such job;",
       "another_jobs_document": "the job document is another job's", "another_projects_job": "another project's job",
       "not_a_conversion": "not a conversion", "glossary_job": "not a conversion",
       **{f"conversion_{s.value}": f"not finished ({s});" for s in JobStatus if s is not JobStatus.COMPLETED}}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(UNUSABLE))
async def test_only_the_finished_conversion_the_runs_record_names_is_used_else_nothing_is_written(monkeypatch, caplog, case):
    """A conversion not named, not started, reset, under way, failed, of another project or not a conversion at all says
    nothing lasting about the run: nothing is written, nothing is read from S3, and no other job is used in its place."""
    w = world(monkeypatch)
    UNUSABLE[case](w)
    assert await w.bind() == sb.SKIPPED
    assert WHY[case] in caplog.text and "nothing is bound" in caplog.text  # the log says why
    assert w.stored() is None and w.db.writes == [] and w.s3.attempts == []
    assert w.queue.asked == ([] if case in ("no_conversion_named", "conversion_reset_to_empty", "id_not_text", "id_a_list")
                             else [CONVERSION])


@pytest.mark.asyncio
async def test_a_conversion_still_under_way_is_not_kept_and_binds_once_finished(monkeypatch):
    w = world(monkeypatch)
    w.conversion_job.status = JobStatus.GENERATING
    for index in range(3, len(w.chunks)):  # later chunks not written yet
        del w.s3.objects[chunk_key(index)], w.s3.objects[report_key(index)]
    assert await w.bind() == sb.SKIPPED and w.stored() is None
    w2 = world(monkeypatch)  # the same story once the conversion has finished
    assert await w2.bind() == sb.WRITTEN and stored_without_time(w2)["status"] == tc.VERIFIED


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["chunk", "original"])
async def test_text_that_is_not_utf8_is_a_missing_input(monkeypatch, where):
    """A chunk is a missing input of ``bind``; an original that is not text is not the original the conversion recorded,
    so (H-1) the run is left unbound with nothing written."""
    w = world(monkeypatch)
    w.s3.undecodable.add(chunk_key(2) if where == "chunk" else f"mithril/{PROJECT}/id-converter/source.txt")
    if where == "chunk":
        assert await w.bind() == sb.WRITTEN and stored_without_time(w)["reason"] == tc.REPORT_INCOMPLETE
    else:
        assert await w.bind() == sb.SKIPPED and left_unbound(w)


# --- digests a browser can write are never read (H-1) -------------------------------------------------


@pytest.mark.asyncio
async def test_digests_a_page_writes_change_nothing_and_a_new_original_leaves_the_run_unbound(monkeypatch, caplog):
    """Before H-1 each of the first three was kept as a refusal for good (``TAGGED_DIGEST``, ``STORY_CHANGED``,
    ``ORIGINAL_DIGEST``). The run document's ``source`` and the story document are no longer read, so they bind exactly as
    an untouched run does. A new upload in the original's place is not the original the conversion recorded: unbound."""
    honest = world(monkeypatch)
    assert await honest.bind() == sb.WRITTEN
    for tamper in (lambda w: w.runs.run["source"].__setitem__("textDigest", tc.text_digest("another text")),
                   lambda w: w.runs.run["source"].__setitem__("sourceRevision", "0" * 64),
                   lambda w: (w.runs.run["source"].__setitem__("sourceRevision", "f" * 64),
                              w.id_doc.__setitem__("sourceRevision", "f" * 64))):
        w = world(monkeypatch)
        tamper(w)
        assert await w.bind() == sb.WRITTEN and stored_without_time(w) == stored_without_time(honest)
    w = world(monkeypatch)
    w.s3.objects[f"mithril/{PROJECT}/id-converter/source.txt"] = O_A.replace("(계속)", "(끝)")  # a new upload in its place
    w.runs.run["source"]["sourceRevision"] = w.id_doc["sourceRevision"] = tc.text_digest(O_A.replace("(계속)", "(끝)"))
    assert await w.bind() == sb.SKIPPED and left_unbound(w) and ORIGINAL_CHANGED in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("tamper", ["fewer_chunks", "one_chunk", "span_claimed_for_an_untagged_job", "another_original"])
async def test_a_job_document_changed_by_anyone_but_the_server_gives_a_refusal_never_verified(monkeypatch, tamper):
    """Security (M1 U3): the verdict rests on the chunks and tag reports at the job's S3 keys. With those as the
    conversion wrote them, a job document changed in Firestore can only make the binding fail. That they are as the
    conversion wrote them is NOT shown here: it rests on no app route writing there (the tripwire
    ``src/lib/s3Writers.test.ts``), and on what the app cannot check itself (the bucket's policy, who else holds S3
    keys); chunks forged at those keys would bind as verified."""
    w = world(monkeypatch)
    if tamper == "fewer_chunks":
        w.conversion_job.total_chunks -= 2
    elif tamper == "one_chunk":
        w.conversion_job.total_chunks = 1
    elif tamper == "span_claimed_for_an_untagged_job":
        for index in range(len(w.chunks)):
            del w.s3.objects[report_key(index)]  # a job that was never span-tagged has no tag reports
    else:
        other = f"mithril/{PROJECT}/id-converter/chapters/forged.txt"
        w.s3.objects[other] = O_A.replace("(계속)", "(끝)")
        w.conversion_job.source_key = other
    if tamper == "another_original":  # H-1: not the original the conversion recorded, so nothing is kept at all
        assert await w.bind() == sb.SKIPPED and left_unbound(w)
        return
    assert await w.bind() == sb.WRITTEN
    assert stored_without_time(w)["status"] == tc.UNVERIFIED


# --- missing objects are inputs; any other failure writes nothing ---------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["chunk", "report", "original"])
async def test_an_object_that_does_not_exist_is_a_missing_input(monkeypatch, missing):
    w = world(monkeypatch)
    key = {"chunk": chunk_key(3), "report": report_key(3), "original": f"mithril/{PROJECT}/id-converter/source.txt"}[missing]
    del w.s3.objects[key]
    if missing == "original":  # H-1: an original that is gone is not the one the conversion recorded: left unbound
        assert await w.bind() == sb.SKIPPED and left_unbound(w)
        return
    assert await w.bind() == sb.WRITTEN
    assert stored_without_time(w)["reason"] == tc.REPORT_INCOMPLETE


@pytest.mark.asyncio
async def test_a_report_that_is_no_json_is_a_missing_input(monkeypatch):
    w = world(monkeypatch)
    w.s3.objects[report_key(2)] = "{not json"
    assert await w.bind() == sb.WRITTEN and stored_without_time(w)["reason"] == tc.REPORT_INCOMPLETE


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [_client_error("AccessDenied"), _client_error("SlowDown"), _client_error("InternalError"),
                                   _client_error("404"), EndpointConnectionError(endpoint_url="https://s3"), OSError("reset")],
                         ids=["denied", "throttled", "s3_internal", "bare_404", "network", "os"])
@pytest.mark.parametrize("where", ["chunk", "report", "original"])
async def test_any_other_read_failure_writes_nothing(monkeypatch, caplog, error, where):
    w = world(monkeypatch)
    key = {"chunk": chunk_key(1), "report": report_key(1), "original": f"mithril/{PROJECT}/id-converter/source.txt"}[where]
    w.s3.fails[key] = error
    assert await w.bind() == sb.SKIPPED
    assert w.stored() is None and w.db.writes == []
    assert f"a read failed ({key}: {type(error).__name__})" in caplog.text  # which read, and how


@pytest.mark.asyncio
async def test_without_the_pictures_bucket_nothing_is_read_elsewhere_and_nothing_is_written(monkeypatch, caplog):
    w = world(monkeypatch)
    monkeypatch.setattr(sb.settings, "pictures_bucket", "")
    assert await w.bind() == sb.SKIPPED
    assert "PICTURES_BUCKET is not configured" in caplog.text
    assert w.s3.attempts == [] and w.stored() is None  # the default bucket is never asked in its place


@pytest.mark.asyncio
async def test_a_firestore_failure_writes_nothing_and_never_raises(monkeypatch):
    for setup in (lambda w: setattr(w.runs, "error", RuntimeError("firestore down")),
                  lambda w: setattr(w.queue, "error", RuntimeError("firestore down")),
                  lambda w: setattr(w.db, "create_error", RuntimeError("firestore down"))):
        w = world(monkeypatch)
        setup(w)
        assert await w.bind() == sb.FAILED and w.stored() is None


@pytest.mark.asyncio
async def test_a_failing_binding_writes_nothing_and_never_raises(monkeypatch):
    w = world(monkeypatch)
    monkeypatch.setattr(sb.text_context, "bind", lambda **_: (_ for _ in ()).throw(RuntimeError("bug")))
    assert await w.bind() == sb.FAILED and w.stored() is None
    monkeypatch.setattr(sb, "get_rc3_run_service", lambda: (_ for _ in ()).throw(RuntimeError("no service")))
    assert await w.bind() == sb.FAILED


@pytest.mark.asyncio
async def test_without_a_run_document_nothing_is_bound(monkeypatch):
    w = world(monkeypatch)
    w.runs.run = None
    assert await w.bind() == sb.SKIPPED and w.stored() is None


# --- U1's refusals are kept like any verdict ---------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,reason", [(None, tc.NOT_SPAN_TAGGED), ("repair", tc.REPAIR_MODE), ("legacy", tc.NOT_SPAN_TAGGED)])
async def test_a_conversion_that_is_not_span_tagged_is_kept_as_such_without_reading_its_chunks(monkeypatch, mode, reason):
    w = world(monkeypatch, mode=mode)
    assert await w.bind() == sb.WRITTEN
    kept = stored_without_time(w)
    assert kept == w.expected() and kept["reason"] == reason and kept["conversion"] == {"jobId": CONVERSION, "mode": mode}
    assert w.s3.attempts == []  # no chunk, no report and no original: ``bind`` refuses it on its mode


@pytest.mark.asyncio
async def test_parts_not_found_or_ambiguous_are_kept(monkeypatch):
    w = world(monkeypatch, text=A + "\n덧붙인 줄")
    assert await w.bind() == sb.WRITTEN and stored_without_time(w)["reason"] == tc.PART_NOT_FOUND
    original = "나린의 집이다.\n그녀의 집이다.\n"
    tagged, spans = tag(original, WORDS)
    w = world(monkeypatch, original=original, spans=spans, text=f"{NARIN}의 집이다.")
    assert await w.bind() == sb.WRITTEN and stored_without_time(w)["reason"] == tc.AMBIGUOUS_PART
    # H-1: the run document's revision is not read, so its absence (``STORY_UNKNOWN`` before H-1) changes nothing.
    w = world(monkeypatch)
    w.runs.run["source"]["sourceRevision"] = None
    assert await w.bind() == sb.WRITTEN and stored_without_time(w)["status"] == tc.VERIFIED


# --- written once ------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_equal_binding_is_left_as_it_is(monkeypatch):
    w = world(monkeypatch)
    assert await w.bind() == sb.WRITTEN
    first = copy.deepcopy(w.db.docs)
    assert await w.bind() == sb.EQUAL and w.db.docs == first and w.db.writes == [BINDING]


@pytest.mark.asyncio
async def test_a_different_binding_already_there_is_kept_and_never_overwritten(monkeypatch, caplog):
    w = world(monkeypatch)
    w.db.docs[BINDING] = {"schema": tc.SCHEMA, "status": "unverified", "reason": "PART_NOT_FOUND", "detail": "", "writtenAt": 1}
    before = copy.deepcopy(w.db.docs)
    assert await w.bind() == sb.CONFLICT and w.db.docs == before
    assert "already stored" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("stored,outcome", [("equal", sb.EQUAL), ("different", sb.CONFLICT), (None, sb.FAILED)])
async def test_a_write_aborted_for_contention_is_judged_by_what_is_stored(monkeypatch, stored, outcome):
    from google.api_core.exceptions import Aborted

    w = world(monkeypatch)
    if stored is not None:
        w.db.docs[BINDING] = {**w.expected(), "writtenAt": 1} if stored == "equal" else {"status": "other", "writtenAt": 1}
    before = copy.deepcopy(w.db.docs)
    w.db.create_error = Aborted("Transaction lock timeout.")
    assert await w.bind() == outcome
    assert w.db.docs == before and w.db.writes == []


@pytest.mark.asyncio
async def test_a_binding_said_to_exist_and_gone_when_read_is_never_written_again(monkeypatch, caplog):
    w = world(monkeypatch)
    w.db.create_error = AlreadyExists("exists")  # deleted between the create and the read
    assert await w.bind() == sb.FAILED and w.db.docs == {} and w.db.writes == []
    assert "nothing is stored now" in caplog.text and "already stored" not in caplog.text
    assert "could not be stored" not in caplog.text  # judged, not failed on the way


@pytest.mark.asyncio
async def test_two_writers_at_once_leave_one_binding(monkeypatch):
    w = world(monkeypatch)
    w.db.create_delay = 0.05
    outcomes = await asyncio.gather(w.bind(), w.bind())
    assert sorted(outcomes) == sorted([sb.WRITTEN, sb.EQUAL]) and w.db.writes == [BINDING]


@pytest.mark.asyncio
async def test_the_stored_document_is_complete_or_absent(monkeypatch):
    w = world(monkeypatch)
    await w.bind()
    kept = stored_without_time(w)
    assert set(kept) == {"schema", "status", "reason", "context", "digest", "split", "paragraphs", "fingerprints",
                         "map", "origin", "tagged", "conversion", "writer"}
    assert len(kept["fingerprints"]) == kept["paragraphs"]


# --- too large -----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_binding_too_large_is_kept_as_too_large_with_its_size_never_cut(monkeypatch):
    w = world(monkeypatch)
    full = len(json.dumps(w.expected(), ensure_ascii=False, sort_keys=True).encode("utf-8"))
    monkeypatch.setattr(sb, "MAX_BYTES", full - 1)
    assert await w.bind() == sb.WRITTEN
    kept = stored_without_time(w)
    assert kept == {"schema": tc.SCHEMA, "status": tc.UNVERIFIED, "reason": sb.TOO_LARGE,
                    "detail": f"{full} bytes, over {full - 1}; the binding was verified",
                    "conversion": {"jobId": CONVERSION, "mode": "span"}, "writer": sb.WRITER}
    w = world(monkeypatch, mode="repair")
    refused = len(json.dumps(w.expected(), ensure_ascii=False, sort_keys=True).encode("utf-8"))
    monkeypatch.setattr(sb, "MAX_BYTES", refused - 1)
    await w.bind()
    assert stored_without_time(w)["detail"] == f"{refused} bytes, over {refused - 1}; the binding was unverified / REPAIR_MODE"
    monkeypatch.setattr(sb, "MAX_BYTES", full)
    w = world(monkeypatch)
    await w.bind()
    assert stored_without_time(w)["status"] == tc.VERIFIED  # exactly at the limit is not over it


def test_the_limits_are_the_owners():
    assert (sb.MAX_BYTES, sb.TIMEOUT_SECONDS, sb.WRITE_RESERVE, sb.TOO_LARGE) == (900_000, 20.0, 5.0, "TOO_LARGE")
    assert (sb.COLLECTION, sb.DOCUMENT, sb.WRITER) == ("textBinding", "v1", "script:rc3-source-binding")
    assert (sb.WRITTEN, sb.EQUAL, sb.CONFLICT, sb.SKIPPED, sb.TIMED_OUT, sb.FAILED) == (
        "written", "equal", "conflict", "skipped", "timed_out", "failed")
    assert sb.READS_AT_ONCE == 8 and sb.MIN_WRITE_SECONDS == 1.0


@pytest.mark.asyncio
async def test_no_more_than_eight_reads_are_in_flight_at_once(monkeypatch):
    w = world(monkeypatch, size=200)  # 41 chunks: two reads each
    w.s3.delay = 0.02
    assert await w.bind() == sb.WRITTEN
    assert len(w.s3.reads) > 3 * sb.READS_AT_ONCE and w.s3.most_in_flight == sb.READS_AT_ONCE == 8


@pytest.mark.parametrize("project,job", [("p1", "conv-1"), ("p.1", "conv.1"), ("p/1", "a.b.c")])
def test_the_report_key_is_where_the_conversion_job_writes_it(project, job):
    from app.workers.handlers.id_converter_generation import _tag_report_key

    for index in (0, 7, 1234):
        assert sb._report_key(get_id_converter_chunk_key(project, job, index)) == _tag_report_key(project, job, index)


# --- time ------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_slow_reads_time_out_and_nothing_is_written_even_when_they_end_later(monkeypatch):
    """A thread cannot be stopped from outside: reads already begun run on in U3's pool (as they did in the default
    executor before). The binding stops waiting at timeout - reserve, begins no read after that, and drops their late
    results: nothing is written, Firestore's client is not even reached for, and every slot comes back."""
    w = world(monkeypatch)
    w.s3.delay = 1.0
    started = time.monotonic()
    assert await w.bind(timeout=0.6, reserve=0.3) == sb.TIMED_OUT
    assert time.monotonic() - started < 0.55  # stopped at timeout - reserve (0.3 s), so the write keeps its reserve
    begun = len(w.s3.reads)
    assert begun == sb.READS_AT_ONCE  # the first reads only: the others were never begun
    await asyncio.sleep(1.1)  # every read begun has ended by now
    assert len(w.s3.reads) == begun and w.s3.done == begun and w.s3.in_flight == 0
    assert w.stored() is None and w.db.writes == [] and w.runs.db_used == 0
    assert sb._POOL.free == sb.S3_THREADS


@pytest.mark.asyncio
async def test_a_slow_binding_times_out_and_its_late_result_is_never_written(monkeypatch):
    w = world(monkeypatch)
    real = sb.text_context.bind

    def slow(**kwargs):
        time.sleep(0.4)
        return real(**kwargs)
    monkeypatch.setattr(sb.text_context, "bind", slow)
    assert await w.bind(timeout=0.3, reserve=0.1) == sb.TIMED_OUT
    await asyncio.sleep(0.5)  # the thread has finished by now
    assert w.stored() is None and w.db.writes == []


@pytest.mark.asyncio
@pytest.mark.parametrize("ready_at", [19.5, 20.0, 100.0], ids=["half_a_second_left", "exactly_at_the_limit", "past_it"])
async def test_no_write_is_begun_after_the_time(monkeypatch, ready_at):
    w = world(monkeypatch)
    clock = iter([0.0, ready_at])
    monkeypatch.setattr(sb, "_clock", lambda: next(clock))  # the binding is ready, and less than a second is left
    assert await w.bind() == sb.TIMED_OUT and w.stored() is None and w.db.writes == []
    assert w.runs.db_used == 0  # Firestore's client is not even reached for


@pytest.mark.asyncio
@pytest.mark.parametrize("ready_at", [19.0, 15.0, 0.1])
async def test_a_binding_ready_with_a_second_or_more_left_is_written(monkeypatch, ready_at):
    w = world(monkeypatch)
    clock = iter([0.0, ready_at])
    monkeypatch.setattr(sb, "_clock", lambda: next(clock))
    assert await w.bind() == sb.WRITTEN and w.runs.db_used == 1


@pytest.mark.asyncio
async def test_a_write_that_does_not_answer_in_time_is_stopped(monkeypatch):
    w = world(monkeypatch)
    monkeypatch.setattr(sb, "MIN_WRITE_SECONDS", 0.0)  # a short limit, for the test's speed
    w.db.create_delay = 0.5
    started = time.monotonic()
    assert await w.bind(timeout=0.3, reserve=0.25) == sb.TIMED_OUT
    assert time.monotonic() - started < 0.45
    await asyncio.sleep(0.6)
    assert w.stored() is None  # the fake's write was stopped on its way


@pytest.mark.asyncio
async def test_a_cancellation_arriving_as_the_binding_is_ready_stops_it_before_the_write(monkeypatch):
    """The worker cancelled in the very step the binding is ready (on Python 3.11 ``wait_for`` lost such a cancellation)."""
    w = world(monkeypatch)
    real = sb._prepare
    task: asyncio.Task | None = None

    async def prepare(*args, **kwargs):
        prepared = await real(*args, **kwargs)
        task.cancel()
        return prepared
    monkeypatch.setattr(sb, "_prepare", prepare)
    task = asyncio.create_task(w.bind())
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.05)
    assert w.stored() is None and w.db.writes == []


@pytest.mark.asyncio
async def test_the_workers_own_cancellation_is_not_swallowed_and_writes_nothing(monkeypatch):
    w = world(monkeypatch)
    w.s3.delay = 0.5
    task = asyncio.create_task(w.bind())
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    begun = len(w.s3.reads)
    await asyncio.sleep(0.6)  # the reads begun have ended (a thread runs on), and their results were dropped
    assert len(w.s3.reads) == begun and w.s3.done == begun and w.stored() is None and w.db.writes == []
    assert sb._POOL.free == sb.S3_THREADS


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["in_the_same_step", "one_step_later"])
async def test_the_workers_cancellation_coming_with_a_failing_read_is_never_lost(monkeypatch, when):
    """A read fails and the worker is cancelled at (or just after) that moment: the cancellation comes through, the
    worker never goes on to its model calls, and nothing is written."""
    w = world(monkeypatch)
    w.s3.delay = 0.01
    w.s3.fails[chunk_key(1)] = _client_error("AccessDenied")
    task: asyncio.Task | None = None
    loop = asyncio.get_running_loop()
    real_fail = sb._Lane.fail

    def fail(lane, why, code=None):  # in the read's own step, as the loop takes in its failure (HEAD's interleaving)
        if when == "in_the_same_step":
            task.cancel()
        else:
            loop.call_soon(task.cancel)
        real_fail(lane, why, code)
    monkeypatch.setattr(sb._Lane, "fail", fail)
    task = asyncio.create_task(w.bind())
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.05)
    assert w.stored() is None and w.db.writes == []


@pytest.mark.asyncio
@pytest.mark.parametrize("together", ["a_chunk_and_its_report", "every_read"])
async def test_reads_failing_together_leave_no_error_for_asyncio_to_log(monkeypatch, together):
    """S3 throttling: several reads fail in the same step. One outcome (skipped), and no "Task exception was never
    retrieved" error records later (each would be an error event in Sentry)."""
    import gc
    import logging

    class Catch(logging.Handler):
        def __init__(self) -> None:
            super().__init__(logging.ERROR)
            self.messages: list[str] = []

        def emit(self, record: logging.LogRecord) -> None:
            self.messages.append(record.getMessage().splitlines()[0])

    w = world(monkeypatch)
    w.s3.delay = 0.01
    for index in ([1] if together == "a_chunk_and_its_report" else range(len(w.chunks))):
        w.s3.fails[chunk_key(index)] = w.s3.fails[report_key(index)] = _client_error("SlowDown")
    catch = Catch()
    logging.getLogger("asyncio").addHandler(catch)
    try:
        assert await w.bind() == sb.SKIPPED
        await asyncio.sleep(0.05)
        gc.collect()
        await asyncio.sleep(0.05)
    finally:
        logging.getLogger("asyncio").removeHandler(catch)
    assert catch.messages == [] and w.stored() is None


@pytest.mark.asyncio
async def test_a_failing_read_leaves_no_cancellation_behind_on_the_worker(monkeypatch):
    w = world(monkeypatch)
    w.s3.fails[chunk_key(1)] = _client_error("AccessDenied")

    async def worker():
        outcome = await w.bind()
        async with asyncio.timeout(5):  # the worker's own later waits are unaffected
            await asyncio.sleep(0)
        return outcome, asyncio.current_task().cancelling()

    assert await asyncio.create_task(worker()) == (sb.SKIPPED, 0)


@pytest.mark.asyncio
async def test_one_failing_read_stops_the_others(monkeypatch):
    """A read fails while seven others are on their way: no read of the binding begins after that, the seven run on to
    their end in their threads (a thread cannot be stopped), their results are dropped, and nothing is written."""
    w = world(monkeypatch)
    w.s3.delay = 0.3
    w.s3.delays[chunk_key(0)] = 0.05
    w.s3.fails[chunk_key(0)] = _client_error("AccessDenied")
    assert await w.bind() == sb.SKIPPED
    assert len(w.s3.reads) == sb.READS_AT_ONCE and w.s3.in_flight == sb.READS_AT_ONCE - 1  # the others still on their way
    await asyncio.sleep(0.4)
    assert len(w.s3.reads) == sb.READS_AT_ONCE and w.s3.done == sb.READS_AT_ONCE - 1  # none begun after the failure
    assert w.stored() is None and w.db.writes == [] and sb._POOL.free == sb.S3_THREADS


@pytest.mark.asyncio
async def test_a_binding_takes_little_time_on_the_fixture(monkeypatch):
    """Measured: the fixture's whole binding with in-memory reads; real S3 adds its own read time."""
    w = world(monkeypatch)
    started = time.monotonic()
    assert await w.bind() == sb.WRITTEN
    assert time.monotonic() - started < 2.0
    assert len(json.dumps(w.expected(), ensure_ascii=False).encode("utf-8")) < 40_000  # far below MAX_BYTES
