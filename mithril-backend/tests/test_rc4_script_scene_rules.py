"""The three script rules of 2026-12-28 (``rc4_script_scene_rules_enabled``): off, 01, 02 and 07 are asked what they were asked
before; on, each gets its own block once, in Korean and English projects, whatever other block was chosen."""

import hashlib
import json

import pytest

from app.config import Settings
from app.core.rc3_profiles import PROFILES
from app.prompts import rc3_templates as t
from app.prompts.rc3_english import english
from app.prompts.rc3_language import ADAPTATION, SEMANTIC_REVIEW, STORY, language_lines_en
from app.prompts.rc3_script_narrative import RC3_SCRIPT_NARRATIVE_RULES, narrative_script_template
from app.prompts.rc3_source_facts import RC3_SOURCE_FACTS_RULES, with_source_facts
from app.prompts.rc4_script_scene_rules import SCENE_RULES, VERSION, with_scene_rules
from app.workers.handlers import rc3_script_generation as script_handler
from tests import test_rc3_script_handler as script
from tests import test_rc3_semantic_review_handler as review
from tests import test_rc4_narrative_step2 as narrative

env = script.env
review_env = review.env
plan_env = narrative.env
SWITCH = "rc4_script_scene_rules_enabled"


def _systems(env):
    return [env.uploads[c["s3Key"]]["request"]["system"] for c in env.runs.doc["calls"]]


def test_the_switch_is_off_and_in_no_profile():
    assert Settings.model_fields[SWITCH].default is False
    assert not [name for name, profile in PROFILES.items() if SWITCH in profile]


@pytest.mark.parametrize(("template", "stage"), [
    (t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT, STORY),
    (t.ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT, STORY),
    *((t.adaptation_script_template(canon, must), ADAPTATION) for canon in (False, True) for must in (False, True)),
    (narrative_script_template(t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT), ADAPTATION),
    (t.ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT, SEMANTIC_REVIEW),
])
def test_the_block_is_added_last_and_the_template_itself_is_not_touched(template, stage):
    before, digest = template.render(), template.content_hash
    ruled = with_scene_rules(template, stage)
    assert ruled.render() == before + "\n\n" + SCENE_RULES[stage]
    assert (template.render(), template.content_hash) == (before, digest)
    assert ruled.content_hash != digest and ruled.version == f"{template.version}.scene-v1"


def test_an_english_project_gets_the_rules_and_the_english_block_last():
    text = english(with_source_facts(with_scene_rules(t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT, ADAPTATION))).render()
    assert text.count(SCENE_RULES[ADAPTATION]) == 1
    assert text.endswith(language_lines_en(ADAPTATION))


def test_a_changed_rule_gets_a_new_version():
    """The rules are in no lock file: whoever changes a word here changes ``VERSION`` with it."""
    digest = hashlib.sha256(json.dumps(SCENE_RULES, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    assert (VERSION, digest) == ("scene-v1", "cafbaaa749ab4e5a")


def test_the_rules_name_no_story_and_leave_a_trailer_its_open_ending():
    everything = "\n".join(SCENE_RULES.values())
    assert not [w for w in ("결혼", "청혼", "약속", "침대", "원룸", "소년", "어린") if w in everything]
    assert all("trailer" in SCENE_RULES[stage] for stage in (ADAPTATION, SEMANTIC_REVIEW))


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_01_and_02_are_asked_with_the_rules_only_with_the_switch(env, monkeypatch, on):
    if on:
        monkeypatch.setattr(script_handler.settings, SWITCH, True)
    result = await script._run(env, [script.story_reply(), script.script_reply()])

    assert result["run_status"] == "ready"
    bases = [t.ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT, t.ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT]
    tail = ["\n\n" + SCENE_RULES[STORY], "\n\n" + SCENE_RULES[ADAPTATION]] if on else ["", ""]
    assert _systems(env) == [base.render() + end for base, end in zip(bases, tail, strict=True)]
    assert [c["promptVersion"] for c in env.runs.doc["calls"]] == [b.version + (".scene-v1" if on else "") for b in bases]


@pytest.mark.asyncio
async def test_the_rules_come_with_the_plan_and_the_facts_in_an_english_project(plan_env, monkeypatch):
    """The plan's 02 variant is chosen by the unchanged template's ID, so the rules must be added after it."""
    async def english_project(_recorder):
        return "en"

    async def facts(_project_id):
        return [{"episode": 1, "subject": "A", "field": "identity", "text": {"en": "a"}}], None

    monkeypatch.setattr(script_handler.settings, SWITCH, True)
    monkeypatch.setattr(script.rc3_calls, "output_language", english_project)
    monkeypatch.setattr(script_handler.source_analyzer, "for_script", facts)
    state = plan_env(narrative.STORIES[0])
    story, reply = narrative._replies(state.doc, tags=True)
    await narrative._run(state, [story, state.doc["plan"], reply], True, monkeypatch)

    assert state.runs.doc["narrativePlan"]["sentToScript"] is True
    first, _, second = (c["system_instruction"] for c in state.provider.calls)
    assert [first.count(x) for x in (SCENE_RULES[STORY], RC3_SOURCE_FACTS_RULES)] == [1, 1]
    assert [second.count(x) for x in (SCENE_RULES[ADAPTATION], RC3_SOURCE_FACTS_RULES, RC3_SCRIPT_NARRATIVE_RULES)] == [1, 1, 1]
    assert first.endswith(language_lines_en(STORY)) and second.endswith(language_lines_en(ADAPTATION))
    assert state.runs.doc["calls"][2]["promptVersion"] == "v11.narrative-v2.scene-v1.facts-v1-en"


@pytest.mark.asyncio
async def test_the_rules_come_with_the_series_canon_and_the_must_have_points(env, monkeypatch):
    async def canon(*_args):
        return [{"id": "P1", "name": "나린"}]

    monkeypatch.setattr(script_handler.settings, SWITCH, True)
    monkeypatch.setattr(script_handler.settings, "rc3_series_canon_enabled", True)
    monkeypatch.setattr(script_handler, "_series_canon", canon)
    monkeypatch.setattr(script_handler.rc3_fidelity, "has_must_have_points", lambda _contract: True)
    await script._run(env, [script.story_reply(), script.script_reply()])
    assert _systems(env) == [
        with_scene_rules(t.ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT, STORY).render(),
        with_scene_rules(t.adaptation_script_template(True, True), ADAPTATION).render(),
    ]


@pytest.mark.asyncio
async def test_the_data_sent_is_the_same_on_and_off(env, monkeypatch):
    await script._run(env, [script.story_reply(), script.script_reply()])
    off = [json.loads(c["prompt"]) for c in env.provider.calls]
    env.provider.calls.clear()
    monkeypatch.setattr(script_handler.settings, SWITCH, True)
    await script._run(env, [script.story_reply(), script.script_reply()])
    assert [json.loads(c["prompt"]) for c in env.provider.calls] == off


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["ko", "en"])
@pytest.mark.parametrize("on", [False, True])
async def test_the_review_checks_the_rules_only_with_the_switch(review_env, monkeypatch, on, language):
    async def output_language(_recorder):
        return language

    monkeypatch.setattr(review.rc3_calls, "output_language", output_language)
    review_env.set(SWITCH, on)
    _, doc = await review._run(review_env)
    base = t.ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT
    expected = with_scene_rules(base, SEMANTIC_REVIEW) if on else base
    expected = english(expected) if language == "en" else expected
    assert doc["status"] == "done" and doc["promptVersion"] == expected.version
    sent = review_env.provider.calls[0]["system_instruction"]
    assert sent == expected.render() and sent.count(SCENE_RULES[SEMANTIC_REVIEW]) == int(on)
