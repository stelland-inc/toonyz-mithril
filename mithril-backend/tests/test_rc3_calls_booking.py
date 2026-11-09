"""#1014: call_stage books LLM spend; book_rc3_cost never raises."""

from types import SimpleNamespace

import pytest

from app.models.job import JobType
from app.providers.llm.base import Usage
from app.workers.handlers import rc3_calls
from app.workers.handlers.rc3_calls import CallRecorder, RunStoppedError, book_rc3_cost, call_stage

JOB = SimpleNamespace(id="j1", project_id="p1", user_id="u1", type=JobType.RC3_DIRECTION)


class FakeCredits:
    def __init__(self, raises=False):
        self.rows = []
        self.raises = raises

    async def record_credit(self, **kwargs):
        if self.raises:
            raise RuntimeError("ledger down")
        self.rows.append(kwargs)


class Template:
    version = "v1"

    def render(self):
        return "system"


class Provider:
    def __init__(self, reply=None, exc=None):
        self.reply, self.exc = reply, exc

    async def generate_structured(self, model, prompt, schema, **kwargs):
        if self.exc:
            raise self.exc
        return self.reply, Usage(1000, 2000, 3000)


@pytest.fixture
def credits(monkeypatch):
    fake = FakeCredits()
    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: fake)

    async def fake_upload(key, payload, **_):
        return None

    monkeypatch.setattr(rc3_calls, "upload_json_object", fake_upload)
    return fake


async def _call(provider, job=JOB):
    async def update(fields):
        return None

    recorder = CallRecorder("rc3/p1/x", update, job=job)
    return await call_stage(
        recorder,
        provider=provider,
        provider_id="anthropic",
        model="claude-sonnet-5-5",
        api_key="k",
        template=Template(),
        stage="s",
        schema_name="story",
        file_name="f.json",
        payload={},
    )


@pytest.mark.asyncio
async def test_schema_failure_is_still_booked(credits):
    with pytest.raises(RunStoppedError):
        await _call(Provider(reply={"not": "a story pack"}))

    assert len(credits.rows) == 1
    row = credits.rows[0]
    assert row["provider_id"] == "anthropic_text"
    assert row["job_type"] == "rc3_direction"
    assert row["cost_usd"] == pytest.approx((1000 * 2.00 + 2000 * 10.00) / 1_000_000)


@pytest.mark.asyncio
async def test_provider_raise_books_nothing(credits):
    with pytest.raises(RunStoppedError):
        await _call(Provider(exc=RuntimeError("boom")))

    assert credits.rows == []


@pytest.mark.asyncio
async def test_recorder_without_job_books_nothing(credits):
    with pytest.raises(RunStoppedError):
        await _call(Provider(reply={}), job=None)

    assert credits.rows == []


@pytest.mark.asyncio
async def test_book_rc3_cost_swallows_ledger_errors(monkeypatch):
    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: FakeCredits(raises=True))

    await book_rc3_cost(JOB, "gemini", 0.039)  # must not raise


@pytest.mark.asyncio
async def test_book_rc3_cost_passes_estimated_flag(credits):
    await book_rc3_cost(JOB, "seedance", 0.6, estimated=True)

    assert credits.rows[0]["estimated"] is True
