"""#982 step 3 — RC3 storyboard handler: 05 → frame check → storyboard doc → frame jobs."""

import copy
import json
from types import SimpleNamespace

import pytest

from app.core import rc3_direction, rc3_storyboard
from app.models.job import JobStatus
from app.prompts.rc3 import contracts
from app.providers.llm.base import Usage
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_storyboard_generation as handler

TESTS = contracts.ROOT / "tests"
SCRIPT = json.loads((TESTS / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((TESTS / "direction_fixture.json").read_text(encoding="utf-8"))
ISSUE = {"code": "C", "path": "p", "message": "m", "repair_owner": "o"}
PREFIX = "rc3/proj-1/run-1/storyboard/sb-1/05_storyboard.json"


def _built():
    return rc3_direction.build_assets(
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
    )


def _direction_doc():
    built = _built()
    return {
        "assets": built["assets"],
        "assetSources": built["assetSources"],
        "direction": rc3_direction.link_asset_ids(DIRECTION, SCRIPT, built["assets"]),
        "directionDigest": "dd",
        "approval": {"directionDigest": "dd"},
    }


def frames_reply(status="ready", **frame):
    base = {
        "shot_id": "SH1",
        "asset_ids": ["CHAR:P1", "BG:L1"],
        "start_state": "Start.",
        "visual_instruction": "Draw it.",
    }
    if status == "blocked":
        return {"status": "blocked", "payload": None, "issues": [ISSUE]}
    issues = [ISSUE] if status == "review" else []
    return {
        "status": status,
        "payload": {"frames": [{**base, **frame}]},
        "issues": issues,
    }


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
        self.frame_requests = []
        self.fail_shots = set()

    async def get_job(self, job_id):
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        self.statuses.append(status)

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((code, message))

    async def create_rc3_frame_job(self, request, user_id):
        if request.shot_id in self.fail_shots:
            raise RuntimeError("no")
        self.frame_requests.append((request, user_id))
        return SimpleNamespace(id=f"frame-{request.shot_id}")


class FakeRuns:
    def __init__(self):
        self.run = {
            "brief": {"style": "ink"},
            "script": SCRIPT,
            "model": {"provider": "gemini", "model": "gemini-test-pro"},
        }
        self.direction = {**_direction_doc(), "scriptDigest": "d0"}
        self.run["views"] = {"scriptDigest": "d0"}
        self.doc = {
            "status": "running",
            "providerProfile": rc3_storyboard.image_provider_profile("16:9"),
        }
        self.writes = []
        self.frames = []
        self.earlier = []  # (storyboard doc with "id", [frame docs]) of earlier storyboards
        self.carried = []

    async def list_directions(self, project_id, run_id):
        return [{"id": "dir-1"}]

    async def list_storyboards(self, project_id, run_id, direction_id):
        return [sb for sb, _ in self.earlier]

    async def list_frames(self, project_id, run_id, direction_id, storyboard_id):
        return next(f for sb, f in self.earlier if sb["id"] == storyboard_id)

    async def write_carried_frame(self, project_id, run_id, direction_id, storyboard_id, shot_id, doc):
        self.carried.append((shot_id, doc))

    async def upsert_frame(self, project_id, run_id, direction_id, storyboard_id, shot_id, fields):
        assert "approval" not in fields
        self.frames.append((shot_id, fields))

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_direction(self, project_id, run_id, direction_id):
        return self.direction

    async def get_storyboard(self, project_id, run_id, direction_id, storyboard_id):
        return self.doc

    async def update_storyboard(self, project_id, run_id, direction_id, storyboard_id, fields):
        assert "approval" not in fields
        self.writes.append(fields)
        self.doc.update(fields)


@pytest.fixture
def env(monkeypatch):
    uploads = {}
    enqueued = []

    async def fake_upload(key, payload, **_):
        uploads[key] = payload

    async def fake_enqueue(job_id):
        enqueued.append(job_id)

    job = SimpleNamespace(
        id="sb-1",
        project_id="proj-1",
        rc3_run_id="run-1",
        rc3_direction_id="dir-1",
        user_id="u1",
        status=JobStatus.PENDING,
        cancellation_requested=False,
    )
    queue = FakeQueue(job)
    runs = FakeRuns()
    state = SimpleNamespace(
        job=job, queue=queue, runs=runs, uploads=uploads, enqueued=enqueued, provider=None
    )

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(handler, "enqueue_frame", fake_enqueue)
    monkeypatch.setattr(rc3_calls, "upload_json_object", fake_upload)
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: state.provider)
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
    return state


async def _process(env, replies):
    env.provider = FakeProvider(replies)
    return await handler.process_rc3_storyboard("sb-1")


@pytest.mark.asyncio
@pytest.mark.per_shot_currency  # merge of integration/rc4-redesign: sandbox #1027, off by default
async def test_ready_clean_stores_digest_and_queues_one_frame_per_shot(env):
    result = await _process(env, [frames_reply()])

    assert result["status"] == "completed" and result["storyboard_status"] == "ready"
    doc = env.runs.doc
    assert doc["status"] == "ready" and doc["checkErrors"] == []
    assert doc["storyboardDigest"] == contracts.digest(doc["storyboard"])
    # #1027 S4: one direction-text pin per shot, from the approved direction
    assert doc["shotDirections"] == rc3_storyboard.shot_directions(env.runs.direction["direction"])
    assert [r.shot_id for r, _ in env.queue.frame_requests] == ["SH1"]
    request, user_id = env.queue.frame_requests[0]
    assert (request.project_id, request.run_id, request.direction_id, request.storyboard_id) == (
        "proj-1",
        "run-1",
        "dir-1",
        "sb-1",
    )
    assert user_id == "u1"
    assert env.enqueued == ["frame-SH1"]
    assert env.queue.statuses == [JobStatus.GENERATING, JobStatus.COMPLETED]


@pytest.mark.asyncio
async def test_sheet_in_direction_but_not_in_shot_is_clean_and_queued(env):
    # #1004: shot SH1 links P1 and L1 only; 05 also names a sheet the direction holds
    env.runs.direction["assets"] = env.runs.direction["assets"] + [{"asset_id": "CHAR:C_EXTRA"}]
    await _process(env, [frames_reply(asset_ids=["CHAR:P1", "BG:L1", "CHAR:C_EXTRA"])])

    assert env.runs.doc["checkErrors"] == []
    assert [r.shot_id for r, _ in env.queue.frame_requests] == ["SH1"]


@pytest.mark.asyncio
async def test_check_error_is_stored_and_nothing_is_queued(env):
    await _process(env, [frames_reply(asset_ids=["CHAR:P1", "CHAR:EXTRA"])])

    assert env.runs.doc["status"] == "ready"
    assert env.runs.doc["checkErrors"] == [rc3_storyboard.FRAME_ASSET_NOT_IN_SHOT]
    assert env.queue.frame_requests == [] and env.enqueued == []


@pytest.mark.asyncio
async def test_review_stores_payload_and_issues_but_queues_nothing(env):
    result = await _process(env, [frames_reply("review")])

    assert result["storyboard_status"] == "review"
    assert env.runs.doc["issues"] == [ISSUE] and env.runs.doc["storyboard"] is not None
    assert env.enqueued == []


@pytest.mark.asyncio
async def test_blocked_stores_issues_and_queues_nothing(env):
    result = await _process(env, [frames_reply("blocked")])

    assert result["storyboard_status"] == "blocked"
    assert env.runs.doc["status"] == "blocked" and env.runs.doc["issues"] == [ISSUE]
    assert "storyboard" not in env.runs.doc
    assert env.enqueued == []


@pytest.mark.asyncio
async def test_schema_failure_marks_failed_keeps_raw_reply_and_draws_nothing(env):
    bad = frames_reply()
    del bad["payload"]["frames"][0]["visual_instruction"]
    result = await _process(env, [bad])

    assert result["status"] == "failed"
    doc = env.runs.doc
    assert doc["status"] == "failed" and doc["error"]["stage"] == "rc3_storyboard"
    assert "schema" in doc["error"]["message"]
    saved = env.uploads[PREFIX]
    assert saved["response"]["payload"]["frames"][0]["shot_id"] == "SH1" and saved["error"]
    assert env.queue.failures[0][0] == "provider_error"
    assert env.enqueued == []


@pytest.mark.asyncio
async def test_uses_the_runs_model_and_records_it(env):
    env.runs.run["model"] = {"provider": "anthropic", "model": "claude-test"}
    await _process(env, [frames_reply()])

    call = env.provider.calls[0]
    assert call["model"] == "claude-test" and "schema_format" not in call
    assert env.runs.doc["model"] == {"provider": "anthropic", "model": "claude-test"}


@pytest.mark.asyncio
async def test_payload_is_exactly_the_five_inputs_with_brief_unchanged(env):
    await _process(env, [frames_reply()])

    call = env.provider.calls[0]
    payload = json.loads(call["prompt"])
    assert set(payload) == {"script", "direction", "assets", "brief", "provider_profile"}
    assert payload["brief"] == {"style": "ink"}
    assert payload["provider_profile"]["verified"] is True
    assert payload["provider_profile"]["reference_limit"] == 10
    assert call["meta"] == {"stage": "rc3_storyboard", "prompt_version": "v2"}


@pytest.mark.asyncio
async def test_call_recorded_under_storyboard_prefix(env):
    await _process(env, [frames_reply()])

    calls = env.runs.doc["calls"]
    assert [c["s3Key"] for c in calls] == [PREFIX]
    assert calls[0]["stage"] == "rc3_storyboard" and calls[0]["status"] == "ok"
    assert env.uploads[PREFIX]["response"]["status"] == "ready"


@pytest.mark.asyncio
async def test_a_frame_that_cannot_be_queued_is_reported_not_fatal(env):
    env.queue.fail_shots = {"SH1"}
    result = await _process(env, [frames_reply()])

    assert result["status"] == "completed"
    assert result["frames_not_queued"] == ["SH1"] and env.enqueued == []
    shot_id, fields = env.runs.frames[0]
    assert shot_id == "SH1" and fields["status"] == "failed" and fields["order"] == 0
    assert "Could not queue" in fields["error"]


@pytest.mark.asyncio
async def test_missing_documents_fail_before_calling_provider(env):
    env.runs.direction = None
    result = await _process(env, [])

    assert result["status"] == "failed" and env.provider.calls == []
    assert env.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
async def test_missing_run_model_fails_before_calling_provider(env):
    env.runs.run["model"] = None
    result = await _process(env, [])

    assert result["status"] == "failed" and env.provider.calls == []


@pytest.mark.asyncio
async def test_unsupported_provider_fails(env):
    env.runs.run["model"] = {"provider": "openai", "model": "gpt"}
    result = await _process(env, [])

    assert result["status"] == "failed" and env.provider.calls == []


@pytest.mark.asyncio
async def test_missing_gemini_key_fails(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "gemini_api_key", "")
    result = await _process(env, [])

    assert result["status"] == "failed"
    assert "Gemini API key" in env.queue.failures[0][1]


@pytest.mark.asyncio
async def test_script_edited_mid_job_fails_closed_and_queues_no_frames(env):
    env.runs.run["views"] = {"scriptDigest": "d1"}

    result = await _process(env, [frames_reply()])

    assert result["status"] == "failed"
    assert env.runs.doc["status"] == "failed" and "script_changed" in env.runs.doc["error"]["message"]
    assert "storyboard" not in env.runs.doc and "storyboardDigest" not in env.runs.doc
    assert env.queue.frame_requests == [] and env.enqueued == []
    assert env.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
async def test_direction_edited_mid_job_fails_closed_and_queues_no_frames(env):
    env.runs.direction["directionDigest"] = "edited"
    env.runs.doc["directionDigest"] = "dd"  # pinned at submit

    result = await _process(env, [frames_reply()])

    assert result["status"] == "failed"
    assert (
        env.runs.doc["status"] == "failed"
        and "direction_changed" in env.runs.doc["error"]["message"]
    )
    assert "storyboard" not in env.runs.doc and "storyboardDigest" not in env.runs.doc
    assert env.queue.frame_requests == [] and env.enqueued == []

@pytest.mark.asyncio
async def test_unexpected_crash_fails_job_and_doc_instead_of_hanging(env, monkeypatch):
    # The task wrapper only logs; an uncaught crash used to leave the job GENERATING and
    # the doc in progress, so the stage loaded forever.
    def boom(*args, **kwargs):
        raise IndexError("list index out of range")

    monkeypatch.setattr(handler, "call_stage", boom)
    result = await _process(env, [frames_reply()])

    assert result["status"] == "failed"
    assert env.runs.doc["status"] == "failed"
    assert "IndexError" in env.runs.doc["error"]["message"]
    assert env.queue.failures == [("internal_error", "IndexError: list index out of range")]


def _earlier_storyboard(runs, **frame_changes):
    """An earlier storyboard whose SH1 frame is approved and drawn from the same inputs."""
    frame = frames_reply()["payload"]["frames"][0]
    sb = {"id": "sb-0", "storyboard": {"frames": [frame]}}
    request = rc3_storyboard.frame_request(frame, runs.direction["assetSources"])
    done = {
        "shotId": "SH1",
        "order": 0,
        "status": "done",
        "prompt": request["prompt"],
        "references": request["references"],
        # Merge of integration/rc4-redesign: a #1027 frame records what carry compares in ``inputReferences``.
        "inputReferences": request["references"],
        "stylePrompt": "",
        "aspectRatio": rc3_storyboard.DEFAULT_ASPECT,
        "imageKey": "old.png",
        "imageUrl": "https://cdn/old.png",
        "approval": {"imageKey": "old.png", "storyboardDigest": "old"},
        "costUsd": 0.04,
        "jobId": "frame-old",
        **frame_changes,
    }
    runs.earlier.append((sb, [done]))


@pytest.mark.asyncio
@pytest.mark.per_shot_currency  # merge of integration/rc4-redesign: sandbox #1027, off by default
async def test_identical_approved_frame_is_carried_with_no_job(env):
    _earlier_storyboard(env.runs)
    result = await _process(env, [frames_reply()])

    assert result["frames_carried"] == ["SH1"] and result["frames_queued"] == []
    assert env.queue.frame_requests == [] and env.enqueued == []
    (shot_id, doc), = env.runs.carried
    assert doc["imageKey"] == "old.png" and doc["approval"]["imageKey"] == "old.png"
    assert doc["approval"]["storyboardDigest"] == env.runs.doc["storyboardDigest"]
    assert doc["carriedFrom"] == {"storyboardId": "sb-0"}
    assert "costUsd" not in doc and "jobId" not in doc


@pytest.mark.asyncio
async def test_changed_or_unapproved_frame_is_drawn_not_carried(env):
    _earlier_storyboard(env.runs, prompt="Different. text")
    result = await _process(env, [frames_reply()])
    assert result["frames_carried"] == [] and result["frames_queued"] == ["SH1"]

    env.runs.earlier.clear()
    env.runs.carried.clear()
    env.queue.frame_requests.clear()
    _earlier_storyboard(env.runs, approval=None)
    env.queue.job.status = JobStatus.PENDING
    result = await _process(env, [frames_reply()])
    assert result["frames_carried"] == [] and env.runs.carried == []
