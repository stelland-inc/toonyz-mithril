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
