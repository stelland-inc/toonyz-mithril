"""12-17 (OpenAI migration): RC3 stages and the picture checks follow ``app.core.model_routing``. A Gemini or Anthropic
run keeps exactly its model; an OpenAI run gives each stage its own task model and effort. No network."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.core import model_routing as routing
from app.core.model_routing import ASTRA, SOL, TERRA
from app.workers.handlers import rc3_calls, rc3_visual_qa_check
from app.workers.handlers.rc3_calls import RC3_STAGE_TASKS, StageCall, ask_stage, stage_route


@pytest.fixture
def use(monkeypatch):
    def _use(**values):
        base = {k: f.default for k, f in Settings.model_fields.items()}
        settings = Settings.model_construct(**{**base, "ai_default_provider": "auto", "openai_api_key": "",
                                               **values})
        monkeypatch.setattr(routing, "_settings", lambda: settings)
        monkeypatch.setattr(rc3_visual_qa_check, "settings", settings)
        return settings

    return _use


def test_a_gemini_run_keeps_its_model_on_every_stage(use):
    use(openai_api_key="sk-test-not-real")
    for stage in RC3_STAGE_TASKS:
        route = stage_route(stage, "gemini", "gemini-test-pro")
        assert (route.provider, route.model, route.reasoning_effort) == ("gemini", "gemini-test-pro", None), stage


def test_an_openai_run_gives_each_stage_its_task_model(use):
    use()
    assert (stage_route("rc3_adaptation_script", "openai", "x").model,
            stage_route("rc3_direction", "openai", "x").model,
            stage_route("rc3_visual_qa", "openai", "x").model) == (SOL, ASTRA, TERRA)
    assert stage_route("rc3_direction", "openai", "x").reasoning_effort == "medium"
    assert stage_route("rc3_visual_qa", "openai", "x").reasoning_effort == "low"


def test_an_unmapped_stage_keeps_the_callers_choice(use):
    use(openai_api_key="sk-test-not-real")
    route = stage_route("rc3_bible_view_check", "gemini", "gemini-fixed")
    assert (route.provider, route.model) == ("gemini", "gemini-fixed")


def test_a_task_setting_moves_the_stage_whatever_the_run(use):
    use(direction_analysis_provider="openai")
    assert stage_route("rc3_direction", "gemini", "gemini-test-pro").model == ASTRA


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
    assert (escalation.model, escalation.reasoning_effort) == (ASTRA, "medium")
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
