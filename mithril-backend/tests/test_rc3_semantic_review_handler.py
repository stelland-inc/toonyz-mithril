"""#1059 step 5 - the review handler writes its own document and never the run."""

import copy
import json
from types import SimpleNamespace

import pytest

from app.core import rc3_fidelity
from app.core.rc3_script import validate
from app.models.job import JobStatus, JobType
from app.prompts.rc3_templates import ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT as PROMPT
from app.prompts.registry import ENGLISH_TEMPLATES
from app.providers.llm.base import Usage
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_semantic_review_generation as handler
from tests.rc3_lock_fakes import LockFakes

TEXT = "그녀는 소리쳤다.\n\n도와줘!"
FINDING = {
    "artifact_id": "script", "location": "S01_B01", "observation": "약속의 내용이 빠졌다", "severity": "critical",
    "repair_stage": "script", "suggested_fix": "약속을 대사로 넣는다",
}
ISSUE = {"code": "C", "path": "p", "message": "m", "repair_owner": "o"}


def ready_reply(findings=(FINDING,)):
    return {"status": "ready", "payload": {"findings": list(findings), "unverified_items": ["direction"]}, "issues": []}


BLOCKED = {"status": "blocked", "payload": None, "issues": [ISSUE]}


def ready_run(digest="d1"):
    return {
        "status": "ready", "brief": {"purpose": "series_regular"},
        "storyPack": {"entities": [{"entity_id": "P1"}], "locations": [], "events": []},
        "script": {"scenes": []}, "views": {"story": "STORY", "screenplay": "S", "scriptDigest": digest},
        "source": {"s3Key": "rc3/p/r/source.txt", "partIndex": 2, "sourceRevision": "rev"},
    }


class FakeRuns(LockFakes):
    """No ``update_run``: a write to the run document is an AttributeError here."""

    def __init__(self):
        self._init_locks()
        self.run = ready_run()
        self.reviews = {}
        self.contract = None

    async def get_run(self, project_id, run_id):
        return copy.deepcopy(self.run)

    async def get_fidelity_contract(self, project_id, part_index):
        assert part_index == 2
        if isinstance(self.contract, Exception):
            raise self.contract
        return self.contract

    async def get_semantic_review(self, project_id, run_id, review_id):
        return self.reviews.get(review_id)

    async def list_semantic_reviews(self, project_id, run_id):
        return [{**doc, "id": key} for key, doc in self.reviews.items()]

    async def create_semantic_review(self, project_id, run_id, review_id, fields):
        self.reviews[review_id] = dict(fields)

    async def update_semantic_review(self, project_id, run_id, review_id, fields):
        self.reviews[review_id].update(fields)


class FakeQueue:
    def __init__(self, job):
        self.job, self.statuses, self.failures = job, [], []

    async def get_job(self, job_id):
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        self.statuses.append(status)

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((code, message))


class FakeCredits:
    def __init__(self):
        self.rows = []

    async def record_credit(self, **kwargs):
        self.rows.append(kwargs)


class FakeProvider:
    def __init__(self, reply, on_call=None):
        self.reply, self.on_call, self.calls = reply, on_call, []

    async def generate_structured(self, model, prompt, response_schema, **kwargs):
        self.calls.append({"model": model, "prompt": prompt, "schema": response_schema, **kwargs})
        if self.on_call:
            self.on_call()
        if isinstance(self.reply, Exception):
            raise self.reply
        return copy.deepcopy(self.reply), Usage(10, 20, 30)


@pytest.fixture
def env(monkeypatch):
    job = SimpleNamespace(
        id="rev-1", project_id="p", user_id="u1", type=JobType.RC3_SEMANTIC_REVIEW, status=JobStatus.PENDING,
        rc3_run_id="r", rc3_script_digest="d1",
    )
    runs, queue, credits = FakeRuns(), FakeQueue(job), FakeCredits()
    runs.reviews["rev-1"] = {"status": "running", "scriptDigest": "d1", "trigger": "auto"}
    state = SimpleNamespace(job=job, runs=runs, queue=queue, credits=credits, uploads={}, provider=None)

    async def upload(key, payload, **_):
        state.uploads[key] = payload

    async def download(key, **_):
        return TEXT

    settings = handler.get_settings()
    for name, value in {
        "rc3_semantic_review_llm_provider": "gemini",
        "rc3_semantic_review_llm_model": "gemini-3.8-flash", "gemini_api_key": "key", "anthropic_api_key": "",
        "rc3_fidelity_contract_enabled": False,
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: credits)
    monkeypatch.setattr(rc3_calls, "upload_json_object", upload)
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(handler, "download_text_object", download)
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: state.provider)
    state.settings, state.set = settings, lambda k, v: monkeypatch.setattr(settings, k, v)
    return state


async def _run(env, reply=None, on_call=None):
    env.provider = FakeProvider(ready_reply() if reply is None else reply, on_call)
    before = copy.deepcopy(env.runs.run)
    result = await handler.process_rc3_semantic_review("rev-1")
    if on_call is None:
        assert env.runs.run == before
    return result, env.runs.reviews["rev-1"]


def _sent(env):
    return json.loads(env.provider.calls[0]["prompt"])


def test_the_fixture_replies_match_the_package_schema():
    assert validate("review", ready_reply()) == [] and validate("review", BLOCKED) == []


@pytest.mark.asyncio
async def test_done(env):
    result, doc = await _run(env)
    assert result["status"] == "completed"
    assert (doc["status"], doc["replyStatus"], doc["scriptDigest"]) == ("done", "ready", "d1")
    assert doc["findings"] == [FINDING] and doc["unverifiedItems"] == ["direction"]
    assert (doc["provider"], doc["model"], doc["promptVersion"]) == ("gemini", "gemini-3.8-flash", PROMPT.version)
    assert doc["calls"][0]["s3Key"] == "rc3/p/r/semantic-reviews/rev-1/07_semantic_review.json"
    assert env.queue.statuses == [JobStatus.GENERATING, JobStatus.COMPLETED] and env.queue.failures == []
    assert env.provider.calls[0]["system_instruction"] == PROMPT.render()
    assert set(_sent(env)) == {"brief", "source", "StoryPack", "editorial_contract", "script", "story_view"}
    assert [r["job_type"] for r in env.credits.rows] == ["rc3_semantic_review"]


@pytest.mark.asyncio
async def test_a_reply_that_fails_the_schema_is_failed_and_still_booked(env):
    result, doc = await _run(env, {"status": "ready", "payload": {"findings": []}, "issues": []})
    assert result["status"] == "failed" and doc["status"] == "failed"
    assert doc["error"]["stage"] == "rc3_semantic_review"
    assert env.queue.failures[0][0] == "provider_error"
    assert len(env.credits.rows) == 1


@pytest.mark.asyncio
async def test_a_review_reply_with_findings_and_no_issues_is_done(env):
    """The shape of the step 0 probe's reply, which the package schema rejects."""
    reply = {**ready_reply(), "status": "review"}
    assert validate("review", reply) == ["SCHEMA:$.issues"]
    _, doc = await _run(env, reply)
    assert (doc["status"], doc["replyStatus"]) == ("done", "review")
    assert doc["findings"] == [FINDING] and doc["issues"] == [] and doc["error"] is None
    assert env.queue.failures == []


@pytest.mark.asyncio
async def test_a_ready_reply_with_issues_keeps_them(env):
    _, doc = await _run(env, {**ready_reply(), "issues": [ISSUE]})
    assert (doc["status"], doc["replyStatus"], doc["issues"]) == ("done", "ready", [ISSUE])


@pytest.mark.asyncio
async def test_a_provider_error_fails_the_review_only(env):
    result, doc = await _run(env, RuntimeError("boom"))
    assert result["status"] == "failed" and doc["status"] == "failed" and "boom" in doc["error"]["message"]
    assert env.credits.rows == []


@pytest.mark.asyncio
async def test_a_crash_fails_the_review_and_its_job(env, monkeypatch):
    async def broken(key, payload, **_):
        raise RuntimeError("s3 down")

    monkeypatch.setattr(rc3_calls, "upload_json_object", broken)
    result, doc = await _run(env)
    assert result["status"] == "failed" and doc["status"] == "failed"
    assert env.queue.failures[0][0] == "internal_error"


@pytest.mark.asyncio
async def test_a_blocked_reply_is_kept_as_such(env):
    _, doc = await _run(env, BLOCKED)
    assert (doc["status"], doc["replyStatus"], doc["findings"], doc["issues"]) == ("done", "blocked", [], [ISSUE])


@pytest.mark.asyncio
async def test_a_script_replaced_before_the_call_is_superseded_and_not_paid_for(env):
    env.runs.run = ready_run("d2")
    result, doc = await _run(env)
    assert result["status"] == "completed" and doc["status"] == "superseded"
    assert env.provider.calls == [] and env.credits.rows == []
    assert env.queue.statuses[-1] == JobStatus.COMPLETED


@pytest.mark.asyncio
async def test_a_script_edited_during_the_call_keeps_the_digest_it_reviewed(env):
    def edit():
        env.runs.run = ready_run("d2")

    _, doc = await _run(env, on_call=edit)
    assert doc["status"] == "done" and doc["scriptDigest"] == "d1"


def _contract(**extra):
    stamp = rc3_fidelity.stamp({"sourceRevision": "rev", "textDigest": rc3_fidelity.text_digest(TEXT)})
    return {**stamp, "digest": "cd", "version": 3, "requiredMoments": [], "dialoguePolicy": "keep",
            "lockedLines": [{"text": "도와줘!", "speakerName": "나린", "sourceRef": "P0002"}], **extra}


@pytest.mark.asyncio
async def test_a_chosen_contract_is_sent_and_recorded(env):
    env.set("rc3_fidelity_contract_enabled", True)
    env.runs.contract = _contract()
    _, doc = await _run(env)
    assert doc["contractDigest"] == "cd" and doc["contractSkipped"] is None
    assert _sent(env)["editorial_contract"]["locked_dialogue"][0]["text"] == "도와줘!"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "contract, reason",
    [(_contract(sourceRevision="old"), "story_changed"), (RuntimeError("read"), "unreadable"), (None, None)],
)
async def test_a_skipped_or_absent_contract_is_not_sent(env, contract, reason):
    env.set("rc3_fidelity_contract_enabled", True)
    env.runs.contract = contract
    _, doc = await _run(env)
    assert doc["status"] == "done" and doc["contractDigest"] is None
    assert (doc["contractSkipped"] or {}).get("skipped") == reason
    assert _sent(env)["editorial_contract"]["locked_dialogue"] == []


@pytest.mark.asyncio
async def test_findings_of_an_earlier_version_are_sent(env):
    env.runs.reviews["old"] = {"status": "done", "replyStatus": "ready", "scriptDigest": "d0", "findings": [FINDING]}
    _, doc = await _run(env)
    assert doc["previousReviewId"] == "old" and _sent(env)["previous_findings"] == [FINDING]


@pytest.mark.asyncio
async def test_findings_of_the_same_version_are_not_sent(env):
    env.runs.reviews["old"] = {"status": "done", "replyStatus": "ready", "scriptDigest": "d1", "findings": [FINDING]}
    _, doc = await _run(env)
    assert doc["previousReviewId"] is None and "previous_findings" not in _sent(env)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "settings",
    [
        # 12-17 (OpenAI migration): OpenAI is a provider now; without its key no call is made.
        {"rc3_semantic_review_llm_provider": "openai", "openai_api_key": ""},
        {"rc3_semantic_review_llm_provider": "mistral"},
        {"gemini_api_key": ""},
        {"rc3_semantic_review_llm_provider": "anthropic"},
    ],
)
async def test_no_call_is_made_without_a_provider_or_a_key(env, settings):
    for name, value in settings.items():
        env.set(name, value)
    result, doc = await _run(env)
    assert result["status"] == "failed" and doc["error"]["code"] == "invalid_request"
    assert env.provider.calls == [] and env.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
async def test_provider_and_model_follow_the_settings(env):
    env.set("rc3_semantic_review_llm_provider", "anthropic")
    env.set("rc3_semantic_review_llm_model", "claude-test")
    env.set("anthropic_api_key", "k")
    _, doc = await _run(env)
    assert (doc["provider"], doc["model"], env.provider.calls[0]["model"]) == ("anthropic", "claude-test", "claude-test")


@pytest.mark.asyncio
@pytest.mark.parametrize("status, job_failed", [("done", False), ("superseded", False), ("failed", True)])
async def test_a_job_queued_again_after_its_work_pays_no_second_call(env, status, job_failed):
    env.runs.reviews["rev-1"]["status"] = status
    _, doc = await _run(env)
    assert doc["status"] == status and env.provider.calls == []
    assert bool(env.queue.failures) is job_failed


class _Projects:
    def __init__(self, doc):
        self.doc = doc

    async def get_project(self, project_id):
        if isinstance(self.doc, Exception):
            raise self.doc
        return self.doc


@pytest.mark.asyncio
async def test_an_english_project_is_reviewed_in_english(env, monkeypatch):
    monkeypatch.setattr(rc3_calls, "get_rc3_run_service", lambda: _Projects({"outputLanguage": "en"}))
    _, doc = await _run(env)
    assert doc["promptVersion"] == doc["calls"][0]["promptVersion"] == f"{PROMPT.version}-en"
    assert env.provider.calls[0]["system_instruction"] == ENGLISH_TEMPLATES[PROMPT.id].render()


@pytest.mark.asyncio
async def test_an_unreadable_project_fails_the_review_without_a_call(env, monkeypatch):
    monkeypatch.setattr(rc3_calls, "get_rc3_run_service", lambda: _Projects(RuntimeError("down")))
    result, doc = await _run(env)
    assert result["status"] == "failed" and doc["error"]["code"] == "output_language_unavailable"
    assert env.provider.calls == [] and env.credits.rows == []
    assert env.queue.failures[0][0] == "output_language_unavailable"
