"""RC4 E1d run 2: the cost cap holds for every provider attempt (the owner's rule), in the E1d script only.
Each Gemini attempt, the provider's own retries included, is admitted against the cap before it is sent, sent
with the output ceiling, and booked after (its usage, thinking included, or its worst case when it reports none)."""

import asyncio
from functools import partial
from types import SimpleNamespace

import pytest
from google.genai import models as gm
from google.genai import types

from app.providers.llm import gemini
from app.services.credits import get_text_cost
from scripts import rc3_e1d_restage as e1d

MODEL = "gemini-2.5-pro"


def usage(inp, out, thoughts):
    return SimpleNamespace(prompt_token_count=inp, candidates_token_count=out, thoughts_token_count=thoughts,
                           total_token_count=inp + out + thoughts)


def reply(text, use):
    return SimpleNamespace(text=text, parsed=None, usage_metadata=use, candidates=[SimpleNamespace(finish_reason="STOP")])


class Config:
    """Stands in for GenerateContentConfig (another test module replaces it with a MagicMock for the whole
    session); like the pydantic model, ``model_copy(update=…)`` returns a changed copy."""

    def __init__(self, **fields):
        self.max_output_tokens = None
        self.system_instruction = None
        self.__dict__.update(fields)

    def model_copy(self, update):
        return Config(**{**self.__dict__, **update})


@pytest.fixture
def model(monkeypatch):
    """A fake Gemini behind the real AsyncModels.generate_content name; each call takes the next reply."""
    sent, replies = [], []

    async def fake(self, **kwargs):
        sent.append(kwargs)
        r = replies.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r

    monkeypatch.setattr(gm.AsyncModels, "generate_content", fake)
    return SimpleNamespace(sent=sent, replies=replies, fake=fake)


def send(config=None, contents="hello"):
    config = config or Config(max_output_tokens=65536, system_instruction="sys")
    return asyncio.run(gm.AsyncModels.generate_content(object(), model=MODEL, contents=contents, config=config))


def test_every_attempt_is_sent_with_the_ceiling_and_booked_with_its_thinking(model):
    guard = e1d.CostGuard(MODEL, 0.65)
    restore = e1d.install_attempt_guard(guard, dry=False)
    try:
        model.replies.append(reply("{}", usage(6000, 2500, 7000)))
        send()
    finally:
        restore()
    assert model.sent[0]["config"].max_output_tokens == e1d.ATTEMPT_OUTPUT_CEILING == 24576
    [a] = guard.attempts
    assert (a["booked"], a["inputTokens"], a["outputTokens"], a["thinkingTokens"]) == ("usage", 6000, 2500, 7000)
    assert a["costUsd"] == round(get_text_cost(MODEL, 6000, 2500, 7000), 6) == 0.1025
    assert guard.spent == a["costUsd"] and guard.reserved == 0


def test_an_attempt_that_could_take_the_run_over_the_cap_is_not_sent(model):
    guard = e1d.CostGuard(MODEL, 0.30)  # one attempt's worst case is about $0.246 here
    restore = e1d.install_attempt_guard(guard, dry=False)
    try:
        model.replies.append(reply("{}", usage(1000, 4000, 4000)))  # $0.08125
        send()
        with pytest.raises(e1d.CapReachedError) as refused:
            send()  # $0.08125 + $0.246 > $0.30
    finally:
        restore()
    assert len(model.sent) == 1 and len(guard.attempts) == 1
    assert guard.refusals[0]["spentUsd"] == 0.08125 and guard.refusals[0]["maxUsd"] == 0.30
    assert not gemini._is_transient_gemini_error(str(refused.value))  # the provider must not retry a refusal


def test_a_failed_attempt_is_booked_at_its_worst_case(model):
    guard = e1d.CostGuard(MODEL, 0.65)
    restore = e1d.install_attempt_guard(guard, dry=False)
    try:
        model.replies.append(RuntimeError("deadline exceeded"))
        with pytest.raises(RuntimeError):
            send()
    finally:
        restore()
    [a] = guard.attempts
    assert a["booked"] == "worst_case" and a["costUsd"] == a["worstCaseUsd"] > 0.24 and "deadline" in a["error"]


def test_the_providers_own_retry_is_admitted_sent_with_the_ceiling_and_booked(model, monkeypatch):
    monkeypatch.setattr(types, "GenerateContentConfig", Config)  # the provider builds its config from this name
    guard = e1d.CostGuard(MODEL, 0.65)
    restore = e1d.install_attempt_guard(guard, dry=False)
    try:
        model.replies += [RuntimeError("503 UNAVAILABLE"), reply('{"ok": true}', usage(5000, 2000, 6000))]
        client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(
            generate_content=partial(gm.AsyncModels.generate_content, object()))))
        result, _ = asyncio.run(gemini.generate_structured_with_client(
            client, MODEL, "prompt", {"type": "object"}, system_instruction="s", max_output_tokens=65536,
            initial_delay_ms=1))
    finally:
        restore()
    assert result == {"ok": True}
    assert [a["booked"] for a in guard.attempts] == ["worst_case", "usage"]  # the hidden retry is on the books
    assert all(s["config"].max_output_tokens == 24576 for s in model.sent)


def test_the_real_generate_content_config_is_copied_with_the_ceiling(model):
    import pydantic

    real = types.GenerateContentConfig
    if not (isinstance(real, type) and issubclass(real, pydantic.BaseModel)):
        pytest.skip("GenerateContentConfig is mocked in this session")
    guard = e1d.CostGuard(MODEL, 0.65)
    restore = e1d.install_attempt_guard(guard, dry=False)
    try:
        model.replies.append(reply("{}", usage(10, 10, 10)))
        original = real(max_output_tokens=65536, system_instruction="sys", temperature=0.4)
        send(original)
    finally:
        restore()
    sent = model.sent[0]["config"]
    assert isinstance(sent, real) and sent.max_output_tokens == 24576 and sent.temperature == 0.4
    assert original.max_output_tokens == 65536  # the caller's config is not changed


def test_a_dry_run_sends_nothing(model):
    guard = e1d.CostGuard(MODEL, 0.65)
    restore = e1d.install_attempt_guard(guard, dry=True)
    try:
        with pytest.raises(e1d.CapReachedError):
            send()
    finally:
        restore()
    assert model.sent == [] and guard.attempts == []


def test_an_attempt_over_the_ceiling_stops_every_later_attempt(model):
    guard = e1d.CostGuard(MODEL, 0.65)
    restore = e1d.install_attempt_guard(guard, dry=False)
    try:
        model.replies.append(reply("{}", usage(1000, 5000, 20000)))  # 25,000 output tokens > 24,576
        send()
        with pytest.raises(e1d.CapReachedError):
            send()
    finally:
        restore()
    assert guard.broken and len(model.sent) == 1 and guard.refusals[0]["reason"] == guard.broken


def test_restoring_puts_the_client_back_and_other_entry_points_are_closed_meanwhile(model):
    guard = e1d.CostGuard(MODEL, 0.65)
    restore = e1d.install_attempt_guard(guard, dry=False)
    try:
        with pytest.raises(e1d.CapReachedError):
            gm.Models.generate_content(object(), model=MODEL, contents="x")
        with pytest.raises(e1d.CapReachedError):
            gm.AsyncModels.generate_content_stream(object(), model=MODEL, contents="x")
    finally:
        restore()
    assert gm.AsyncModels.generate_content is model.fake


# --- H-1 B (owner decision 2026-11-18): a wider attempt limit, for the v4.2 paid check ---------------------------------


def test_a_wider_ceiling_is_sent_reserved_and_breaks_only_above_it(model):
    guard = e1d.CostGuard(MODEL, 0.85, 32768)
    assert guard.worst_case(8) == get_text_cost(MODEL, 8, 32768) > e1d.CostGuard(MODEL, 0.85).worst_case(8)
    restore = e1d.install_attempt_guard(guard, dry=False)
    try:
        model.replies += [reply("{}", usage(1000, 3000, 27000)), reply("{}", usage(1000, 3000, 30000))]
        send()  # 30,000 output tokens: over the default 24,576, within 32,768
        assert guard.broken is None and guard.attempts[0]["booked"] == "usage"
        send()  # 33,000 > 32,768
        assert guard.broken
        with pytest.raises(e1d.CapReachedError):
            send()
    finally:
        restore()
    assert [s["config"].max_output_tokens for s in model.sent] == [32768, 32768]
    assert guard.attempts[0]["worstCaseUsd"] == round(get_text_cost(MODEL, 8, 32768), 6)  # "hello" + "sys"
