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
from app.services.s3 import get_id_converter_chapter_converted_key  # noqa: E402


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
