"""#983 step 4 — RC3 video request route, submit guards and service guards."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_video_request_jobs as route
from app.models.job import JobStatus, JobType, Rc3VideoRequestJobSubmitRequest
from app.prompts.rc3 import contracts
from app.services import firestore as fs
from tests import rc3_sheet_pin_support as pin_support
from tests.rc3_lock_fakes import LockFakes
from app.services.firestore import JobQueueService, Rc3StoryboardRefused

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

USER = SimpleNamespace(uid="u1")
REQUEST = Rc3VideoRequestJobSubmitRequest(
    project_id="p", run_id="r", direction_id="d", storyboard_id="s", budget_usd=20
)
TESTS = contracts.ROOT / "tests"
SCRIPT = json.loads((TESTS / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((TESTS / "direction_fixture.json").read_text(encoding="utf-8"))


class _RouteQueue:
    def __init__(self, job=None, refuse=None):
        self.created = []
        self.job = job
        self.refuse = refuse

    async def create_rc3_video_request_job(self, request, user_id):
        if self.refuse:
            raise self.refuse
        self.created.append((request, user_id))
        return SimpleNamespace(id="job-1", status=JobStatus.PENDING, created_at=datetime.now(UTC))

    async def get_job(self, job_id):
        return self.job


class _Task:
    def __init__(self):
        self.queued = []

    async def kiq(self, job_id):
        self.queued.append(job_id)


@pytest.fixture
def task(monkeypatch):
    t = _Task()
    monkeypatch.setattr(route, "process_rc3_video_request_job", t)
    return t


@pytest.mark.asyncio
async def test_submit_creates_and_queues(monkeypatch, task):
    queue = _RouteQueue()
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    response = await route.submit_rc3_video_request_job(REQUEST, USER)

    assert response.job_id == "job-1" and queue.created[0][1] == "u1"
    assert task.queued == ["job-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, code",
    [
        ("storyboard_not_approved", 409),
        ("budget_unset", 409),
        ("script_changed", 409),
        ("direction_changed", 409),
        ("storyboard_not_found", 404),
        ("direction_not_found", 404),
    ],
)
async def test_refusal_maps_to_http_and_queues_nothing(monkeypatch, task, reason, code):
    queue = _RouteQueue(refuse=Rc3StoryboardRefused(reason, "nope"))
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_video_request_job(REQUEST, USER)

    assert exc.value.status_code == code and task.queued == []


@pytest.mark.asyncio
async def test_status_rejects_other_users_and_other_job_types(monkeypatch):
    other_user = SimpleNamespace(type=JobType.RC3_VIDEO_REQUEST, user_id="someone-else")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(other_user))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_video_request_job_status("j", USER)
    assert exc.value.status_code == 403

    wrong_type = SimpleNamespace(type=JobType.RC3_SCRIPT, user_id="u1")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(wrong_type))
    with pytest.raises(HTTPException) as exc:
        await route.get_rc3_video_request_job_status("j", USER)
    assert exc.value.status_code == 400


# --- service guards ---------------------------------------------------------------------


def _frame(shot="SH1", key="k1", digest="sd", prompt="S\n\nV"):
    return {
        "shotId": shot,
        "status": "done",
        "imageKey": key,
        "prompt": prompt,
        "approval": {"imageKey": key, "storyboardDigest": digest},
    }


class _FakeRuns(LockFakes):
    def __init__(self, frames=None, storyboard=None, direction=None, run=True, plans=None):
        self._init_locks()
        self.plans = plans or []
        self.run = {"script": SCRIPT, "model": {"provider": "gemini", "model": "m"}} if run else None
        self.direction = {"direction": DIRECTION, "directionDigest": "dd"} if direction is None else direction
        self.storyboard = (
            {
                "storyboardDigest": "sd",
                "directionDigest": "dd",
                "storyboard": {"frames": [{"shot_id": "SH1", "start_state": "S", "visual_instruction": "V"}]},
                "imageSettings": {"aspectRatio": "9:16"},
            }
            if storyboard is None
            else storyboard
        )
        self.frames = [_frame()] if frames is None else frames
        self.created = []
        self.run_updates = []

    async def update_run(self, project_id, run_id, fields):
        self.run_updates.append(fields)

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_direction(self, project_id, run_id, direction_id):
        return self.direction

    async def get_storyboard(self, project_id, run_id, direction_id, storyboard_id):
        return self.storyboard

    async def list_frames(self, project_id, run_id, direction_id, storyboard_id):
        return self.frames

    async def get_video_doc(self, project_id):
        return {"aspectRatio": "9:16"}

    async def get_project(self, project_id):
        return {"aspectRatio": "16:9"}

    async def list_video_plans(self, project_id, run_id, direction_id, storyboard_id):
        return self.plans

    async def create_video_plan(
        self, project_id, run_id, direction_id, storyboard_id, plan_id, data
    ):
        self.created.append((storyboard_id, plan_id, data))


class _FakeJobRef:
    def __init__(self):
        self.docs = []

    async def set(self, doc):
        self.docs.append(doc)


def _service(monkeypatch, runs):
    ref = _FakeJobRef()
    service = JobQueueService.__new__(JobQueueService)  # no Firestore client needed
    service._job_ref = lambda job_id: ref
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    return service, ref


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "runs, reason",
    [
        (_FakeRuns(run=False), "direction_not_found"),
        (_FakeRuns(frames=[]), "storyboard_not_approved"),
        (_FakeRuns(frames=[_frame(key="k1", prompt="drawn from older text")]), "storyboard_not_approved"),
        (
            _FakeRuns(direction={"direction": DIRECTION, "directionDigest": "changed"}),
            "direction_changed",
        ),
    ],
)
async def test_create_refuses_unapproved_or_stale_storyboard(monkeypatch, runs, reason):
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(REQUEST, "u1")

    assert exc.value.reason == reason
    assert ref.docs == [] and runs.created == [] and runs.run_updates == []


@pytest.mark.asyncio
@pytest.mark.parametrize("budget", [0, -1, float("nan"), float("inf")])
async def test_create_refuses_a_cap_that_is_not_a_positive_number(monkeypatch, budget):
    runs = _FakeRuns()
    service, ref = _service(monkeypatch, runs)
    request = REQUEST.model_copy(update={"budget_usd": budget})

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(request, "u1")

    assert exc.value.reason == "budget_unset" and ref.docs == []


@pytest.mark.asyncio
async def test_create_records_aspect_cap_and_running_plan_doc(monkeypatch):
    runs = _FakeRuns()
    service, ref = _service(monkeypatch, runs)

    job = await service.create_rc3_video_request_job(REQUEST, "u1")

    assert job.type == JobType.RC3_VIDEO_REQUEST
    assert (job.rc3_run_id, job.rc3_direction_id, job.rc3_storyboard_id) == ("r", "d", "s")
    assert job.rc3_plan_id == job.id
    assert ref.docs[0]["rc3_plan_id"] == job.id
    storyboard_id, plan_id, data = runs.created[0]
    assert (storyboard_id, plan_id) == ("s", job.id)
    assert data["status"] == "running" and data["budgetUsd"] == 20
    assert data["aspectRatio"] == "9:16" and data["frameAspectRatio"] == "9:16"
    assert data["storyboardDigest"] == "sd" and data["createdBy"] == "u1"
    assert data["model"] == {"provider": "gemini", "model": "m"}


@pytest.mark.asyncio
async def test_create_keeps_the_cap_on_the_run_and_a_new_cap_replaces_it(monkeypatch):
    runs = _FakeRuns()
    service, _ = _service(monkeypatch, runs)

    await service.create_rc3_video_request_job(REQUEST, "u1")
    await service.create_rc3_video_request_job(REQUEST.model_copy(update={"budget_usd": 7.5}), "u1")

    assert runs.run_updates == [{"lastBudgetUsd": 20}, {"lastBudgetUsd": 7.5}]


def test_request_auto_is_optional_and_checks_the_trigger():
    assert REQUEST.auto is None
    ok = Rc3VideoRequestJobSubmitRequest(
        project_id="p", run_id="r", direction_id="d", storyboard_id="s", budget_usd=1,
        auto={"trigger": "storyboard_approval"},
    )
    assert ok.auto.trigger == "storyboard_approval"
    with pytest.raises(ValueError):
        Rc3VideoRequestJobSubmitRequest(
            project_id="p", run_id="r", direction_id="d", storyboard_id="s", budget_usd=1,
            auto={"trigger": "nope"},
        )


# --- clip route and service guards (step 6) ---------------------------------------------

from app.api.routes import rc3_clip_jobs as clip_route  # noqa: E402
from app.models.job import Rc3ClipJobSubmitRequest  # noqa: E402

CLIP_REQUEST = Rc3ClipJobSubmitRequest(
    project_id="p",
    run_id="r",
    direction_id="d",
    storyboard_id="s",
    plan_id="plan",
    shot_id="SH1",
    chain=True,
)


class _ClipRouteQueue(_RouteQueue):
    async def create_rc3_clip_job(self, request, user_id):
        return await self.create_rc3_video_request_job(request, user_id)


@pytest.fixture
def clip_task(monkeypatch):
    t = _Task()
    monkeypatch.setattr(clip_route, "process_rc3_clip_job", t)
    return t


@pytest.mark.asyncio
async def test_clip_submit_creates_and_queues(monkeypatch, clip_task):
    queue = _ClipRouteQueue()
    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: queue)

    response = await clip_route.submit_rc3_clip_job(CLIP_REQUEST, USER)

    assert response.job_id == "job-1" and queue.created[0][0].chain is True
    assert clip_task.queued == ["job-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, code",
    [
        ("plan_not_ready", 409),
        ("script_changed", 409),
        ("direction_changed", 409),
        ("storyboard_not_approved", 409),
        ("clip_generating", 409),
        ("plan_not_found", 404),
        ("shot_not_found", 404),
    ],
)
async def test_clip_refusal_maps_to_http_and_queues_nothing(monkeypatch, clip_task, reason, code):
    queue = _ClipRouteQueue(refuse=Rc3StoryboardRefused(reason, "nope"))
    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await clip_route.submit_rc3_clip_job(CLIP_REQUEST, USER)

    assert exc.value.status_code == code and clip_task.queued == []


@pytest.mark.asyncio
async def test_clip_status_rejects_other_users_and_other_job_types(monkeypatch):
    other_user = SimpleNamespace(type=JobType.RC3_CLIP, user_id="someone-else")
    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: _RouteQueue(other_user))
    with pytest.raises(HTTPException) as exc:
        await clip_route.get_rc3_clip_job_status("j", USER)
    assert exc.value.status_code == 403

    wrong_type = SimpleNamespace(type=JobType.RC3_FRAME, user_id="u1")
    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: _RouteQueue(wrong_type))
    with pytest.raises(HTTPException) as exc:
        await clip_route.get_rc3_clip_job_status("j", USER)
    assert exc.value.status_code == 400


class _ClipRuns(_FakeRuns):
    def __init__(self, plan="ready", clips=None, **kwargs):
        super().__init__(**kwargs)
        self.plan = (
            {
                "status": "ready",
                "storyboardDigest": "sd",
                "plan": {
                    "jobs": [
                        {"job_id": f"VJ-{s}", "shot_ids": [s]} for s in ("SH1", "SH2", "SH3")
                    ]
                },
            }
            if plan == "ready"
            else plan
        )
        self.clips = clips or []
        self.upserts = []

    async def get_video_plan(self, project_id, run_id, direction_id, storyboard_id, plan_id):
        return self.plan

    async def list_clips(self, project_id, run_id, direction_id, storyboard_id, plan_id):
        return self.clips

    async def upsert_clip(self, project_id, run_id, direction_id, storyboard_id, plan_id, shot_id, fields):
        self.upserts.append((shot_id, fields))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "runs, reason",
    [
        (_ClipRuns(plan=None), "plan_not_found"),
        (_ClipRuns(plan={"status": "failed", "plan": {"jobs": []}}), "plan_not_ready"),
        (_ClipRuns(frames=[_frame(prompt="drawn from older text")]), "storyboard_not_approved"),
        (
            _ClipRuns(storyboard={"storyboardDigest": "new", "storyboard": {"frames": [{"shot_id": "SH1", "start_state": "S", "visual_instruction": "V"}]}}),
            "storyboard_not_approved",
        ),
        (_ClipRuns(clips=[{"shotId": "SH1", "status": "generating"}]), "clip_generating"),
    ],
)
async def test_clip_create_refusals(monkeypatch, runs, reason):
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == reason and ref.docs == [] and runs.upserts == []


@pytest.mark.asyncio
async def test_clip_create_refuses_a_shot_outside_the_plan(monkeypatch):
    runs = _ClipRuns()
    service, _ = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(
            CLIP_REQUEST.model_copy(update={"shot_id": "SH9"}), "u1"
        )

    assert exc.value.reason == "shot_not_found"


@pytest.mark.asyncio
async def test_generate_queues_missing_and_failed_later_shots_only(monkeypatch):
    runs = _ClipRuns(
        clips=[
            {"shotId": "SH1", "status": "done"},
            {"shotId": "SH2", "status": "failed"},
            {"shotId": "SH3", "status": "done"},
        ]
    )
    service, ref = _service(monkeypatch, runs)

    job = await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert job.type == JobType.RC3_CLIP
    assert (job.rc3_plan_id, job.rc3_shot_id, job.rc3_chain) == ("plan", "SH1", True)
    queued = {shot: fields for shot, fields in runs.upserts}
    assert set(queued) == {"SH1", "SH2"}
    assert queued["SH1"]["jobId"] == job.id and queued["SH1"]["status"] == "queued"
    assert queued["SH2"]["jobId"] is None and queued["SH2"]["jobKey"] == "VJ-SH2"


@pytest.mark.asyncio
async def test_redo_queues_only_its_own_shot(monkeypatch):
    runs = _ClipRuns(clips=[{"shotId": "SH1", "status": "done"}])
    service, _ = _service(monkeypatch, runs)

    job = await service.create_rc3_clip_job(
        CLIP_REQUEST.model_copy(update={"chain": False}), "u1"
    )

    assert [s for s, _ in runs.upserts] == ["SH1"] and job.rc3_chain is False


def _three_shot_storyboard(digest="sd", edited=None):
    edited = edited or {}
    return {
        "storyboardDigest": digest,
        "directionDigest": "dd",
        "storyboard": {
            "frames": [
                {"shot_id": s, "start_state": edited.get(s, f"S-{s}"), "visual_instruction": f"V-{s}"}
                for s in ("SH1", "SH2", "SH3")
            ]
        },
    }


def _text(shot, start=None):
    return f"{start or 'S-' + shot}\n\nV-{shot}"


def _three_frames(redrawn=None):
    frames = []
    for s in ("SH1", "SH2", "SH3"):
        if redrawn and s in redrawn:
            frames.append(_frame(shot=s, key="k2", prompt=_text(s, redrawn[s])))
        else:
            frames.append(_frame(shot=s, key="k1", prompt=_text(s)))
    return frames


def _new_plan():
    runs = _ClipRuns()
    runs.plan["framePrompts"] = {s: _text(s) for s in ("SH1", "SH2", "SH3")}
    return runs


@pytest.mark.asyncio
async def test_clip_create_accepts_a_new_plan_after_a_frame_edit_once_the_frame_is_reapproved(monkeypatch):
    # #1026 R3: shot SH2's text was edited (digest moved) and its frame redrawn and approved.
    runs = _new_plan()
    runs.storyboard = _three_shot_storyboard("sd2", {"SH2": "S2-new"})
    runs.frames = _three_frames({"SH2": "S2-new"})
    service, _ = _service(monkeypatch, runs)

    job = await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert job.type == JobType.RC3_CLIP


@pytest.mark.asyncio
async def test_clip_create_still_refuses_a_new_plan_while_the_edited_frame_is_unapproved(monkeypatch):
    runs = _new_plan()
    runs.storyboard = _three_shot_storyboard("sd2", {"SH2": "S2-new"})
    runs.frames = _three_frames()  # SH2 still drawn from the older text
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == "storyboard_not_approved" and ref.docs == []


def _noted_runs():
    """New plan, SH2's frame text edited, its frame redrawn and approved: SH2 carries the note."""
    runs = _new_plan()
    runs.storyboard = _three_shot_storyboard("sd2", {"SH2": "S2-new"})
    runs.frames = _three_frames({"SH2": "S2-new"})
    return runs


@pytest.mark.asyncio
async def test_clip_create_refuses_the_noted_shot_with_frame_text_changed(monkeypatch):
    # #1026 R4 (S9 block): shot SH2 waits for the PD to edit, reset or keep its prompt.
    runs = _noted_runs()
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST.model_copy(update={"shot_id": "SH2"}), "u1")

    assert exc.value.reason == "frame_text_changed" and ref.docs == [] and runs.upserts == []


@pytest.mark.asyncio
async def test_clip_create_renders_other_shots_and_a_chain_skips_the_noted_one(monkeypatch):
    runs = _noted_runs()
    service, _ = _service(monkeypatch, runs)

    await service.create_rc3_clip_job(CLIP_REQUEST, "u1")  # SH1, chain on

    assert [s for s, _ in runs.upserts] == ["SH1", "SH3"]


@pytest.mark.asyncio
async def test_clip_create_accepts_the_shot_once_its_pin_is_refreshed(monkeypatch):
    runs = _noted_runs()
    runs.plan["framePrompts"]["SH2"] = _text("SH2", "S2-new")  # keep / edit / reset wrote this
    service, _ = _service(monkeypatch, runs)

    job = await service.create_rc3_clip_job(CLIP_REQUEST.model_copy(update={"shot_id": "SH2"}), "u1")

    assert job.type == JobType.RC3_CLIP


@pytest.mark.asyncio
async def test_clip_create_refuses_an_old_plan_after_a_frame_edit(monkeypatch):
    runs = _ClipRuns()  # no framePrompts: today's digest rule
    runs.storyboard = _three_shot_storyboard("sd2", {"SH2": "S2-new"})
    runs.frames = _three_frames({"SH2": "S2-new"})
    service, _ = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == "storyboard_not_approved"


# --- #995: a direction made from an edited-away script is refused ---------------------------


def _stale(runs):
    runs.run["views"] = {"scriptDigest": "new"}
    runs.direction["scriptDigest"] = "old"
    return runs


@pytest.mark.asyncio
async def test_video_request_create_refuses_a_direction_from_an_older_script(monkeypatch):
    runs = _stale(_FakeRuns())
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(REQUEST, "u1")

    assert exc.value.reason == "script_changed" and ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_clip_create_refuses_a_direction_from_an_older_script(monkeypatch):
    runs = _stale(_ClipRuns())
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == "script_changed" and ref.docs == [] and runs.upserts == []


@pytest.mark.asyncio
async def test_clip_create_needs_the_direction(monkeypatch):
    runs = _ClipRuns()
    runs.direction = None
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == "direction_not_found"


# --------------------------------------------------------------------------- #996 D8


@pytest.mark.asyncio
async def test_clip_create_refuses_a_storyboard_from_an_older_direction(monkeypatch):
    runs = _ClipRuns()
    runs.storyboard["directionDigest"] = "old"  # the direction was edited since (now "dd")
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == "direction_changed" and ref.docs == [] and runs.upserts == []


# --------------------------------------------------------------------------- #998 prompt edit

import copy  # noqa: E402

from app.models.job import Rc3PromptEditRequest  # noqa: E402
from app.services.firestore import Rc3PromptEditRefused, Rc3RunService  # noqa: E402

EDITOR = {"id": "u1", "name": "PD"}
SHOTS = ("SH1", "SH2")


def _plan_doc(**overrides):
    doc = {
        "status": "ready",
        "storyboardDigest": "sd",
        "plan": {"jobs": [{"job_id": f"VJ-{s}", "shot_ids": [s]} for s in SHOTS]},
        "generation": {
            "jobs": [
                {"job_id": f"VJ-{s}", "shot_ids": [s], "provider_prompt": f"Prompt {s}."}
                for s in SHOTS
            ]
        },
    }
    doc.update(overrides)
    return doc


class _EditService:
    def __init__(self):
        self.run = {"views": {"scriptDigest": "s0"}}
        self.direction = {"scriptDigest": "s0", "directionDigest": "dd"}
        self.storyboard = {"storyboardDigest": "sd", "directionDigest": "dd"}
        self.plan = _plan_doc()
        self.clips = []
        self.calls = []
        self.refuse = None

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_direction(self, *ids):
        return self.direction

    async def get_storyboard(self, *ids):
        return self.storyboard

    async def get_video_plan(self, *ids):
        return self.plan

    async def list_clips(self, *ids):
        return self.clips

    async def apply_prompt_edit(self, *args, **kwargs):
        if self.refuse:
            raise Rc3PromptEditRefused(self.refuse, self.refuse)
        self.calls.append(args)
        self.kwargs = kwargs
        return args[5] + 1


@pytest.fixture
def edit_env(monkeypatch):
    service = _EditService()
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    return service


def _edit_request(**overrides):
    fields = dict(
        project_id="p", run_id="r", direction_id="d", storyboard_id="s", plan_id="plan",
        editor=EDITOR, base_revision=0, shot_id="SH1", prompt="New prompt.",
    )
    fields.update(overrides)
    return Rc3PromptEditRequest(**fields)


async def _refusal(**overrides):
    with pytest.raises(HTTPException) as exc:
        await route.edit_rc3_video_prompt(_edit_request(**overrides), USER)
    return exc.value


@pytest.mark.asyncio
async def test_edit_accepted_returns_the_new_revision_and_passes_the_new_generation(edit_env):
    response = await route.edit_rc3_video_prompt(_edit_request(reason="tone"), USER)

    assert response.prompt_revision == 1 and response.edits_appended == 1
    (args,) = edit_env.calls
    assert args[3:6] == ("s", "plan", 0)
    assert [j["provider_prompt"] for j in args[6]["jobs"]] == ["New prompt.", "Prompt SH2."]
    assert args[7][0]["kind"] == "edit" and args[8] == EDITOR and args[9] == "tone"


@pytest.mark.asyncio
async def test_edit_stale_revision_is_409_plan_changed(edit_env):
    edit_env.plan["promptRevision"] = 3
    exc = await _refusal(base_revision=2)
    assert exc.status_code == 409 and exc.detail["code"] == "plan_changed"
    assert edit_env.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [{"status": s} for s in ("review", "blocked", "failed", "running")]
    + [{"generation": None}, {"plan": None}],
)
async def test_edit_not_ready_plan_is_409_not_editable(edit_env, change):
    edit_env.plan.update(change)
    exc = await _refusal()
    assert exc.status_code == 409 and exc.detail["code"] == "plan_not_editable"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_stale_storyboard_direction_or_script_is_409(edit_env):
    edit_env.plan["storyboardDigest"] = "old"
    exc = await _refusal()
    assert exc.status_code == 409 and exc.detail["code"] == "storyboard_changed"
    edit_env.plan["storyboardDigest"] = "sd"

    edit_env.storyboard["directionDigest"] = "older"
    exc = await _refusal()
    assert exc.status_code == 409 and exc.detail["code"] == "direction_changed"
    edit_env.storyboard["directionDigest"] = "dd"

    edit_env.run["views"] = {"scriptDigest": "s1"}
    exc = await _refusal()
    assert exc.status_code == 409 and exc.detail["code"] == "script_changed"
    assert edit_env.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["queued", "submitting", "generating"])
async def test_edit_blocked_while_a_clip_is_in_flight(edit_env, state):
    edit_env.clips = [{"shotId": "SH2", "status": state}]
    exc = await _refusal()
    assert exc.status_code == 409 and exc.detail["code"] == "plan_busy"
    assert edit_env.calls == []

    edit_env.clips = [{"shotId": "SH2", "status": "done"}, {"shotId": "SH1", "status": "failed"}]
    await route.edit_rc3_video_prompt(_edit_request(), USER)
    assert len(edit_env.calls) == 1


@pytest.mark.asyncio
async def test_edit_empty_unknown_shot_and_unchanged_are_refused_and_write_nothing(edit_env):
    exc = await _refusal(prompt="   ")
    assert exc.status_code == 422 and exc.detail["code"] == "empty_text"
    exc = await _refusal(shot_id="SH9")
    assert exc.status_code == 404 and exc.detail["code"] == "shot_not_found"
    exc = await _refusal(prompt="Prompt SH1.")
    assert exc.status_code == 422 and exc.detail["code"] == "nothing_to_change"
    exc = await _refusal(shot_id=None)
    assert exc.status_code == 404 and exc.detail["code"] == "shot_not_found"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_failing_the_reply_check_is_422_check_failed_and_writes_nothing(
    edit_env, monkeypatch
):
    malformed = {"jobs": [{"job_id": "VJ-SH1", "shot_ids": ["SH1"], "provider_prompt": ""}]}
    monkeypatch.setattr(route.rc3_video, "apply_prompt_edit", lambda *a: (malformed, [{}]))
    exc = await _refusal()
    assert exc.status_code == 422 and exc.detail["code"] == "check_failed"
    assert exc.detail["errors"]
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_missing_plan_is_404(edit_env):
    edit_env.plan = None
    exc = await _refusal()
    assert exc.status_code == 404 and exc.detail["code"] == "plan_not_found"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, code",
    [("plan_changed", 409), ("plan_not_editable", 409), ("edit_limit", 409), ("plan_not_found", 404)],
)
async def test_edit_service_refusal_maps_to_http(edit_env, reason, code):
    edit_env.refuse = reason
    exc = await _refusal()
    assert exc.status_code == code and exc.detail["code"] == reason


@pytest.mark.asyncio
async def test_reset_before_any_edit_is_422_no_model_generation(edit_env):
    exc = await _refusal(reset="all", shot_id=None, prompt=None)
    assert exc.status_code == 422 and exc.detail["code"] == "no_model_generation"
    exc = await _refusal(reset="shot", prompt=None)
    assert exc.detail["code"] == "no_model_generation"
    exc = await _refusal(reset="shot", shot_id=None, prompt=None)
    assert exc.status_code == 404 and exc.detail["code"] == "shot_not_found"


@pytest.mark.asyncio
async def test_reset_all_and_shot_restore_the_model_generation(edit_env):
    model = copy.deepcopy(edit_env.plan["generation"])
    edited = copy.deepcopy(model)
    edited["jobs"][0]["provider_prompt"] = "changed"
    edit_env.plan.update(generation=edited, modelGeneration=model, promptRevision=4)

    response = await route.edit_rc3_video_prompt(
        _edit_request(reset="all", shot_id=None, prompt=None, base_revision=4), USER
    )
    assert response.prompt_revision == 5
    assert edit_env.calls[-1][6] == model and edit_env.calls[-1][7][0]["kind"] == "reset_all"

    await route.edit_rc3_video_prompt(
        _edit_request(reset="shot", prompt=None, base_revision=4), USER
    )
    assert edit_env.calls[-1][6] == model and edit_env.calls[-1][7][0]["kind"] == "reset_shot"


# --- #1026 S5: edit / reset / keep clear the shot's "frame text changed" note ---


def _edited_storyboard_env(edit_env):
    """A new plan pinned to the old text of SH1 and SH2; SH1's frame text was edited since."""
    edit_env.storyboard = {
        "storyboardDigest": "sd2",
        "directionDigest": "dd",
        "storyboard": {
            "frames": [
                {"shot_id": "SH1", "start_state": "S1-new", "visual_instruction": "V-SH1"},
                {"shot_id": "SH2", "start_state": "S-SH2", "visual_instruction": "V-SH2"},
            ]
        },
    }
    edit_env.plan["framePrompts"] = {"SH1": _text("SH1"), "SH2": _text("SH2")}


@pytest.mark.asyncio
async def test_edit_refreshes_only_the_edited_shots_frame_pin(edit_env):
    _edited_storyboard_env(edit_env)
    await route.edit_rc3_video_prompt(_edit_request(), USER)
    assert edit_env.kwargs["frame_prompts"] == {"SH1": _text("SH1", "S1-new")}


@pytest.mark.asyncio
async def test_keep_hands_on_who_the_plan_added_beside_the_shots_own_list(edit_env, monkeypatch):
    _edited_storyboard_env(edit_env)
    edit_env.plan["frameRefExtras"] = {"SH1": ["CHAR:LATE"], "SH2": ["CHAR:OTHER"]}
    given = []
    monkeypatch.setattr(route.rc3_video, "rebuild_reference_ids", lambda *a: given.append(a[2:]))
    await route.edit_rc3_video_prompt(_edit_request(reset="keep", prompt=None), USER)
    assert given == [("SH1", ["CHAR:LATE"])]


@pytest.mark.asyncio
async def test_keep_writes_one_keep_record_changes_no_prompt_and_refreshes_the_pin(edit_env):
    _edited_storyboard_env(edit_env)
    before = copy.deepcopy(edit_env.plan["generation"])

    response = await route.edit_rc3_video_prompt(
        _edit_request(reset="keep", prompt=None), USER
    )

    assert response.edits_appended == 1
    (args,) = edit_env.calls
    assert args[6] == before
    assert [(r["kind"], r["shotId"], r["before"], r["after"]) for r in args[7]] == [
        ("keep", "SH1", "Prompt SH1.", "Prompt SH1.")
    ]
    assert edit_env.kwargs["frame_prompts"] == {"SH1": _text("SH1", "S1-new")}
    assert edit_env.kwargs["source_ko_change"] is None


@pytest.mark.asyncio
async def test_keep_needs_a_shot_in_the_plan(edit_env):
    _edited_storyboard_env(edit_env)
    exc = await _refusal(reset="keep", prompt=None, shot_id=None)
    assert exc.status_code == 404 and exc.detail["code"] == "shot_not_found"
    exc = await _refusal(reset="keep", prompt=None, shot_id="SH9")
    assert exc.status_code == 404 and exc.detail["code"] == "shot_not_found"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_reset_shot_and_reset_all_refresh_the_pins(edit_env):
    _edited_storyboard_env(edit_env)
    model = copy.deepcopy(edit_env.plan["generation"])
    edited = copy.deepcopy(model)
    edited["jobs"][0]["provider_prompt"] = "changed"
    edit_env.plan.update(generation=edited, modelGeneration=model)

    await route.edit_rc3_video_prompt(_edit_request(reset="shot", prompt=None), USER)
    assert edit_env.kwargs["frame_prompts"] == {"SH1": _text("SH1", "S1-new")}

    await route.edit_rc3_video_prompt(
        _edit_request(reset="all", shot_id=None, prompt=None), USER
    )
    assert edit_env.kwargs["frame_prompts"] == {
        "SH1": _text("SH1", "S1-new"),
        "SH2": _text("SH2"),
    }


@pytest.mark.asyncio
async def test_old_plan_gets_no_pin_from_an_edit(edit_env):
    await route.edit_rc3_video_prompt(_edit_request(), USER)
    assert edit_env.kwargs["frame_prompts"] is None


# --- service transaction (fake Firestore) ---


class _Snap:
    def __init__(self, data):
        self.exists = data is not None
        self._data = data

    def to_dict(self):
        return copy.deepcopy(self._data)


class _Ref:
    def __init__(self, data):
        self.data = data

    async def get(self, transaction=None):
        return _Snap(self.data)


class _Txn:
    def __init__(self):
        self.updates = []

    def update(self, ref, fields):
        self.updates.append(fields)


def _txn_service(monkeypatch, plan):
    txn = _Txn()
    service = Rc3RunService.__new__(Rc3RunService)
    service.db = SimpleNamespace(transaction=lambda: txn)
    service._video_plan_ref = lambda *a: _Ref(plan)
    monkeypatch.setattr(fs.firestore, "async_transactional", lambda fn: (lambda t: fn(t)))
    return service, txn


_RECORD = {"kind": "edit", "shotId": "SH1", "jobId": "VJ-SH1", "before": "a", "after": "b"}


async def _apply(service, plan, base=0, source_ko_change=None):
    new = copy.deepcopy(plan["generation"] or _plan_doc()["generation"])
    new["jobs"][0]["provider_prompt"] = "New prompt."
    return await service.apply_prompt_edit(
        "p", "r", "d", "s", "plan", base, new, [_RECORD], EDITOR, "typo",
        source_ko_change=source_ko_change,
    )


@pytest.mark.asyncio
async def test_service_merges_frame_pins_in_the_same_write_and_skips_old_plans(monkeypatch):
    plan = _plan_doc(framePrompts={"SH1": "old1", "SH2": "old2"})
    service, txn = _txn_service(monkeypatch, plan)
    new = copy.deepcopy(plan["generation"])
    await service.apply_prompt_edit(
        "p", "r", "d", "s", "plan", 0, new, [_RECORD], EDITOR, None,
        frame_prompts={"SH1": "new1"},
    )
    assert txn.updates[0]["framePrompts"] == {"SH1": "new1", "SH2": "old2"}
    assert txn.updates[0]["promptRevision"] == 1  # one write carries both

    old_plan = _plan_doc()  # no framePrompts: stays on the digest rule
    service, txn = _txn_service(monkeypatch, old_plan)
    await service.apply_prompt_edit(
        "p", "r", "d", "s", "plan", 0, new, [_RECORD], EDITOR, None,
        frame_prompts={"SH1": "new1"},
    )
    assert "framePrompts" not in txn.updates[0]


@pytest.mark.asyncio
async def test_service_sets_model_copy_once_and_revision_goes_0_1_2(monkeypatch):
    plan = _plan_doc()  # no promptRevision field at all
    original = copy.deepcopy(plan["generation"])
    service, txn = _txn_service(monkeypatch, plan)

    assert await _apply(service, plan, base=0) == 1
    (fields,) = txn.updates
    assert fields["promptRevision"] == 1 and fields["edited"] is True
    assert fields["generation"]["jobs"][0]["provider_prompt"] == "New prompt."
    assert fields["modelGeneration"] == original
    (record,) = fields["edits"].values
    assert record["reason"] == "typo" and record["by"] == EDITOR
    assert (record["baseRevision"], record["newRevision"]) == (0, 1)
    assert not any(k in fields for k in ("approval", "clips", "plan", "status"))

    plan.update(promptRevision=1, modelGeneration={"jobs": ["keep"]})
    txn.updates.clear()
    assert await _apply(service, plan, base=1) == 2
    assert "modelGeneration" not in txn.updates[0] and txn.updates[0]["promptRevision"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change, reason",
    [
        ({"promptRevision": 5}, "plan_changed"),
        ({"status": "review"}, "plan_not_editable"),
        ({"status": "running"}, "plan_not_editable"),
        ({"generation": None}, "plan_not_editable"),
        ({"edits": [{}] * 500}, "edit_limit"),
    ],
)
async def test_service_refusals_write_nothing(monkeypatch, change, reason):
    plan = _plan_doc(**change)
    service, txn = _txn_service(monkeypatch, plan)

    with pytest.raises(Rc3PromptEditRefused) as exc:
        await _apply(service, plan)

    assert exc.value.reason == reason and txn.updates == []


@pytest.mark.asyncio
async def test_service_501st_record_is_edit_limit_and_500th_is_allowed(monkeypatch):
    plan = _plan_doc(edits=[{}] * 499)
    service, txn = _txn_service(monkeypatch, plan)
    assert await _apply(service, plan) == 1
    plan["edits"] = [{}] * 500
    with pytest.raises(Rc3PromptEditRefused) as exc:
        await _apply(service, plan)
    assert exc.value.reason == "edit_limit"


@pytest.mark.asyncio
async def test_service_missing_plan_is_not_found(monkeypatch):
    plan = _plan_doc()
    service, _ = _txn_service(monkeypatch, plan)
    service._video_plan_ref = lambda *a: _Ref(None)
    with pytest.raises(Rc3PromptEditRefused) as exc:
        await _apply(service, plan)
    assert exc.value.reason == "plan_not_found"


# --- #1000: a direction whose pinned sheets changed is refused (sheets_changed) ------------

SHEET_PIN = {
    "assetSources": {"CHAR:A": {"sheetType": "prop", "docId": "p1"}},
    "sheetPin": {"CHAR:A": {"description": "tall", "drawnAt": None}},
}


def _sheet_docs(target, description="short"):
    """Give a fake run service the three sheet lists; ``short`` differs from the pinned ``tall``."""

    async def characters(project_id):
        return [{"id": "p1", "description": description}]

    async def empty(project_id):
        return []

    target.list_character_props = characters
    target.list_object_props = empty
    target.list_backgrounds = empty
    return target


@pytest.mark.asyncio
async def test_video_request_create_refuses_a_direction_with_a_changed_sheet(monkeypatch):
    runs = _sheet_docs(_FakeRuns())
    runs.direction.update(SHEET_PIN)
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(REQUEST, "u1")

    assert exc.value.reason == "sheets_changed" and ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_clip_create_refuses_a_direction_with_a_changed_sheet(monkeypatch):
    runs = _sheet_docs(_ClipRuns())
    runs.direction.update(SHEET_PIN)
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == "sheets_changed" and ref.docs == [] and runs.upserts == []


@pytest.mark.asyncio
async def test_clip_create_with_unchanged_sheets_still_queues(monkeypatch):
    runs = _sheet_docs(_ClipRuns(), description="tall")
    runs.direction.update(SHEET_PIN)
    service, ref = _service(monkeypatch, runs)
    await service.create_rc3_clip_job(CLIP_REQUEST, "u1")
    assert len(ref.docs) == 1


@pytest.mark.asyncio
async def test_clip_and_video_submit_map_sheets_changed_to_409(monkeypatch, task, clip_task):
    refusal = Rc3StoryboardRefused("sheets_changed", "nope")
    monkeypatch.setattr(route, "get_job_queue_service", lambda: _RouteQueue(refuse=refusal))
    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: _ClipRouteQueue(refuse=refusal))
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_video_request_job(REQUEST, USER)
    assert exc.value.status_code == 409
    with pytest.raises(HTTPException) as exc:
        await clip_route.submit_rc3_clip_job(CLIP_REQUEST, USER)
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_edit_with_a_changed_sheet_is_409_sheets_changed(edit_env):
    edit_env.direction.update(SHEET_PIN)
    _sheet_docs(edit_env)
    exc = await _refusal()
    assert exc.status_code == 409 and exc.detail["code"] == "sheets_changed"
    assert edit_env.calls == []


# --- S3-007: the pinned image (owner decisions O-7..O-10) ----------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_video_request_create_with_the_image_pin_enforced(monkeypatch, fields, address, refused):
    pin_support.enforce(monkeypatch)
    runs = pin_support.image_docs(_FakeRuns(), address)
    runs.direction.update(pin_support.pin(fields))
    service, ref = _service(monkeypatch, runs)
    if refused:
        with pytest.raises(Rc3StoryboardRefused) as exc:
            await service.create_rc3_video_request_job(REQUEST, "u1")
        assert exc.value.reason == "sheets_changed" and ref.docs == [] and runs.created == []
    else:
        await service.create_rc3_video_request_job(REQUEST, "u1")
        assert len(ref.docs) == 1 and len(runs.created) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_clip_create_with_the_image_pin_enforced(monkeypatch, fields, address, refused):
    pin_support.enforce(monkeypatch)
    runs = pin_support.image_docs(_ClipRuns(), address)
    runs.direction.update(pin_support.pin(fields))
    service, ref = _service(monkeypatch, runs)
    if refused:
        with pytest.raises(Rc3StoryboardRefused) as exc:
            await service.create_rc3_clip_job(CLIP_REQUEST, "u1")
        assert exc.value.reason == "sheets_changed" and ref.docs == [] and runs.upserts == []
    else:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")
        assert len(ref.docs) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_video_edit_route_with_the_image_pin_enforced(monkeypatch, edit_env, fields, address, refused):
    pin_support.enforce(monkeypatch)
    edit_env.direction.update(pin_support.pin(fields))
    pin_support.image_docs(edit_env, address)
    if refused:
        exc = await _refusal()
        assert exc.status_code == 409 and exc.detail["code"] == "sheets_changed"
        assert edit_env.calls == []
    else:
        await route.edit_rc3_video_prompt(_edit_request(), USER)
        assert len(edit_env.calls) == 1


# --- sourceKo reading copies (#1010 D6) ---


@pytest.mark.asyncio
async def test_edit_forwards_source_ko_and_revision_logic_is_unchanged(edit_env):
    response = await route.edit_rc3_video_prompt(_edit_request(source_ko="새 프롬프트."), USER)

    assert response.prompt_revision == 1  # +1 as before; the copy adds no revision
    assert edit_env.kwargs["source_ko_change"] == {
        "reset": None, "shot_id": "SH1", "source_ko": "새 프롬프트.",
    }


@pytest.mark.asyncio
async def test_request_without_source_ko_still_passes(edit_env):
    await route.edit_rc3_video_prompt(_edit_request(), USER)
    assert edit_env.kwargs["source_ko_change"]["source_ko"] is None


@pytest.mark.asyncio
async def test_source_ko_with_a_reset_is_refused(edit_env):
    exc = await _refusal(reset="shot", prompt=None, source_ko="x")
    assert exc.status_code == 422 and exc.detail["code"] == "invalid_source_ko"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_service_stores_and_clears_prompt_source_ko(monkeypatch):
    plan = _plan_doc()
    service, txn = _txn_service(monkeypatch, plan)

    set_ko = {"reset": None, "shot_id": "SH1", "source_ko": "한국어"}
    await _apply(service, plan, source_ko_change=set_ko)
    assert txn.updates[0]["promptSourceKo"] == {"SH1": "한국어"}
    assert txn.updates[0]["promptRevision"] == 1

    plan["promptSourceKo"] = {"SH1": "옛것", "SH2": "유지"}
    txn.updates.clear()
    await _apply(service, plan, source_ko_change=dict(set_ko, source_ko=None))
    assert txn.updates[0]["promptSourceKo"] == {"SH2": "유지"}

    txn.updates.clear()
    reset_all = {"reset": "all", "shot_id": None, "source_ko": None}
    await _apply(service, plan, source_ko_change=reset_all)
    assert txn.updates[0]["promptSourceKo"] == fs.firestore.DELETE_FIELD


@pytest.mark.asyncio
async def test_service_leaves_prompt_source_ko_alone_without_a_change(monkeypatch):
    plan = _plan_doc()
    plan["promptSourceKo"] = {"SH1": "유지"}
    service, txn = _txn_service(monkeypatch, plan)

    await _apply(service, plan)
    assert "promptSourceKo" not in txn.updates[0]


# --- #1024: a sheet drawn for something the direction listed as missing --------------------

NEW_SHEET = {
    "assetSources": {},
    "sheetPin": {},
    "missing": {"characters": ["C_NEW"], "locations": [], "items": []},
}


def _new_sheet_docs(target, with_sheet=True):
    """Fake run service whose only sheet is a character drawn after the direction ran."""

    async def characters(project_id):
        if not with_sheet:
            return []
        return [
            {
                "id": "p9",
                "category": "character",
                "name": "C_NEW",
                "designSheetImageRef": "https://cdn/c.png",
            }
        ]

    async def empty(project_id):
        return []

    target.list_character_props = characters
    target.list_object_props = empty
    target.list_backgrounds = empty
    return target


@pytest.mark.asyncio
async def test_video_request_create_refuses_a_direction_with_a_new_sheet(monkeypatch):
    runs = _new_sheet_docs(_FakeRuns())
    runs.direction.update(NEW_SHEET)
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_video_request_job(REQUEST, "u1")

    assert exc.value.reason == "sheets_changed" and "CHAR:C_NEW" in str(exc.value)
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_clip_create_refuses_a_direction_with_a_new_sheet(monkeypatch):
    runs = _new_sheet_docs(_ClipRuns())
    runs.direction.update(NEW_SHEET)
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST, "u1")

    assert exc.value.reason == "sheets_changed" and ref.docs == [] and runs.upserts == []


# --- #1027 S6: edit / reset / keep refresh the shot's context pin; keep rebuilds references ---


@pytest.mark.asyncio
async def test_edit_passes_the_refreshed_context_pin_for_the_edited_shot(edit_env, monkeypatch):
    seen = {}

    def fake_refresh(plan_doc, plan, direction, script, shot_ids):
        seen["ids"] = shot_ids
        return {"SH1": "CTX"}

    monkeypatch.setattr(route.rc3_video, "refresh_shot_contexts", fake_refresh)
    await route.edit_rc3_video_prompt(_edit_request(), USER)
    assert seen["ids"] == ["SH1"] and edit_env.kwargs["shot_contexts"] == {"SH1": "CTX"}
    assert edit_env.kwargs["new_plan"] is None


@pytest.mark.asyncio
async def test_keep_rebuilds_the_shots_reference_ids_from_the_direction(edit_env):
    edit_env.direction = {
        "scriptDigest": "s0", "directionDigest": "dd",
        "direction": {"shots": [{"shot_id": "SH1", "asset_ids": ["A9", "A1"]},
                                {"shot_id": "SH2", "asset_ids": ["A2"]}]},
    }
    await route.edit_rc3_video_prompt(_edit_request(reset="keep", prompt=None), USER)
    jobs = {j["shot_ids"][0]: j for j in edit_env.kwargs["new_plan"]["jobs"]}
    assert jobs["SH1"]["reference_ids"] == ["A9", "A1"]
    assert jobs["SH2"] == edit_env.plan["plan"]["jobs"][1]


@pytest.mark.asyncio
async def test_keep_with_unmoved_assets_writes_no_plan(edit_env):
    await route.edit_rc3_video_prompt(_edit_request(reset="keep", prompt=None), USER)
    assert edit_env.kwargs["new_plan"] is None


@pytest.mark.asyncio
async def test_service_merges_context_pins_and_replaces_the_plan_in_one_write(monkeypatch):
    plan = _plan_doc(shotContexts={"SH1": "c1", "SH2": "c2"})
    service, txn = _txn_service(monkeypatch, plan)
    new_plan = {**plan["plan"], "jobs": []}
    await service.apply_prompt_edit(
        "p", "r", "d", "s", "plan", 0, copy.deepcopy(plan["generation"]), [_RECORD], EDITOR, None,
        shot_contexts={"SH1": "c1b"}, new_plan=new_plan,
    )
    fields = txn.updates[0]
    assert fields["shotContexts"] == {"SH1": "c1b", "SH2": "c2"}
    assert fields["plan"] == new_plan and fields["promptRevision"] == 1

    old_plan = _plan_doc()  # no shotContexts: no pin from an edit, and no plan unless rebuilt
    service, txn = _txn_service(monkeypatch, old_plan)
    await service.apply_prompt_edit(
        "p", "r", "d", "s", "plan", 0, copy.deepcopy(old_plan["generation"]), [_RECORD], EDITOR,
        None, shot_contexts={"SH1": "c1b"},
    )
    assert "shotContexts" not in txn.updates[0] and "plan" not in txn.updates[0]


# --- #1027 S7: a plan note names its cause; direction and script causes block like frame text --


def _causes(monkeypatch, causes):
    from app.core import rc3_video

    monkeypatch.setattr(rc3_video, "shot_input_changed", lambda *a, **k: causes)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cause, words",
    [
        (["direction"], "direction shot"),
        (["script"], "script"),
        (["frame", "direction"], "frame text and direction shot"),
    ],
)
async def test_clip_create_refuses_a_shot_whose_direction_or_script_moved(monkeypatch, cause, words):
    runs = _noted_runs()  # every frame approved; the causes below are patched in
    _causes(monkeypatch, {"SH2": cause})
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST.model_copy(update={"shot_id": "SH2"}), "u1")

    assert exc.value.reason == "shot_input_changed" and words in str(exc.value)
    assert ref.docs == [] and runs.upserts == []


@pytest.mark.asyncio
async def test_clip_create_keeps_the_old_code_for_a_frame_text_cause_alone(monkeypatch):
    runs = _noted_runs()  # every frame approved; the causes below are patched in
    _causes(monkeypatch, {"SH2": ["frame"]})
    service, _ = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(CLIP_REQUEST.model_copy(update={"shot_id": "SH2"}), "u1")

    assert exc.value.reason == "frame_text_changed"


@pytest.mark.asyncio
async def test_a_chain_skips_every_noted_shot_whatever_the_cause(monkeypatch):
    runs = _noted_runs()  # every frame approved; the causes below are patched in
    _causes(monkeypatch, {"SH2": ["direction"]})
    service, _ = _service(monkeypatch, runs)

    await service.create_rc3_clip_job(CLIP_REQUEST, "u1")  # SH1, chain on

    assert [s for s, _ in runs.upserts] == ["SH1", "SH3"]


@pytest.mark.asyncio
async def test_clip_submit_maps_shot_input_changed_to_409(monkeypatch, clip_task):
    queue = _ClipRouteQueue(refuse=Rc3StoryboardRefused("shot_input_changed", "noted"))
    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await clip_route.submit_rc3_clip_job(CLIP_REQUEST, USER)

    assert exc.value.status_code == 409 and clip_task.queued == []
