"""#1078 F6: the RC3 script step's functions, driven with a fake ``ask`` and no settings, services or workers."""

import asyncio
import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_script
from app.core import rc3_script_step as step
from app.core.rc3_switches import ScriptSwitches
from app.prompts.rc3_templates import (
    ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT,
    ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
)

FIXTURE = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "rc3_replay" / "narin_ep01" / "fixture.json").read_text(
        encoding="utf-8"
    )
)
STORY, SCRIPT = "rc3_story_understanding", "rc3_adaptation_script"
ISSUE = {"code": "C", "path": "p", "message": "m", "repair_owner": "o"}


def inputs(**over):
    base = dict(
        text=FIXTURE["text"],
        s3_key="rc3/p/text.txt",
        brief=copy.deepcopy(FIXTURE["job"]["rc3_brief"]),
        glossary=FIXTURE["glossary_doc"]["glossary"],
        fidelity_contract=None,
        fidelity_skipped=None,
        canon=[],
        previous_state=None,
        place=None,
        story_template=ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
        script_template=ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT,
        provider_id="gemini",
        model="m",
        switches=ScriptSwitches(),
    )
    base.update(over)
    return step.ScriptInputs(**base)


class FakeAsk:
    def __init__(self, story=None, script=None):
        self.replies = {
            STORY: copy.deepcopy(story or FIXTURE["replies"][STORY]["response"]),
            SCRIPT: copy.deepcopy(script or FIXTURE["replies"][SCRIPT]["response"]),
        }
        self.calls = []

    async def __call__(self, template, stage, schema_name, file_name, payload):
        self.calls.append((template, stage, schema_name, file_name, payload))
        return self.replies[stage]


def run(coro):
    return asyncio.run(coro)


def test_prepare_fields_are_the_source_fields_in_order():
    prepared = step.prepare(inputs())
    assert list(prepared.fields) == [
        "source.s3Key", "source.paragraphCount", "source.paragraphSplit", "source.glossaryDigest", "sourceItemRefs"
    ]
    assert prepared.fields["source.paragraphSplit"] == rc3_script.PARAGRAPH_SPLIT_BLANK
    assert prepared.fields["source.paragraphCount"] == len(prepared.paragraphs)
    assert prepared.brief_fields == {}


def test_prepare_line_split_follows_the_switch():
    prepared = step.prepare(inputs(switches=ScriptSwitches(line_paragraphs=True)))
    assert prepared.split_mode == rc3_script.PARAGRAPH_SPLIT_LINE


def test_prepare_overrides_a_voiceover_the_switch_does_not_allow():
    brief = {**FIXTURE["job"]["rc3_brief"], "allow_voiceover": True}
    off = step.prepare(inputs(brief=brief, switches=ScriptSwitches(voiceover=False)))
    assert off.brief["allow_voiceover"] is False
    assert off.brief_fields["briefOverrides"] == {"allow_voiceover": {"asked": True, "used": False}}
    on = step.prepare(inputs(brief=brief, switches=ScriptSwitches(voiceover=True)))
    assert on.brief["allow_voiceover"] is True and on.brief_fields == {}


def test_understand_sends_the_brief_bundle_state_and_canon():
    canon = [{"id": "M1"}]
    i = inputs(canon=canon, previous_state={"summary": "x"})
    ask = FakeAsk()
    understood = run(step.understand(i, step.prepare(i), ask))
    (_, stage, schema, file_name, payload), = ask.calls
    assert (stage, schema, file_name) == step.STORY_STAGE
    assert set(payload) == {"brief", "source_bundle", "previous_state", "series_canon"}
    assert payload["previous_state"] == {"summary": "x"}
    assert list(understood.fields) == ["storyPack", "storyIssues"] and not understood.blocked


def test_understand_blocked_stops_with_the_issues():
    i = inputs()
    ask = FakeAsk(story={"status": "blocked", "payload": None, "issues": [ISSUE]})
    understood = run(step.understand(i, step.prepare(i), ask))
    assert understood.blocked and understood.fields == {"status": "blocked", "storyIssues": [ISSUE]}
    assert understood.story_pack is None


def test_adapt_ready_has_the_ready_fields_and_calls_on_checking_once_after_02():
    i = inputs()
    prepared = step.prepare(i)
    ask = FakeAsk()
    understood = run(step.understand(i, prepared, ask))
    seen = []

    async def on_checking():
        seen.append(len(ask.calls))

    adapted = run(step.adapt(i, prepared, understood, ask, on_checking))
    assert seen == [2]
    assert not adapted.blocked and adapted.fields["status"] == "ready"
    assert adapted.script_digest == adapted.fields["views"]["scriptDigest"]
    assert adapted.check_errors == adapted.fields["checkErrors"]
    assert "sourceChecks" not in adapted.fields  # source checks off


def test_adapt_blocked_writes_script_issues_and_no_checking_mark():
    i = inputs()
    prepared = step.prepare(i)
    ask = FakeAsk(script={"status": "blocked", "payload": None, "issues": [ISSUE]})
    understood = run(step.understand(i, prepared, ask))
    marks = []

    async def on_checking():
        marks.append(1)

    adapted = run(step.adapt(i, prepared, understood, ask, on_checking))
    assert adapted.blocked and adapted.fields == {"status": "blocked", "scriptIssues": [ISSUE]}
    assert marks == []


def test_adapt_source_checks_follow_the_switches():
    i = inputs(switches=ScriptSwitches(source_checks=True, adaptation_rules=True))
    prepared = step.prepare(i)
    ask = FakeAsk()
    understood = run(step.understand(i, prepared, ask))
    adapted = run(step.adapt(i, prepared, understood, ask))
    assert "sourceChecks" in adapted.fields


def test_the_module_imports_without_settings_services_or_workers():
    code = (
        "import sys\n"
        "for name in ('app.services', 'app.workers'):\n"
        "    sys.modules[name] = None\n"
        "import app.config\n"
        "def boom(*a, **k):\n"
        "    raise AssertionError('get_settings called')\n"
        "app.config.get_settings = boom\n"
        "import app.core.rc3_script_step as m\n"
        "assert not [n for n in sys.modules if n.startswith(('app.services.', 'app.workers.'))]\n"
        "print('ok')\n"
    )
    root = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True)
    assert done.returncode == 0 and "ok" in done.stdout, done.stderr[-2000:]


def test_a_whole_run_reads_no_settings(monkeypatch):
    import app.config

    def boom(*a, **k):
        raise AssertionError("get_settings called")

    monkeypatch.setattr(app.config, "get_settings", boom)
    switches = ScriptSwitches(voiceover=True, duration_planner=True, source_checks=True, adaptation_rules=True)
    i = inputs(switches=switches, brief={**FIXTURE["job"]["rc3_brief"], "allow_voiceover": False})
    prepared = step.prepare(i)
    ask = FakeAsk()
    understood = run(step.understand(i, prepared, ask))
    assert run(step.adapt(i, prepared, understood, ask)).fields["status"] == "ready"


@pytest.mark.asyncio
async def test_ask_stage_reports_a_raising_validator_as_the_call_error():
    """A validator that raises must not escape ask_stage: call_stage still has to book the billed call."""
    from types import SimpleNamespace

    from app.workers.handlers.rc3_calls import ask_stage

    usage = SimpleNamespace(input_tokens=1, output_tokens=2, thinking_tokens=0, total_tokens=3)

    class Provider:
        async def generate_structured(self, *a, **k):
            return {"x": 1}, usage

    def boom(_reply):
        raise RuntimeError("bad validator")

    result = await ask_stage(
        provider=Provider(),
        provider_id="gemini",
        model="m",
        api_key="k",
        template=SimpleNamespace(render=lambda: "sys", version="v1"),
        stage="s",
        schema_name="story",
        payload={},
        schema={"type": "object"},
        validator=boom,
    )
    assert result.usage is not None
    assert result.error and "bad validator" in result.error
