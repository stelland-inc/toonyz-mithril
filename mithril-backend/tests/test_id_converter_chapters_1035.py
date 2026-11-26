"""#1035: Single Chapter jobs carry an ordered chapter_sources list (contract only so far)."""

import pytest
from pydantic import ValidationError

from app.models.job import (
    ChapterSource,
    IdConverterBatchJobSubmitRequest,
    IdConverterGlossaryJobSubmitRequest,
)

CHAPTERS = [{"id": "a", "key": "k/a.txt"}, {"id": "b", "key": "k/b.txt"}]


def test_glossary_accepts_chapter_sources_alone():
    req = IdConverterGlossaryJobSubmitRequest(project_id="p", chapter_sources=CHAPTERS)
    assert req.chapter_sources == [ChapterSource(**c) for c in CHAPTERS]
    assert req.source_key is None


def test_batch_accepts_chapter_sources_alone():
    req = IdConverterBatchJobSubmitRequest(
        project_id="p", glossary=[], chapter_sources=CHAPTERS
    )
    assert [c.id for c in req.chapter_sources] == ["a", "b"]


@pytest.mark.parametrize("extra", [{"source_key": "k"}, {"original_text": "x"}])
def test_glossary_rejects_chapter_sources_with_other_source(extra):
    with pytest.raises(ValidationError):
        IdConverterGlossaryJobSubmitRequest(
            project_id="p", chapter_sources=CHAPTERS, **extra
        )


@pytest.mark.parametrize("extra", [{"source_key": "k"}, {"chunks": [{"originalIndex": 0}]}])
def test_batch_rejects_chapter_sources_with_other_source(extra):
    with pytest.raises(ValidationError):
        IdConverterBatchJobSubmitRequest(
            project_id="p", glossary=[], chapter_sources=CHAPTERS, **extra
        )


def test_empty_and_duplicate_chapter_sources_rejected():
    with pytest.raises(ValidationError):
        IdConverterGlossaryJobSubmitRequest(project_id="p", chapter_sources=[])
    with pytest.raises(ValidationError):
        IdConverterGlossaryJobSubmitRequest(
            project_id="p", chapter_sources=[CHAPTERS[0], CHAPTERS[0]]
        )


def test_no_source_still_rejected_and_old_kinds_unchanged():
    with pytest.raises(ValidationError):
        IdConverterGlossaryJobSubmitRequest(project_id="p")
    with pytest.raises(ValidationError):
        IdConverterBatchJobSubmitRequest(project_id="p", glossary=[])
    assert IdConverterGlossaryJobSubmitRequest(project_id="p", source_key="k").chapter_sources is None
    assert IdConverterBatchJobSubmitRequest(project_id="p", glossary=[], source_key="k").chapter_sources is None


# --- step 2: create_chapter_chunks -------------------------------------------

from app.workers.handlers.id_converter_generation import (  # noqa: E402
    CHUNK_SIZE,
    create_chapter_chunks,
    create_chunks,
)

LONG = ("line of chapter text\n" * 600)  # > 2 chunks
SHORT = "short chapter\n"


def test_chapter_chunks_match_create_chunks_per_chapter():
    texts = [LONG, SHORT, LONG[:7000]]
    chunks = create_chapter_chunks(texts)
    for ci, text in enumerate(texts):
        got = [c["originalText"] for c in chunks if c["chapterIndex"] == ci]
        assert got == [c["originalText"] for c in create_chunks(text)]
        assert "".join(got) == text


def test_chapter_chunks_global_indexes_and_order():
    chunks = create_chapter_chunks([LONG, SHORT, LONG])
    assert [c["originalIndex"] for c in chunks] == list(range(len(chunks)))
    chapters = [c["chapterIndex"] for c in chunks]
    assert chapters == sorted(chapters)
    assert set(chapters) == {0, 1, 2}
    assert max(len(c["originalText"]) for c in chunks) <= CHUNK_SIZE


def test_chapter_chunks_never_span_chapters():
    # Two short chapters would fit one CHUNK_SIZE chunk if joined; they must stay apart.
    chunks = create_chapter_chunks([SHORT, SHORT])
    assert [c["originalText"] for c in chunks] == [SHORT, SHORT]
    assert [c["chapterIndex"] for c in chunks] == [0, 1]


def test_chapter_chunks_skip_empty_chapter_but_keep_indexes():
    chunks = create_chapter_chunks([SHORT, "", SHORT])
    assert [c["chapterIndex"] for c in chunks] == [0, 2]
    assert [c["originalIndex"] for c in chunks] == [0, 1]
    assert create_chapter_chunks([]) == []


# --- step 3: S3 key, set_converted_text, job create ---------------------------

from unittest.mock import AsyncMock, MagicMock  # noqa: E402

from app.services import firestore as fs  # noqa: E402
from app.services.s3 import (  # noqa: E402
    get_id_converter_chapter_converted_key,
    get_id_converter_converted_key,
)


def _service(monkeypatch):
    service = object.__new__(fs.JobQueueService)
    job_set = AsyncMock()
    snap = MagicMock(exists=False)
    projects = MagicMock()
    projects.document.return_value.get = AsyncMock(return_value=snap)
    service.db = MagicMock()
    service.db.collection.return_value = projects
    monkeypatch.setattr(service, "_job_ref", lambda _id: MagicMock(set=job_set))
    monkeypatch.setattr(fs, "get_settings", lambda: MagicMock(
        character_registry_enabled=False, place_registry_enabled=False))
    return service, job_set


def _id_converter_service(monkeypatch):
    service = object.__new__(fs.IdConverterService)
    doc_set = AsyncMock()
    monkeypatch.setattr(service, "_doc_ref", lambda _p: MagicMock(set=doc_set))
    return service, doc_set


def test_chapter_converted_key_is_per_job_and_chapter():
    assert (
        get_id_converter_chapter_converted_key("p", "j", "c1")
        == "mithril/p/id-converter/j/chapter-c1.txt"
    )
    assert get_id_converter_chapter_converted_key("p", "j", "a/b").endswith("chapter-a_b.txt")


@pytest.mark.asyncio
async def test_set_converted_text_writes_chapter_list(monkeypatch):
    service, doc_set = _id_converter_service(monkeypatch)
    chapters = [{"id": "a", "key": "k/a", "url": "u/a"}, {"id": "b", "key": "k/b", "url": "u/b"}]
    await service.set_converted_text("p", "k", "u", "j", converted_chapters=chapters)
    written = doc_set.call_args.args[0]
    assert written["convertedChapters"] == chapters
    assert doc_set.call_args.kwargs == {"merge": True}


@pytest.mark.asyncio
@pytest.mark.parametrize("absent", [None, []])
async def test_set_converted_text_clears_chapter_list_when_absent(monkeypatch, absent):
    service, doc_set = _id_converter_service(monkeypatch)
    await service.set_converted_text("p", "k", "u", "j", converted_chapters=absent)
    assert doc_set.call_args.args[0]["convertedChapters"] is fs.firestore.DELETE_FIELD
    # positional call used by existing callers still works
    await service.set_converted_text("p", "k", "u", "j")
    assert doc_set.call_args.args[0]["convertedChapters"] is fs.firestore.DELETE_FIELD


@pytest.mark.asyncio
async def test_glossary_job_stores_chapter_sources(monkeypatch):
    service, job_set = _service(monkeypatch)
    req = IdConverterGlossaryJobSubmitRequest(project_id="p", chapter_sources=CHAPTERS)
    job = await service.create_id_converter_glossary_job(req, "u")
    assert job.chapter_sources == CHAPTERS
    assert job_set.call_args.args[0]["chapter_sources"] == CHAPTERS
    assert job.source_key is None


@pytest.mark.asyncio
async def test_batch_job_with_chapters_has_no_inline_chunks(monkeypatch):
    service, job_set = _service(monkeypatch)
    req = IdConverterBatchJobSubmitRequest(project_id="p", glossary=[], chapter_sources=CHAPTERS)
    job = await service.create_id_converter_batch_job(req, "u", total_chunks=7)
    assert job.chapter_sources == CHAPTERS
    assert job.chunks_data is None
    assert job.total_chunks == 7


@pytest.mark.asyncio
async def test_jobs_without_chapters_store_none(monkeypatch):
    service, _ = _service(monkeypatch)
    req = IdConverterBatchJobSubmitRequest(project_id="p", glossary=[], source_key="k")
    job = await service.create_id_converter_batch_job(req, "u", total_chunks=3)
    assert job.chapter_sources is None
    assert job.total_chunks == 3


# --- step 4: handler ----------------------------------------------------------

from contextlib import asynccontextmanager  # noqa: E402

from app.workers.handlers import id_converter_generation as h  # noqa: E402
from tests.test_id_converter_s3_895 import _batch_job, _wire  # noqa: E402

CH_A = "alpha line\n" * 700   # > 1 chunk
CH_B = "beta line\n"
CH_C = "gamma line\n" * 700


@pytest.fixture
def sequential(monkeypatch):
    monkeypatch.setattr(h.settings, "id_converter_parallel_chunks_enabled", False, raising=False)

    @asynccontextmanager
    async def no_limit(provider):
        yield

    monkeypatch.setattr(h, "distributed_rate_limit", no_limit)


def _chapter_job(sources):
    job = _batch_job()
    job.source_key = None
    job.chapter_sources = sources
    return job


@pytest.mark.asyncio
async def test_load_source_text_joins_chapters_in_order(monkeypatch):
    store = {"k/a": "AAA", "k/b": "BBB", "k/c": "CCC"}

    async def download(key, bucket=None):
        return store[key]

    monkeypatch.setattr(h, "download_text_object", download)
    monkeypatch.setattr(h.settings, "pictures_bucket", "pics", raising=False)
    sources = [{"id": "c", "key": "k/c"}, {"id": "a", "key": "k/a"}, {"id": "b", "key": "k/b"}]
    job = _chapter_job(sources)
    job.original_text = None
    assert await h._load_source_text(job) == "CCC\n\nAAA\n\nBBB"


@pytest.mark.asyncio
async def test_batch_writes_one_converted_object_per_chapter(monkeypatch, sequential):
    sources = [{"id": "a", "key": "k/a"}, {"id": "b", "key": "k/b"}, {"id": "c", "key": "k/c"}]
    job = _chapter_job(sources)
    store = {"k/a": CH_A, "k/b": CH_B, "k/c": CH_C}
    jq, ic, convert = _wire(monkeypatch, job, "", store)

    result = await h.process_batch_conversion("job1")

    assert result["status"] == "completed"
    expected_chunks = create_chapter_chunks([CH_A, CH_B, CH_C])
    assert result["total_chunks"] == len(expected_chunks)
    # a chunk never mixes chapters: each converted chunk starts with its chapter's first 3 chars
    per_chapter = {}
    for ci, sid in enumerate(["a", "b", "c"]):
        key = get_id_converter_chapter_converted_key("proj", "job1", sid)
        per_chapter[sid] = store[key]
        n = sum(1 for c in expected_chunks if c["chapterIndex"] == ci)
        assert store[key].count("T[") == n
    assert per_chapter["a"].count("T[alp]") == per_chapter["a"].count("T[")
    assert per_chapter["b"] == "T[bet]"
    assert per_chapter["c"].count("T[gam]") == per_chapter["c"].count("T[")

    kwargs = ic.set_converted_text.await_args.kwargs
    assert [c["id"] for c in kwargs["converted_chapters"]] == ["a", "b", "c"]
    assert kwargs["converted_chapters"][1]["key"] == get_id_converter_chapter_converted_key(
        "proj", "job1", "b"
    )
    # joined converted.txt keeps its shape: all chunks, "\n\n"
    joined = store[get_id_converter_converted_key("proj", "job1")]
    assert joined == "\n\n".join(
        per_chapter[s] for s in ["a", "b", "c"]
    )


@pytest.mark.asyncio
async def test_batch_chapter_job_without_text_chapter_leaves_it_out(monkeypatch, sequential):
    sources = [{"id": "a", "key": "k/a"}, {"id": "e", "key": "k/e"}, {"id": "c", "key": "k/c"}]
    job = _chapter_job(sources)
    store = {"k/a": CH_B, "k/e": "", "k/c": CH_B}
    jq, ic, _ = _wire(monkeypatch, job, "", store)
    await h.process_batch_conversion("job1")
    ids = [c["id"] for c in ic.set_converted_text.await_args.kwargs["converted_chapters"]]
    assert ids == ["a", "c"]


@pytest.mark.asyncio
async def test_batch_without_chapters_is_unchanged(monkeypatch, sequential):
    source = ("abc" * 1000 + "\n") * 4
    job = _batch_job()
    store = {}
    jq, ic, _ = _wire(monkeypatch, job, source, store)
    result = await h.process_batch_conversion("job1")
    assert result["status"] == "completed"
    assert ic.set_converted_text.await_args.kwargs["converted_chapters"] is None
    assert not any("chapter-" in k for k in store)
    assert "chapterIndex" not in create_chunks(source)[0]


@pytest.mark.asyncio
async def test_chain_forwards_chapter_sources(monkeypatch):
    sources = [{"id": "a", "key": "k/a"}, {"id": "b", "key": "k/b"}]
    job = _chapter_job(sources)
    job.user_id = "u"
    texts = {"k/a": CH_A, "k/b": CH_B}

    async def download(key, bucket=None):
        return texts[key]

    created = {}

    async def create_batch(req, user_id, total_chunks=None):
        created["req"], created["total"] = req, total_chunks
        return MagicMock(id="batch1")

    jq = MagicMock(create_id_converter_batch_job=create_batch)
    ic = MagicMock(get_data=AsyncMock(return_value=None), update_step=AsyncMock())
    kiq = AsyncMock()
    monkeypatch.setattr(h, "download_text_object", download)
    monkeypatch.setattr(h.settings, "pictures_bucket", "pics", raising=False)
    monkeypatch.setattr(h, "get_job_queue_service", lambda: jq)
    monkeypatch.setattr(h, "get_id_converter_service", lambda: ic)
    import app.workers.tasks as tasks
    monkeypatch.setattr(tasks.process_id_converter_batch_job, "kiq", kiq)

    await h._chain_batch_conversion(job, [{"id": "C_001"}], None, "joined")

    req = created["req"]
    assert [c.id for c in req.chapter_sources] == ["a", "b"]
    assert req.source_key is None and not req.chunks
    assert created["total"] == len(create_chapter_chunks([CH_A, CH_B]))
    kiq.assert_awaited_once()


# --- step 5: route pass-through -----------------------------------------------

from datetime import datetime, timezone  # noqa: E402
from types import SimpleNamespace  # noqa: E402

from app.api.routes import id_converter_jobs as routes  # noqa: E402


@pytest.mark.asyncio
async def test_submit_routes_pass_chapter_sources_to_job_create(monkeypatch):
    seen = {}

    def _job():
        return SimpleNamespace(id="j1", status=fs.JobStatus.PENDING, created_at=datetime.now(timezone.utc))

    async def create_glossary(req, uid):
        seen["glossary"] = req
        return _job()

    async def create_batch(req, uid):
        seen["batch"] = req
        return _job()

    jq = MagicMock(
        create_id_converter_glossary_job=create_glossary,
        create_id_converter_batch_job=create_batch,
    )
    monkeypatch.setattr(routes, "get_job_queue_service", lambda: jq)
    monkeypatch.setattr(routes.process_id_converter_glossary_job, "kiq", AsyncMock())
    monkeypatch.setattr(routes.process_id_converter_batch_job, "kiq", AsyncMock())
    user = SimpleNamespace(uid="u")
    # M1 U3 (security): the user owns the project, and its chapters are the project's own files.
    import app.api.rc3_access as access
    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=AsyncMock(return_value={"ownerId": "u"})))
    own = [{"id": "a", "key": "mithril/p/id-converter/chapters/a.txt"}, {"id": "b", "key": "mithril/p/id-converter/chapters/b.txt"}]

    g = IdConverterGlossaryJobSubmitRequest(project_id="p", chapter_sources=own)
    b = IdConverterBatchJobSubmitRequest(project_id="p", glossary=[], chapter_sources=own)
    await routes.submit_glossary_analysis_job(g, user)
    await routes.submit_batch_conversion_job(b, user)

    assert [c.id for c in seen["glossary"].chapter_sources] == ["a", "b"]
    assert [c.key for c in seen["batch"].chapter_sources] == [own[0]["key"], own[1]["key"]]
