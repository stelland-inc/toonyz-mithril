"""#1044 step 6 - RC3 music handler: track doc, bookings, failure, cancel; and the route."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_gate
from app.api.routes import rc3_music_jobs as route
from app.models.job import JobStatus, JobType, Rc3MusicJobSubmitRequest
from app.providers.llm.base import Usage
from app.services.firestore import Rc3StoryboardRefused
from app.workers.handlers import rc3_music_generation as handler

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

USER = SimpleNamespace(uid="u1")
BRIEF = {"prompt": "Soft piano rising to strings, sparse.", "mood": ["calm", "tense"]}


def make_job(length=33.2):
    return SimpleNamespace(
        id="music-1234567890",
        project_id="proj-1",
        rc3_run_id="run-1",
        rc3_direction_id="dir-1",
        rc3_storyboard_id="sb-1",
        rc3_plan_id="plan-1",
        rc3_music_length_sec=length,
        rc3_music_shots=None,
        user_id="u1",
        type=JobType.RC3_MUSIC,
        status=JobStatus.PENDING,
        cancellation_requested=False,
    )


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
        self.run = {"script": {"scenes": [{"purpose": "시작"}, {"purpose": "반전"}]}}
        self.writes = []

    async def get_run(self, project_id, run_id):
        return self.run

    async def update_music_track(self, project_id, run_id, direction_id, storyboard_id, plan_id, track_id, fields):
        assert (plan_id, track_id) == ("plan-1", "music-1234567890")
        self.writes.append(fields)

    def track(self):
        merged = {}
        for fields in self.writes:
            merged.update(fields)
        return merged


class Env:
    pass


@pytest.fixture
def env(monkeypatch):
    e = Env()
    e.bookings = []
    e.uploads = []
    e.briefs = []
    e.composed = []
    e.brief_error = None
    e.compose_error = None
    e.reply = BRIEF
    e.runs = FakeRuns()
    e.job = make_job()
    e.queue = FakeQueue(e.job)

    async def brief(purposes, length_sec, api_key, **timed):
        e.timed = timed
        e.briefs.append((purposes, length_sec))
        if e.brief_error:
            raise e.brief_error
        return e.reply, Usage(input_tokens=1000, output_tokens=100, total_tokens=1100)

    async def compose(prompt, length_sec, api_key):
        e.composed.append((prompt, length_sec))
        if e.compose_error:
            raise e.compose_error
        return b"mp3-bytes"

    async def upload(key, data, *, content_type="application/octet-stream", bucket=None):
        e.uploads.append((key, data, content_type))
        return f"https://cdn/{key}"

    async def book(job, provider_id, cost_usd, *, estimated=False):
        e.bookings.append((provider_id, cost_usd))

    settings = SimpleNamespace(
        gemini_api_key="g",
        elevenlabs_api_key="e",
        elevenlabs_music_cost_per_min=0.15,
        rc4_music_scene_times_enabled=False,
        rc4_story_music_enabled=False,
        rc4_music_per_clip_enabled=False,
        rc4_music_sections_enabled=False,
    )
    e.settings = settings
    monkeypatch.setattr(handler, "get_settings", lambda: settings)
    monkeypatch.setattr(handler, "_write_brief", brief)
    monkeypatch.setattr(handler, "_compose", compose)
    monkeypatch.setattr(handler.s3, "upload_binary_object", upload)
    monkeypatch.setattr(handler, "book_rc3_cost", book)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: e.runs)
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: e.queue)
    return e


@pytest.mark.asyncio
async def test_happy_path_writes_a_completed_track_and_books_both_calls(env):
    result = await handler.process_rc3_music("music-1234567890")

    assert result["status"] == "completed"
    assert env.briefs == [(["시작", "반전"], 34)]
    assert env.composed == [(BRIEF["prompt"], 34)]
    key = "projects/proj-1/rc3/run-1/music/music-1234567890.mp3"
    assert env.uploads == [(key, b"mp3-bytes", "audio/mpeg")]
    track = env.runs.track()
    assert track["status"] == "completed" and track["audioKey"] == key
    assert track["prompt"] == BRIEF["prompt"] and track["mood"] == ["calm", "tense"]
    assert track["lengthSec"] == 34 and track["model"] == "music_v2_5"
    assert track["costUsd"] == pytest.approx(34 / 60 * 0.15)
    assert [b[0] for b in env.bookings] == ["gemini_text", "elevenlabs_music"]
    assert env.bookings[1][1] == pytest.approx(0.085)
    assert env.queue.statuses[-1] == JobStatus.COMPLETED and env.queue.failures == []


@pytest.mark.asyncio
async def test_the_brief_is_told_when_each_scene_plays_with_the_switch(env):
    """Steps 6-7 audit, gap 10."""
    await handler.process_rc3_music("music-1234567890")
    assert env.timed == {}
    env.settings.rc4_music_scene_times_enabled = True
    for scene, sec in zip(env.runs.run["script"]["scenes"], (10, 24), strict=False):
        scene["estimated_duration_sec"] = sec
    await handler.process_rc3_music("music-1234567890")
    assert env.timed == {"timed": True} and env.briefs[-1][0][0] == "(0-10 s) 시작"


@pytest.mark.asyncio
async def test_a_string_reply_is_parsed_too(env):
    env.reply = json.dumps(BRIEF)
    assert (await handler.process_rc3_music("music-1234567890"))["status"] == "completed"


@pytest.mark.asyncio
async def test_composition_failure_fails_the_track_and_books_no_track(env):
    env.compose_error = RuntimeError("ElevenLabs Music error 502: down")

    result = await handler.process_rc3_music("music-1234567890")

    assert result["status"] == "failed"
    track = env.runs.track()
    assert track["status"] == "failed" and track["error"]["code"] == "provider_error"
    assert "audioKey" not in track and env.uploads == []
    # The Gemini call was billed; the track was not.
    assert [b[0] for b in env.bookings] == ["gemini_text"]
    assert env.queue.failures[0][0] == "provider_error"


@pytest.mark.asyncio
async def test_brief_failure_books_nothing_and_never_composes(env):
    env.brief_error = RuntimeError("boom")

    result = await handler.process_rc3_music("music-1234567890")

    assert result["status"] == "failed" and env.bookings == [] and env.composed == []
    assert env.runs.track()["status"] == "failed"


@pytest.mark.asyncio
async def test_an_unusable_brief_fails_without_composing(env):
    env.reply = {"prompt": "  ", "mood": []}

    result = await handler.process_rc3_music("music-1234567890")

    assert result["status"] == "failed" and env.composed == []
    assert [b[0] for b in env.bookings] == ["gemini_text"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tweak",
    [
        lambda e: setattr(e.settings, "gemini_api_key", ""),
        lambda e: setattr(e.settings, "elevenlabs_api_key", ""),
        lambda e: setattr(e.runs, "run", {"script": {"scenes": []}}),
    ],
)
async def test_refusals_are_invalid_request_and_call_nothing(env, tweak):
    tweak(env)

    result = await handler.process_rc3_music("music-1234567890")

    assert result["status"] == "failed"
    assert env.queue.failures[0][0] == "invalid_request"
    assert env.briefs == [] and env.composed == [] and env.bookings == []


@pytest.mark.asyncio
async def test_cancel_before_composition_stops_and_books_nothing_for_the_track(env):
    env.job.cancellation_requested = True

    result = await handler.process_rc3_music("music-1234567890")

    assert result["status"] == "cancelled"
    assert env.runs.track()["status"] == "cancelled"
    assert env.composed == [] and env.queue.statuses[-1] == JobStatus.CANCELLED


@pytest.mark.asyncio
async def test_a_missing_job_is_reported(monkeypatch):
    class Empty:
        async def get_job(self, job_id):
            return None

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: Empty())
    assert (await handler.process_rc3_music("x"))["status"] == "error"


# --- route ----------------------------------------------------------------------------


def request(**extra):
    base = dict(
        project_id="p", run_id="r", direction_id="d", storyboard_id="s", plan_id="plan-1", length_sec=30
    )
    base.update(extra)
    return Rc3MusicJobSubmitRequest(**base)


class _RouteQueue:
    def __init__(self, job=None, refuse=None):
        self.created = []
        self.job = job
        self.refuse = refuse
        self.cancelled = []
        self.can_cancel = True

    async def create_rc3_music_job(self, req, user_id):
        if self.refuse:
            raise self.refuse
        self.created.append((req, user_id))
        return SimpleNamespace(id="job-1", status=JobStatus.PENDING, created_at=datetime.now(UTC))

    async def get_job(self, job_id):
        return self.job

    async def mark_cancellation_requested(self, job_id):
        self.cancelled.append(job_id)
        return self.can_cancel


class _Task:
    def __init__(self):
        self.queued = []

    async def kiq(self, job_id):
        self.queued.append(job_id)


@pytest.fixture
def task(monkeypatch):
    t = _Task()
    monkeypatch.setattr(route, "process_rc3_music_job", t)
    return t


@pytest.fixture
def gate():
    """Music has no switch of its own since intent/1080-rc3-switches-are-too-many-to-set: only RC3's kill-switch."""
    return None


def test_the_router_is_behind_the_rc3_kill_switch():
    assert route.router in rc3_gate.RC3_ROUTERS
    assert route.router.prefix == "/rc3-music-jobs"


@pytest.mark.asyncio
async def test_submit_creates_and_queues(monkeypatch, task, gate):
    queue = _RouteQueue()
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    response = await route.submit_rc3_music_job(request(), USER)

    assert response.job_id == "job-1" and queue.created[0][1] == "u1"
    assert task.queued == ["job-1"]


@pytest.mark.asyncio
async def test_refused_plan_is_404_and_queues_nothing(monkeypatch, task, gate):
    monkeypatch.setattr(
        route,
        "get_job_queue_service",
        lambda: _RouteQueue(refuse=Rc3StoryboardRefused("plan_not_found", "no")),
    )

    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_music_job(request(), USER)

    assert exc.value.status_code == 404 and task.queued == []


@pytest.mark.asyncio
async def test_status_and_cancel_reject_other_users_and_other_job_types(monkeypatch):
    other_user = SimpleNamespace(type=JobType.RC3_MUSIC, user_id="someone-else")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(other_user))
    for call in (route.get_rc3_music_job_status, route.cancel_rc3_music_job):
        with pytest.raises(HTTPException) as exc:
            await call("j", USER)
        assert exc.value.status_code == 403

    wrong_type = SimpleNamespace(type=JobType.RC3_CUT, user_id="u1")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(wrong_type))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_music_job_status("j", USER)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_cancel_marks_the_job_and_a_finished_job_is_409(monkeypatch):
    job = SimpleNamespace(type=JobType.RC3_MUSIC, user_id="u1", status=JobStatus.GENERATING)
    queue = _RouteQueue(job)
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)
    assert (await route.cancel_rc3_music_job("j", USER))["message"] == "Cancellation requested"
    assert queue.cancelled == ["j"]

    queue.can_cancel = False
    with pytest.raises(HTTPException) as exc:
        await route.cancel_rc3_music_job("j", USER)
    assert exc.value.status_code == 409
