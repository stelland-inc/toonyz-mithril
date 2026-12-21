"""#1122 D5, D6: ``call_stage`` sends the English sibling for an English project (R3, R6, R7)."""

import pytest

from app.prompts.rc3_templates import (
    ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT,
    ACTIVE_RC3_DIRECTION_EDITOR_PROMPT,
    ACTIVE_RC3_DIRECTION_PROMPT,
    ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT,
    ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
    ACTIVE_RC3_STORYBOARD_PROMPT,
    ACTIVE_RC3_VIDEO_REQUEST_PROMPT,
)
from app.prompts.rc3_visual_qa import ACTIVE_RC3_VISUAL_QA_PROMPT
from app.prompts.registry import ENGLISH_TEMPLATES
from app.workers.handlers import rc3_calls
from app.workers.handlers.rc3_calls import CallRecorder, RunStoppedError, call_stage
from tests.test_rc3_calls_booking import JOB, Provider, credits  # noqa: F401  (fixture)

STAGES = [
    ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
    ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT,
    ACTIVE_RC3_DIRECTION_PROMPT,
    ACTIVE_RC3_DIRECTION_EDITOR_PROMPT,
    ACTIVE_RC3_STORYBOARD_PROMPT,
    ACTIVE_RC3_VIDEO_REQUEST_PROMPT,
    ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT,
]


class Projects:
    def __init__(self, doc):
        self.doc, self.reads = doc, 0

    async def get_project(self, project_id):
        self.reads += 1
        if isinstance(self.doc, Exception):
            raise self.doc
        return self.doc


class Sent(Provider):
    def __init__(self):
        super().__init__(reply={"ok": True})
        self.systems = []

    async def generate_structured(self, model, prompt, schema, **kwargs):
        self.systems.append(kwargs["system_instruction"])
        return await super().generate_structured(model, prompt, schema, **kwargs)


@pytest.fixture
def project(monkeypatch, credits):  # noqa: F811
    def set_project(doc):
        projects = Projects(doc)
        monkeypatch.setattr(rc3_calls, "get_rc3_run_service", lambda: projects)
        return projects

    return set_project


def _recorder(job=JOB):
    updates = []

    async def update(fields):
        updates.append(fields)

    recorder = CallRecorder("rc3/p1/x", update, job=job)
    recorder.updates = updates
    return recorder


async def _call(recorder, provider, template):
    return await call_stage(
        recorder, provider=provider, provider_id="anthropic", model="claude-sonnet-5-5", api_key="k",
        template=template, stage="s", schema_name="story", file_name="f.json", payload={}, validator=lambda reply: [],
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("doc", [{}, {"outputLanguage": "ko"}, {"outputLanguage": "fr"}])
@pytest.mark.parametrize("template", STAGES, ids=lambda t: t.id)
async def test_a_korean_project_sends_the_base(project, template, doc):
    project(doc)
    recorder, provider = _recorder(), Sent()
    await _call(recorder, provider, template)
    assert provider.systems == [template.render()]
    assert recorder.calls[0]["promptVersion"] == template.version


@pytest.mark.asyncio
@pytest.mark.parametrize("template", STAGES, ids=lambda t: t.id)
async def test_an_english_project_sends_the_sibling(project, template):
    project({"outputLanguage": "en"})
    recorder, provider = _recorder(), Sent()
    await _call(recorder, provider, template)
    assert provider.systems == [ENGLISH_TEMPLATES[template.id].render()]
    assert recorder.calls[0]["promptVersion"] == f"{template.version}-en"


@pytest.mark.asyncio
async def test_a_recorder_without_a_job_is_korean_and_reads_nothing(project):
    projects = project({"outputLanguage": "en"})
    recorder, provider = _recorder(job=None), Sent()
    await _call(recorder, provider, ACTIVE_RC3_DIRECTION_PROMPT)
    assert provider.systems == [ACTIVE_RC3_DIRECTION_PROMPT.render()] and projects.reads == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("doc", [RuntimeError("firestore down"), None])
async def test_an_unreadable_project_stops_the_stage_before_the_model(project, doc):
    project(doc)
    recorder, provider = _recorder(), Sent()
    with pytest.raises(RunStoppedError, match="output_language_unavailable"):
        await _call(recorder, provider, ACTIVE_RC3_DIRECTION_PROMPT)
    assert provider.systems == [] and recorder.calls == []
    assert recorder.updates == [
        {"status": "failed", "error": {"stage": "s", "message": "output_language_unavailable"}}
    ]


@pytest.mark.asyncio
async def test_the_project_is_read_once_per_recorder(project):
    projects = project({"outputLanguage": "en"})
    recorder, provider = _recorder(), Sent()
    for _ in range(3):
        await _call(recorder, provider, ACTIVE_RC3_DIRECTION_PROMPT)
    assert projects.reads == 1


@pytest.mark.asyncio
async def test_a_template_with_no_sibling_reads_nothing(project):
    projects = project(RuntimeError("must not be read"))
    recorder, provider = _recorder(), Sent()
    await _call(recorder, provider, ACTIVE_RC3_VISUAL_QA_PROMPT)
    assert provider.systems == [ACTIVE_RC3_VISUAL_QA_PROMPT.render()] and projects.reads == 0
