"""Stream B: the narrative analysis stage (call, check, one repair, fallback), its booked caller, and the plan store.

Models are mocked: replies are the invented-story fixtures. Nothing is sent anywhere.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any

import pytest

from app.prompts.rc4_narrative_analysis import (
    ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT,
    ACTIVE_RC4_NARRATIVE_REPAIR_PROMPT,
    NARRATIVE_ANALYSIS_RULES,
)
from app.providers.llm.base import Usage
from app.services.rc4_narrative import analysis, store
from app.services.rc4_narrative.analysis import CallResult, analyse
from app.services.rc4_narrative.schema import NarrativePlan, strict_json_schema
from app.workers.handlers import rc3_calls
from tests.rc4_narrative_support import STORIES, drop_beat, load


class Script:
    """A fake ``Caller``: answers in turn and records each call."""

    def __init__(self, *replies: Any):
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, template, stage, file_name, payload):
        self.calls.append({"template": template, "stage": stage, "file": file_name, "payload": copy.deepcopy(payload)})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, CallResult):
            return reply
        return CallResult(reply=copy.deepcopy(reply), error=None)


async def _analyse(doc, call, **over):
    kwargs = dict(brief=doc["brief"], paragraphs=doc["story"]["paragraphs"], story_pack=doc["story"]["story_pack"],
                  output_language="en", max_source_chars=200_000)
    kwargs.update(over)
    return await analyse(call, **kwargs)


# --- the system prompt ------------------------------------------------------------------------------------------------


def test_the_prompt_teaches_the_method():
    text = ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT.render()
    for part in ("A. Setup", "B. Inciting incident", "C. Rising action", "D. Turning points", "E. Climax", "F. Resolution"):
        assert part in text
    for dimension in ("plot", "character", "emotion", "conflict", "causal", "climax_relevance", "resolution_relevance"):
        assert dimension in text
    assert "Visual spectacle is not a dimension" in text
    assert "critical-beat rule" in text and "Never truncate" in text
    for length in ("30 s:", "60 s:", "90 s:", "120 s:", "180 s:"):
        assert length in text
    assert "guidance, not rules" in text
    repair = ACTIVE_RC4_NARRATIVE_REPAIR_PROMPT.render()
    assert repair.startswith(NARRATIVE_ANALYSIS_RULES) and "# Repair task" in repair


# --- call, check, repair, fall back ------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", STORIES)
@pytest.mark.asyncio
async def test_a_good_first_answer_is_used_with_one_call(name):
    doc = load(name)
    call = Script(doc["plan"])
    outcome = await _analyse(doc, call)
    assert outcome.status == "ready" and outcome.calls == 1 and outcome.problems == []
    assert outcome.plan.climax.beat_id == doc["plan"]["climax"]["beat_id"]
    sent = call.calls[0]
    assert sent["template"] is ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT and sent["stage"] == "rc4_narrative_analysis"
    assert sent["payload"]["source"]["paragraphs"] == doc["story"]["paragraphs"], "the whole source, never cut"
    assert sent["payload"]["brief"]["target_duration_sec"] == doc["brief"]["target_duration_sec"]
    assert sent["payload"]["output_language"] == "en"


@pytest.mark.parametrize("name", STORIES)
@pytest.mark.asyncio
async def test_one_repair_sends_back_the_plan_and_its_problems(name):
    doc = load(name)
    bad = drop_beat(doc["plan"], doc["plan"]["climax"]["beat_id"], None)
    call = Script(bad, doc["plan"])
    outcome = await _analyse(doc, call)
    assert outcome.status == "repaired" and outcome.calls == 2
    assert "the climax is not kept" in outcome.problems
    repair = call.calls[1]
    assert repair["template"] is ACTIVE_RC4_NARRATIVE_REPAIR_PROMPT and repair["stage"] == "rc4_narrative_repair"
    assert repair["payload"]["plan"] == bad and "the climax is not kept" in repair["payload"]["problems"]
    assert repair["payload"]["target_duration_sec"] == doc["brief"]["target_duration_sec"]
    assert "source" not in repair["payload"], "the repair does not pay for the source again"


@pytest.mark.parametrize("name", STORIES)
@pytest.mark.asyncio
async def test_a_plan_still_wrong_after_the_repair_falls_back(name):
    doc = load(name)
    bad = drop_beat(doc["plan"], doc["plan"]["climax"]["beat_id"], None)
    call = Script(bad, bad, doc["plan"])
    outcome = await _analyse(doc, call)
    assert outcome.plan is None and outcome.status == "fallback" and outcome.reason == analysis.FALLBACK_STILL_INVALID
    assert outcome.calls == 2 and len(call.replies) == 1, "never a second repair"
    assert "the climax is not kept" in outcome.problems


@pytest.mark.asyncio
async def test_a_malformed_answer_is_repaired_like_a_wrong_one():
    doc = load("romance_umbrellas_90s")
    broken = copy.deepcopy(doc["plan"])
    broken["climax"]["kind"] = "explosion"
    call = Script(CallResult(reply=broken, error="Reply does not match the schema: climax.kind"), doc["plan"])
    outcome = await _analyse(doc, call)
    assert outcome.status == "repaired" and any(p.startswith("climax.kind") for p in outcome.problems)


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["first", "repair"])
async def test_a_cut_off_answer_falls_back_without_a_repair(which):
    """Round 2: a reply missing top-level fields ran out of output; a repair would be cut off the same way."""
    doc = load("long_salt_caravan_60s")
    cut = {k: v for k, v in doc["plan"].items() if k not in ("climax", "adaptation")}
    bad = drop_beat(doc["plan"], doc["plan"]["climax"]["beat_id"], None)
    call = Script(cut) if which == "first" else Script(bad, cut)
    outcome = await _analyse(doc, call)
    assert (outcome.status, outcome.reason) == ("fallback", analysis.FALLBACK_TRUNCATED)
    assert outcome.calls == (1 if which == "first" else 2) and call.replies == []
    assert any(p.startswith("adaptation") for p in outcome.problems)
    assert analysis.truncated(cut) and not analysis.truncated(doc["plan"]) and not analysis.truncated(None)


@pytest.mark.asyncio
async def test_a_failed_call_falls_back_without_a_repair():
    doc = load("short_paper_crane_30s")
    call = Script(CallResult(reply=None, error="TimeoutError: slow"))
    outcome = await _analyse(doc, call)
    assert (outcome.status, outcome.reason, outcome.calls) == ("fallback", analysis.FALLBACK_CALL_FAILED, 1)
    assert outcome.problems == ["TimeoutError: slow"]


@pytest.mark.asyncio
async def test_a_failed_repair_call_falls_back():
    doc = load("short_paper_crane_30s")
    bad = drop_beat(doc["plan"], "B006", None)
    outcome = await _analyse(doc, Script(bad, CallResult(reply=None, error="HTTP 500")))
    assert (outcome.status, outcome.reason, outcome.calls) == ("fallback", analysis.FALLBACK_CALL_FAILED, 2)


@pytest.mark.asyncio
async def test_an_unexpected_error_is_a_fallback_never_a_raise():
    doc = load("short_paper_crane_30s")
    outcome = await _analyse(doc, Script(RuntimeError("boom")))
    assert (outcome.status, outcome.reason) == ("fallback", analysis.FALLBACK_ERROR)
    assert outcome.problems == ["RuntimeError: boom"]


@pytest.mark.parametrize(
    ("over", "reason"),
    [
        ({"brief": {"target_duration_sec": 60, "purpose": "trailer"}}, analysis.SKIP_TRAILER),
        ({"brief": {"purpose": "series_regular"}}, analysis.SKIP_NO_TARGET),
        ({"brief": {"target_duration_sec": 0}}, analysis.SKIP_NO_TARGET),
        ({"brief": {"target_duration_sec": True}}, analysis.SKIP_NO_TARGET),
        ({"max_source_chars": 100}, analysis.SKIP_SOURCE_TOO_LONG),
    ],
)
@pytest.mark.asyncio
async def test_skips_make_no_call(over, reason):
    doc = load("short_paper_crane_30s")
    call = Script()
    outcome = await _analyse(doc, call, **over)
    assert (outcome.status, outcome.reason, outcome.calls, call.calls) == ("skipped", reason, 0, [])


# --- the real caller: booked and recorded, never stops the run ------------------------------------------------------------


class FakeProvider:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    async def generate_structured(self, model, prompt, response_schema, **kwargs):
        self.calls.append({"model": model, "prompt": prompt, "schema": response_schema, **kwargs})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return copy.deepcopy(reply), Usage(1000, 2000, 3000)


class FakeRecorder:
    def __init__(self, job):
        self.job = job
        self.recorded = []
        self.updates = []
        self.output_language = None

    async def record_call(self, **kwargs):
        self.recorded.append(kwargs)

    async def update(self, fields):
        self.updates.append(fields)


@pytest.fixture
def booked(monkeypatch):
    rows = []

    class Credits:
        async def record_credit(self, **kwargs):
            rows.append(kwargs)

    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: Credits())
    return rows


def _job():
    return SimpleNamespace(id="job-1", project_id="proj-1", user_id="user-1", type=SimpleNamespace(value="rc3_script"))


@pytest.mark.asyncio
async def test_the_caller_books_and_records_each_call(booked):
    doc = load("short_paper_crane_30s")
    provider = FakeProvider(doc["plan"])
    recorder = FakeRecorder(_job())
    call = analysis.make_caller(recorder, provider=provider, provider_id="gemini", model="gemini-3.8-flash", api_key="k")
    result = await call(ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT, "rc4_narrative_analysis", "rc4_narrative_analysis.json",
                        {"brief": {}})
    assert result.error is None and result.reply == doc["plan"]
    assert provider.calls[0]["schema"] == strict_json_schema()
    assert provider.calls[0]["system_instruction"] == ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT.render()
    assert [(r["provider_id"], r["job_id"]) for r in booked] == [("gemini_text", "job-1")]
    assert booked[0]["cost_usd"] > 0
    assert recorder.recorded[0]["status"] == "ok" and recorder.recorded[0]["prompt_version"] == "v2"
    assert recorder.updates == []
    # Round 2: on Gemini this call thinks more than Step 2's other calls (which ask for the least, 0).
    assert provider.calls[0]["thinking_budget"] == analysis.GEMINI_THINKING_BUDGET
    assert "reasoning_effort" not in provider.calls[0]


@pytest.mark.asyncio
async def test_on_openai_the_call_carries_the_routes_effort_and_books_openai(booked, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "narrative_analysis_reasoning_effort", "")
    doc = load("short_paper_crane_30s")
    provider = FakeProvider(doc["plan"])
    recorder = FakeRecorder(_job())
    call = analysis.make_caller(recorder, provider=provider, provider_id="openai", model="gpt-6.2-sol", api_key="k")
    result = await call(ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT, "rc4_narrative_analysis", "f.json", {"brief": {}})
    assert result.error is None
    sent = provider.calls[0]
    assert sent["model"] == "gpt-6.2-sol" and sent["reasoning_effort"] == "medium"
    assert sent["thinking_budget"] != analysis.GEMINI_THINKING_BUDGET
    assert [r["provider_id"] for r in booked] == ["openai_text"]
    assert recorder.recorded[0]["request"]["reasoningEffort"] == "medium"


@pytest.mark.asyncio
async def test_a_bad_reply_is_still_booked_and_does_not_fail_the_run(booked):
    provider = FakeProvider({"version": "rc4.narrative.v1"})
    recorder = FakeRecorder(_job())
    call = analysis.make_caller(recorder, provider=provider, provider_id="gemini", model="gemini-3.8-flash", api_key="k")
    result = await call(ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT, "rc4_narrative_analysis", "f.json", {})
    assert result.error.startswith("Reply does not match the schema") and isinstance(result.reply, dict)
    assert len(booked) == 1 and recorder.recorded[0]["status"] == "failed"
    assert not any(u.get("status") == "failed" for u in recorder.updates), "an optional stage never fails the run"


@pytest.mark.asyncio
async def test_a_provider_error_books_nothing_and_a_failed_record_is_swallowed(booked):
    provider = FakeProvider(RuntimeError("down"))
    recorder = FakeRecorder(_job())

    async def broken_record(**kwargs):
        raise OSError("s3 down")

    recorder.record_call = broken_record
    call = analysis.make_caller(recorder, provider=provider, provider_id="gemini", model="m", api_key="k")
    result = await call(ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT, "rc4_narrative_analysis", "f.json", {})
    assert result.reply is None and "down" in result.error
    assert booked == []


def _cut_off_error(model="gpt-6.2-sol"):
    from app.providers.llm.openai import OpenAIReplyError

    return OpenAIReplyError(f"OpenAI {model}: the reply was cut off at the output limit",
                            usage=Usage(5000, 128000, 133000), raw_text='{"version": "rc4.narrative.v1", "premise": "A')


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["first", "repair"])
async def test_a_cut_off_openai_reply_is_booked_once_and_falls_back_without_a_repair(booked, monkeypatch, which):
    """Stream A round 2: on OpenAI ``ask_stage`` returns a cut-off reply as text with its usage (it was billed). The
    stage books each call exactly once, records it as failed, and never sends a repair after a cut-off."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "narrative_analysis_reasoning_effort", "")
    doc = load("long_road_mapmaker_120s")
    bad = drop_beat(doc["plan"], doc["plan"]["climax"]["beat_id"], None)
    provider = FakeProvider(_cut_off_error()) if which == "first" else FakeProvider(bad, _cut_off_error())
    recorder = FakeRecorder(_job())
    call = analysis.make_caller(recorder, provider=provider, provider_id="openai", model="gpt-6.2-sol", api_key="k")
    outcome = await _analyse(doc, call)
    calls = 1 if which == "first" else 2
    assert (outcome.status, outcome.reason, outcome.calls) == ("fallback", analysis.FALLBACK_TRUNCATED, calls)
    assert len(provider.calls) == calls and provider.replies == []
    assert [r["provider_id"] for r in booked] == ["openai_text"] * calls, "each billed call booked exactly once"
    assert booked[-1]["cost_usd"] > 0
    assert [r["status"] for r in recorder.recorded] == ["ok"] * (calls - 1) + ["failed"]
    assert "cut off" in outcome.problems[0]
    assert all(c["validate_reply"] is False and c["reasoning_effort"] == "medium" for c in provider.calls)


@pytest.mark.asyncio
async def test_a_reply_that_is_not_json_is_booked_once_and_falls_back(booked):
    from app.providers.llm.openai import OpenAIReplyError

    doc = load("short_paper_crane_30s")
    error = OpenAIReplyError("OpenAI gpt-6.2-sol reply does not match the schema: not JSON: x",
                             usage=Usage(100, 200, 300), raw_text="Sorry, here is the plan:")
    provider = FakeProvider(error)
    recorder = FakeRecorder(_job())
    call = analysis.make_caller(recorder, provider=provider, provider_id="openai", model="gpt-6.2-sol", api_key="k")
    outcome = await _analyse(doc, call)
    assert (outcome.status, outcome.reason, outcome.calls) == ("fallback", analysis.FALLBACK_CALL_FAILED, 1)
    assert [r["provider_id"] for r in booked] == ["openai_text"]


def _route_settings(**over):
    """Hermetic settings (no .env, as ``test_model_routing_1217``): only ``over`` counts as set explicitly."""
    from app.config import Settings

    base = {"ai_default_provider": "auto", "openai_api_key": "", "image_draw_provider": "auto"}
    return Settings.model_construct(_fields_set=set(over),
                                    **{**{k: f.default for k, f in Settings.model_fields.items()}, **base, **over})


@pytest.mark.parametrize(
    ("over", "route"),
    [
        # the owner's model and effort whenever the task runs on OpenAI
        ({"openai_api_key": "sk-test"}, ("openai", "gpt-6.2-sol", "medium")),
        ({"ai_default_provider": "openai", "openai_api_key": "sk-test"}, ("openai", "gpt-6.2-sol", "medium")),
        # Gemini when chosen or without an OpenAI key: Step 2's writing model, not the routing table's helper model
        ({}, ("gemini", "gemini-3.8-flash", None)),
        ({"ai_default_provider": "gemini", "openai_api_key": "sk-test"}, ("gemini", "gemini-3.8-flash", None)),
        # the task's own settings win
        ({"openai_api_key": "sk-test", "narrative_analysis_reasoning_effort": "high"}, ("openai", "gpt-6.2-sol", "high")),
        ({"narrative_analysis_provider": "openai", "narrative_analysis_model": "gpt-6.3-astra"},
         ("openai", "gpt-6.3-astra", "medium")),
        ({"narrative_analysis_provider": "gemini", "narrative_analysis_model": "gemini-3.8-pro", "openai_api_key": "k"},
         ("gemini", "gemini-3.8-pro", None)),
        # the older settings stay as legacy pins
        ({"narrative_analysis_llm_provider": "openai"}, ("openai", "gpt-6.2-sol", "medium")),
        ({"narrative_analysis_llm_model": "gemini-3.8-pro"}, ("gemini", "gemini-3.8-pro", None)),
        # an explicit pin, even to the default Gemini, keeps the call there (as A's STORY_ADAPTATION_LLM_PROVIDER)
        ({"openai_api_key": "sk-test", "narrative_analysis_llm_provider": "gemini"}, ("gemini", "gemini-3.8-flash", None)),
        ({"openai_api_key": "sk-test", "story_adaptation_llm_provider": "gemini"}, ("gemini", "gemini-3.8-flash", None)),
    ],
)
def test_the_route_is_the_task_route_with_the_legacy_pins(over, route):
    r = analysis.resolve_route(_route_settings(**over))
    assert (r.provider, r.model, r.reasoning_effort) == route


def test_an_effort_the_model_refuses_stops_before_any_call():
    with pytest.raises(ValueError):
        analysis.resolve_route(_route_settings(openai_api_key="k", narrative_analysis_reasoning_effort="max"))


def test_limits_depend_on_the_model_and_the_source():
    assert analysis.max_source_chars("gpt-6.2-sol", 200_000) == 200_000
    assert analysis.max_source_chars("gemini-3.8-flash", 1_000_000) == 400_000
    assert analysis.max_source_chars("claude-sonnet-5-5", 1_000_000) == 120_000
    assert analysis.max_source_chars("some-model", 1_000_000) == analysis.SOURCE_CHARS_UNKNOWN
    assert analysis.max_source_chars("gemini-3.8-flash", 50_000) == 50_000, "the setting stays the ceiling"
    assert analysis.beat_cap("gpt-6.2-sol", 6_000) == 40
    assert analysis.beat_cap("gpt-6.2-sol", 40_000) == 60
    assert analysis.beat_cap("gemini-3.8-flash", 40_000) == 60
    assert analysis.beat_cap("gpt-4.1", 40_000) == 32, "a 32K output ceiling holds fewer beats"


def test_the_api_key_follows_the_provider():
    keys = SimpleNamespace(gemini_api_key="g", openai_api_key="o", anthropic_api_key="a")
    assert [analysis.api_key_for(p, keys) for p in ("gemini", "openai", "anthropic", "x")] == ["g", "o", "a", ""]


# --- run_stage: the whole stage for the handler ------------------------------------------------------------------------


class Doc:
    def __init__(self, data=None, fail=False):
        self.data = data
        self.fail = fail

    async def set(self, data):
        if self.fail:
            raise RuntimeError("firestore down")
        self.data = copy.deepcopy(data)

    async def get(self):
        if self.fail:
            raise RuntimeError("firestore down")
        return SimpleNamespace(exists=self.data is not None, to_dict=lambda: copy.deepcopy(self.data))

    async def delete(self):
        if self.fail:
            raise RuntimeError("firestore down")
        self.data = None


class Runs:
    """``run_ref(p, r).collection("narrative").document("plan")`` and ``get_run`` over memory."""

    def __init__(self, fail=False):
        self.docs: dict[tuple, Doc] = {}
        self.runs: dict[tuple, dict] = {}
        self.fail = fail

    def run_ref(self, project_id, run_id):
        runs = self

        class Ref:
            def collection(self, name):
                class Col:
                    def document(self, doc_id):
                        return runs.docs.setdefault((project_id, run_id, name, doc_id), Doc(fail=runs.fail))

                return Col()

        return Ref()

    async def get_run(self, project_id, run_id):
        if self.fail:
            raise RuntimeError("firestore down")
        return self.runs.get((project_id, run_id))


@pytest.fixture
def runs(monkeypatch):
    fake = Runs()
    monkeypatch.setattr(store, "_runs", lambda: fake)
    return fake


def _settings(**over):
    base = dict(narrative_analysis_llm_provider="gemini", narrative_analysis_llm_model="gemini-3.8-flash",
                narrative_analysis_max_source_chars=200_000, gemini_api_key="k", openai_api_key="", anthropic_api_key="")
    base.update(over)
    return SimpleNamespace(**base)


async def _stage(doc, provider, runs, monkeypatch, recorder=None, fidelity=None, **settings_over):
    from app.core.model_routing import Route

    monkeypatch.setattr("app.providers.llm.get_llm_provider", lambda pid: provider)
    monkeypatch.setattr(analysis, "resolve_route", lambda s: Route(analysis.TASK, s.narrative_analysis_llm_provider,
                                                                     s.narrative_analysis_llm_model, None, None))
    return await analysis.run_stage(
        recorder or FakeRecorder(_job()), project_id="proj-1", run_id="job-1", brief=doc["brief"],
        paragraphs=doc["story"]["paragraphs"], story_pack=doc["story"]["story_pack"], settings=_settings(**settings_over),
        fidelity=fidelity,
    )


def vouch(runs, record, project_id="proj-1", run_id="job-1", sent=True, check=None):
    """The run doc as the script job leaves it: the stage's record, sent to the script, and the script check."""
    runs.runs[(project_id, run_id)] = {"narrativePlan": {**record, "sentToScript": sent},
                                       **({"narrativeCheck": check} if check is not None else {})}


@pytest.mark.asyncio
async def test_run_stage_stores_the_plan_and_returns_the_summary(runs, booked, monkeypatch):
    doc = load("fantasy_cartographer_120s")
    plan, fields = await _stage(doc, FakeProvider(doc["plan"]), runs, monkeypatch)
    assert plan is not None and plan.adaptation.target_duration_sec == 120
    record = fields["narrativePlan"]
    assert record["status"] == "ready" and record["calls"] == 1 and record["climax"]["kind"] == "sacrifice"
    assert record["model"] == {"provider": "gemini", "model": "gemini-3.8-flash"}
    assert record["warnings"] == []
    stored = runs.docs[("proj-1", "job-1", "narrative", "plan")].data
    assert stored["planDigest"] == record["planDigest"] and stored["status"] == "ready"
    # Round 2: only a plan the run doc vouches for (sent to the script, same digest) is loaded.
    assert await store.load_narrative_plan("proj-1", "job-1") is None
    vouch(runs, record)
    assert await store.load_narrative_plan("proj-1", "job-1") == plan


@pytest.mark.asyncio
async def test_run_stage_falls_back_when_the_plan_cannot_be_stored(booked, monkeypatch):
    fake = Runs(fail=True)
    monkeypatch.setattr(store, "_runs", lambda: fake)
    doc = load("short_paper_crane_30s")
    plan, fields = await _stage(doc, FakeProvider(doc["plan"]), fake, monkeypatch)
    assert plan is None
    assert fields["narrativePlan"]["status"] == "fallback" and fields["narrativePlan"]["reason"] == analysis.FALLBACK_STORE_FAILED


@pytest.mark.asyncio
async def test_run_stage_skips_a_long_source_without_a_call(runs, booked, monkeypatch):
    doc = load("short_paper_crane_30s")
    provider = FakeProvider()
    plan, fields = await _stage(doc, provider, runs, monkeypatch, narrative_analysis_max_source_chars=10)
    assert plan is None and provider.calls == [] and booked == []
    assert fields["narrativePlan"]["status"] == "skipped" and fields["narrativePlan"]["reason"] == "source_too_long"


@pytest.mark.asyncio
async def test_run_stage_writes_english_or_korean_as_the_project_does(runs, booked, monkeypatch):
    class Projects:
        async def get_project(self, project_id):
            return {"outputLanguage": "en"}

    monkeypatch.setattr(rc3_calls, "get_rc3_run_service", lambda: Projects())
    doc = load("short_paper_crane_30s")
    provider = FakeProvider(doc["plan"])
    await _stage(doc, provider, runs, monkeypatch)
    assert '"output_language": "en"' in provider.calls[0]["prompt"]


# --- the store ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_old_runs_have_no_plan(runs):
    assert await store.load_narrative_plan("proj-1", "old-run") is None
    assert await store.load_beat_scenes("proj-1", "old-run") is None


@pytest.mark.asyncio
async def test_a_malformed_or_unreadable_plan_reads_as_none(runs, monkeypatch):
    runs.docs[("proj-1", "r", "narrative", "plan")] = Doc({"plan": {"version": "rc4.narrative.v1"}})
    assert await store.load_narrative_plan("proj-1", "r") is None
    failing = Runs(fail=True)
    monkeypatch.setattr(store, "_runs", lambda: failing)
    assert await store.load_narrative_plan("proj-1", "r") is None
    assert await store.load_beat_scenes("proj-1", "r") is None


@pytest.mark.asyncio
async def test_save_then_load_round_trips_every_story(runs):
    for name in STORIES:
        plan = NarrativePlan.model_validate(load(name)["plan"])
        digest = await store.save_narrative_plan("p", name, plan, model={"provider": "openai", "model": "gpt-6.2-sol"},
                                                 status="repaired", problems=["x"])
        vouch(runs, {"status": "repaired", "planDigest": digest}, "p", name)
        assert await store.load_narrative_plan("p", name) == plan
        assert runs.docs[("p", name, "narrative", "plan")].data["repairedProblems"] == ["x"] and len(digest) == 16


@pytest.mark.asyncio
async def test_beat_scenes_come_from_the_check_against_the_used_plan(runs):
    check = {"planDigest": "D1", "beatScenes": {"B001": ["SC1"], "B002": []}}
    vouch(runs, {"status": "ready", "planDigest": "D1"}, "p", "r", check=check)
    assert await store.load_beat_scenes("p", "r") == {"B001": ["SC1"], "B002": []}
    vouch(runs, {"status": "ready", "planDigest": "D2"}, "p", "r", check=check)
    assert await store.load_beat_scenes("p", "r") is None, "a check made against another plan"
    vouch(runs, {"status": "ready", "planDigest": "D1"}, "p", "r", sent=False, check=check)
    assert await store.load_beat_scenes("p", "r") is None, "a candidate run's script did not use the plan"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "record",
    [
        {"status": "fallback", "reason": "still_invalid"},
        {"status": "skipped", "reason": "trailer"},
        {"status": "ready", "sentToScript": False},
        {"status": "ready", "planDigest": "0000000000000000"},
        {"status": "ready", "planDigest": None},
    ],
)
async def test_a_stale_plan_document_is_never_loaded(runs, record):
    """Round 2: a document left by an earlier attempt, a candidate run, or a record that does not match it."""
    plan = NarrativePlan.model_validate(load("short_paper_crane_30s")["plan"])
    digest = await store.save_narrative_plan("p", "r", plan, model={}, status="ready")
    runs.runs[("p", "r")] = {"narrativePlan": {"planDigest": digest, "sentToScript": True, **record}}
    assert await store.load_narrative_plan("p", "r") is None


@pytest.mark.asyncio
async def test_a_tampered_plan_document_is_not_loaded(runs):
    plan = NarrativePlan.model_validate(load("short_paper_crane_30s")["plan"])
    digest = await store.save_narrative_plan("p", "r", plan, model={}, status="ready")
    vouch(runs, {"status": "ready", "planDigest": digest}, "p", "r")
    runs.docs[("p", "r", "narrative", "plan")].data["plan"]["premise"] = "changed"
    assert await store.load_narrative_plan("p", "r") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["call_failed", "skipped", "still_invalid"])
async def test_a_retry_that_falls_back_deletes_the_earlier_plan(runs, booked, monkeypatch, failure):
    doc = load("short_paper_crane_30s")
    plan, fields = await _stage(doc, FakeProvider(doc["plan"]), runs, monkeypatch)
    assert runs.docs[("proj-1", "job-1", "narrative", "plan")].data is not None
    bad = drop_beat(doc["plan"], doc["plan"]["climax"]["beat_id"], None)
    provider = {"call_failed": FakeProvider(RuntimeError("down")), "skipped": FakeProvider(),
                "still_invalid": FakeProvider(bad, bad)}[failure]
    over = {"narrative_analysis_max_source_chars": 10} if failure == "skipped" else {}
    again, fields = await _stage(doc, provider, runs, monkeypatch, **over)
    assert again is None and fields["narrativePlan"]["status"] in ("fallback", "skipped")
    assert runs.docs[("proj-1", "job-1", "narrative", "plan")].data is None
