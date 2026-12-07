"""#1077 P6: the candidate switch, the empty blocks, the candidates and the handler lookup."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.core import app_environment
from app.models.job import JobStatus
from app.prompts import rc3_candidates, rc3_learned_rules, rc3_review_items, rc3_templates
from app.prompts.rc3_purpose import RC3_PURPOSE_RULES
from app.prompts.rc3_templates import (
    ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT as CANON,
)
from app.prompts.rc3_templates import (
    ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT as BASE,
)
from app.prompts.rc3_templates import ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT as REVIEW
from app.workers.handlers import rc3_script_generation as handler
from scripts.rc3_corrections.rules import load_rules
from tests.test_rc3_script_handler import _run, env, script_reply, story_reply  # noqa: F401  (env is a fixture)

SANDBOX_PROJECT = app_environment.SANDBOX_FIREBASE_PROJECT_ID


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch):
    for name in ("APP_ENVIRONMENT", "SENTRY_ENVIRONMENT", "FIREBASE_PROJECT_ID", "RC3_CANDIDATES_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(app_environment, "_confirmed_project", "")


def _settings(**kw):
    return Settings(_env_file=None, **kw)


# --- P1, P7: the switch is refused outside the Sandbox -------------------------------------------------------------


def test_the_switch_is_off_by_default_and_builds():
    assert _settings().rc3_candidates_enabled is False


def test_on_without_the_sandbox_guard_fails_to_build():
    with pytest.raises(ValueError, match="rc3_candidates_enabled"):
        _settings(rc3_candidates_enabled=True)
    with pytest.raises(ValueError, match="rc3_candidates_enabled"):
        _settings(rc3_candidates_enabled=True, firebase_project_id=SANDBOX_PROJECT)  # named, but never confirmed


def test_on_in_production_fails_to_build(monkeypatch):
    monkeypatch.setattr(app_environment, "_confirmed_project", SANDBOX_PROJECT)
    with pytest.raises(ValueError, match="APP_ENVIRONMENT is production"):
        _settings(rc3_candidates_enabled=True, firebase_project_id=SANDBOX_PROJECT, app_environment="production")


def test_on_in_the_confirmed_sandbox_builds(monkeypatch):
    monkeypatch.setattr(app_environment, "_confirmed_project", SANDBOX_PROJECT)
    assert _settings(rc3_candidates_enabled=True, firebase_project_id=SANDBOX_PROJECT).rc3_candidates_enabled is True


def test_the_switch_is_in_no_quality_profile():
    from app.core.rc3_profiles import PROFILES

    assert all("rc3_candidates_enabled" not in profile for profile in PROFILES.values())


# --- P2: empty blocks change nothing -------------------------------------------------------------------------------


def test_the_blocks_start_empty_and_add_nothing():
    assert rc3_learned_rules.LEARNED_RULES == () and rc3_review_items.REVIEW_ITEMS == ()
    assert rc3_learned_rules.render_block(()) == "" and rc3_review_items.render_block(()) == ""
    assert BASE.render().endswith(RC3_PURPOSE_RULES)
    assert CANON.render().endswith(rc3_templates.CANON_RULE)
    assert REVIEW.render().endswith(rc3_templates.language_lines(rc3_templates.SEMANTIC_REVIEW))
    assert rc3_templates.RC3_PURPOSE_RULES == RC3_PURPOSE_RULES


def test_a_line_is_rendered_numbered_with_its_rule_id():
    block = rc3_learned_rules.render_block((("R001", "Keep the speech level."), ("R002", "Name the speaker.")))
    assert "1. Keep the speech level. [R001]" in block and "2. Name the speaker. [R002]" in block


def test_a_review_item_block_has_its_own_heading():
    block = rc3_review_items.render_block((("R001", "Is the speech level kept?"),))
    assert block.startswith(rc3_review_items.HEADING) and "[R001]" in block


def test_lines_reach_02_after_the_purpose_block_and_07_after_the_language_block(monkeypatch):
    lines = (("R001", "Keep the speech level."),)
    assert rc3_templates._purpose_with_learned(lines) == (
        RC3_PURPOSE_RULES + "\n\n" + rc3_learned_rules.render_block(lines)
    )
    assert rc3_templates._purpose_with_learned(()) == RC3_PURPOSE_RULES
    monkeypatch.setattr(rc3_templates, "REVIEW_ITEMS", (("R002", "Is it kept?"),))
    assert rc3_templates._render_semantic_review().endswith("Is it kept? [R002]")


def test_the_size_limit_catches_too_many_lines_and_too_many_characters():
    assert rc3_learned_rules.block_problems(()) == []
    assert any("lines" in p for p in rc3_learned_rules.block_problems([("R001", "x")] * 16))
    assert any("characters" in p for p in rc3_learned_rules.block_problems([("R001", "x" * 2001)]))
    assert any("both" in p for p in rc3_learned_rules.block_problems([("", "x")]))


def _rules_by_id():
    return {rule["id"]: rule for rule in load_rules()}


@pytest.mark.parametrize(
    "lines", [rc3_learned_rules.LEARNED_RULES, rc3_review_items.REVIEW_ITEMS], ids=["02", "07"]
)
def test_shipped_lines_are_within_the_limit_and_tied_to_accepted_rules(lines):
    assert rc3_learned_rules.block_problems(lines) == []
    rules = _rules_by_id()
    for rule_id, _ in lines:
        assert rules.get(rule_id, {}).get("status") == "accepted", f"{rule_id} is not an accepted rule"
        assert rules[rule_id].get("trials"), f"{rule_id} has no trial"  # the kept trial is checked by trial.py check


def test_every_candidate_line_is_within_the_limit_and_tied_to_an_accepted_rule():
    import re

    rules = _rules_by_id()
    for candidate in rc3_candidates.CANDIDATES.values():
        lines = candidate.lines or ()
        assert rc3_learned_rules.block_problems(lines) == []
        for rule_id, _ in lines:
            # #1079 S12: an optimizer winner is registered for its held-out run before its new lines are reviewed as
            # rules, so its lines may carry the run's provisional IDs (O<run>-<n>). Shipped lines may not (above).
            if re.fullmatch(r"O\d{3,}-\d+", rule_id):
                continue
            assert rules.get(rule_id, {}).get("status") == "accepted"


# --- P3: candidates ------------------------------------------------------------------------------------------------


def test_no_purpose_rules_drops_only_the_purpose_block():
    base = rc3_candidates.candidate_template("no_purpose_rules", False)
    canon = rc3_candidates.candidate_template("no_purpose_rules", True)
    assert RC3_PURPOSE_RULES not in base.render() and RC3_PURPOSE_RULES not in canon.render()
    assert BASE.render() == base.render().rstrip() + "\n\n" + RC3_PURPOSE_RULES
    assert CANON.render() == BASE.render() + "\n\n" + rc3_templates.CANON_RULE
    assert canon.render() == base.render() + "\n\n" + rc3_templates.CANON_RULE
    assert (base.id, canon.id) == (
        "rc3_adaptation_script_cand_no_purpose_rules",
        "rc3_adaptation_script_canon_cand_no_purpose_rules",
    )


def test_a_candidate_with_lines_uses_them_instead_of_learned_rules():
    candidate = rc3_candidates.Candidate(name="x1", version="v1", lines=(("R001", "Keep the speech level."),))
    text = rc3_candidates._system(candidate, canon=False)
    assert text == BASE.render() + "\n\n" + rc3_learned_rules.render_block(candidate.lines)
    assert rc3_candidates._system(candidate, canon=True).endswith(rc3_templates.CANON_RULE)


def test_a_candidate_with_an_unknown_variant_or_a_bad_name_is_refused():
    with pytest.raises(ValueError, match="variant"):
        rc3_candidates.Candidate(name="x", version="v1", variant="nope")
    with pytest.raises(ValueError, match="name"):
        rc3_candidates.Candidate(name="Bad Name", version="v1")


def test_each_candidate_template_is_registered():
    from app.prompts.registry import ALL_PROMPT_TEMPLATES

    registered = {t.id for t in ALL_PROMPT_TEMPLATES}
    assert {t.id for t in rc3_candidates.CANDIDATE_PROMPTS.values()} <= registered


# --- P4: the handler ------------------------------------------------------------------------------------------------


class _Projects:
    def __init__(self, project=None, error=None):
        self.project, self.error = project, error

    async def get_project(self, project_id):
        if self.error:
            raise self.error
        return self.project


def _with_project(env, monkeypatch, project=None, error=None, switch=True):  # noqa: F811
    projects = _Projects(project, error)
    monkeypatch.setattr(env.runs, "get_project", projects.get_project, raising=False)
    monkeypatch.setattr(handler.settings, "rc3_candidates_enabled", switch)


@pytest.mark.asyncio
async def test_the_candidate_template_is_used_only_with_the_switch_on_and_the_field_set(env, monkeypatch):  # noqa: F811
    _with_project(env, monkeypatch, {"rc3Candidate": "no_purpose_rules"})
    result = await _run(env, [story_reply(), script_reply()])
    assert result["run_status"] == "ready"
    calls = env.runs.doc["calls"]
    assert [c["promptVersion"] for c in calls] == ["v9", "v3"]
    assert RC3_PURPOSE_RULES not in env.provider.calls[1]["system_instruction"]
    assert env.provider.calls[0]["meta"]["prompt_version"] == "v9"  # 01 runs as deployed
    assert env.runs.doc["candidate"] == {"name": "no_purpose_rules", "version": "v3"}


@pytest.mark.asyncio
async def test_the_field_is_ignored_with_the_switch_off(env, monkeypatch):  # noqa: F811
    _with_project(env, monkeypatch, {"rc3Candidate": "no_purpose_rules"}, switch=False)
    await _run(env, [story_reply(), script_reply()])
    assert [c["promptVersion"] for c in env.runs.doc["calls"]] == ["v9", "v10"]
    assert "candidate" not in env.runs.doc


@pytest.mark.asyncio
async def test_a_project_without_the_field_runs_as_deployed(env, monkeypatch):  # noqa: F811
    _with_project(env, monkeypatch, {"seriesId": None})
    await _run(env, [story_reply(), script_reply()])
    assert [c["promptVersion"] for c in env.runs.doc["calls"]] == ["v9", "v10"]
    assert "candidate" not in env.runs.doc


@pytest.mark.asyncio
async def test_an_unknown_candidate_fails_the_job_before_any_model_call(env, monkeypatch):  # noqa: F811
    _with_project(env, monkeypatch, {"rc3Candidate": "nope"})
    result = await _run(env, [])
    assert result["status"] == "failed" and env.provider.calls == []
    assert env.queue.failures[0][0] == "unknown_candidate"
    assert JobStatus.GENERATING in env.queue.statuses


@pytest.mark.asyncio
async def test_an_unreadable_project_fails_the_job_rather_than_running_the_deployed_text(env, monkeypatch):  # noqa: F811
    _with_project(env, monkeypatch, error=RuntimeError("firestore down"))
    result = await _run(env, [])
    assert result["status"] == "failed" and env.provider.calls == []
    assert env.queue.failures[0][0] == "candidate_unavailable"


# --- P5: the runner ---------------------------------------------------------------------------------------------------


def _case():
    from types import SimpleNamespace

    return SimpleNamespace(paragraph_split="line", glossary_digest="g1")


def _run_doc(candidate=None):
    run = {"source": {"paragraphSplit": "line", "glossaryDigest": "g1"}}
    if candidate:
        run["candidate"] = {"name": candidate, "version": "v1"}
    return run


def test_input_mismatch_refuses_a_run_whose_candidate_differs_from_the_one_asked_for():
    from scripts.rc3_eval.sandbox_client import input_mismatch

    assert input_mismatch(_case(), _run_doc()) == []
    assert input_mismatch(_case(), _run_doc("no_purpose_rules"), "no_purpose_rules") == []
    # asked for a candidate, the deployment ran as deployed (switch off, or the field was not set)
    assert input_mismatch(_case(), _run_doc(), "no_purpose_rules") == [
        "candidate (run None, asked 'no_purpose_rules')"
    ]
    # a plain run after a candidate run, with the field not cleared
    assert input_mismatch(_case(), _run_doc("no_purpose_rules"))[0].startswith("candidate (run 'no_purpose_rules'")


class _Doc:
    def __init__(self, updates):
        self.updates = updates

    async def update(self, fields):
        self.updates.append(fields)


class _Db:
    def __init__(self):
        self.updates = []

    def collection(self, name):
        return self

    def document(self, doc_id):
        return _Doc(self.updates)


def _client():
    from scripts.rc3_eval.sandbox_client import SandboxClient

    client = SandboxClient.__new__(SandboxClient)
    client.db = _Db()
    client.state = {"narin_ep01": {"project_id": "eval-proj"}}
    return client


@pytest.mark.asyncio
async def test_set_candidate_writes_and_clears_the_field_on_eval_projects_only():
    from google.cloud.firestore_v1 import DELETE_FIELD

    client = _client()
    await client.set_candidate("eval-proj", "no_purpose_rules")
    await client.set_candidate("eval-proj", None)
    assert client.db.updates == [{"rc3Candidate": "no_purpose_rules"}, {"rc3Candidate": DELETE_FIELD}]
    with pytest.raises(RuntimeError, match="not created by the eval runner"):
        await client.set_candidate("a-pds-project", "no_purpose_rules")
    assert len(client.db.updates) == 2


@pytest.mark.asyncio
async def test_the_project_is_read_once_for_the_candidate_and_the_series_canon(env, monkeypatch):  # noqa: F811
    reads = []

    async def get_project(project_id):
        reads.append(project_id)
        return {"rc3Candidate": "no_purpose_rules", "seriesId": None}

    monkeypatch.setattr(env.runs, "get_project", get_project, raising=False)
    monkeypatch.setattr(handler.settings, "rc3_candidates_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_series_canon_enabled", True)
    await _run(env, [story_reply(), script_reply()])
    assert len(reads) == 1
    assert env.runs.doc["candidate"] == {"name": "no_purpose_rules", "version": "v3"}
