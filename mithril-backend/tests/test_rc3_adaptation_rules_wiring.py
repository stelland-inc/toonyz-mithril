"""F1-02: the ``rc4_adaptation_rules_enabled`` switch at its two call sites, the script job and the edit route.

Off (the default), both call ``rc3_source_checks.check`` exactly as before F1-02: the same five positional arguments
and no keyword. With that, ``tests/test_rc3_adaptation_rules.py``'s snapshot (the base commit's own output) proves the
stored ``sourceChecks`` unchanged. On, the run's fidelity contract reaches the rules and the verdict stays the same.
Inputs are the existing tests' synthetic two-line story; no client material.
"""
from __future__ import annotations

import pytest

from app.api.routes import rc3_script_jobs as route
from app.config import Settings
from app.core import rc3_adaptation_rules as ar
from app.core import rc3_fidelity
from app.core import rc3_script as core
from app.core import rc3_source_checks
from app.workers.handlers import rc3_script_generation as handler
from tests.test_rc3_script_handler import SOURCE, _run, env, script_reply, story_reply  # noqa: F401
from tests.test_rc3_script_route import USER, _edit_request, edit_env, p2_env  # noqa: F401

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")


def test_the_switch_is_off_by_default():
    assert Settings.model_fields["rc4_adaptation_rules_enabled"].default is False


_REAL_CHECK = rc3_source_checks.check  # captured before any test patches it


class _Spy:
    def __init__(self, monkeypatch):
        self.calls = []
        real = rc3_source_checks.check

        def spy(*args, **kwargs):
            self.calls.append((args, kwargs))
            return real(*args, **kwargs)

        monkeypatch.setattr(rc3_source_checks, "check", spy)


# --- the script job -----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_job_switch_off_calls_the_check_exactly_as_before_and_stores_no_record(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_source_checks_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_adaptation_rules_enabled", False)
    spy = _Spy(monkeypatch)
    await _run(env, [story_reply(), script_reply()])
    [(args, kwargs)] = spy.calls
    assert len(args) == 5 and kwargs == {}
    stored = env.runs.doc["sourceChecks"]
    assert "adaptation" not in stored
    assert stored == rc3_source_checks.stamp(_REAL_CHECK(*args), stored["scriptDigest"], args[3])


@pytest.mark.asyncio
async def test_job_switch_on_alone_does_nothing_without_the_source_checks(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_source_checks_enabled", False)
    monkeypatch.setattr(handler.settings, "rc4_adaptation_rules_enabled", True)
    spy = _Spy(monkeypatch)
    await _run(env, [story_reply(), script_reply()])
    assert spy.calls == [] and "sourceChecks" not in env.runs.doc


@pytest.mark.asyncio
async def test_job_switch_on_adds_the_record_and_never_changes_the_verdict(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_source_checks_enabled", True)
    await _run(env, [story_reply(), script_reply()])
    before = {k: v for k, v in env.runs.doc.items() if k != "sourceChecks"}
    off_checks = env.runs.doc["sourceChecks"]
    monkeypatch.setattr(handler.settings, "rc4_adaptation_rules_enabled", True)
    env.runs.doc.clear()
    spy = _Spy(monkeypatch)
    await _run(env, [story_reply(), script_reply()])
    [(args, kwargs)] = spy.calls
    assert len(args) == 5 and kwargs == {"adaptation_rules": True, "contract": None}
    after = env.runs.doc
    assert {k: v for k, v in after.items() if k != "sourceChecks"} == before  # status, checkErrors, script …
    assert after["sourceChecks"]["adaptation"]["rules"] == ar.RULES
    assert {k: v for k, v in after["sourceChecks"].items() if k not in ("adaptation", "findings", "counts")} == {
        k: v for k, v in off_checks.items() if k not in ("findings", "counts")}


@pytest.mark.asyncio
async def test_job_passes_the_contract_that_applies_to_the_run(env, monkeypatch):  # noqa: F811
    contract = rc3_fidelity.clean_contract({"requiredMoments": [{"momentId": "M1", "sourceRefs": ["P0001"]}]})
    contract.update(rc3_fidelity.stamp({"sourceRevision": "rev-1", "textDigest": rc3_fidelity.text_digest(SOURCE)}))

    async def get_fidelity_contract(project_id, part_index):
        return contract

    async def get_run(project_id, run_id):
        return {"source": {"sourceRevision": "rev-1"}}

    monkeypatch.setattr(env.runs, "get_fidelity_contract", get_fidelity_contract, raising=False)
    monkeypatch.setattr(env.runs, "get_run", get_run, raising=False)
    monkeypatch.setattr(env.job, "part_index", 0, raising=False)
    monkeypatch.setattr(handler.settings, "rc3_fidelity_contract_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_source_checks_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_adaptation_rules_enabled", True)
    spy = _Spy(monkeypatch)
    await _run(env, [story_reply(), script_reply()])
    [(_, kwargs)] = spy.calls
    assert kwargs["contract"] is not None and kwargs["contract"]["digest"] == contract["digest"]
    moments = env.runs.doc["sourceChecks"]["adaptation"]["coverage"]["moments"]
    assert [m["momentId"] for m in moments] == ["M1"]


@pytest.mark.asyncio
async def test_a_blocked_job_with_the_switch_on_stores_an_empty_record(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_source_checks_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_adaptation_rules_enabled", True)
    blocked = {"status": "blocked", "payload": None, "issues": story_reply("review")["issues"]}
    await _run(env, [story_reply(), blocked])
    assert env.runs.doc["status"] == "blocked" and env.runs.doc["sourceChecks"]["adaptation"] is None


# --- the edit route -----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_route_switch_off_rechecks_exactly_as_before(p2_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(route.get_settings(), "rc4_adaptation_rules_enabled", False)
    spy = _Spy(monkeypatch)
    await route.edit_rc3_script(_edit_request(p2_env), USER)
    [(args, kwargs)] = spy.calls
    assert len(args) == 5 and kwargs == {}
    fresh = p2_env.kwargs[0]["source_checks"]
    assert "adaptation" not in fresh
    assert fresh == rc3_source_checks.stamp(_REAL_CHECK(*args), fresh["scriptDigest"], args[3])


@pytest.mark.asyncio
async def test_route_switch_on_rechecks_with_the_rules_and_the_edits_contract(p2_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(route.get_settings(), "rc4_adaptation_rules_enabled", True)
    spy = _Spy(monkeypatch)
    await route.edit_rc3_script(_edit_request(p2_env), USER)
    [(args, kwargs)] = spy.calls
    assert kwargs == {"adaptation_rules": True, "contract": None}  # no contract switch: no contract
    assert p2_env.kwargs[0]["source_checks"]["adaptation"]["rules"] == ar.RULES


@pytest.mark.asyncio
async def test_route_passes_the_contract_the_edit_was_checked_against(p2_env, monkeypatch):  # noqa: F811
    text = "그녀는 소리쳤다."
    contract = rc3_fidelity.clean_contract({"requiredMoments": [{"momentId": "M1", "sourceRefs": ["P0001"]}]})
    contract.update(rc3_fidelity.stamp(rc3_fidelity.run_story(p2_env.run, text)))
    seen = {}

    async def get_fidelity_contract(project_id, part_index):
        return contract

    async def download(key):
        return text

    async def recheck(*args, **kwargs):
        seen.update(kwargs)
        return None

    monkeypatch.setattr(p2_env, "get_fidelity_contract", get_fidelity_contract, raising=False)
    monkeypatch.setattr(route, "download_text_object", download)
    monkeypatch.setattr(route, "_recheck_sources", recheck)
    monkeypatch.setattr(route.get_settings(), "rc3_fidelity_contract_enabled", True)
    await route.edit_rc3_script(_edit_request(p2_env), USER)
    assert seen["contract"]["digest"] == contract["digest"]
    monkeypatch.setattr(route.get_settings(), "rc3_fidelity_contract_enabled", False)
    seen.clear()
    p2_env.run["views"] = core.render_views(p2_env.run["script"], p2_env.run["storyPack"])
    await route.edit_rc3_script(_edit_request(p2_env, text="또 바꿈"), USER)
    assert seen == {"contract": None}


def test_paragraph_split_is_unchanged_for_the_route_fixture():
    assert core.split_paragraphs("그녀는 소리쳤다.", core.PARAGRAPH_SPLIT_LINE) == [
        {"id": "P0001", "text": "그녀는 소리쳤다."}]


@pytest.mark.asyncio
async def test_route_recheck_hands_its_contract_to_the_rules(p2_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(route.get_settings(), "rc4_adaptation_rules_enabled", True)
    spy = _Spy(monkeypatch)
    contract = {"requiredMoments": [{"momentId": "M1", "sourceRefs": ["P0001"]}]}
    run = p2_env.run
    paragraphs = core.split_paragraphs("그녀는 소리쳤다.", core.paragraph_split_mode(run))
    result = await route._recheck_sources("p", run, run["script"], paragraphs, "digest", contract=contract)
    [(_, kwargs)] = spy.calls
    assert kwargs == {"adaptation_rules": True, "contract": contract}
    assert [m["momentId"] for m in result["adaptation"]["coverage"]["moments"]] == ["M1"]
