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
