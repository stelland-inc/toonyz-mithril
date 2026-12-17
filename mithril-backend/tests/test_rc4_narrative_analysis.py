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
    del broken["climax"]
    call = Script(CallResult(reply=broken, error="Reply does not match the schema: climax: Field required"), doc["plan"])
    outcome = await _analyse(doc, call)
    assert outcome.status == "repaired" and any(p.startswith("climax") for p in outcome.problems)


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
    assert recorder.recorded[0]["status"] == "ok" and recorder.recorded[0]["prompt_version"] == "v1"
    assert recorder.updates == []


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


def test_the_route_is_the_settings_until_stream_a_lands(monkeypatch):
    settings = SimpleNamespace(narrative_analysis_llm_provider="gemini", narrative_analysis_llm_model="gemini-3.8-flash")
    try:
        import app.core.model_routing  # noqa: F401
    except ImportError:
        assert analysis.resolve_route(settings) == ("gemini", "gemini-3.8-flash")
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


async def _stage(doc, provider, runs, monkeypatch, recorder=None, **settings_over):
    monkeypatch.setattr("app.providers.llm.get_llm_provider", lambda pid: provider)
    monkeypatch.setattr(analysis, "resolve_route", lambda s: (s.narrative_analysis_llm_provider, s.narrative_analysis_llm_model))
    return await analysis.run_stage(
        recorder or FakeRecorder(_job()), project_id="proj-1", run_id="job-1", brief=doc["brief"],
        paragraphs=doc["story"]["paragraphs"], story_pack=doc["story"]["story_pack"], settings=_settings(**settings_over),
    )


@pytest.mark.asyncio
async def test_run_stage_stores_the_plan_and_returns_the_summary(runs, booked, monkeypatch):
    doc = load("fantasy_cartographer_120s")
    plan, fields = await _stage(doc, FakeProvider(doc["plan"]), runs, monkeypatch)
    assert plan is not None and plan.adaptation.target_duration_sec == 120
    record = fields["narrativePlan"]
    assert record["status"] == "ready" and record["calls"] == 1 and record["climax"]["kind"] == "sacrifice"
    assert record["model"] == {"provider": "gemini", "model": "gemini-3.8-flash"}
    loaded = await store.load_narrative_plan("proj-1", "job-1")
    assert loaded == plan
    stored = runs.docs[("proj-1", "job-1", "narrative", "plan")].data
    assert stored["planDigest"] == record["planDigest"] and stored["status"] == "ready"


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
        assert await store.load_narrative_plan("p", name) == plan
        assert runs.docs[("p", name, "narrative", "plan")].data["repairedProblems"] == ["x"] and len(digest) == 16


@pytest.mark.asyncio
async def test_beat_scenes_come_from_the_run_check(runs):
    runs.runs[("p", "r")] = {"narrativeCheck": {"beatScenes": {"B001": ["SC1"], "B002": []}}}
    assert await store.load_beat_scenes("p", "r") == {"B001": ["SC1"], "B002": []}
