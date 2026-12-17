"""12-17 (OpenAI migration): RC3 stages and the picture checks follow ``app.core.model_routing``. A Gemini or Anthropic
run keeps exactly its model; an OpenAI run gives each stage its own task model and effort. No network."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.core import model_routing as routing
from app.core.model_routing import FIXED_ROUTES, NEON, SOL, TERRA
from app.workers.handlers import rc3_calls, rc3_visual_qa_check
from app.workers.handlers.rc3_calls import RC3_STAGE_TASKS, StageCall, ask_stage, stage_route


@pytest.fixture
def use(monkeypatch):
    def _use(**values):
        base = {k: f.default for k, f in Settings.model_fields.items()}
        settings = Settings.model_construct(_fields_set=set(values), **{**base, "ai_default_provider": "auto",
                                                                        "openai_api_key": "", **values})
        monkeypatch.setattr(routing, "_settings", lambda: settings)
        monkeypatch.setattr(rc3_visual_qa_check, "settings", settings)
        return settings

    return _use


def test_a_gemini_run_keeps_its_model_on_every_stage(use):
    use(openai_api_key="sk-test-not-real")
    for stage, task in RC3_STAGE_TASKS.items():
        route = stage_route(stage, "gemini", "gemini-test-pro")
        expected = NEON if task in FIXED_ROUTES else "gemini-test-pro"  # 12-18: Direction is fixed on Neon
        assert (route.provider, route.model, route.reasoning_effort) == ("gemini", expected, None), stage


def test_direction_editor_and_staging_run_on_neon_whatever_the_run(use):
    use(openai_api_key="sk-test-not-real")
    for stage in ("rc3_direction", "rc3_direction_editor", "rc3_staging"):
        for provider, model in (("openai", "gpt-6.2-sol"), ("gemini", "gemini-3.8-flash"), ("anthropic", "claude-x")):
            route = stage_route(stage, provider, model)
            assert (route.provider, route.model, route.reasoning_effort) == ("gemini", NEON, None), (stage, provider)


def test_an_openai_run_gives_each_stage_its_task_model(use):
    use()
    assert (stage_route("rc3_adaptation_script", "openai", "x").model,
            stage_route("rc3_direction", "openai", "x").model,
            stage_route("rc3_visual_qa", "openai", "x").model) == (SOL, NEON, TERRA)
    assert stage_route("rc3_direction", "openai", "x").reasoning_effort is None
    assert stage_route("rc3_visual_qa", "openai", "x").reasoning_effort == "low"


def test_an_unmapped_stage_keeps_the_callers_choice(use):
    use(openai_api_key="sk-test-not-real")
    route = stage_route("rc3_bible_view_check", "gemini", "gemini-fixed")
    assert (route.provider, route.model) == ("gemini", "gemini-fixed")


def test_a_task_setting_moves_the_stage_whatever_the_run(use):
    use(storyboard_writing_provider="openai")
    assert stage_route("rc3_storyboard", "gemini", "gemini-test-pro").model == SOL


class _Template:
    version = "v1"

    def render(self):
        return "system"


class _Provider:
    def __init__(self):
        self.calls = []

    async def generate_structured(self, model, prompt, schema, **kwargs):
        self.calls.append({"model": model, **kwargs})
        from app.providers.llm.base import Usage

        return {"ok": True}, Usage(1, 1, 2)


@pytest.mark.asyncio
async def test_ask_stage_switches_provider_and_sends_the_effort(use, monkeypatch):
    use(story_adaptation_provider="openai")
    openai_stand_in = _Provider()
    monkeypatch.setattr("app.providers.llm.get_llm_provider", lambda pid: openai_stand_in)
    gemini_stand_in = _Provider()
    result = await ask_stage(provider=gemini_stand_in, provider_id="gemini", model="gemini-test-pro", api_key="k",
                             template=_Template(), stage="rc3_adaptation_script", schema_name="x",
                             payload={"a": 1}, schema={"type": "object", "properties": {}},
                             validator=lambda reply: [])
    assert isinstance(result, StageCall)
    assert gemini_stand_in.calls == []
    assert openai_stand_in.calls[0]["model"] == SOL and openai_stand_in.calls[0]["reasoning_effort"] == "medium"
    assert "schema_format" not in openai_stand_in.calls[0]
    assert (result.provider_id, result.model) == ("openai", SOL)
    assert result.request["reasoningEffort"] == "medium"


@pytest.mark.asyncio
async def test_a_video_keeps_a_gemini_caller_on_gemini(use, monkeypatch):
    use(visual_qa_provider="openai")
    monkeypatch.setattr("app.providers.llm.get_llm_provider", lambda pid: pytest.fail("must not switch"))
    gemini_stand_in = _Provider()
    result = await ask_stage(provider=gemini_stand_in, provider_id="gemini", model="gemini-test-flash", api_key="k",
                             template=_Template(), stage="rc3_visual_qa", schema_name="x", payload={},
                             schema={"type": "object", "properties": {}}, validator=lambda reply: [],
                             media=[(b"\x00", "video/mp4")])
    assert result.provider_id == "gemini" and gemini_stand_in.calls[0]["model"] == "gemini-test-flash"


def test_visual_qa_routes(use):
    settings = use(openai_api_key="sk-test-not-real")
    assert (rc3_visual_qa_check.check_route().provider, rc3_visual_qa_check.check_route().model) == ("openai", TERRA)
    assert rc3_visual_qa_check.check_route(video=True).model == settings.rc3_visual_qa_model
    escalation = rc3_visual_qa_check.escalation_route()
    assert (escalation.provider, escalation.model, escalation.reasoning_effort) == ("gemini", NEON, None)
    assert rc3_visual_qa_check.escalation_route(video=True).model == NEON
    use(openai_api_key="sk-test-not-real", rc3_visual_qa_escalation_model="")
    assert rc3_visual_qa_check.escalation_route() is None  # the setting is the on/off switch
    use(openai_api_key="sk-test-not-real", ai_default_provider="gemini")
    assert rc3_visual_qa_check.check_route().provider == "gemini"


def test_openai_is_an_rc3_provider():
    assert "openai" in rc3_calls.SUPPORTED_PROVIDERS and "openai" in rc3_calls.MEDIA_PROVIDERS


class _RecordingProvider(_Provider):
    """Records one attempt the way the real providers do (``attempts_list`` of the call's meta)."""

    async def generate_structured(self, model, prompt, schema, **kwargs):
        from app.providers.llm.base import attempts_list, now_iso, record_attempt

        record_attempt(attempts_list(kwargs.get("meta")), provider="gemini", model=model, started_at=now_iso())
        return await super().generate_structured(model, prompt, schema, **kwargs)


@pytest.mark.asyncio
async def test_ask_stage_collects_the_attempts_without_changing_the_call(use):
    """CONTRACTS §6 through ``CALL_ATTEMPTS``: the call's meta stays exactly {stage, prompt_version} (the off-baseline
    goldens hash the provider arguments), and the list is gone after the call."""
    from app.providers.llm.base import CALL_ATTEMPTS

    use()
    provider = _RecordingProvider()
    result = await ask_stage(provider=provider, provider_id="gemini", model="gemini-test-pro", api_key="k",
                             template=_Template(), stage="rc3_adaptation_script", schema_name="x", payload={},
                             schema={"type": "object", "properties": {}}, validator=lambda reply: [])
    assert provider.calls[0]["meta"] == {"stage": "rc3_adaptation_script", "prompt_version": "v1"}
    assert [a["status"] for a in result.attempts] == ["completed"]
    assert CALL_ATTEMPTS.get() is None


# --- round 2 (review of 1562fb8b5..9ccded175) ----------------------------------------------------------------------


class _OpenAIStandIn(_Provider):
    """Answers like the OpenAI provider: a parsed reply when asked not to validate, or an unusable-reply error."""

    def __init__(self, reply=None, error=None):
        super().__init__()
        self.reply, self.error = reply, error

    async def generate_structured(self, model, prompt, schema, **kwargs):
        from app.providers.llm.base import Usage, attempts_list, now_iso, record_attempt

        self.calls.append({"model": model, **kwargs})
        usage = Usage(1200, 300, 1500)
        if self.error is not None:
            record_attempt(attempts_list(kwargs.get("meta")), provider="openai", model=model, started_at=now_iso(),
                           usage=usage, error=self.error, error_kind="invalid_reply")
            from app.providers.llm.openai import OpenAIReplyError

            raise OpenAIReplyError(self.error, usage=usage, raw_text="{\"cut")
        record_attempt(attempts_list(kwargs.get("meta")), provider="openai", model=model, started_at=now_iso(),
                       usage=usage)
        return self.reply, usage


async def _ask_openai(provider, validator):
    return await ask_stage(provider=provider, provider_id="openai", model="gpt-6.2-sol", api_key="",
                           template=_Template(), stage="rc3_adaptation_script", schema_name="x", payload={},
                           schema={"type": "object", "properties": {}, "allOf": [{}]}, validator=validator)


@pytest.mark.asyncio
async def test_on_openai_rc3_checks_the_reply_itself_and_keeps_the_usage(use):
    use()
    provider = _OpenAIStandIn(reply={"wrong": True})
    result = await _ask_openai(provider, validator=lambda reply: ["missing field: script"])
    assert provider.calls[0]["validate_reply"] is False
    assert result.error.startswith("Reply does not match the schema") and result.reply == {"wrong": True}
    assert result.usage == {"inputTokens": 1200, "outputTokens": 300, "thinkingTokens": 0, "totalTokens": 1500}
    assert [a["status"] for a in result.attempts] == ["completed"]


@pytest.mark.asyncio
async def test_an_unusable_openai_reply_is_still_recorded_with_its_usage(use):
    use()
    result = await _ask_openai(_OpenAIStandIn(error="the reply was cut off at the output limit"),
                               validator=lambda reply: [])
    assert "cut off" in result.error and result.reply == "{\"cut"
    assert result.usage["inputTokens"] == 1200
    assert [(a["status"], a["error_kind"]) for a in result.attempts] == [("failed", "invalid_reply")]


@pytest.mark.asyncio
async def test_call_stage_books_and_records_a_billed_reply_that_failed(use, monkeypatch):
    from types import SimpleNamespace

    use()
    booked, updates = [], []

    async def book(job, provider_id, cost, **kwargs):
        booked.append((provider_id, cost))

    async def update(fields):
        updates.append(fields)

    async def english_or_korean(recorder, template):
        return template

    monkeypatch.setattr(rc3_calls, "book_rc3_cost", book)
    monkeypatch.setattr(rc3_calls, "stage_template", english_or_korean)
    monkeypatch.setattr(rc3_calls, "upload_json_object", lambda *a, **k: _done())
    recorder = rc3_calls.CallRecorder("rc3/p/r", update, job=SimpleNamespace(id="j", user_id="u", project_id="p"))
    with pytest.raises(rc3_calls.RunStoppedError):
        await rc3_calls.call_stage(recorder, provider=_OpenAIStandIn(error="the model refused: no"),
                                   provider_id="openai", model="gpt-6.2-sol", api_key="", template=_Template(),
                                   stage="rc3_adaptation_script", schema_name="x", file_name="02.json", payload={},
                                   schema={"type": "object", "properties": {}}, validator=lambda reply: [])
    assert booked and booked[0][0] == "openai_text" and booked[0][1] > 0
    assert recorder.calls[-1]["status"] == "failed" and recorder.calls[-1]["usage"]["inputTokens"] == 1200


async def _done():
    return None


def test_an_rc3_openai_run_ignores_the_legacy_handlers_pins(use):
    use(storyboard_llm_provider="openai", storyboard_llm_model="gpt-4.1")
    assert stage_route("rc3_storyboard", "openai", "gpt-6.2-sol").model == SOL
    use(storyboard_llm_provider="openai", storyboard_llm_model="gpt-4.1", storyboard_writing_reasoning_effort="high")
    route = stage_route("rc3_storyboard", "gemini", "gemini-test-pro")  # the task's own effort setting only
    assert (route.provider, route.model) == ("gemini", "gemini-test-pro")
    use(direction_analysis_llm_provider="openai", direction_analysis_llm_model="gpt-4.1")
    assert stage_route("rc3_direction", "openai", "gpt-6.2-sol").model == NEON  # fixed: the legacy pin is ignored


class _SlowAfterABilledAttempt(_Provider):
    """A first attempt the provider answered (billed), then a retry that never returns."""

    async def generate_structured(self, model, prompt, schema, **kwargs):
        import asyncio

        from app.providers.llm.base import Usage, attempts_list, now_iso, record_attempt

        record_attempt(attempts_list(kwargs.get("meta")), provider="gemini", model=model, started_at=now_iso(),
                       usage=Usage(1000, 400, 1400), error="empty reply", error_kind="invalid_reply")
        await asyncio.sleep(60)


@pytest.mark.asyncio
async def test_a_call_cut_by_a_time_limit_still_books_every_attempt(use, monkeypatch):
    """12-18 (review of the Story Reasoning hook): ``asyncio.wait_for`` around ``call_stage`` used to drop the billed
    attempts of a call it cancelled. Now each attempt is booked, the one in flight as a timeout (no cost, a note)."""
    import asyncio
    from types import SimpleNamespace

    from app.services import cost_ledger

    use()
    booked: list[dict] = []

    async def book(job, **kwargs):
        booked.append(kwargs)

    async def english_or_korean(recorder, template):
        return template

    monkeypatch.setattr(rc3_calls, "book_rc3_call", book)
    monkeypatch.setattr(rc3_calls, "stage_template", english_or_korean)

    async def update(fields):
        return None

    recorder = rc3_calls.CallRecorder("rc3/p/r", update, job=SimpleNamespace(id="j", user_id="u", project_id="p"))
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(
            rc3_calls.call_stage(recorder, provider=_SlowAfterABilledAttempt(), provider_id="gemini",
                                 model="gemini-test-pro", api_key="k", template=_Template(), stage="rc3_story_reasoning",
                                 task="story_reasoning", schema_name="x", file_name="r.json", payload={},
                                 schema={"type": "object", "properties": {}}, validator=lambda reply: []),
            timeout=0.05)
    assert len(booked) == 1
    call = booked[0]
    assert (call["provider_id"], call["model"]) == ("gemini", NEON)  # where the call actually ran (fixed route)
    statuses = [cost_ledger.attempt_status(a) for a in call["attempts"]]
    assert statuses == [cost_ledger.FAILED_CHARGED, cost_ledger.FAILED_UNKNOWN]
