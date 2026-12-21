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
    id = "test_template"
    version = "v1"

    def render(self):
        return "system"


class Provider:
    def __init__(self, reply=None, exc=None, usage=None):
        self.reply, self.exc = reply, exc
        self.usage = usage or Usage(1000, 2000, 3000)

    async def generate_structured(self, model, prompt, schema, **kwargs):
        if self.exc:
            raise self.exc
        return self.reply, self.usage


@pytest.fixture
def credits(monkeypatch):
    fake = FakeCredits()
    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: fake)

    async def fake_upload(key, payload, **_):
        return None

    monkeypatch.setattr(rc3_calls, "upload_json_object", fake_upload)
    return fake


def _recorder(job=JOB):
    async def update(fields):
        return None

    return CallRecorder("rc3/p1/x", update, job=job)


async def _call(provider, job=JOB, provider_id="anthropic", model="claude-sonnet-5-5", recorder=None):
    return await call_stage(
        recorder or _recorder(job),
        provider=provider,
        provider_id=provider_id,
        model=model,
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
async def test_gemini_thinking_tokens_are_recorded_and_booked_at_the_output_rate(credits):
    # The E1d staging calls: 24,038 in, 11,426 out, 26,909 thinking on gemini-2.5-pro.
    usage = Usage(24_038, 11_426, 24_038 + 11_426 + 26_909, thinking_tokens=26_909)
    recorder = _recorder()
    with pytest.raises(RunStoppedError):
        await _call(
            Provider(reply={}, usage=usage),
            provider_id="gemini",
            model="gemini-2.5-pro",
            recorder=recorder,
        )

    assert recorder.calls[0]["usage"] == {
        "inputTokens": 24_038,
        "outputTokens": 11_426,
        "thinkingTokens": 26_909,
        "totalTokens": 62_373,
    }
    row = credits.rows[0]
    assert row["provider_id"] == "gemini_text"
    assert row["cost_usd"] == pytest.approx((24_038 * 1.25 + (11_426 + 26_909) * 10.00) / 1_000_000)
    assert row["cost_usd"] == pytest.approx(0.4134, abs=1e-4)  # was booked as $0.1443


@pytest.mark.asyncio
async def test_call_without_thinking_records_zero_and_books_the_same_cost(credits):
    recorder = _recorder()
    with pytest.raises(RunStoppedError):
        await _call(Provider(reply={}), recorder=recorder)

    assert recorder.calls[0]["usage"]["thinkingTokens"] == 0
    assert credits.rows[0]["cost_usd"] == pytest.approx((1000 * 2.00 + 2000 * 10.00) / 1_000_000)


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


@pytest.mark.asyncio
async def test_a_call_paid_without_a_job_document_is_booked_and_updates_none(monkeypatch):
    """Guardians ep.1: an identity crop has a ledger name, not a job document; updating one failed after the ledger row
    was written, and the log said the cost was not booked."""
    from app.services.rc3_identity_assets import ledger_job

    calls = []

    class Credits:
        async def record_credit(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(rc3_calls, "get_credits_service", Credits)
    await book_rc3_cost(ledger_job("identity-crop-x", "u", "p"), "gemini", 0.001)
    await book_rc3_cost(JOB, "gemini", 0.002)
    assert calls[0]["update_job_doc"] is False and calls[0]["job_id"] == "identity-crop-x"
    assert calls[0]["cost_usd"] == 0.001 and "update_job_doc" not in calls[1]  # a worker job still gets its cost
