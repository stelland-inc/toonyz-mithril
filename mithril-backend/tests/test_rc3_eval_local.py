"""#1078 weeks 9-10: local eval runs (S9-S12, L1-L5), with a fake provider serving the narin replay fixture's replies.

No network, Firestore or sandbox: the real ``narin_ep01`` case, the worker's own step functions, and fakes for the two
Gemini paths (``ask_stage``'s provider and the judge's ``score.judge_call``).
"""

import asyncio
import copy
import dataclasses
import json
import random
from pathlib import Path

import pytest

from app.core.rc3_switches import SETTING_OF, ScriptSwitches
from app.providers.llm.base import Usage
from scripts.rc3_eval import limits as limits_mod
from scripts.rc3_eval import local, report, score
from scripts.rc3_eval.case import REPO_ROOT, load_case
from scripts.rc3_eval.limits import AdaptiveLimiter, Budget, Limits, classify

FIXTURE = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "rc3_replay" / "narin_ep01" / "fixture.json").read_text(
        encoding="utf-8"
    )
)
STORY, SCRIPT = "rc3_story_understanding", "rc3_adaptation_script"
CASE = load_case(REPO_ROOT / "eval" / "data" / "rc3" / "narin_ep01")


def run(coro):
    return asyncio.run(coro)


class FakeProvider:
    """``generate_structured`` for 01 and 02, answering from the fixture; ``errors`` are raised first, in order."""

    def __init__(self, errors=None, story=None):
        self.calls = []
        self.errors = list(errors or [])
        self.replies = {
            STORY: story or FIXTURE["replies"][STORY]["response"],
            SCRIPT: FIXTURE["replies"][SCRIPT]["response"],
        }

    async def generate_structured(self, model, user, schema, **kwargs):
        stage, version = kwargs["meta"]["stage"], kwargs["meta"]["prompt_version"]
        self.calls.append({"stage": stage, "version": version, "model": model, "api_key": kwargs["api_key"]})
        if self.errors:
            raise self.errors.pop(0)
        return copy.deepcopy(self.replies[stage]), Usage(input_tokens=1000, output_tokens=100, total_tokens=1100)


@pytest.fixture
def judge(monkeypatch):
    calls = []

    async def fake(model, prompt, schema, stage, version, api_key=None):
        calls.append({"stage": stage, "api_key": api_key})
        if stage == "rc3_eval_answer":
            reply = {"answers": [{"id": q.id, "answer": "an answer"} for q in CASE.answer_key.questions],
                     "claims": []}
        else:
            reply = {"grade": "correct", "reason": "matches"}
        return reply, Usage(input_tokens=10, output_tokens=10, total_tokens=20)

    monkeypatch.setattr(score, "judge_call", fake)
    return calls


def setup(**switches):
    return local.CaseSetup(switches=ScriptSwitches(**switches), fidelity_contract=True, source="test")


def go(provider, tmp_path, **kw):
    kw.setdefault("switches", setup())
    kw.setdefault("model", "gemini-test")
    return run(local.run_local(
        [CASE], api_key="eval-key", provider=provider, cache_dir=tmp_path / "cache", say=lambda _: None,
        price_fn=lambda model, usage: 0.01 if usage else 0.0, **kw,
    ))


# --- limits (S12) ---------------------------------------------------------------------------------------------------


def test_limiter_halves_on_a_rate_limit_and_adds_one_after_twenty_clean_calls():
    async def body():
        limiter = AdaptiveLimiter(8, ceiling=10)
        await limiter.rate_limited()
        assert limiter.limit == 4
        await limiter.rate_limited()
        await limiter.rate_limited()
        await limiter.rate_limited()
        assert limiter.limit == 1  # never below the floor
        for _ in range(19):
            await limiter.succeeded()
        assert limiter.limit == 1
        await limiter.succeeded()
        assert limiter.limit == 2
        for _ in range(200):
            await limiter.succeeded()
        assert limiter.limit == 10  # never above the ceiling
        assert (limiter.lowest, limiter.highest) == (1, 10)

    run(body())


def test_limiter_holds_calls_beyond_its_limit():
    async def body():
        limiter = AdaptiveLimiter(2)
        peak = 0

        async def one():
            nonlocal peak
            await limiter.acquire()
            peak = max(peak, limiter.in_use)
            await asyncio.sleep(0.01)
            await limiter.release()

        await asyncio.gather(*(one() for _ in range(6)))
        return peak

    assert run(body()) == 2


def _limits(**kw):
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    return Limits(AdaptiveLimiter(4), sleep=sleep, rng=random.Random(1), **kw), slept


def test_rate_limit_errors_are_retried_with_growing_backoff_and_counted():
    limits, slept = _limits()
    attempts = []

    async def fn():
        attempts.append(1)
        if len(attempts) < 3:
            raise RuntimeError("429 RESOURCE_EXHAUSTED")
        return "ok"

    assert run(limits.call(fn)) == "ok"
    assert (limits.calls, limits.retries, limits.rate_limit_errors) == (3, 2, 2)
    assert limits.limiter.limit == 1  # halved twice from 4
    assert slept[1] > slept[0] / 2 and all(0 < s <= limits_mod.MAX_DELAY_S for s in slept)


def test_retries_stop_after_five_and_return_the_last_error():
    limits, _ = _limits()

    async def fn():
        return {"error": "503 UNAVAILABLE"}

    result = run(limits.call(fn, lambda r: r["error"]))
    assert result == {"error": "503 UNAVAILABLE"}
    assert (limits.calls, limits.retries, limits.rate_limit_errors) == (6, 5, 0)


def test_a_schema_failure_is_not_retried():
    limits, slept = _limits()

    async def fn():
        return {"error": "Reply does not match the schema: scenes"}

    run(limits.call(fn, lambda r: r["error"]))
    assert (limits.calls, limits.retries, slept) == (1, 0, [])


@pytest.mark.parametrize(("error", "kind"), [
    ("ClientError: 429 RESOURCE_EXHAUSTED", "rate_limit"),
    ("ServerError: 503 UNAVAILABLE", "transient"),
    ("ServerError: 504 DEADLINE_EXCEEDED", "transient"),
    ("ReadTimeout: ", "transient"),
    # A schema failure is never retried, whatever its path or text holds.
    ("Reply does not match the schema: SCHEMA:$.scenes[500] (max 503)", None),
    ("Reply does not match the schema: quota", None),
    # Numbers and words inside other errors aren't status codes.
    ("ValueError: 5001 tokens about a deadline", None),
])
def test_errors_are_classified_on_whole_codes_and_words(error, kind):
    assert classify(error) == kind


def test_an_exception_that_is_not_transient_is_raised_at_once():
    limits, _ = _limits()

    async def fn():
        raise ValueError("bad prompt")

    with pytest.raises(ValueError):
        run(limits.call(fn))
    assert limits.retries == 0


def test_budget_lets_one_run_in_until_the_first_finishes_then_uses_the_mean():
    budget = Budget(usd=1.0)
    assert budget.start_run()
    assert not budget.start_run() and not budget.stopped  # waits for the first run's numbers
    budget.spend(0.3, 3)
    budget.finish_run(0.3, 3)
    assert budget.start_run() and budget.start_run()  # 0.3 spent + 2 × 0.3 in flight = 0.9
    assert not budget.start_run() and budget.stopped  # a fourth would reach 1.2
    assert not budget.start_run()


def test_budget_on_calls():
    budget = Budget(calls=5)
    assert budget.start_run()
    budget.spend(0.0, 2)
    budget.finish_run(0.0, 2)
    assert budget.start_run()
    assert not budget.start_run() and budget.stopped  # 2 + 2 in flight + 2 > 5


def test_no_budget_never_stops():
    budget = Budget()
    assert all(budget.start_run() for _ in range(100))


# --- inputs (S9) ----------------------------------------------------------------------------------------------------


def test_the_contract_is_stamped_for_the_case_text_and_applies():
    from app.core import rc3_fidelity

    contract = local.contract_for(CASE)
    chosen, skipped = rc3_fidelity.select_contract(contract, rc3_fidelity.run_story({"source": {}}, CASE.source_text))
    assert chosen is contract and skipped is None
    assert len(contract["lockedLines"]) == len(CASE.contract.locked_lines)


def test_inputs_follow_the_case_and_the_switches():
    inputs, candidate = local.inputs_for(CASE, setup(voiceover=True), local.Templates(), "gemini", "m")
    assert inputs.text == CASE.source_text and inputs.glossary == CASE.glossary
    assert inputs.brief == CASE.full_brief()
    assert inputs.switches.voiceover and inputs.fidelity_contract is not None
    assert inputs.place is None and inputs.canon == [] and inputs.previous_state is None
    assert candidate is None
    off = local.CaseSetup(switches=ScriptSwitches(), fidelity_contract=False)
    assert local.inputs_for(CASE, off, local.Templates(), "gemini", "m")[0].fidelity_contract is None


def test_canon_rows_from_the_context_pick_the_canon_templates():
    from app.prompts.rc3_templates import (
        ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT,
        ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT,
    )

    context = local.Context(previous_state={"x": 1}, series_canon=[{"id": "C_A"}], digest="d")
    no_contract = local.CaseSetup(switches=ScriptSwitches(), fidelity_contract=False)  # CASE has points (#1147)
    inputs, _ = local.inputs_for(CASE, no_contract, local.Templates(), "gemini", "m", context)
    assert inputs.story_template is ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT
    assert inputs.script_template is ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT
    assert inputs.previous_state == {"x": 1}


def test_context_file_is_read_with_or_without_the_user_wrapper(tmp_path):
    (tmp_path / "context").mkdir()
    (tmp_path / "context" / "inputs.json").write_text(
        json.dumps({"user": {"previous_state": {"a": 1}, "series_canon": [{"id": "C"}]}}), encoding="utf-8"
    )
    context = local.load_context(type("C", (), {"directory": tmp_path})())
    assert context.previous_state == {"a": 1} and context.series_canon == [{"id": "C"}] and context.digest
    assert local.load_context(type("C", (), {"directory": tmp_path / "none"})()) == local.Context()


def test_apply_fields_sets_dotted_keys_nested():
    doc = {}
    local.apply_fields(doc, {"source.s3Key": None, "source.paragraphCount": 3, "status": "ready"})
    assert doc == {"source": {"s3Key": None, "paragraphCount": 3}, "status": "ready"}


def test_switches_from_an_env_config_need_the_fidelity_setting():
    values = {name: True for name in SETTING_OF.values()}
    with pytest.raises(ValueError, match="rc3_fidelity_contract_enabled"):
        local.setup_from_env_config({"switches": values}, "x")
    got = local.setup_from_env_config({"switches": {**values, "rc3_fidelity_contract_enabled": False}}, "x", "m")
    assert got.switches == ScriptSwitches(**{f: True for f in SETTING_OF}) and not got.fidelity_contract
    assert got.model == "m"


def test_switches_default_to_the_latest_sandbox_results_that_recorded_them(tmp_path):
    values = {**{name: False for name in SETTING_OF.values()}, "rc3_fidelity_contract_enabled": True}
    values["rc3_span_tagging_enabled"] = True

    def results(folder, mode, span):
        (tmp_path / folder).mkdir()
        record = {"switches": {**values, "rc3_span_tagging_enabled": span}}
        (tmp_path / folder / "results.json").write_text(json.dumps({
            "inputs": {"mode": mode} if mode else {},
            "runs": [{"case_id": CASE.case_id, "run_id": folder, "env_config": record, "inputs": {"model": "g"}}],
        }), encoding="utf-8")

    results("20261201T000000Z", None, False)
    results("20261202T000000Z", None, True)
    results("20261203T000000Z-local", "local", False)  # local results never give the switches
    got = run(local.resolve_setups([CASE], None, None, runs_dir=tmp_path))[CASE.case_id]
    assert got.switches.span_tagging and got.source == "20261202T000000Z:20261202T000000Z" and got.model == "g"
    older = run(local.resolve_setups([CASE], None, tmp_path / "20261201T000000Z"))[CASE.case_id]
    assert not older.switches.span_tagging


def test_a_profile_gives_the_switches_for_every_case():
    got = run(local.resolve_setups([CASE], "rc3.v4", None))[CASE.case_id]
    assert got.switches == ScriptSwitches.from_profile("rc3.v4") and got.source == "profile:rc3.v4"


# --- runs (L1, L2, L5) ----------------------------------------------------------------------------------------------


def test_a_local_run_is_scored_and_reads_like_a_sandbox_run(tmp_path, judge):
    provider = FakeProvider()
    done = go(provider, tmp_path, out_dir=tmp_path / "out")
    [record] = done["runs"]
    assert record["status"] == "scored", record["reason"]
    assert record["mode"] == "local" and record["cached_01"] is False
    assert [c["stage"] for c in provider.calls] == [STORY, SCRIPT]
    assert {c["api_key"] for c in provider.calls} == {"eval-key"}
    assert record["inputs"]["model"] == "gemini-test"
    assert set(record["inputs"]["prompt_versions"]) == {STORY, SCRIPT}
    assert record["entity_names"]  # #1079 G2
    assert record["scores"]["questions"]["score"] == 1.0
    assert record["scores"]["errors"]["contract"] == "applied"
    judge_calls = 1 + len(CASE.answer_key.questions)
    assert record["calls"] == 2 + judge_calls and record["cost_usd"] == pytest.approx(0.01 * (2 + judge_calls))
    assert {c["api_key"] for c in judge} == {"eval-key"}
    assert (tmp_path / "out" / "beats" / f"{CASE.case_id}-1.txt").is_file()
    assert done["cached_01"] == "none" and done["budget"]["spent_calls"] == record["calls"]


def test_a_second_run_reuses_the_cached_01_reply(tmp_path, judge):
    go(FakeProvider(), tmp_path)
    provider = FakeProvider()
    done = go(provider, tmp_path)
    assert [c["stage"] for c in provider.calls] == [SCRIPT]  # no 01 call
    assert done["runs"][0]["cached_01"] is True and done["runs"][0]["status"] == "scored"
    assert done["cached_01"] == "all"
    # --no-cache asks again
    provider = FakeProvider()
    assert go(provider, tmp_path, cache=False)["runs"][0]["cached_01"] is False
    assert [c["stage"] for c in provider.calls] == [STORY, SCRIPT]


def test_the_cache_misses_on_another_01_version_switch_or_model(tmp_path, judge):
    from app.prompts.rc3_templates import ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT as STORY_T

    go(FakeProvider(), tmp_path)
    bumped = dataclasses.replace(STORY_T, version=STORY_T.version + "-test")
    for kw in (
        {"templates": local.Templates(story=bumped)},
        {"switches": setup(span_tagging=True)},
        {"model": "gemini-other"},
    ):
        provider = FakeProvider()
        go(provider, tmp_path, **kw)
        assert provider.calls[0]["stage"] == STORY, kw


def test_a_blocked_01_is_not_cached_and_not_scored(tmp_path, judge):
    blocked = {"status": "blocked", "issues": [{"code": "C", "path": "p", "message": "m", "repair_owner": "o"}],
               "payload": None}
    provider = FakeProvider(story=blocked)
    [record] = go(provider, tmp_path)["runs"]
    assert record["status"] == "failed" and record["reason"].startswith("blocked: story issues")
    assert not list((tmp_path / "cache").glob("*.json"))


def test_a_provider_failure_fails_the_run_after_the_retries(tmp_path, judge, monkeypatch):
    async def no_sleep(_):
        return None

    provider = FakeProvider(errors=[RuntimeError("boom: not transient")])
    limits = Limits(AdaptiveLimiter(2), sleep=no_sleep)
    [record] = go(provider, tmp_path, limits=limits)["runs"]
    assert record["status"] == "failed" and "boom" in record["reason"]
    assert limits.retries == 0


def test_an_unregistered_template_is_used_as_given_and_its_version_recorded(tmp_path, judge):
    from app.prompts.rc3_templates import ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT as SCRIPT_T
    from app.prompts.registry import ALL_PROMPT_TEMPLATES

    candidate = dataclasses.replace(SCRIPT_T, id="rc3_adaptation_script_opt_test", version="opt-v7")
    before = list(ALL_PROMPT_TEMPLATES)
    provider = FakeProvider()
    [record] = go(provider, tmp_path, templates=local.Templates(script={False: candidate, True: candidate}))["runs"]
    assert record["status"] == "scored"
    assert provider.calls[1] == {**provider.calls[1], "stage": SCRIPT, "version": "opt-v7"}
    assert record["inputs"]["prompt_versions"][SCRIPT] == ["opt-v7"]
    assert record["inputs"]["templates"][SCRIPT] == {"id": "rc3_adaptation_script_opt_test", "version": "opt-v7"}
    assert ALL_PROMPT_TEMPLATES == before and candidate not in ALL_PROMPT_TEMPLATES


def test_a_budget_stops_before_the_last_runs_and_says_so(tmp_path, judge):
    per_run = 0.01 * (2 + 1 + len(CASE.answer_key.questions))
    budget = Budget(usd=per_run * 2.5)
    done = go(FakeProvider(), tmp_path, repeats=4, budget=budget)
    assert len(done["runs"]) == 2 and len(done["not_started"]) == 2
    assert done["budget"]["stopped"] and done["budget"]["spent_usd"] <= budget.usd
    assert [r["repeat"] for r in done["runs"]] == [1, 2]


def test_run_local_needs_the_eval_key(tmp_path, monkeypatch):
    monkeypatch.delenv("RC3_EVAL_GEMINI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="RC3_EVAL_GEMINI_API_KEY"):
        run(local.run_local([CASE], switches=setup(), model="m", provider=FakeProvider(), cache_dir=tmp_path))


def test_cache_clear(tmp_path):
    cache = local.Cache(tmp_path)
    cache.put("k", {"reply": {}})
    assert cache.get("k") == {"reply": {}}
    assert local.Cache(tmp_path, read=False).get("k") is None
    assert cache.clear() == 1 and cache.get("k") is None


# --- the report (L1, L4, L6) ----------------------------------------------------------------------------------------


def test_cached_and_fresh_runs_are_never_compared():
    assert report.cache_refusal({"cached_01": "none"}, {"inputs": {}}) is None
    assert report.cache_refusal({"cached_01": "all"}, {"inputs": {"cached_01": "all"}}) is None
    assert "cached" in report.cache_refusal({"cached_01": "all"}, {"inputs": {}})
    assert "some" in report.cache_refusal({"cached_01": "some"}, {"inputs": {"cached_01": "some"}})


def test_a_local_report_says_how_it_ran_and_that_parity_is_pending(tmp_path, judge):
    done = go(FakeProvider(), tmp_path, repeats=2, budget=Budget(usd=0.0001))
    results = {
        "run_id": "r-local",
        "inputs": {
            "mode": "local", "runner_git_sha": "abc", "runner_git_dirty": False, "script_models": ["gemini-test"],
            "judge_model": "j", "prompt_versions": {}, "repeats": 2, "cache": True, "cached_01": done["cached_01"],
        },
        "local": {k: done[k] for k in ("time_s", "cost_usd", "limits", "budget", "not_started")} | {"parity": None},
        "runs": done["runs"],
    }
    results["summary"] = report.summarise(done["runs"])
    text = report.render(results, {"inputs": {"cached_01": "all"}, "cases": {}, "overall": {}})
    assert report.PARITY_PENDING in text
    assert "Stopped by budget" in text and "## Time and cost per run" in text
    assert "Not compared: this run's 01 replies were fresh" in text


def test_a_budget_with_room_runs_everything_even_when_workers_waited(tmp_path, judge):
    done = go(FakeProvider(), tmp_path, repeats=3, budget=Budget(usd=100.0), concurrency=2)
    assert [r["repeat"] for r in done["runs"]] == [1, 2, 3] and not done["not_started"]
    assert not done["budget"]["stopped"] and done["budget"]["runs_finished"] == 3
