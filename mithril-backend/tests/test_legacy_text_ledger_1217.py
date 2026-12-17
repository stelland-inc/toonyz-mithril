"""12-17 (cost ledger): the legacy text handlers book the provider and model that answered (the route), with a ledger
record that carries the call's tokens and price, not the old fixed ``gemini_text`` with an estimate. Everything is
mocked: no provider, no network, no Firestore."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.model_routing import Route
from app.models.job import JobStatus
from app.providers.llm.base import Usage
from app.services import cost_ledger

SOL = "gpt-6.2-sol"


def _job(**over):
    now = datetime.now(UTC)
    base = dict(id="job-1", project_id="proj-1", user_id="user-1", type=SimpleNamespace(value="story_adaptation"),
                retry_count=0, created_at=now, updated_at=now)
    return SimpleNamespace(**{**base, **over})


def _usage() -> Usage:
    return Usage(input_tokens=100_000, output_tokens=10_000, total_tokens=110_000)


def _openai_route():
    """A stand-in for ``route_for_call``: every task is routed to OpenAI's gpt-6.2-sol."""
    def route_for_call(task_id, *_a, **_k):
        return Route(task=task_id, provider="openai", model=SOL, reasoning_effort="low", max_output_tokens=None)
    return route_for_call


def _provider(result: dict, usage: Usage):
    provider = MagicMock()
    provider.id = "openai"
    provider.generate_structured = AsyncMock(return_value=(result, usage))
    return provider


def _assert_openai_booking(kwargs: dict, task: str) -> None:
    assert kwargs["provider_id"] == "openai_text"
    record = kwargs["ledger"]
    assert isinstance(record, cost_ledger.CostRecord)
    assert (record.provider, record.model, record.task_type) == ("openai", SOL, task)
    assert (record.input_tokens, record.output_tokens) == (100_000, 10_000)
    assert record.actual_cost_usd is not None and record.actual_cost_usd > 0
    assert record.cost_source == cost_ledger.PROVIDER_USAGE


# ------------------------------------------------------------------------------------------------- job_text_record


def test_job_text_record_carries_provider_model_tokens_and_actual_price():
    record = cost_ledger.job_text_record(_job(), provider="openai", model=SOL, usage=_usage(), task="story_adaptation")
    assert (record.provider, record.model, record.task_type) == ("openai", SOL, "story_adaptation")
    assert (record.job_id, record.project_id, record.user_id) == ("job-1", "proj-1", "user-1")
    assert (record.input_tokens, record.output_tokens) == (100_000, 10_000)
    # gpt-6.2-sol: $2 input, $10 output per 1M: (100,000 x 2 + 10,000 x 10) / 1M = 0.3
    assert record.actual_cost_usd == pytest.approx(0.3)
    assert record.cost_source == cost_ledger.PROVIDER_USAGE
    # the routed provider name is lower-cased; no provider falls back to gemini
    assert cost_ledger.job_text_record(_job(), provider="OpenAI", model=SOL, usage=_usage(), task="t").provider == \
        "openai"
    assert cost_ledger.job_text_record(_job(), provider=None, model="gemini-3.8-flash", usage=_usage(),
                                       task="t").provider == "gemini"


def test_job_text_record_gives_each_call_a_fresh_key_unless_one_is_given():
    a = cost_ledger.job_text_record(_job(), provider="openai", model=SOL, usage=_usage(), task="t")
    b = cost_ledger.job_text_record(_job(), provider="openai", model=SOL, usage=_usage(), task="t")
    assert a.call_key and b.call_key and a.call_key != b.call_key
    assert a.operation_id != b.operation_id  # two paid calls, two records
    c = cost_ledger.job_text_record(_job(), provider="openai", model=SOL, usage=_usage(), task="t", call_key="k1")
    d = cost_ledger.job_text_record(_job(), provider="openai", model=SOL, usage=_usage(), task="t", call_key="k1")
    assert c.call_key == d.call_key == "k1" and c.operation_id == d.operation_id


def test_job_text_record_is_none_safe_on_bad_input():
    # a provider that is not a name cannot be built: None, never an exception (the booking writes its plain record)
    assert cost_ledger.job_text_record(_job(), provider=123, model=SOL, usage=_usage(), task="t") is None
    # no job, no usage, or a usage of an unknown shape never raise
    record = cost_ledger.job_text_record(None, provider="openai", model=SOL, usage=None, task="t")
    assert record is None or record.provider == "openai"
    record = cost_ledger.job_text_record(_job(), provider="openai", model=SOL, usage=object(), task="t")
    assert record is None or record.model == SOL


# ------------------------------------------------------------------------------------------------- id_converter


@pytest.mark.asyncio
async def test_id_converter_glossary_books_the_routed_openai_call(monkeypatch):
    from app.workers.handlers import id_converter_generation as h

    now = datetime.now(UTC)
    job = SimpleNamespace(
        id="job1", project_id="p1", series_id=None, status=JobStatus.PENDING, user_id="u", file_uri=None,
        source_key=None, original_text="text", type=SimpleNamespace(value="id_converter_glossary"),
        created_at=now, updated_at=now,
    )
    queue = MagicMock(get_job=AsyncMock(return_value=job), update_job=AsyncMock(), update_job_status=AsyncMock())
    entities = [{"name": "유라", "type": "CHARACTER", "role": "main",
                 "variants": [{"id": "C_YURA_PRESENT", "description": "d"}]}]
    credits = MagicMock(record_credit=AsyncMock())
    monkeypatch.setattr(h, "route_for_call", _openai_route())
    monkeypatch.setattr(h, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(h, "get_id_converter_service", lambda: MagicMock(update_glossary=AsyncMock()))
    monkeypatch.setattr(h, "get_character_registry_service", lambda: MagicMock())
    monkeypatch.setattr(h, "bind_job_context", lambda _job: None)
    monkeypatch.setattr(h, "_get_api_key", lambda *_a: "key")
    monkeypatch.setattr(h, "check_cancellation", AsyncMock())
    monkeypatch.setattr(h, "_load_source_text", AsyncMock(return_value="text"))
    monkeypatch.setattr(h, "_is_first_conversion", AsyncMock(return_value=False))
    monkeypatch.setattr(h, "record_prompt_call", AsyncMock())
    monkeypatch.setattr(h, "_analyze_glossary_with_gemini", AsyncMock(return_value=(entities, _usage())))
    monkeypatch.setattr(h, "_chain_batch_conversion", AsyncMock())
    monkeypatch.setattr(h.settings, "character_registry_enabled", False, raising=False)
    monkeypatch.setattr("app.services.firestore.get_rc3_run_service",
                        lambda: MagicMock(get_project=AsyncMock(return_value={})))
    monkeypatch.setattr("app.services.credits.get_credits_service", lambda: credits)

    result = await h.process_glossary_analysis("job1")

    assert result["status"] == "completed"
    credits.record_credit.assert_awaited_once()
    _assert_openai_booking(credits.record_credit.await_args.kwargs, "id_converter_glossary")


# ------------------------------------------------------------------------------------------------- series video guide


@pytest.mark.asyncio
async def test_series_video_guide_books_the_routed_openai_call(monkeypatch):
    from app.workers.handlers import series_video_guide as h

    credits = MagicMock(record_credit=AsyncMock())
    provider = _provider({"genre": "drama"}, _usage())
    monkeypatch.setattr(h, "route_for_call", _openai_route())
    monkeypatch.setattr(h, "get_llm_provider", lambda _pid: provider)
    monkeypatch.setattr(h, "get_credits_service", lambda: credits)

    await h.generate_series_video_guide(user_id="user-1", project_id="proj-1", series_id="s1", parts=[],
                                        glossary=[], genre_hint="drama", api_key="key", job_id="job-1")

    assert provider.generate_structured.await_args.args[0] == SOL
    credits.record_credit.assert_awaited_once()
    kwargs = credits.record_credit.await_args.kwargs
    _assert_openai_booking(kwargs, "series_video_guide")
    record = kwargs["ledger"]
    assert (record.job_id, record.project_id, record.user_id, record.job_type) == (
        "job-1", "proj-1", "user-1", "series_video_guide")


# ------------------------------------------------------------------------------------------------- i2v storyboard


@pytest.mark.asyncio
async def test_i2v_action_script_books_the_routed_openai_call(monkeypatch):
    from app.workers.handlers import i2v_storyboard_generation as h

    credits = MagicMock(record_credit=AsyncMock())
    provider = _provider({"scenes": []}, _usage())
    monkeypatch.setattr(h, "route_for_call", _openai_route())
    monkeypatch.setattr(h, "get_llm_provider", lambda _pid: provider)
    monkeypatch.setattr(h, "record_prompt_call", AsyncMock())
    monkeypatch.setattr(h, "get_job_queue_service", lambda: MagicMock())
    monkeypatch.setattr("app.services.credits.get_credits_service", lambda: credits)

    await h._generate_i2v_action_script(_job(type=SimpleNamespace(value="i2v_storyboard")), "key",
                                        [{"clips": [{"clipId": "c1"}]}])

    credits.record_credit.assert_awaited_once()
    _assert_openai_booking(credits.record_credit.await_args.kwargs, "i2v_action_script")


# ------------------------------------------------------------------------------------------------- story adaptation


@pytest.mark.asyncio
async def test_story_adaptation_reasoning_pass_books_the_routed_openai_call(monkeypatch):
    from app.workers.handlers import story_adaptation_generation as h

    credits = MagicMock(record_credit=AsyncMock())
    provider = _provider({"scenes": []}, _usage())
    monkeypatch.setattr(h, "resolve_stage_llm", lambda *_a, **_k: ("openai", SOL))
    monkeypatch.setattr(h, "stage_effort", lambda *_a, **_k: "medium")
    monkeypatch.setattr(h, "get_llm_provider", lambda _pid: provider)
    monkeypatch.setattr(h, "record_prompt_call", AsyncMock())
    monkeypatch.setattr(h, "get_job_queue_service", lambda: MagicMock())
    monkeypatch.setattr(h, "get_credits_service", lambda: credits)

    await h._generate_scene_reasoning("job-1", _job(), "key", [{"sceneId": "s1", "clips": []}])

    credits.record_credit.assert_awaited_once()
    _assert_openai_booking(credits.record_credit.await_args.kwargs, "story_adaptation_reasoning")


@pytest.mark.asyncio
async def test_story_adaptation_book_text_credit_records_the_stage(monkeypatch):
    from app.workers.handlers import story_adaptation_generation as h

    credits = MagicMock(record_credit=AsyncMock())
    monkeypatch.setattr(h, "get_credits_service", lambda: credits)

    await h._book_text_credit(_job(), "job-1", "openai", SOL, _usage())
    _assert_openai_booking(credits.record_credit.await_args.kwargs, "story_adaptation")
    await h._book_text_credit(_job(), "job-1", "openai", SOL, _usage(), task="story_adaptation_direction")
    _assert_openai_booking(credits.record_credit.await_args.kwargs, "story_adaptation_direction")
