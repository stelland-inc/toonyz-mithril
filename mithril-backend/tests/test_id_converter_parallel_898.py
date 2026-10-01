"""#898: parallel IdConverter chunk tagging, set-based resume, boundary variant check."""

import asyncio
from contextlib import asynccontextmanager

import pytest

from app.core.id_converter_boundary import VariantFlip, find_variant_flips
from app.services.s3 import get_id_converter_chunk_key, get_id_converter_converted_key
from app.workers.handlers import id_converter_generation as h
from tests.test_id_converter_s3_895 import _batch_job, _wire

GLOSSARY = [
    {"name": "Cain", "variants": [{"id": "C_001_YOUNG"}, {"id": "C_001_ADULT"}]},
    {"name": "Abel", "variants": [{"id": "A_001"}, {"id": "A_001_2"}]},
]


# --- boundary detection (pure) ------------------------------------------------


def test_flip_detected_between_last_and_first_variant() -> None:
    flips = find_variant_flips("x C_001_ADULT y C_001_YOUNG", "C_001_ADULT z", GLOSSARY)
    assert flips == [VariantFlip("Cain", "C_001_YOUNG", "C_001_ADULT")]


def test_same_variant_or_absent_entity_is_not_a_flip() -> None:
    assert find_variant_flips("C_001_YOUNG", "C_001_YOUNG later C_001_ADULT", GLOSSARY) == []
    assert find_variant_flips("C_001_YOUNG", "nobody tagged here", GLOSSARY) == []
    assert find_variant_flips("no tags", "C_001_ADULT", GLOSSARY) == []


def test_id_prefix_does_not_match_longer_id() -> None:
    # A_001 must not be read out of A_001_2, nor out of a longer token.
    assert find_variant_flips("A_001_2", "A_001_2", GLOSSARY) == []
    assert find_variant_flips("A_001", "A_001_2", GLOSSARY) == [VariantFlip("Abel", "A_001", "A_001_2")]
    assert find_variant_flips("XA_001", "A_001_2", GLOSSARY) == []


def test_empty_glossary() -> None:
    assert find_variant_flips("a", "b", []) == []


# --- handler ------------------------------------------------------------------

SOURCE = "".join(f"L{n}" + "a" * 3000 + "\n" for n in range(6))


@pytest.fixture
def parallel(monkeypatch):
    monkeypatch.setattr(h.settings, "id_converter_parallel_chunks_enabled", True, raising=False)
    monkeypatch.setattr(h.settings, "id_converter_tag_only_enabled", True, raising=False)
    monkeypatch.setattr(h.settings, "id_converter_chunk_concurrency", 3, raising=False)

    @asynccontextmanager
    async def no_limit(provider):
        no_limit.providers.append(provider)
        yield

    no_limit.providers = []
    monkeypatch.setattr(h, "distributed_rate_limit", no_limit)
    return no_limit


def _install_convert(monkeypatch, fn) -> None:
    monkeypatch.setattr(h, "_convert_chunk_with_gemini", fn)


@pytest.mark.asyncio
async def test_chunks_run_concurrently_bounded_and_use_original_tail(monkeypatch, parallel) -> None:
    job, store = _batch_job(), {}
    jq, ic, _ = _wire(monkeypatch, job, SOURCE, store)
    chunks = h.create_chunks(SOURCE)
    assert len(chunks) >= 4

    inflight = peak = 0
    seen: dict[str, str] = {}

    async def convert(chunk_text, glossary, prev, api_key, template=None):
        nonlocal inflight, peak
        inflight += 1
        peak = max(peak, inflight)
        seen[chunk_text[:2]] = prev
        await asyncio.sleep(0.05)
        inflight -= 1
        return f"T[{chunk_text[:2]}]", {}

    _install_convert(monkeypatch, convert)
    result = await h.process_batch_conversion("job1")

    assert result["status"] == "completed"
    assert peak == 3  # bounded by ID_CONVERTER_CHUNK_CONCURRENCY, and actually parallel
    assert set(parallel.providers) == {"gemini_text"}
    # chunk i's context is chunk i-1's ORIGINAL tail, not its tagged output
    assert seen[chunks[1]["originalText"][:2]] == chunks[0]["originalText"][-1000:]
    assert seen[chunks[0]["originalText"][:2]] == ""
    # joined in chunk order even though completion order is arbitrary
    joined = store[get_id_converter_converted_key("proj", "job1")]
    assert joined == "\n\n".join(f"T[{c['originalText'][:2]}]" for c in chunks)
    # the recorded set is complete and small ints only
    last = [c.kwargs for c in jq.update_job.await_args_list if "completed_chunk_indexes" in c.kwargs][-1]
    assert last["completed_chunk_indexes"] == list(range(len(chunks)))
    assert last["completed_chunks"] == len(chunks)


@pytest.mark.asyncio
async def test_resume_skips_out_of_order_completed_chunks(monkeypatch, parallel) -> None:
    chunks = h.create_chunks(SOURCE)
    job = _batch_job(completed=2)
    job.completed_chunk_indexes = [0, 2]  # NOT a prefix
    store = {
        get_id_converter_chunk_key("proj", "job1", 0): "T[L0]",
        get_id_converter_chunk_key("proj", "job1", 2): "T[L2]",
    }
    _wire(monkeypatch, job, SOURCE, store)
    called: list[str] = []

    async def convert(chunk_text, glossary, prev, api_key, template=None):
        called.append(chunk_text[:2])
        return f"T[{chunk_text[:2]}]", {}

    _install_convert(monkeypatch, convert)
    await h.process_batch_conversion("job1")

    assert "L0" not in called and "L2" not in called  # no re-tagging
    assert "L1" in called  # and nothing skipped
    joined = store[get_id_converter_converted_key("proj", "job1")]
    assert joined == "\n\n".join(f"T[{c['originalText'][:2]}]" for c in chunks)


@pytest.mark.asyncio
async def test_boundary_flip_reruns_next_chunk_with_tagged_tail(monkeypatch, parallel, capsys) -> None:
    job, store = _batch_job(), {}
    job.glossary_result = GLOSSARY
    _wire(monkeypatch, job, SOURCE, store)
    calls: list[tuple[str, str]] = []

    async def convert(chunk_text, glossary, prev, api_key, template=None):
        marker = chunk_text[:2]
        calls.append((marker, prev))
        if marker == "L0":
            return "flashback C_001_YOUNG", {}
        if marker == "L1":
            # blind parallel pass sees no tags and flips; with the tagged tail it holds
            return ("C_001_YOUNG cont" if "C_001_YOUNG" in prev else "C_001_ADULT cont"), {}
        return f"T[{marker}]", {}

    _install_convert(monkeypatch, convert)
    await h.process_batch_conversion("job1")

    l1 = [c for c in calls if c[0] == "L1"]
    assert len(l1) == 2  # one blind run, one re-run
    assert l1[1][1] == "flashback C_001_YOUNG"[-1000:]  # re-run got the TAGGED tail
    assert store[get_id_converter_chunk_key("proj", "job1", 1)] == "C_001_YOUNG cont"
    assert "C_001_ADULT" not in store[get_id_converter_converted_key("proj", "job1")]
    assert len([c for c in calls if c[0] == "L2"]) == 1  # no flip, no re-run

    log = [line for line in capsys.readouterr().out.splitlines() if "boundary_rerun" in line]
    assert len(log) == 1
    assert '"entity": "Cain"' in log[0] and '"from": "C_001_YOUNG"' in log[0]
    assert '"to": "C_001_ADULT"' in log[0] and '"changed": true' in log[0]


@pytest.mark.asyncio
async def test_failure_cancels_in_flight_and_keeps_finished_chunks(monkeypatch, parallel) -> None:
    job, store = _batch_job(), {}
    jq, _, _ = _wire(monkeypatch, job, SOURCE, store)
    retry = []

    async def fake_error(job_, error, state_machine, custom_api_key=None):
        retry.append(error)
        return {"status": "retry_scheduled"}

    monkeypatch.setattr(h, "_handle_batch_error", fake_error)

    async def convert(chunk_text, glossary, prev, api_key, template=None):
        if chunk_text.startswith("L1"):
            raise RuntimeError("boom")
        if chunk_text.startswith("L0"):
            return "T[L0]", {}
        await asyncio.sleep(5)  # would hang the test if not cancelled
        return "never", {}

    _install_convert(monkeypatch, convert)
    result = await asyncio.wait_for(h.process_batch_conversion("job1"), timeout=3)

    assert result["status"] == "retry_scheduled" and retry
    assert get_id_converter_chunk_key("proj", "job1", 0) in store
    assert get_id_converter_converted_key("proj", "job1") not in store


@pytest.mark.asyncio
async def test_flag_off_stays_sequential(monkeypatch) -> None:
    monkeypatch.setattr(h.settings, "id_converter_parallel_chunks_enabled", False, raising=False)
    job, store = _batch_job(), {}
    _wire(monkeypatch, job, SOURCE, store)
    order: list[str] = []

    async def convert(chunk_text, glossary, prev, api_key, template=None):
        order.append(chunk_text[:2])
        return f"T[{chunk_text[:2]}]", {}

    _install_convert(monkeypatch, convert)
    await h.process_batch_conversion("job1")

    assert order == [f"L{n}" for n in range(len(order))]
    # context is the TAGGED previous output, as before
    assert store[get_id_converter_converted_key("proj", "job1")].count("T[") == len(order)
