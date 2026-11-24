"""#895: IdConverter keeps chunk text in S3, not in Firestore docs."""

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from app.models.job import (
    IdConverterBatchJobSubmitRequest,
    IdConverterGlossaryJobSubmitRequest,
    JobStatus,
)
from app.services.s3 import get_id_converter_chunk_key, get_id_converter_converted_key
from app.workers.handlers import id_converter_generation as h


def test_glossary_request_needs_text_or_key() -> None:
    with pytest.raises(ValidationError):
        IdConverterGlossaryJobSubmitRequest(project_id="p")
    assert IdConverterGlossaryJobSubmitRequest(project_id="p", source_key="k").source_key == "k"
    assert IdConverterGlossaryJobSubmitRequest(project_id="p", original_text="t").original_text == "t"


def test_batch_request_needs_chunks_or_key() -> None:
    with pytest.raises(ValidationError):
        IdConverterBatchJobSubmitRequest(project_id="p", glossary=[])
    assert IdConverterBatchJobSubmitRequest(project_id="p", glossary=[], source_key="k").source_key == "k"


def test_keys_are_stable_and_ordered() -> None:
    assert get_id_converter_chunk_key("p", "j", 3) == "mithril/p/id-converter/j/chunk-0003.txt"
    assert get_id_converter_converted_key("p", "j") == "mithril/p/id-converter/j/converted.txt"


@pytest.fixture(autouse=True)
def _sequential_path(monkeypatch):
    # These tests cover the sequential S3 path; a local .env may turn the parallel one on (#898).
    # An autouse fixture, not _wire: the 898 tests reuse _wire and set the flag themselves.
    monkeypatch.setattr(h.settings, "id_converter_parallel_chunks_enabled", False, raising=False)

    @asynccontextmanager
    async def no_limit(provider):  # the Redis rate limiter is not under test (#898 wraps the call)
        yield

    monkeypatch.setattr(h, "distributed_rate_limit", no_limit)


def _batch_job(completed: int = 0) -> SimpleNamespace:
    return SimpleNamespace(
        id="job1", project_id="proj", user_id="u", type=SimpleNamespace(value="id_converter_batch"),
        status=JobStatus.PENDING, source_key="mithril/proj/id-converter/source.txt",
        chunks_data=None, completed_chunks=completed, total_chunks=None,
        current_chunk_index=0, glossary_result=[], cancellation_requested=False,
    )


def _wire(monkeypatch, job, source: str, store: dict):
    jq = MagicMock()
    jq.get_job = AsyncMock(return_value=job)
    jq.update_job = AsyncMock()
    jq.update_job_status = AsyncMock()
    ic = MagicMock()
    ic.update_step = AsyncMock()
    ic.set_converted_text = AsyncMock()
    ic.update_chunks = AsyncMock()

    async def download(key, bucket=None):
        return source if key == job.source_key else store[key]

    async def upload(key, text, **kw):
        store[key] = text

    async def convert(chunk_text, glossary, prev, api_key, template=None):
        convert.prev.append(prev)
        return f"T[{chunk_text[:3]}]", {}

    convert.prev = []
    monkeypatch.setattr(h.settings, "pictures_bucket", "pics", raising=False)
    monkeypatch.setattr(h, "get_job_queue_service", lambda: jq)
    monkeypatch.setattr(h, "get_id_converter_service", lambda: ic)
    monkeypatch.setattr(h, "download_text_object", download)
    monkeypatch.setattr(h, "upload_text_object", upload)
    monkeypatch.setattr(h, "_convert_chunk_with_gemini", convert)
    monkeypatch.setattr(h, "_get_api_key", lambda *a, **k: "key")
    monkeypatch.setattr(h, "bind_job_context", lambda j: None)
    monkeypatch.setattr(h, "record_prompt_call", AsyncMock())
    monkeypatch.setattr(h, "validate_id_converter_batch_chunk_output", lambda *a, **k: None)
    return jq, ic, convert


@pytest.mark.asyncio
async def test_batch_s3_never_writes_chunk_text_to_firestore(monkeypatch) -> None:
    source = ("abc" * 1000 + "\n") * 4  # > 1 chunk
    job, store = _batch_job(), {}
    jq, ic, convert = _wire(monkeypatch, job, source, store)

    result = await h.process_batch_conversion("job1")

    assert result["status"] == "completed"
    for call in jq.update_job.await_args_list:
        assert "chunks_data" not in call.kwargs
    ic.update_chunks.assert_not_awaited()
    total = result["total_chunks"]
    assert total >= 2
    for i in range(total):
        assert get_id_converter_chunk_key("proj", "job1", i) in store
    joined = store[get_id_converter_converted_key("proj", "job1")]
    assert joined.count("T[") == total
    ic.set_converted_text.assert_awaited_once()


@pytest.mark.asyncio
async def test_batch_s3_resume_uses_stored_prev_chunk(monkeypatch) -> None:
    source = ("abc" * 1000 + "\n") * 4
    job = _batch_job(completed=1)
    store = {get_id_converter_chunk_key("proj", "job1", 0): "PREVIOUS-TAGGED"}
    jq, ic, convert = _wire(monkeypatch, job, source, store)

    await h.process_batch_conversion("job1")

    assert convert.prev[0] == "PREVIOUS-TAGGED"  # context for chunk 1 came from S3
    joined = store[get_id_converter_converted_key("proj", "job1")]
    assert joined.startswith("PREVIOUS-TAGGED\n\n")
