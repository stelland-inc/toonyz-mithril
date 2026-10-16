"""#940 — Story Adaptation LLM calls regenerate or trim runaway free-text fields."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.job import JobDocument, JobStatus, JobType
from app.workers.handlers import story_adaptation_generation as handler

LOOP = "Okay. The prop note is complete. I'm satisfied. Done. Final. Yes. " * 400
GOOD = "Cracked pocket watch on a chain."


def _job() -> JobDocument:
    now = datetime.now(UTC)
    return JobDocument(
        id="job-0", type=JobType.STORY_ADAPTATION, project_id="p1", scene_index=0,
        clip_index=0, provider_id="gemini", prompt="", aspect_ratio="", api_key_hash="hash",
        status=JobStatus.GENERATING, created_at=now, updated_at=now, user_id="u1",
    )


class _Provider:
    """Hands out `responses` in order, repeating the last one."""

    def __init__(self, responses: list[dict]):
        self.responses = responses
        self.calls = 0

    async def generate_structured(self, model, prompt, schema, **kwargs):
        response = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return response, "usage"


async def _guarded(provider: _Provider, attempts: int, degeneration: list | None):
    credits = MagicMock()
    credits.record_credit = AsyncMock()
    with patch.object(handler, "get_credits_service", return_value=credits), \
            patch.object(handler, "get_text_cost_from_usage", return_value=0.01), \
            patch.object(handler.settings, "story_adaptation_degeneration_max_attempts", attempts):
        data, usage = await handler._guarded_structured(
            lambda: provider.generate_structured("gemini-2.5-flash", "prompt", {}),
            job_id="job-0", job=_job(), provider_id="gemini", model="gemini-2.5-flash",
            stage="story_adaptation", degeneration=degeneration,
        )
    return data, usage, credits


@pytest.mark.asyncio
async def test_clean_output_is_one_call_and_untouched():
    provider = _Provider([{"scenes": [{"prop_notes": GOOD}]}])
    records: list = []
    data, _, credits = await _guarded(provider, 2, records)

    assert data == {"scenes": [{"prop_notes": GOOD}]}
    assert provider.calls == 1
    assert records == []
    credits.record_credit.assert_not_awaited()


@pytest.mark.asyncio
async def test_runaway_output_is_regenerated_and_discarded_attempt_billed():
    provider = _Provider([{"scenes": [{"prop_notes": GOOD + " " + LOOP}]}, {"scenes": [{"prop_notes": GOOD}]}])
    records: list = []
    data, _, credits = await _guarded(provider, 2, records)

    assert data == {"scenes": [{"prop_notes": GOOD}]}
    assert provider.calls == 2
    assert records == []
    credits.record_credit.assert_awaited_once()


@pytest.mark.asyncio
async def test_exhausted_retries_trim_and_record_without_the_junk():
    provider = _Provider([{"scenes": [{"prop_notes": GOOD + " " + LOOP, "action": "ok"}]}])
    records: list = []
    data, _, _ = await _guarded(provider, 2, records)

    assert provider.calls == 2
    assert data["scenes"][0]["prop_notes"].startswith(GOOD[:-1])
    assert len(data["scenes"][0]["prop_notes"]) < 200
    assert data["scenes"][0]["action"] == "ok"
    assert len(records) == 1
    assert records[0]["stage"] == "story_adaptation"
    assert records[0]["path"] == "scenes[0].prop_notes"
    assert records[0]["action"] == "trimmed"
    assert records[0]["length"] > 20_000
    assert LOOP not in str(records)


@pytest.mark.asyncio
async def test_single_attempt_budget_trims_without_regenerating():
    provider = _Provider([{"note": GOOD + " " + LOOP}])
    data, _, credits = await _guarded(provider, 1, None)

    assert provider.calls == 1
    assert len(data["note"]) < 200
    credits.record_credit.assert_not_awaited()
