"""Gemini thinking tokens are billed at the output rate but are not in output tokens.

Text costs used to price input + output only, so gemini-2.5-pro calls were under-booked
by 2-3x. These pin the fixed formula and that providers without separate thinking
(Anthropic, OpenAI) keep their old cost.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from google.genai import types

from app.api.routes import credits as credits_route
from app.providers.llm.base import Usage
from app.services.credits import DEFAULT_COST_USD, get_text_cost, get_text_cost_from_usage
from app.workers.handlers.storyboard_generation import _merge_usage

# Four gemini-2.5-pro E1d staging calls (sandbox, 2026-11-15).
IN, OUT, THINK = 24_038, 11_426, 26_909


def test_thinking_tokens_are_priced_at_the_output_rate():
    assert get_text_cost("gemini-2.5-pro", IN, OUT, THINK) == pytest.approx(
        (IN * 1.25 + (OUT + THINK) * 10.00) / 1_000_000
    )
    assert get_text_cost("gemini-2.5-pro", IN, OUT, THINK) == pytest.approx(0.4134, abs=1e-4)
    # The old formula, which left the thinking out.
    assert get_text_cost("gemini-2.5-pro", IN, OUT) == pytest.approx(0.1443, abs=1e-4)


def test_unknown_model_keeps_the_flat_default():
    assert get_text_cost("no-such-model", IN, OUT, THINK) == DEFAULT_COST_USD


def test_from_gemini_reads_thoughts_token_count():
    meta = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=IN,
        candidates_token_count=OUT,
        thoughts_token_count=THINK,
        total_token_count=IN + OUT + THINK,
    )
    usage = Usage.from_gemini(meta)

    assert usage == Usage(IN, OUT, IN + OUT + THINK, thinking_tokens=THINK)
    assert get_text_cost_from_usage("gemini-2.5-pro", usage) == pytest.approx(
        get_text_cost("gemini-2.5-pro", IN, OUT, THINK)
    )


def test_from_gemini_without_thinking_is_unchanged():
    # thinking_budget=0 (flash) or an older model: the SDK leaves thoughts_token_count None.
    meta = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=1000, candidates_token_count=2000, total_token_count=3000
    )
    usage = Usage.from_gemini(meta)

    assert usage == Usage(1000, 2000, 3000)
    assert get_text_cost_from_usage("gemini-2.5-flash", usage) == pytest.approx(
        (1000 * 0.30 + 2000 * 2.50) / 1_000_000
    )


def test_from_gemini_total_falls_back_to_the_sum_with_thinking():
    meta = SimpleNamespace(prompt_token_count=10, candidates_token_count=20, thoughts_token_count=5)
    assert Usage.from_gemini(meta).total_tokens == 35


def test_from_gemini_ignores_a_non_int_thoughts_count():
    meta = MagicMock(prompt_token_count=10, candidates_token_count=20, total_token_count=30)
    assert Usage.from_gemini(meta).thinking_tokens == 0


@pytest.mark.parametrize(
    "usage",
    [
        Usage.from_anthropic(SimpleNamespace(input_tokens=1000, output_tokens=2000)),
        Usage.from_openai(
            SimpleNamespace(prompt_tokens=1000, completion_tokens=2000, total_tokens=3000)
        ),
    ],
    ids=["anthropic", "openai"],
)
def test_providers_that_count_thinking_as_output_are_unchanged(usage):
    assert usage.thinking_tokens == 0
    assert get_text_cost_from_usage("claude-sonnet-5-5", usage) == pytest.approx(
        (1000 * 2.00 + 2000 * 10.00) / 1_000_000
    )


def test_usage_object_without_the_field_costs_as_before():
    usage = SimpleNamespace(input_tokens=1000, output_tokens=2000)
    assert get_text_cost_from_usage("gemini-2.5-pro", usage) == pytest.approx(
        (1000 * 1.25 + 2000 * 10.00) / 1_000_000
    )


def test_storyboard_merge_usage_keeps_thinking():
    merged = _merge_usage(Usage(1, 2, 8, thinking_tokens=5), Usage(10, 20, 37, thinking_tokens=7))
    assert merged == Usage(11, 22, 45, thinking_tokens=12)


class _Credits:
    def __init__(self):
        self.rows = []

    async def record_credit(self, **kwargs):
        self.rows.append(kwargs)


@pytest.mark.asyncio
async def test_direct_credit_route_books_reported_thinking(monkeypatch):
    fake = _Credits()
    monkeypatch.setattr(credits_route, "get_credits_service", lambda: fake)
    body = credits_route.RecordCreditRequest(
        model="gemini-2.5-pro",
        input_tokens=IN,
        output_tokens=OUT,
        thinking_tokens=THINK,
        job_type="character_sheet_judge",
    )

    out = await credits_route.record_direct_credit(body, SimpleNamespace(uid="u1"))

    expected = get_text_cost("gemini-2.5-pro", IN, OUT, THINK)
    assert fake.rows[0]["cost_usd"] == pytest.approx(expected)
    assert out["cost_usd"] == round(expected, 6)


def test_direct_credit_route_defaults_thinking_to_zero():
    body = credits_route.RecordCreditRequest(
        model="gemini-2.5-pro", input_tokens=1, output_tokens=1, job_type="x"
    )
    assert body.thinking_tokens == 0
