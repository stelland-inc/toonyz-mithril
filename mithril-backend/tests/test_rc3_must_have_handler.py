"""#1147 R1, R2: the script job picks 02's must-have variant only when the contract that applies has points."""

import json

import pytest

from app.prompts.rc3_candidates import CANDIDATES, candidate_template
from app.prompts.rc3_templates import (
    ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
    adaptation_script_template,
)
from app.workers.handlers import rc3_script_generation as handler
from tests.test_rc3_fidelity import EARLIER, _contract, _run_doc, _this_story
from tests.test_rc3_script_handler import _run, env, script_reply, story_reply  # noqa: F401

POINT = {"momentId": "M1", "sourceRefs": ["P0001"], "description": "꼭 살릴 내용"}
WITH_POINT = _contract([], [POINT], story=_this_story())
LINES_ONLY = _contract([{"lineId": "L1", "text": "도와줘", "sourceRef": "P0001"}], story=_this_story())


async def _job(env, monkeypatch, contract, *, feature=True, canon=False, project=None):  # noqa: F811
    """Runs the job; returns the inputs it was prepared with and 02's editorial contract."""
    seen = []
    prepare = handler.rc3_script_step.prepare

    def spy(inputs):
        seen.append(inputs)
        return prepare(inputs)

    async def get_fidelity_contract(project_id, part_index):
        return contract

    async def get_project(project_id):
        return project

    async def series_canon(*args):
        return [{"id": "NARIN", "name": "나린"}]

    monkeypatch.setattr(handler.rc3_script_step, "prepare", spy)
    env.runs.get_fidelity_contract = get_fidelity_contract
    env.runs.get_run = _run_doc("rev-2")
    env.runs.get_project = get_project
    env.job.part_index = 0
    monkeypatch.setattr(handler.settings, "rc3_fidelity_contract_enabled", feature)
    monkeypatch.setattr(handler.settings, "rc3_candidates_enabled", project is not None)
    monkeypatch.setattr(handler.settings, "rc3_series_canon_enabled", canon)
    monkeypatch.setattr(handler, "_series_canon", series_canon)
    result = await _run(env, [story_reply(), script_reply()])
    assert result["status"] == "completed"
    return seen[0], json.loads(env.provider.calls[1]["prompt"])["editorial_contract"]


@pytest.mark.asyncio
@pytest.mark.parametrize("canon", [False, True])
async def test_a_contract_with_points_gets_the_rule(env, monkeypatch, canon):  # noqa: F811
    inputs, editorial = await _job(env, monkeypatch, WITH_POINT, canon=canon)
    assert inputs.script_template is adaptation_script_template(canon, True)
    assert editorial["must_keep_source_refs"] == [{"source_refs": ["P0001"], "moment": "꼭 살릴 내용"}]


@pytest.mark.asyncio
async def test_01_is_the_same_with_points(env, monkeypatch):  # noqa: F811
    inputs, _ = await _job(env, monkeypatch, WITH_POINT)
    assert inputs.story_template is ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT


@pytest.mark.asyncio
@pytest.mark.parametrize("canon", [False, True])
@pytest.mark.parametrize("contract, feature", [
    (WITH_POINT, False), (None, True), (LINES_ONLY, True), (EARLIER, True),
], ids=["feature-off", "no-contract", "no-points", "skipped-contract"])
async def test_without_points_that_apply_the_template_is_unchanged(env, monkeypatch, contract, feature, canon):  # noqa: F811
    inputs, editorial = await _job(env, monkeypatch, contract, feature=feature, canon=canon)
    assert inputs.script_template is adaptation_script_template(canon, False)
    assert not editorial.get("must_keep_source_refs")


@pytest.mark.asyncio
async def test_a_candidate_keeps_its_own_text(env, monkeypatch):  # noqa: F811
    name = next(iter(CANDIDATES))
    inputs, _ = await _job(env, monkeypatch, WITH_POINT, project={"rc3Candidate": name})
    assert inputs.script_template is candidate_template(name, False)


def test_a_local_eval_run_picks_as_the_handler_does():
    from scripts.rc3_eval import local

    templates = local.Templates()
    for canon in (False, True):
        for points in (False, True):
            assert templates.pick(canon, points)[1] is adaptation_script_template(canon, points)
    name = next(iter(CANDIDATES))
    assert local.Templates(candidate=name).pick(False, True)[1] is candidate_template(name, False)


@pytest.mark.parametrize("feature", [False, True])
def test_a_local_eval_run_uses_the_cases_own_points(monkeypatch, feature):
    from scripts.rc3_eval import local
    from tests.test_rc3_eval_local import CASE, setup

    monkeypatch.setattr(local, "contract_for", lambda case: WITH_POINT)
    case_setup = local.CaseSetup(switches=setup().switches, fidelity_contract=feature)
    inputs, _ = local.inputs_for(CASE, case_setup, local.Templates(), "gemini", "m")
    assert inputs.script_template is adaptation_script_template(False, feature)
