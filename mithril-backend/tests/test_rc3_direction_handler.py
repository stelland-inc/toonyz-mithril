"""#981 step 4 — RC3 direction handler: 03 → link → check → direction doc."""

import copy
import json
from types import SimpleNamespace

import pytest

from app.core import rc3_direction as core
from app.models.job import JobStatus
from app.prompts.rc3 import contracts
from app.prompts.rc3_templates import ACTIVE_RC3_DIRECTION_ONE_FRAMING_BUDGET_PROMPT
from app.providers.llm.base import Usage
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler

TESTS = contracts.ROOT / "tests"
SCRIPT = json.loads((TESTS / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((TESTS / "direction_fixture.json").read_text(encoding="utf-8"))
ISSUE = {"code": "C", "path": "p", "message": "m", "repair_owner": "o"}


def _run():
    return {
        "brief": {"package_version": "RC3"},
        "storyPack": {"entities": [], "locations": [], "events": [], "unknowns": []},
        "script": SCRIPT,
        "views": {"story": "story text", "screenplay": "s", "scriptDigest": "sd"},
        "model": {"provider": "gemini", "model": "gemini-test-pro"},
        "approval": {"scriptDigest": "sd"},
    }


def _assets():
    return core.build_assets(
        [
            {
                "id": "d1",
                "name": "P1",
                "category": "character",
                "description": "hero",
                "designSheetImageRef": "https://cdn/p1.png",
            }
        ],
        [
            {
                "id": "b1",
                "name": "Alley",
                "matchedLocationId": "L1",
                "partIndex": 0,
                "angles": [{"angle": "front", "imageRef": "https://cdn/a.png"}],
            }
        ],
    )["assets"]


def direction_reply(status="ready"):
    if status == "blocked":
        return {"status": "blocked", "payload": None, "issues": [ISSUE]}
    issues = [ISSUE] if status == "review" else []
    return {"status": status, "payload": copy.deepcopy(DIRECTION), "issues": issues}


class FakeProvider:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def generate_structured(self, model, prompt, response_schema, **kwargs):
        self.calls.append({"model": model, "prompt": prompt, "schema": response_schema, **kwargs})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return copy.deepcopy(reply), Usage(10, 20, 30)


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


class FakeRuns:
    def __init__(self):
        self.run = _run()
        self.doc = {"assets": _assets(), "status": "running"}
        self.writes = []
        self.enforcement = None  # RC4 SA-P4 P4-E E3c (C-12c): no continuity enforcement record unless a test sets one
        self.enforcement_reads = 0

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_continuity_enforcement(self):
        self.enforcement_reads += 1
        return self.enforcement

    async def get_direction(self, project_id, run_id, direction_id):
        return self.doc

    async def update_direction(self, project_id, run_id, direction_id, fields):
        assert "approval" not in fields
        self.writes.append(fields)
        self.doc.update(fields)


@pytest.fixture
def env(monkeypatch):
    uploads = {}

    async def fake_upload(key, payload, **_):
        uploads[key] = payload

    job = SimpleNamespace(
        id="dir-1",
        project_id="proj-1",
        rc3_run_id="run-1",
        status=JobStatus.PENDING,
        cancellation_requested=False,
    )
    queue = FakeQueue(job)
    runs = FakeRuns()
    state = SimpleNamespace(job=job, queue=queue, runs=runs, uploads=uploads, provider=None)

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc3_calls, "upload_json_object", fake_upload)
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: state.provider)
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
    return state


async def _process(env, replies):
    env.provider = FakeProvider(replies)
    return await handler.process_rc3_direction("dir-1")


@pytest.mark.asyncio
async def test_script_with_check_errors_fails_before_any_model_call(env):
    env.runs.run["checkErrors"] = ["DIALOGUE_SPEAKER_COUNT"]

    result = await _process(env, [])

    assert result["status"] == "failed"
    assert "DIALOGUE_SPEAKER_COUNT" in result["error"]
    assert env.provider.calls == []
    assert env.queue.failures and env.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
async def test_check_error_refusal_names_the_beat(env):
    env.runs.run["checkErrors"] = ["DIALOGUE_SPEAKER_COUNT"]
    env.runs.run["checkErrorRefs"] = {"DIALOGUE_SPEAKER_COUNT": ["S04_B06"]}

    result = await _process(env, [])

    assert "DIALOGUE_SPEAKER_COUNT (S04_B06)" in result["error"]
    assert env.provider.calls == []


@pytest.mark.asyncio
@pytest.mark.per_shot_currency  # merge of integration/rc4-redesign: sandbox #1027, off by default
async def test_ready_links_checks_and_digests(env):
    result = await _process(env, [direction_reply()])

    assert result["status"] == "completed" and result["direction_status"] == "ready"
    doc = env.runs.doc
    assert doc["status"] == "ready"
    assert doc["direction"]["shots"][0]["asset_ids"] == ["CHAR:P1", "BG:L1"]
    assert doc["checkErrors"] == []
    assert doc["directionDigest"] == contracts.digest(doc["direction"])
    # #1027 S1: one beat-text pin per shot, from the run's script
    assert list(doc["shotBeats"]) == [s["shot_id"] for s in doc["direction"]["shots"]]
    assert doc["shotBeats"] == core.shot_beats(doc["direction"], env.runs.run["script"])
    assert env.queue.statuses == [JobStatus.GENERATING, JobStatus.COMPLETED]
    assert env.queue.failures == []


@pytest.mark.asyncio
async def test_ready_links_items_between_characters_and_background(env):
    env.runs.run["sourceItemRefs"] = {"SRC1": ["I_ORB"]}
    env.runs.doc["assets"] = core.build_assets(
        [
            {"id": "d1", "name": "P1", "category": "character", "designSheetImageRef": "https://cdn/p1.png"},
            {"id": "o1", "name": "I_ORB", "category": "object", "designSheetImageRef": "https://cdn/o.png"},
        ],
        [
            {
                "id": "b1",
                "name": "Alley",
                "matchedLocationId": "L1",
                "partIndex": 0,
                "angles": [{"angle": "front", "imageRef": "https://cdn/a.png"}],
            }
        ],
        ["I_ORB"],
    )["assets"]

    await _process(env, [direction_reply()])

    doc = env.runs.doc
    assert doc["direction"]["shots"][0]["asset_ids"] == ["CHAR:P1", "ITEM:I_ORB", "BG:L1"]
    assert doc["checkErrors"] == []


@pytest.mark.asyncio
async def test_models_own_asset_ids_replaced_and_check_runs_with_snapshot_ids(env):
    env.runs.doc["assets"] = []  # no sheets: nothing can link
    await _process(env, [direction_reply()])

    assert env.runs.doc["direction"]["shots"][0]["asset_ids"] == []
    assert env.runs.doc["checkErrors"] == []


@pytest.mark.asyncio
async def test_check_errors_are_stored_not_fixed(env):
    reply = direction_reply()
    reply["payload"]["shots"][0]["primary_beat_ids"] = ["B1", "B3"]
    await _process(env, [reply])

    assert env.runs.doc["status"] == "ready"
    assert "BEAT_COVERAGE_OR_ORDER" in env.runs.doc["checkErrors"]


@pytest.mark.asyncio
async def test_runs_on_gemini_4_neon_whatever_the_runs_model_and_records_it(env, monkeypatch):
    """12-18 (2b6443b9d): Direction is fixed on Gemini 4 Neon. A run written on another provider and model still sends
    its 03 call to gemini-4-neon, and the stored call records that; the doc's ``model`` stays the run's."""
    import app.providers.llm as llm

    asked = []
    monkeypatch.setattr(llm, "get_llm_provider", lambda provider_id: asked.append(provider_id) or env.provider)
    env.runs.run["model"] = {"provider": "anthropic", "model": "claude-test"}
    await _process(env, [direction_reply()])

    assert asked == ["gemini"]
    call = env.provider.calls[0]
    assert call["model"] == "gemini-4-neon"
    assert call["schema_format"] == "json_schema"  # a Gemini call
    saved = env.uploads[env.runs.doc["calls"][0]["s3Key"]]
    assert (saved["request"]["provider"], saved["request"]["model"]) == ("gemini", "gemini-4-neon")
    # 12-18: the doc records the model the calls ran on (spec 1.5), not the run's.
    assert env.runs.doc["model"] == {"provider": "gemini", "model": "gemini-4-neon"}


@pytest.mark.asyncio
async def test_payload_is_exactly_the_five_inputs(env):
    await _process(env, [direction_reply()])

    payload = json.loads(env.provider.calls[0]["prompt"])
    assert set(payload) == {"brief", "script", "story_view", "StoryPack", "preset_candidates"}
    assert payload["preset_candidates"] == [] and payload["story_view"] == "story text"
    # One framing and the shot budget are always on: an unmarked direction gets their template.
    assert env.provider.calls[0]["meta"] == {
        "stage": "rc3_direction", "prompt_version": ACTIVE_RC3_DIRECTION_ONE_FRAMING_BUDGET_PROMPT.version,
    }


@pytest.mark.asyncio
async def test_call_recorded_under_direction_prefix(env):
    await _process(env, [direction_reply()])

    calls = env.runs.doc["calls"]
    assert [c["s3Key"] for c in calls] == ["rc3/proj-1/run-1/direction/dir-1/03_direction.json"]
    assert calls[0]["stage"] == "rc3_direction" and calls[0]["status"] == "ok"
    saved = env.uploads[calls[0]["s3Key"]]
    assert saved["request"]["system"].startswith("당신은 MITHRIL")
    assert saved["response"]["status"] == "ready"


@pytest.mark.asyncio
async def test_review_stored_with_issues_and_payload(env):
    result = await _process(env, [direction_reply("review")])

    assert result["direction_status"] == "review"
    assert env.runs.doc["status"] == "review"
    assert env.runs.doc["issues"] == [ISSUE]
    assert env.runs.doc["direction"] is not None


@pytest.mark.asyncio
async def test_blocked_stored_with_issues_and_no_shots(env):
    result = await _process(env, [direction_reply("blocked")])

    assert result["direction_status"] == "blocked"
    assert env.runs.doc["status"] == "blocked"
    assert env.runs.doc["issues"] == [ISSUE]
    assert "direction" not in env.runs.doc
    assert env.queue.statuses == [JobStatus.GENERATING, JobStatus.COMPLETED]


@pytest.mark.asyncio
async def test_schema_failure_marks_failed_keeps_raw_reply_and_no_shots(env):
    bad = direction_reply()
    del bad["payload"]["shots"][0]["purpose"]
    result = await _process(env, [bad])

    assert result["status"] == "failed"
    doc = env.runs.doc
    assert doc["status"] == "failed"
    assert doc["error"]["stage"] == "rc3_direction"
    assert "schema" in doc["error"]["message"]
    assert "direction" not in doc
    saved = env.uploads["rc3/proj-1/run-1/direction/dir-1/03_direction.json"]
    assert saved["response"]["payload"]["shots"][0]["shot_id"] == "SH1"
    assert saved["error"]
    assert env.queue.failures and env.queue.failures[0][0] == "provider_error"


@pytest.mark.asyncio
async def test_provider_exception_marks_failed(env):
    result = await _process(env, [RuntimeError("boom")])

    assert result["status"] == "failed"
    assert env.runs.doc["status"] == "failed"
    assert "boom" in env.runs.doc["error"]["message"]


@pytest.mark.asyncio
async def test_missing_run_model_fails_before_calling_provider(env):
    env.runs.run["model"] = None
    result = await _process(env, [])

    assert result["status"] == "failed"
    assert env.provider.calls == []
    assert env.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
async def test_unsupported_provider_fails(env):
    # 12-17 (OpenAI migration): OpenAI is an RC3 provider now; a provider outside the list still fails before a call.
    env.runs.run["model"] = {"provider": "mistral", "model": "m"}
    result = await _process(env, [])

    assert result["status"] == "failed"
    assert env.provider.calls == []


@pytest.mark.asyncio
async def test_missing_gemini_key_fails(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "gemini_api_key", "")
    result = await _process(env, [])

    assert result["status"] == "failed"
    assert "Gemini API key" in env.queue.failures[0][1]

@pytest.mark.asyncio
async def test_unexpected_crash_fails_job_and_doc_instead_of_hanging(env, monkeypatch):
    # The task wrapper only logs; an uncaught crash used to leave the job GENERATING and
    # the doc in progress, so the stage loaded forever.
    def boom(*args, **kwargs):
        raise IndexError("list index out of range")

    monkeypatch.setattr(handler, "call_stage", boom)
    result = await _process(env, [direction_reply()])

    assert result["status"] == "failed"
    assert env.runs.doc["status"] == "failed"
    assert "IndexError" in env.runs.doc["error"]["message"]
    assert env.queue.failures == [("internal_error", "IndexError: list index out of range")]


def test_video_job_context_survives_a_dialogue_beat_with_no_speaker():
    from app.core import rc3_video

    script = copy.deepcopy(SCRIPT)
    beat = next(b for sc in script["scenes"] for b in sc["beats"] if b["kind"] == "dialogue")
    beat["actor_refs"] = []
    shot_ids = [sh["shot_id"] for sh in DIRECTION["shots"]]
    brief = {"text_policy": {}, "audio_mode": "none"}

    context = rc3_video._job_context(script, DIRECTION, shot_ids, brief)

    assert "?: " in context["story_view"]
    assert context["script_hash"] == contracts.digest(script)
