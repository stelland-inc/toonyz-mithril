"""#970: the handler builds `placeContext` from the split and the glossary — advisory, fail-open."""

import logging

import pytest

from app.workers.handlers import story_adaptation_generation as handler

PART_1 = "수완은 L_SUWAN_YARD까지 걸어 나왔다."
PART_2 = "“그래?” " + "가" * 50 + " 그는 L_TAESEOB_HOUSE에 도착했다."
DOC = {"glossary": [
    {"type": "LOCATION", "name": "수완의 집 마당", "variants": [{"id": "L_SUWAN_YARD"}]},
    {"type": "LOCATION", "name": "태섭의 집", "variants": [{"id": "L_TAESEOB_HOUSE"}]},
]}


class _Job:
    def __init__(self, part_index: int | None, project_type: str | None = "text-to-video") -> None:
        self.project_id, self.part_index, self.project_type = "p1", part_index, project_type


def _split(monkeypatch: pytest.MonkeyPatch, texts: dict[int, str] | None) -> list[str]:
    calls: list[str] = []

    async def _load(job_id: str, job: object) -> dict[int, str] | None:
        calls.append(job_id)
        return texts

    monkeypatch.setattr(handler, "_load_split_texts", _load)
    return calls


@pytest.mark.asyncio
async def test_part_two_carries_the_last_place_of_part_one(monkeypatch):
    _split(monkeypatch, {0: PART_1, 1: PART_2})
    ctx = await handler._build_place_context("j", _Job(1), PART_2, DOC)
    assert ctx["carriedPlaceId"] == "L_SUWAN_YARD"
    assert ctx["carriedFromPart"] == 0
    assert ctx["partPlaceIds"] == ["L_TAESEOB_HOUSE"]
    assert ctx["placeNames"] == {"L_SUWAN_YARD": "수완의 집 마당", "L_TAESEOB_HOUSE": "태섭의 집"}


@pytest.mark.asyncio
async def test_first_part_has_nothing_to_carry(monkeypatch):
    _split(monkeypatch, {0: PART_1, 1: PART_2})
    ctx = await handler._build_place_context("j", _Job(0), PART_1, DOC)
    assert ctx["carriedPlaceId"] is None
    assert ctx["partPlaceIds"] == ["L_SUWAN_YARD"]
    ctx = await handler._build_place_context("j", _Job(None), PART_1, DOC)
    assert ctx["carriedPlaceId"] is None  # unset part index = part 0


@pytest.mark.asyncio
async def test_a_run_alone_reads_the_split_not_the_previous_adaptation(monkeypatch):
    _split(monkeypatch, {0: PART_1, 1: PART_2, 2: "L_X"})
    ctx = await handler._build_place_context("j", _Job(2), "L_X", DOC)
    assert ctx["carriedPlaceId"] == "L_TAESEOB_HOUSE"
    assert ctx["carriedFromPart"] == 1


@pytest.mark.asyncio
async def test_split_load_failure_gives_none(monkeypatch):
    _split(monkeypatch, None)
    assert await handler._build_place_context("j", _Job(1), PART_2, DOC) is None


@pytest.mark.asyncio
async def test_glossary_doc_read_failure_gives_none_without_reading_the_split(monkeypatch):
    calls = _split(monkeypatch, {0: PART_1})
    assert await handler._build_place_context("j", _Job(1), PART_2, None) is None
    assert calls == []


@pytest.mark.asyncio
async def test_unexpected_error_is_fail_open(monkeypatch):
    _split(monkeypatch, {0: PART_1})

    def boom(*args, **kwargs):
        raise ValueError("bad glossary")

    monkeypatch.setattr(handler, "build_place_context", boom)
    assert await handler._build_place_context("j", _Job(1), PART_2, DOC) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("project_type", ["manga-to-video", "webtoon-to-video-nsfw", "image-to-video"])
async def test_image_to_video_types_are_skipped(monkeypatch, project_type):
    calls = _split(monkeypatch, {0: PART_1, 1: PART_2})
    assert await handler._build_place_context("j", _Job(1, project_type), PART_2, DOC) is None
    assert calls == []


@pytest.mark.asyncio
async def test_logs_counts_only(monkeypatch, caplog):
    _split(monkeypatch, {0: PART_1, 1: PART_2})
    with caplog.at_level(logging.INFO, logger=handler.logger.name):
        await handler._build_place_context("j", _Job(1), PART_2, DOC)
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "place context" in logged
    for private in ("L_SUWAN_YARD", "L_TAESEOB_HOUSE", "수완", "태섭"):
        assert private not in logged
