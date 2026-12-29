"""Stream B: the narrative plan in RC3 Step 2 (``rc4_narrative_plan_enabled``), through the real script handler.

Off: no new call, no new run field, and 02 is sent exactly the base template and payload (the switch matrix's golden
02 request, built on the base, holds byte for byte as well). On: 01, then the narrative analysis, then 02 with the plan
block and the plan; the plan is stored and the script is checked against it. A failed analysis sends 02 exactly as off.
"""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from app.core import rc3_fidelity, rc3_script, rc3_script_step
from app.core.model_routing import Route
from app.core.rc3_switches import ScriptSwitches
from app.models.job import JobStatus, JobType
from app.prompts.rc3_candidates import CANDIDATES, candidate_template
from app.prompts.rc3_must_have import MUST_HAVE_RULE
from app.prompts.rc3_script_narrative import (
    NARRATIVE_SCRIPT_TEMPLATES,
    RC3_SCRIPT_NARRATIVE_RULES,
    narrative_script_template,
)
from app.prompts.rc3_templates import (
    ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT,
    adaptation_script_template,
)
from app.prompts.registry import ENGLISH_TEMPLATES
from app.providers.llm.base import Usage
from app.services.rc4_narrative import analysis, store
from app.services.rc4_narrative.schema import NarrativePlan
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_script_generation as handler
from tests.rc4_narrative_support import STORIES, drop_beat, load, script_from_plan

BASE_PAYLOAD_KEYS = ["brief", "StoryPack", "editorial_contract", "source", "timing_feedback"]


# --- the 02 templates --------------------------------------------------------------------------------------------------


# Every 02 template the handler can pick outside a sandbox candidate, by (canon, must-have points).
SCRIPT_TEMPLATES = [adaptation_script_template(canon, points) for points in (False, True) for canon in (False, True)]


def test_the_plan_templates_are_the_base_plus_the_block_last():
    for base in SCRIPT_TEMPLATES:
        plan_template = narrative_script_template(base)
        assert plan_template.id == f"{base.id}_narrative" and plan_template.version.startswith(base.version)
        assert plan_template.render() == base.render() + "\n\n" + RC3_SCRIPT_NARRATIVE_RULES
        english = ENGLISH_TEMPLATES[plan_template.id].render()
        assert RC3_SCRIPT_NARRATIVE_RULES in english and english.rstrip().endswith("번역하거나 바꾸지 않는다.")
    assert narrative_script_template(SimpleNamespace(id="rc3_adaptation_script_cand_x")) is None
    assert set(NARRATIVE_SCRIPT_TEMPLATES) == {t.id for t in SCRIPT_TEMPLATES} and len(SCRIPT_TEMPLATES) == 4


def test_the_block_gives_the_must_have_points_priority_over_the_plan():
    """The block says "no scene outside the plan" and "a trade-off alone is no review"; ``MUST_HAVE_RULE`` says a point
    is never dropped silently. The block's last line settles it for the points. It asks for no issue: a "ready" reply with one
    is refused by the schema, and the paid script was lost (review 2026-12-28)."""
    last = RC3_SCRIPT_NARRATIVE_RULES.split("\n")[-1]
    assert "must_keep_source_refs는 narrative_plan보다 우선한다" in last and "그대로 남긴다" in last and "issues에도 적지 않는다" in last
    for canon in (False, True):
        text = narrative_script_template(adaptation_script_template(canon, True)).render()
        assert text.index(MUST_HAVE_RULE) < text.index(RC3_SCRIPT_NARRATIVE_RULES) and text.endswith(last)


def test_the_block_names_allocation_climax_resolution_carriers_and_knowledge():
    for words in ("narrative_plan.parts", "brief.target_duration_sec", "climax", "resolution", "function_carried_by",
                  "knowledge_changes", "B001"):
        assert words in RC3_SCRIPT_NARRATIVE_RULES


# --- the step (pure): what 02 is sent -----------------------------------------------------------------------------------


def _inputs(doc, plan=None, template=ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT):
    text = "\n\n".join(p["text"] for p in doc["story"]["paragraphs"])
    return rc3_script_step.ScriptInputs(
        text=text, s3_key="k", brief=doc["brief"], glossary=[], fidelity_contract=None, fidelity_skipped=None,
        canon=[], previous_state=None, place=None, story_template=None, script_template=template, provider_id="gemini",
        model="m", switches=ScriptSwitches(), **({"narrative_plan": plan} if plan is not None else {}),
    )


async def _adapt(doc, inputs, *, tags=False):
    sent = []
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"], tags=tags)

    async def ask(template, stage, schema_name, file_name, payload, **override):
        sent.append({"template": template, "payload": copy.deepcopy(payload), "override": override})
        reply = {"status": "ready", "payload": copy.deepcopy(script), "issues": []}
        if "validator" in override:
            assert override["validator"](reply) == []
        return reply

    prepared = rc3_script_step.prepare(inputs)
    understood = rc3_script_step.Understood(blocked=False, fields={}, story_pack=doc["story"]["story_pack"])
    adapted = await rc3_script_step.adapt(inputs, prepared, understood, ask)
    return sent[0], adapted


@pytest.mark.asyncio
@pytest.mark.parametrize("name", STORIES)
async def test_off_the_02_request_is_the_base_request(name):
    doc = load(name)
    sent, adapted = await _adapt(doc, _inputs(doc))
    assert sent["template"] is ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT
    assert sent["override"] == {}, "02 is asked exactly as before: the package schema, no extra argument"
    assert list(sent["payload"]) == BASE_PAYLOAD_KEYS
    assert sent["payload"]["editorial_contract"]["required_events"] == []
    assert "narrativeCheck" not in adapted.fields
    # The default is the switch-off value.
    assert rc3_script_step.ScriptInputs.__dataclass_fields__["narrative_plan"].default is None


@pytest.mark.asyncio
@pytest.mark.parametrize("name", STORIES)
async def test_on_the_02_request_carries_the_plan(name):
    doc = load(name)
    plan = NarrativePlan.model_validate(doc["plan"])
    template = narrative_script_template(ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT)
    sent, adapted = await _adapt(doc, _inputs(doc, plan, template))
    off, _ = await _adapt(doc, _inputs(doc))
    payload = sent["payload"]
    assert list(payload) == [*BASE_PAYLOAD_KEYS, "narrative_plan"]
    view = payload["narrative_plan"]
    assert sum(p["seconds"] for p in view["parts"]) == doc["brief"]["target_duration_sec"]
    assert view["climax"]["beat_id"] == plan.climax.beat_id
    assert any(b["part"] == "resolution" for b in view["on_screen"])
    system = sent["template"].render()
    assert system.endswith(RC3_SCRIPT_NARRATIVE_RULES)
    assert "결말(narrative_plan.resolution_beat_ids의 비트)은 반드시 실제 beats로 존재해야 한다" in system
    assert view["resolution_beat_ids"] == [b for b in plan.structure.resolution if b in {x["beat_id"] for x in view["on_screen"]}]
    # Everything the base sends is still sent, the same; only required_events gains the critical beats' events.
    for key in ("brief", "StoryPack", "source", "timing_feedback"):
        assert payload[key] == off["payload"][key]
    contract, base_contract = payload["editorial_contract"], off["payload"]["editorial_contract"]
    assert {k: v for k, v in contract.items() if k != "required_events"} == {
        k: v for k, v in base_contract.items() if k != "required_events"}
    assert contract["required_events"] and set(contract["required_events"]) <= set(base_contract["event_ids"])
    check = adapted.fields["narrativeCheck"]
    assert check["warnings"] == [] and check["scriptDigest"] == adapted.script_digest
    assert set(check["beatSources"].values()) == {"matched"}, "02 tagged nothing: every beat is matched by its refs"
    tag_schema = sent["override"]["schema"]
    scene = tag_schema["$defs"]["payload"]["properties"]["scenes"]["items"]
    assert "narrative_beat_ids" in scene["properties"] and "narrative_beat_ids" not in scene["required"]


@pytest.mark.asyncio
@pytest.mark.parametrize("name", STORIES)
async def test_on_the_scene_tags_map_the_beats_and_leave_the_script(name):
    doc = load(name)
    plan = NarrativePlan.model_validate(doc["plan"])
    template = narrative_script_template(ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT)
    _, tagged = await _adapt(doc, _inputs(doc, plan, template), tags=True)
    _, untagged = await _adapt(doc, _inputs(doc, plan, template))
    check = tagged.fields["narrativeCheck"]
    assert check["warnings"] == []
    on_screen = {b for part in doc["plan"]["adaptation"]["allocation"] for b in part["beat_ids"]}
    assert {b for b, how in check["beatSources"].items() if how == "tagged"} == on_screen
    assert check["beatScenes"][plan.climax.beat_id]
    # The tags are taken off: the stored script (and its digest) is the untagged one.
    assert tagged.script_digest == untagged.script_digest
    assert "narrative_beat_ids" not in json.dumps(tagged.fields, ensure_ascii=False).replace('"beatSources"', "")


# --- the handler ---------------------------------------------------------------------------------------------------------


class FakeProvider:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def generate_structured(self, model, prompt, response_schema, **kwargs):
        self.calls.append({"model": model, "prompt": prompt, "schema": response_schema, **kwargs})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return copy.deepcopy(reply), Usage(100, 200, 300)


class FakeQueue:
    def __init__(self, job):
        self.job = job
        self.statuses = []
        self.failures = []

    async def get_job(self, job_id):
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        self.statuses.append(status)

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((code, message))


class PlanDoc:
    def __init__(self):
        self.data = None

    async def delete(self):
        self.data = None

    async def set(self, data):
        self.data = copy.deepcopy(data)

    async def get(self):
        return SimpleNamespace(exists=self.data is not None, to_dict=lambda: copy.deepcopy(self.data))


class FakeRuns:
    def __init__(self):
        self.doc = {}
        self.writes = []
        self.plan_doc = PlanDoc()

    async def update_run(self, project_id, run_id, fields):
        self.writes.append(fields)
        for key, value in fields.items():
            if "." in key:
                outer, inner = key.split(".", 1)
                self.doc.setdefault(outer, {})[inner] = value
            else:
                self.doc[key] = value

    async def get_run(self, project_id, run_id):
        return self.doc

    def run_ref(self, project_id, run_id):
        plan_doc = self.plan_doc
        return SimpleNamespace(collection=lambda name: SimpleNamespace(document=lambda doc_id: plan_doc))


@pytest.fixture
def env(monkeypatch):
    def setup(name):
        doc = load(name)
        job = SimpleNamespace(
            id="job-1", project_id="proj-1", user_id="user-1", type=JobType.RC3_SCRIPT, status=JobStatus.PENDING,
            part_index=None,
            rc3_text_s3_key="rc3/proj-1/job-1/source.txt", rc3_brief=doc["brief"], llm_provider=None,
            cancellation_requested=False,
        )
        state = SimpleNamespace(doc=doc, job=job, queue=FakeQueue(job), runs=FakeRuns(), uploads={}, rows=[],
                                provider=None)

        async def fake_upload(key, payload, **_):
            state.uploads[key] = payload

        async def fake_download(key, **_):
            return "\n\n".join(p["text"] for p in doc["story"]["paragraphs"])

        async def fake_glossary_doc(project_id, prefix):
            return {"glossary": []}

        class Credits:
            async def record_credit(self, **kwargs):
                state.rows.append(kwargs)

        monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: Credits())
        monkeypatch.setattr(rc3_calls, "upload_json_object", fake_upload)
        monkeypatch.setattr(handler, "get_job_queue_service", lambda: state.queue)
        monkeypatch.setattr(handler, "get_rc3_run_service", lambda: state.runs)
        monkeypatch.setattr(store, "_runs", lambda: state.runs)
        monkeypatch.setattr(handler, "download_text_object", fake_download)
        monkeypatch.setattr(handler, "load_id_converter_doc", fake_glossary_doc)
        monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
        monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: state.provider)
        monkeypatch.setattr("app.providers.llm.get_llm_provider", lambda provider_id: state.provider)
        monkeypatch.setattr(analysis, "resolve_route",
                            lambda s: Route(analysis.TASK, "gemini", "gemini-narrative-test", None, None))
        monkeypatch.setattr(handler.settings, "story_adaptation_llm_provider", "gemini")
        monkeypatch.setattr(handler.settings, "story_adaptation_llm_model", "gemini-test-pro")
        monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
        return state

    return setup


def _replies(doc, *, tags=False):
    story = {"status": "ready", "payload": doc["story"]["story_pack"], "issues": []}
    script = {"status": "ready", "payload": script_from_plan(doc["plan"], doc["story"]["story_pack"], tags=tags),
              "issues": []}
    return story, script


async def _run(state, replies, switch, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc4_narrative_plan_enabled", switch)
    state.provider = FakeProvider(replies)
    return await handler.process_rc3_script("job-1")


def _no_tags_outside_the_calls(state):
    """The stored script (run doc ``script``, ``views``, ...) has the package's shape; only the 02 call record keeps
    the reply as it came."""
    doc = {k: v for k, v in state.runs.doc.items() if k != "calls"}
    assert doc["script"]["scenes"] and "narrative_beat_ids" not in json.dumps(doc, ensure_ascii=False)
    assert "narrative_beat_ids" in json.dumps(state.uploads["rc3/proj-1/job-1/02_adaptation_script.json"])


@pytest.mark.asyncio
async def test_off_runs_01_and_02_only_and_writes_nothing_new(env, monkeypatch):
    state = env("action_bridge_60s")
    story, script = _replies(state.doc)
    result = await _run(state, [story, script], False, monkeypatch)
    assert result.get("run_status") == "ready", (result, state.runs.doc.get("error"))
    assert len(state.provider.calls) == 2 and len(state.rows) == 2
    assert "narrativePlan" not in state.runs.doc and "narrativeCheck" not in state.runs.doc
    assert state.runs.plan_doc.data is None
    second = state.provider.calls[1]
    assert second["system_instruction"] == ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT.render()
    assert list(json.loads(second["prompt"])) == BASE_PAYLOAD_KEYS
    assert second["schema"] == rc3_script.gemini_schema("adaptation"), "the package schema, unchanged"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", STORIES)
async def test_on_the_plan_is_made_stored_sent_and_checked(env, monkeypatch, name):
    state = env(name)
    story, script = _replies(state.doc, tags=True)
    result = await _run(state, [story, state.doc["plan"], script], True, monkeypatch)
    assert result["run_status"] == "ready" and state.queue.failures == []
    assert "narrative_beat_ids" in json.dumps(state.provider.calls[2]["schema"])
    _no_tags_outside_the_calls(state)
    calls = state.provider.calls
    assert len(calls) == 3 and len(state.rows) == 3, "the analysis is booked like the other calls"
    assert calls[1]["model"] == "gemini-narrative-test"
    assert calls[1]["system_instruction"].startswith("You are the story editor of Mithril")
    assert [c["stage"] for c in state.runs.doc["calls"]] == [
        "rc3_story_understanding", "rc4_narrative_analysis", "rc3_adaptation_script"]
    assert calls[2]["system_instruction"].endswith(RC3_SCRIPT_NARRATIVE_RULES)
    sent = json.loads(calls[2]["prompt"])
    assert sent["narrative_plan"]["climax"]["beat_id"] == state.doc["plan"]["climax"]["beat_id"]
    record = state.runs.doc["narrativePlan"]
    assert record["status"] == "ready" and record["sentToScript"] is True
    assert record["targetDurationSec"] == state.doc["brief"]["target_duration_sec"]
    assert await store.load_narrative_plan("proj-1", "job-1") == NarrativePlan.model_validate(state.doc["plan"])
    check = state.runs.doc["narrativeCheck"]
    assert check["warnings"] == [] and check["scriptDigest"] == state.runs.doc["views"]["scriptDigest"]
    assert "tagged" in check["beatSources"].values()
    assert await store.load_beat_scenes("proj-1", "job-1") == check["beatScenes"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["provider", "still_invalid"])
async def test_a_failed_analysis_sends_02_exactly_as_off(env, monkeypatch, failure):
    off = env("romance_umbrellas_90s")
    story, script = _replies(off.doc)
    await _run(off, [story, script], False, monkeypatch)
    off_request = off.provider.calls[1]

    state = env("romance_umbrellas_90s")
    if failure == "provider":
        middle = [RuntimeError("provider down")]
    else:
        bad = drop_beat(state.doc["plan"], state.doc["plan"]["climax"]["beat_id"], None)
        middle = [bad, bad]
    result = await _run(state, [story, *middle, script], True, monkeypatch)
    assert result["run_status"] == "ready" and state.runs.doc["status"] == "ready"
    on_request = state.provider.calls[-1]
    assert on_request["system_instruction"] == off_request["system_instruction"]
    assert on_request["prompt"] == off_request["prompt"], "02's request is byte-identical to the switch-off one"
    assert on_request["schema"] == off_request["schema"]
    record = state.runs.doc["narrativePlan"]
    assert record["status"] == "fallback"
    assert record["reason"] == ("call_failed" if failure == "provider" else "still_invalid")
    assert "narrativeCheck" not in state.runs.doc and state.runs.plan_doc.data is None
    assert await store.load_narrative_plan("proj-1", "job-1") is None


@pytest.mark.asyncio
async def test_a_repaired_plan_is_used(env, monkeypatch):
    state = env("nonlinear_letter_coat_60s")
    story, script = _replies(state.doc)
    bad = copy.deepcopy(state.doc["plan"])
    climax = next(b for b in bad["beats"] if b["beat_id"] == bad["climax"]["beat_id"])
    climax["narrative_role"] = "turning_point"  # (a wrong total alone is now set right without a repair)
    result = await _run(state, [story, bad, state.doc["plan"], script], True, monkeypatch)
    assert result["run_status"] == "ready"
    record = state.runs.doc["narrativePlan"]
    assert record["status"] == "repaired" and record["calls"] == 2 and record["repairedProblems"]
    assert [c["stage"] for c in state.runs.doc["calls"]][1:3] == ["rc4_narrative_analysis", "rc4_narrative_repair"]
    assert len(state.rows) == 4


@pytest.mark.asyncio
async def test_a_trailer_gets_no_plan_and_no_call(env, monkeypatch):
    state = env("short_paper_crane_30s")
    state.job.rc3_brief = {**state.doc["brief"], "purpose": "trailer"}
    story, script = _replies(state.doc)
    await _run(state, [story, script], True, monkeypatch)
    assert len(state.provider.calls) == 2
    assert state.runs.doc["narrativePlan"]["status"] == "skipped" and state.runs.doc["narrativePlan"]["reason"] == "trailer"


# --- round 2: the handler ------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_cancelled_job_pays_for_no_analysis(env, monkeypatch):
    state = env("action_bridge_60s")
    state.job.cancellation_requested = True
    story, script = _replies(state.doc)
    result = await _run(state, [story, state.doc["plan"], script], True, monkeypatch)
    assert result["status"] == "cancelled"
    assert len(state.provider.calls) == 1 and len(state.rows) == 1, "only 01 ran"
    assert "narrativePlan" not in state.runs.doc and state.runs.plan_doc.data is None


@pytest.mark.asyncio
async def test_the_analysis_is_sent_the_locked_lines_and_must_keep_moments(env, monkeypatch):
    from app.core import rc3_fidelity

    fidelity = {"locked_dialogue": [{"text": "Hold the rope.", "speaker": "x", "source_ref": "P0002"}],
                "must_keep_source_refs": [{"source_refs": ["P0003"], "moment": "The crossing."}]}
    seen = []

    def editorial_inputs(contract):
        seen.append(contract)
        return fidelity

    monkeypatch.setattr(rc3_fidelity, "editorial_inputs", editorial_inputs)
    state = env("action_bridge_60s")
    story, script = _replies(state.doc)
    await _run(state, [story, state.doc["plan"], script], True, monkeypatch)
    sent = json.loads(state.provider.calls[1]["prompt"])
    assert sent["fidelity"] == fidelity and seen and all(c is None for c in seen)
    assert sent["limits"] == {"max_beats": 40}


@pytest.mark.asyncio
async def test_without_a_contract_the_analysis_gets_no_fidelity_field(env, monkeypatch):
    state = env("action_bridge_60s")
    story, script = _replies(state.doc)
    await _run(state, [story, state.doc["plan"], script], True, monkeypatch)
    assert "fidelity" not in json.loads(state.provider.calls[1]["prompt"])


@pytest.mark.asyncio
async def test_a_long_source_asks_for_up_to_60_beats(env, monkeypatch):
    state = env("long_road_mapmaker_120s")
    story, script = _replies(state.doc)
    result = await _run(state, [story, state.doc["plan"], script], True, monkeypatch)
    assert result["run_status"] == "ready"
    assert json.loads(state.provider.calls[1]["prompt"])["limits"] == {"max_beats": 60}


@pytest.mark.asyncio
async def test_a_candidate_run_pays_for_no_plan(env, monkeypatch):
    """A sandbox candidate's 02 text has no plan variant, so its plan could not be sent: no analysis is made."""
    state = env("action_bridge_60s")
    story, script = _replies(state.doc)
    await _run(state, [story, state.doc["plan"], script], True, monkeypatch)
    assert state.runs.plan_doc.data is not None  # an earlier attempt of the job, before it named a candidate
    state.runs.doc, state.rows = {}, []
    name = next(iter(CANDIDATES))

    async def get_project(project_id):
        return {"rc3Candidate": name}

    state.runs.get_project = get_project
    monkeypatch.setattr(handler.settings, "rc3_candidates_enabled", True)
    result = await _run(state, [story, script], True, monkeypatch)
    assert result["run_status"] == "ready"
    assert len(state.provider.calls) == 2 and len(state.rows) == 2, "01 and 02 only"
    record = state.runs.doc["narrativePlan"]
    assert record == {"status": "skipped", "reason": "no_script_variant", "problems": [], "calls": 0, "model": {}}
    assert state.runs.plan_doc.data is None, "the earlier plan is not this run's script's plan"
    assert await store.load_narrative_plan("proj-1", "job-1") is None
    assert "narrativeCheck" not in state.runs.doc
    second = state.provider.calls[1]
    assert second["system_instruction"] == candidate_template(name, False).render()
    assert "narrative_plan" not in json.loads(second["prompt"])


@pytest.mark.asyncio
async def test_a_record_that_cannot_be_written_sends_02_without_the_plan(env, monkeypatch):
    state = env("action_bridge_60s")
    original = state.runs.update_run

    async def update_run(project_id, run_id, fields):
        if "narrativePlan" in fields:
            raise RuntimeError("firestore down")
        await original(project_id, run_id, fields)

    state.runs.update_run = update_run
    story, script = _replies(state.doc)
    result = await _run(state, [story, state.doc["plan"], script], True, monkeypatch)
    assert result["run_status"] == "ready"
    assert state.runs.plan_doc.data is None
    assert "narrative_plan" not in json.loads(state.provider.calls[2]["prompt"])
    assert "narrativeCheck" not in state.runs.doc


@pytest.mark.asyncio
async def test_a_retry_that_falls_back_leaves_no_earlier_plan(env, monkeypatch):
    state = env("action_bridge_60s")
    story, script = _replies(state.doc)
    await _run(state, [story, state.doc["plan"], script], True, monkeypatch)
    assert state.runs.plan_doc.data is not None
    state.runs.doc = {}
    await _run(state, [story, RuntimeError("provider down"), script], True, monkeypatch)
    assert state.runs.doc["narrativePlan"]["status"] == "fallback"
    assert state.runs.plan_doc.data is None
    assert await store.load_narrative_plan("proj-1", "job-1") is None


# --- must-have points (#1147) with the plan (bug found 2026-12-28) ---------------------------------------------------------


def _with_points(state, monkeypatch, *, canon=False, english=False):
    """The run's part has a fidelity contract with one must-have point; optionally a series canon, an English project."""
    text = "\n\n".join(p["text"] for p in state.doc["story"]["paragraphs"])
    story = rc3_fidelity.run_story({}, text)
    climax = state.doc["plan"]["climax"]["beat_id"]  # a beat the plan shows: a dropped one would be sent for repair
    state.point_refs = next(b["source_refs"] for b in state.doc["plan"]["beats"] if b["beat_id"] == climax)
    contract = {"version": 1, "digest": "c1", "lockedLines": [], **rc3_fidelity.stamp(story),
                "requiredMoments": [{"momentId": "M1", "sourceRefs": state.point_refs, "description": "The crossing."}]}

    async def get_fidelity_contract(project_id, part_index):
        return copy.deepcopy(contract)

    async def get_project(project_id):
        return {"outputLanguage": "en"} if english else {}

    async def series_canon(*args):
        return [{"id": "NARIN", "name": "Narin"}]

    state.job.part_index = 0
    state.runs.get_fidelity_contract = get_fidelity_contract
    state.runs.get_project = get_project
    monkeypatch.setattr(rc3_calls, "get_rc3_run_service", lambda: state.runs)  # the calls read the output language here
    monkeypatch.setattr(handler.settings, "rc3_fidelity_contract_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_series_canon_enabled", canon)
    monkeypatch.setattr(handler, "_series_canon", series_canon)
    return state


@pytest.mark.asyncio
@pytest.mark.parametrize("english", [False, True], ids=["ko", "en"])
@pytest.mark.parametrize("canon", [False, True], ids=["plain", "canon"])
async def test_a_run_with_must_have_points_is_written_from_its_plan(env, monkeypatch, canon, english):
    """The paid plan was thrown away here: the two must-have templates had no plan variant."""
    state = _with_points(env("action_bridge_60s"), monkeypatch, canon=canon, english=english)
    story, script = _replies(state.doc)
    result = await _run(state, [story, state.doc["plan"], script], True, monkeypatch)
    assert result.get("run_status") == "ready", (result, state.queue.failures)
    assert len(state.provider.calls) == 3
    record = state.runs.doc["narrativePlan"]
    assert record["status"] == "ready" and record["sentToScript"] is True and "notSentReason" not in record
    assert await store.load_narrative_plan("proj-1", "job-1") == NarrativePlan.model_validate(state.doc["plan"])
    assert state.runs.doc["narrativeCheck"]["scriptDigest"]
    request = state.provider.calls[2]
    system, sent = request["system_instruction"], json.loads(request["prompt"])
    assert system.count(MUST_HAVE_RULE) == system.count(RC3_SCRIPT_NARRATIVE_RULES) == 1
    template = narrative_script_template(adaptation_script_template(canon, True))
    assert system == (ENGLISH_TEMPLATES[template.id] if english else template).render()
    assert sent["narrative_plan"]["climax"]["beat_id"] == state.doc["plan"]["climax"]["beat_id"]
    assert sent["editorial_contract"]["must_keep_source_refs"] == [
        {"source_refs": state.point_refs, "moment": "The crossing."}]


@pytest.mark.asyncio
@pytest.mark.parametrize("english", [False, True], ids=["ko", "en"])
async def test_the_points_the_plan_and_the_scene_rules_go_together(env, monkeypatch, english):
    from app.prompts.rc3_language import ADAPTATION
    from app.prompts.rc4_script_scene_rules import SCENE_RULES

    monkeypatch.setattr(handler.settings, "rc4_script_scene_rules_enabled", True)
    state = _with_points(env("action_bridge_60s"), monkeypatch, canon=True, english=english)
    story, script = _replies(state.doc)
    result = await _run(state, [story, state.doc["plan"], script], True, monkeypatch)
    assert result.get("run_status") == "ready", (result, state.queue.failures)
    system = state.provider.calls[2]["system_instruction"]
    blocks = [MUST_HAVE_RULE, RC3_SCRIPT_NARRATIVE_RULES, SCENE_RULES[ADAPTATION]]
    assert [system.count(b) for b in blocks] == [1, 1, 1]
    assert sorted(blocks, key=system.index) == blocks


@pytest.mark.asyncio
@pytest.mark.parametrize("canon", [False, True], ids=["plain", "canon"])
async def test_off_a_run_with_must_have_points_is_sent_the_must_have_template(env, monkeypatch, canon):
    state = _with_points(env("action_bridge_60s"), monkeypatch, canon=canon)
    story, script = _replies(state.doc)
    await _run(state, [story, script], False, monkeypatch)
    assert len(state.provider.calls) == 2 and "narrativePlan" not in state.runs.doc
    second = state.provider.calls[1]
    assert second["system_instruction"] == adaptation_script_template(canon, True).render()
    assert "narrative_plan" not in json.loads(second["prompt"])
    assert second["schema"] == rc3_script.gemini_schema("adaptation")
