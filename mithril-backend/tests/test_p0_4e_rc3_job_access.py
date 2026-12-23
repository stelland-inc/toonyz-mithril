"""Phase 0 P0-4e (SR-16 and its sibling sweep): who may start or change RC3 work on a project.

Routes: every RC3 job submit route, and every RC3 job route that writes a project's run (the edits, the storyboard
background binding, the frame restore), checks the project with ``require_project_access`` (the project's owner, or an
admin by ``mithrilUsers``; never by the role the proxy forwards) before it spends, reads or writes anything. A refusal
is the shared 403 ``forbidden`` answer.

Workers: each RC3 job task checks the job's stored user against its stored project before the handler runs (before
any read of the project's data), and ends a refused job as ``invalid_request``, not retryable, with a fixed text.
"""

from __future__ import annotations

import contextlib
import importlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute

import app.api.rc3_access as access
from app.api.routes import (
    rc3_clip_jobs,
    rc3_cut_jobs,
    rc3_direction_jobs,
    rc3_finished_video_jobs,
    rc3_frame_jobs,
    rc3_music_jobs,
    rc3_script_jobs,
    rc3_semantic_review_jobs,
    rc3_storyboard_jobs,
    rc3_video_request_jobs,
)
from app.config import get_settings
from app.models import job as models
from app.models.job import JobStatus

PROJECTS = {"mine": {"ownerId": "u1"}, "theirs": {"ownerId": "u2"}, "legacy": {"ownerId": ""}, "noowner": {}}
ADMINS = {"a1"}
OWNER = SimpleNamespace(uid="u1", role=None)
STRANGER = SimpleNamespace(uid="u3", role="user")
ADMIN = SimpleNamespace(uid="a1", role=None)
FORGED = SimpleNamespace(uid="u9", role="admin")  # says admin, is not one
EMPTY = SimpleNamespace(uid="", role=None)
FORBIDDEN = {"code": "forbidden", "message": "Only the project's owner or an admin can do this"}
ED = {"id": "u1", "name": "Writer"}

ROUTE_MODULES = (
    rc3_script_jobs,
    rc3_direction_jobs,
    rc3_storyboard_jobs,
    rc3_frame_jobs,
    rc3_video_request_jobs,
    rc3_clip_jobs,
    rc3_cut_jobs,
    rc3_music_jobs,
    rc3_semantic_review_jobs,
    rc3_finished_video_jobs,
)
# What a route may call after the access check: each one stands for "the route went on".
DOWNSTREAM = ("enforce_spend", "get_job_queue_service", "get_rc3_run_service", "_require_ready_providers", "enqueue",
              "check_source")

_RUN = {"run_id": "r"}
_DIR = {**_RUN, "direction_id": "d"}
_SB = {**_DIR, "storyboard_id": "s"}

# (name, module, endpoint, request model, fields besides project_id)
ROUTES = [
    ("script-submit", rc3_script_jobs, "submit_rc3_script_job", models.Rc3ScriptJobSubmitRequest,
     {"text": "이야기", "brief": {}}),
    ("script-edit", rc3_script_jobs, "edit_rc3_script", models.Rc3ScriptEditRequest,
     {**_RUN, "base_digest": "g", "editor": ED}),
    ("direction-submit", rc3_direction_jobs, "submit_rc3_direction_job", models.Rc3DirectionJobSubmitRequest, _RUN),
    ("direction-edit", rc3_direction_jobs, "edit_rc3_direction", models.Rc3DirectionEditRequest,
     {**_DIR, "base_digest": "g", "editor": ED}),
    # Slice 3: the owner's camera side for a shot, written onto the Direction
    ("direction-viewpoint", rc3_direction_jobs, "set_rc3_viewpoint", rc3_direction_jobs.Rc3ViewpointRequest,
     {**_DIR, "base_digest": "g", "shot_id": "sh", "stand": "zone_a"}),
    ("storyboard-submit", rc3_storyboard_jobs, "submit_rc3_storyboard_job", models.Rc3StoryboardJobSubmitRequest, _DIR),
    ("storyboard-edit", rc3_storyboard_jobs, "edit_rc3_storyboard", models.Rc3StoryboardEditRequest,
     {**_SB, "base_digest": "g", "editor": ED}),
    ("storyboard-binding", rc3_storyboard_jobs, "bind_rc3_storyboard_background", models.Rc3StoryboardBindingRequest,
     {**_SB, "base_digest": "g", "shot_id": "sh", "action": "mark_no_background", "editor": ED}),
    ("frame-submit", rc3_frame_jobs, "submit_rc3_frame_job", models.Rc3FrameJobSubmitRequest, {**_SB, "shot_id": "sh"}),
    ("frames-readiness", rc3_frame_jobs, "rc3_frames_readiness", models.Rc3FramesReadinessRequest, _SB),
    ("frames-start", rc3_frame_jobs, "start_rc3_frames", models.Rc3FramesStartRequest,
     {**_SB, "storyboard_digest": "g", "shot_ids": ["sh"]}),
    ("frame-restore", rc3_frame_jobs, "restore_rc3_frame", models.Rc3FrameRestoreRequest,
     {**_SB, "shot_id": "sh", "image_key": "k1", "base_image_key": "k0"}),
    # Slice 5: the owner accepts a keyframe that failed its hard fact checks (tested in test_rc4_slice5_visual_facts.py)
    ("frame-accept-facts", rc3_frame_jobs, "accept_rc3_frame_facts", models.Rc3FrameFactsAcceptRequest,
     {**_SB, "shot_id": "sh", "image_key": "k1", "reason": "as drawn"}),
    ("video-request-submit", rc3_video_request_jobs, "submit_rc3_video_request_job",
     models.Rc3VideoRequestJobSubmitRequest, {**_SB, "budget_usd": 1.0}),
    ("video-prompt-edit", rc3_video_request_jobs, "edit_rc3_video_prompt", models.Rc3PromptEditRequest,
     {**_SB, "plan_id": "pl", "base_revision": 1, "editor": ED}),
    ("clip-submit", rc3_clip_jobs, "submit_rc3_clip_job", models.Rc3ClipJobSubmitRequest,
     {**_SB, "plan_id": "pl", "shot_id": "sh"}),
    ("cut-submit", rc3_cut_jobs, "submit_rc3_cut_job", models.Rc3CutJobSubmitRequest,
     {**_SB, "plan_id": "pl", "clips": [{"shot_id": "sh", "video_key": "v.mp4"}]}),
    ("music-submit", rc3_music_jobs, "submit_rc3_music_job", models.Rc3MusicJobSubmitRequest,
     {**_SB, "plan_id": "pl", "length_sec": 10.0}),
    ("semantic-review-submit", rc3_semantic_review_jobs, "submit_rc3_semantic_review_job",
     models.Rc3SemanticReviewJobSubmitRequest, {**_RUN, "script_digest": "g"}),
    # Handoff P1: the Step 7 timeline save writes the plan, so it checks the project and its series like a submit.
    ("timeline-save", rc3_cut_jobs, "save_rc3_timeline", models.Rc3TimelineSaveRequest,
     {**_SB, "plan_id": "pl", "timeline_edit": {"version": 1, "entries": [], "shots": []}}),
    # Step 6 check: the plan's cost limit is a write on the plan as well.
    ("plan-budget-save", rc3_video_request_jobs, "save_rc3_plan_budget", models.Rc3PlanBudgetRequest,
     {**_SB, "plan_id": "pl", "budget_usd": 20.0}),
    ("finished-video-submit", rc3_finished_video_jobs, "submit_rc3_finished_video_job",
     models.Rc3FinishedVideoJobSubmitRequest, {**_DIR, "s3_video_url": "u"}),
    # #1186: the fixed cuts are written on the direction
    ("finished-video-cuts-save", rc3_finished_video_jobs, "save_rc3_finished_video_cuts",
     models.Rc3FinishedVideoCutsRequest, {**_DIR, "job_id": "j", "cuts": []}),
]
# Routes of these modules that need no project check: they read no project (the script model list). The status and
# cancel routes act on the caller's own job (``job.user_id == user.uid``). Cut accept writes the project's final video,
# so it checks the project as well (P4e-R-L2, tested below).
NOT_PROJECT_ROUTES = {
    "get_rc3_script_models",
}


class Proceeded(Exception):
    """The route went past the access check (it called what comes next)."""


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(project_reads=[], admin_reads=[], proceeded=[])

    async def get_project(project_id):
        state.project_reads.append(project_id)
        return dict(PROJECTS[project_id]) if project_id in PROJECTS else None

    async def is_admin(uid):
        state.admin_reads.append(uid)
        return uid in ADMINS

    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    import app.services.credits as credits

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))

    def downstream(name):
        def proceed(*args, **kwargs):
            state.proceeded.append(name)
            raise Proceeded(name)

        return proceed

    for module in ROUTE_MODULES:
        for name in DOWNSTREAM:
            if hasattr(module, name):
                monkeypatch.setattr(module, name, downstream(f"{module.__name__.rsplit('.', 1)[1]}.{name}"))
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_provider_readiness_enabled", True)
    # #1186: every project here is on the demo list, so those routes reach their project check
    monkeypatch.setattr(type(settings), "rc3_video_storyboard_projects",
                        property(lambda _: frozenset([*PROJECTS, "missing", "a/b", ""])))
    return state


def _call(route, project_id, user):
    _, module, endpoint, model, fields = route
    return getattr(module, endpoint)(model(project_id=project_id, **fields), user)


ROUTE_IDS = [r[0] for r in ROUTES]


# ---------------------------------------------------------------------------------------------------------------- routes


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
@pytest.mark.parametrize(
    "project_id, user",
    [
        ("mine", STRANGER),  # another user's project (SR-16)
        ("mine", FORGED),  # the proxy's role is not trusted
        ("mine", EMPTY),  # no user ID
        ("legacy", STRANGER),  # a project with an empty owner is nobody's
        ("noowner", OWNER),  # a project with no owner field is nobody's
        ("missing", OWNER),  # no such project
        ("a/b", OWNER),  # not a project ID (never read)
        ("", OWNER),
    ],
    ids=["stranger", "forged-admin-role", "no-uid", "empty-owner", "no-owner", "missing", "malformed", "empty-id"],
)
async def test_refused_before_anything_else(world, route, project_id, user):
    with pytest.raises(HTTPException) as caught:
        await _call(route, project_id, user)

    assert caught.value.status_code == 403
    assert caught.value.detail == FORBIDDEN
    assert world.proceeded == []  # no spend check, no queue, no run read or write, no provider check
    assert "a/b" not in world.project_reads and "" not in world.project_reads


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
@pytest.mark.parametrize(
    "project_id, user", [("mine", OWNER), ("theirs", ADMIN), ("legacy", ADMIN)], ids=["owner", "admin", "admin-legacy"]
)
async def test_owner_or_admin_goes_on(world, route, project_id, user):
    with pytest.raises(Proceeded):
        await _call(route, project_id, user)

    # Phase 0 P0C-SW-2: a job submit then checks the project's series too (one more read of the project; no series
    # here, so no series check), tested in ``test_p0c_sw2_job_series.py``.
    assert world.project_reads == [project_id] * (
        2 if route[0].endswith(("-submit", "-start", "-readiness", "-save")) else 1)
    assert len(world.proceeded) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
async def test_admin_is_read_from_mithril_users_not_the_session(world, route):
    with pytest.raises(HTTPException):
        await _call(route, "theirs", FORGED)

    assert world.admin_reads == ["u9"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "route", [r for r in ROUTES if r[0] in ("direction-submit", "script-submit", "clip-submit")],
    ids=["direction-submit", "script-submit", "clip-submit"],
)
async def test_the_spend_check_comes_after_the_project_check(world, route, monkeypatch):
    """A refused caller learns nothing from the spend limit and is never charged a reservation."""
    _, module, *_ = route
    spent = []

    async def enforce_spend(*args, **kwargs):
        spent.append(args)
        raise Proceeded("spend")

    monkeypatch.setattr(module, "enforce_spend", enforce_spend)
    monkeypatch.setattr(get_settings(), "rc3_provider_readiness_enabled", False)

    with pytest.raises(HTTPException):
        await _call(route, "mine", STRANGER)
    assert spent == []

    with pytest.raises(Proceeded):
        await _call(route, "mine", OWNER)
    assert len(spent) == 1


def test_every_project_route_of_the_rc3_job_routers_is_covered():
    """A new POST route on these routers must be added here (and checked), or named as needing no project check."""
    covered = {r[2] for r in ROUTES}
    seen = set()
    for module in ROUTE_MODULES:
        for route in module.router.routes:
            if not isinstance(route, APIRoute):
                continue
            name = route.endpoint.__name__
            if "{job_id}" in route.path:
                # The caller's own job: the existing ``job.user_id == user.uid`` rule (status, cancel). A cut accept
                # is checked against the project instead (#1105 R3), as is the first viewer of a cut (Step 6 story audit).
                assert name.startswith(("get_", "cancel_", "accept_")) or name == "start_first_viewer", name
                continue
            seen.add(name)
            assert name in covered or name in NOT_PROJECT_ROUTES, f"{module.__name__}.{name} has no P0-4e test"
    assert covered <= seen


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "project_id, user",
    [("mine", STRANGER), ("mine", FORGED), ("legacy", STRANGER), ("missing", OWNER), ("a/b", OWNER)],
    ids=["stranger", "forged-admin-role", "empty-owner", "missing", "malformed"],
)
async def test_cut_accept_refuses_a_job_on_a_project_its_user_may_not_use(world, monkeypatch, project_id, user):
    """P4e-R-L2: the caller's own cut job is not enough to make it another project's final video."""
    job = SimpleNamespace(id="cut-1", type=models.JobType.RC3_CUT, user_id=user.uid, project_id=project_id)

    async def get_job(job_id):
        return job

    monkeypatch.setattr(rc3_cut_jobs, "get_job_queue_service", lambda: SimpleNamespace(get_job=get_job))

    with pytest.raises(HTTPException) as caught:
        await rc3_cut_jobs.accept_rc3_cut("cut-1", models.Rc3CutAcceptRequest(reason="A reason long enough"), user)

    assert caught.value.status_code == 403
    assert caught.value.detail == FORBIDDEN
    assert world.proceeded == []  # no cut read, no manifest write, no final video


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "project_id, user",
    [("mine", STRANGER), ("mine", FORGED), ("legacy", STRANGER), ("missing", OWNER), ("a/b", OWNER)],
    ids=["stranger", "forged-admin-role", "empty-owner", "missing", "malformed"],
)
async def test_the_first_viewer_refuses_a_cut_of_a_project_its_user_may_not_use(world, monkeypatch, project_id, user):
    job = SimpleNamespace(id="cut-1", type=models.JobType.RC3_CUT, user_id=user.uid, project_id=project_id)

    async def get_job(job_id):
        return job

    monkeypatch.setattr(rc3_cut_jobs, "get_job_queue_service", lambda: SimpleNamespace(get_job=get_job))
    monkeypatch.setattr(rc3_cut_jobs.get_settings(), "rc4_first_viewer_enabled", True)

    with pytest.raises(HTTPException) as caught:
        await rc3_cut_jobs.start_first_viewer("cut-1", user)

    assert caught.value.status_code == 403 and caught.value.detail == FORBIDDEN
    assert world.proceeded == []  # no cut read, nothing claimed or paid


# After #1080 the decider rule (``require_project_decider``) always runs after this check and takes the session's role
# for an admin; an admin therefore needs both: ``mithrilUsers`` (this check) and the session role (the decider).
SESSION_ADMIN = SimpleNamespace(uid="a1", role="admin")


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id, user", [("mine", OWNER), ("theirs", SESSION_ADMIN)], ids=["owner", "admin"])
async def test_cut_accept_goes_on_for_the_owner_or_an_admin(world, monkeypatch, project_id, user):
    job = SimpleNamespace(id="cut-1", type=models.JobType.RC3_CUT, user_id=user.uid, project_id=project_id)

    async def get_job(job_id):
        return job

    monkeypatch.setattr(rc3_cut_jobs, "get_job_queue_service", lambda: SimpleNamespace(get_job=get_job))

    with pytest.raises(Proceeded):
        await rc3_cut_jobs.accept_rc3_cut("cut-1", models.Rc3CutAcceptRequest(reason="A reason long enough"), user)

    assert project_id in world.project_reads
    assert world.proceeded == ["rc3_cut_jobs.get_rc3_run_service"]


@pytest.mark.asyncio
async def test_cut_accept_goes_on_for_a_cut_another_user_made(world, monkeypatch):
    """#1105 R3: the maker check is gone; an admin accepts a cut the owner's colleague made."""
    job = SimpleNamespace(id="cut-1", type=models.JobType.RC3_CUT, user_id="someone-else", project_id="theirs")

    async def get_job(job_id):
        return job

    monkeypatch.setattr(rc3_cut_jobs, "get_job_queue_service", lambda: SimpleNamespace(get_job=get_job))

    with pytest.raises(Proceeded):
        await rc3_cut_jobs.accept_rc3_cut(
            "cut-1", models.Rc3CutAcceptRequest(reason="A reason long enough"), SESSION_ADMIN
        )

    assert world.proceeded == ["rc3_cut_jobs.get_rc3_run_service"]


@pytest.mark.asyncio
async def test_cut_accept_needs_an_admin_by_mithril_users_and_by_session(world, monkeypatch):
    """C-2 (after #1080): an admin by ``mithrilUsers`` without the session role passes this check and is then refused by
    the decider rule; a session that only says admin is refused by this check (``FORGED`` in the refusal test)."""
    job = SimpleNamespace(id="cut-1", type=models.JobType.RC3_CUT, user_id="a1", project_id="theirs")

    async def get_job(job_id):
        return job

    monkeypatch.setattr(rc3_cut_jobs, "get_job_queue_service", lambda: SimpleNamespace(get_job=get_job))

    with pytest.raises(HTTPException) as caught:
        await rc3_cut_jobs.accept_rc3_cut("cut-1", models.Rc3CutAcceptRequest(reason="A reason long enough"), ADMIN)

    assert caught.value.status_code == 403
    assert caught.value.detail["message"] == "Only the project's owner or an admin can make this decision"
    assert world.admin_reads == ["a1"]  # this check let the admin by mithrilUsers through
    assert world.proceeded == []


# --------------------------------------------------------------------------------------------------------------- workers

# (task name, handler module, handler function)
TASKS = [
    ("process_rc3_script_job", "app.workers.handlers.rc3_script_generation", "process_rc3_script"),
    ("process_rc3_direction_job", "app.workers.handlers.rc3_direction_generation", "process_rc3_direction"),
    ("process_rc3_storyboard_job", "app.workers.handlers.rc3_storyboard_generation", "process_rc3_storyboard"),
    ("process_rc3_frame_job", "app.workers.handlers.rc3_frame_generation", "process_rc3_frame"),
    ("process_rc3_video_request_job", "app.workers.handlers.rc3_video_request_generation",
     "process_rc3_video_request"),
    ("process_rc3_clip_job", "app.workers.handlers.rc3_clip_generation", "process_rc3_clip"),
    ("process_rc3_cut_job", "app.workers.handlers.rc3_cut_generation", "process_rc3_cut"),
    ("process_rc3_semantic_review_job", "app.workers.handlers.rc3_semantic_review_generation",
     "process_rc3_semantic_review"),
    ("process_rc3_music_job", "app.workers.handlers.rc3_music_generation", "process_rc3_music"),
    ("process_rc3_finished_video_job", "app.workers.handlers.rc3_finished_video", "process_rc3_finished_video"),
]
TASK_IDS = [t[0] for t in TASKS]
WORKER_REFUSED = "This job names a project its user may not use"


class _Queue:
    def __init__(self, jobs):
        self.jobs = jobs
        self.failed = []
        self.reads = []

    async def get_job(self, job_id):
        self.reads.append(job_id)
        return self.jobs.get(job_id)

    async def fail_job(self, job_id, error_code, error_message, retryable=False):
        self.failed.append((job_id, error_code, error_message, retryable))

    async def begin_frame_job(self, job_id):
        return "run"  # this delivery takes the job (tests/test_rc3_keyframe_start.py)


def _job(user_id, project_id="mine", status=JobStatus.PENDING, **ids):
    fields = {"rc3_run_id": "r1", "rc3_direction_id": None, "rc3_storyboard_id": None, "rc3_plan_id": None,
              "rc3_shot_id": None, **ids}
    return SimpleNamespace(id="j1", type=models.JobType.RC3_DIRECTION, user_id=user_id, project_id=project_id,
                           status=status, **fields)


@pytest.fixture
def worker(world, monkeypatch):
    """The task, with its handler replaced by a recorder; the queue holds the job ``j1`` set by the test."""
    import app.runtime.lease as lease
    import app.services.firestore as firestore
    from app.workers import tasks

    import app.runtime.reaper as reaper

    state = SimpleNamespace(handled=[], queue=_Queue({}), world=world, tasks=tasks, stage_failed=[])
    monkeypatch.setattr(firestore, "get_job_queue_service", lambda: state.queue)

    async def fail_stage_doc(job, message, code="lost_worker"):
        state.stage_failed.append((job, message, code))

    monkeypatch.setattr(reaper, "fail_stage_doc", fail_stage_doc)

    @contextlib.asynccontextmanager
    async def no_lease(job_id):
        yield

    monkeypatch.setattr(lease, "job_lease", no_lease)

    def install(task):
        _, module_name, function = task
        module = importlib.import_module(module_name)

        async def handler(job_id, *args, **kwargs):
            state.handled.append(job_id)
            return {"job_id": job_id, "status": "completed"}

        monkeypatch.setattr(module, function, handler)

    state.install = install
    return state


async def _run(worker, task):
    worker.install(task)
    return await getattr(worker.tasks, task[0])("j1")


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
@pytest.mark.parametrize(
    "job",
    [
        _job("u3"),  # a stranger's job on another user's project
        _job("u9"),  # not an admin by mithrilUsers
        _job(None),  # no user
        _job(""),
        _job("u1", "missing"),  # no such project
        _job("u1", "noowner"),
        _job("u3", "legacy"),
        _job("u1", "a/b"),  # not a project ID
        _job("u1", None),
    ],
    ids=["stranger", "not-admin", "no-user", "empty-user", "missing", "no-owner", "empty-owner", "malformed", "none"],
)
async def test_worker_refuses_before_the_handler(worker, task, job):
    worker.queue.jobs["j1"] = job

    result = await _run(worker, task)

    assert worker.handled == []
    assert worker.queue.failed == [("j1", "invalid_request", WORKER_REFUSED, False)]
    assert result["status"] == "failed"
    assert result["error"] == WORKER_REFUSED


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
@pytest.mark.parametrize("job", [_job("u1"), _job("a1", "theirs")], ids=["owner", "admin"])
async def test_worker_runs_the_owners_and_admins_jobs(worker, task, job):
    worker.queue.jobs["j1"] = job

    result = await _run(worker, task)

    assert worker.handled == ["j1"]
    assert worker.queue.failed == []
    assert result["status"] == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
async def test_worker_leaves_a_missing_job_to_its_handler(worker, task):
    """No job, nothing to read: the handler ends it as not found, as before."""
    result = await _run(worker, task)

    assert worker.handled == ["j1"]
    assert worker.queue.failed == []
    assert result["status"] == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
@pytest.mark.parametrize("status", [JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED])
async def test_worker_does_not_rewrite_a_finished_refused_job(worker, task, status):
    worker.queue.jobs["j1"] = _job("u3", status=status)

    result = await _run(worker, task)

    assert worker.stage_failed == []

    assert worker.handled == []
    assert worker.queue.failed == []
    assert result["status"] == "failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
async def test_worker_fails_closed_when_the_project_cannot_be_read(worker, task, monkeypatch):
    async def get_project(project_id):
        raise RuntimeError("firestore down")

    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    worker.queue.jobs["j1"] = _job("u1")

    result = await _run(worker, task)

    assert worker.handled == []
    assert result["status"] == "error"


@pytest.mark.asyncio
@pytest.mark.parametrize("job, allowed", [(_job("u3"), False), (_job("u1"), True), (None, True)],
                         ids=["refused", "owner", "missing"])
async def test_may_run_answers_true_or_false(worker, job, allowed):
    """The rule's own answer, as the tasks read it (a refusal is ``False``, never ``None``)."""
    from app.workers import rc3_job_access

    if job is not None:
        worker.queue.jobs["j1"] = job

    assert await rc3_job_access.may_run("j1") is allowed


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
async def test_worker_refusal_names_the_job(worker, task):
    worker.queue.jobs["j1"] = _job("u3")

    result = await _run(worker, task)

    assert result == {"job_id": "j1", "status": "failed", "error": WORKER_REFUSED}


@pytest.mark.asyncio
async def test_worker_refusal_logs_the_job_and_user_only(worker, caplog):
    """One warning: the job ID and the user ID; never the project ID."""
    import logging

    worker.queue.jobs["j1"] = _job("u3", "mine")

    with caplog.at_level(logging.WARNING, logger="app.workers.rc3_job_access"):
        await _run(worker, TASKS[1])

    lines = [r.getMessage() for r in caplog.records if r.name == "app.workers.rc3_job_access"]
    assert lines == ["[RC3-ACCESS] Job j1 refused before any read: user 'u3' may not use its project"]
    assert "mine" not in lines[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
async def test_worker_read_failure_is_reported_as_an_error_of_the_job(worker, task, monkeypatch):
    async def get_project(project_id):
        raise RuntimeError("firestore down")

    monkeypatch.setattr(access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    worker.queue.jobs["j1"] = _job("u1")

    result = await _run(worker, task)

    assert result == {"job_id": "j1", "status": "error", "error": "firestore down"}
    assert worker.queue.failed == []


# ------------------------------------------------------------------------------------- P4e-R-L1: the refused stage doc

STAGE_JOB = {"id": "j1", "project_id": "mine", "rc3_run_id": "r1", "rc3_direction_id": "d1", "rc3_storyboard_id": None,
             "rc3_plan_id": None, "rc3_shot_id": None, "type": "rc3_direction"}


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
async def test_worker_closes_the_refused_jobs_stage_document(worker, task):
    """The page stops loading: the stage document is failed with the same fixed text, code ``invalid_request``."""
    worker.queue.jobs["j1"] = _job("u3", rc3_direction_id="d1")

    await _run(worker, task)

    assert worker.stage_failed == [(STAGE_JOB, WORKER_REFUSED, "invalid_request")]


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
async def test_worker_closes_no_stage_document_of_an_allowed_job(worker, task):
    worker.queue.jobs["j1"] = _job("u1")

    await _run(worker, task)

    assert worker.stage_failed == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "job",
    [
        _job("u3", "a/b"),
        _job("u3", None),
        _job("u3", rc3_run_id="r/x"),
        _job("u3", rc3_direction_id="../d"),
        _job("u3", rc3_storyboard_id=""),
        _job("u3", rc3_plan_id=7),
        _job("u3", rc3_shot_id="s" * 129),
    ],
    ids=["project-slash", "no-project", "run-slash", "direction-dots", "storyboard-empty", "plan-number", "shot-long"],
)
async def test_worker_writes_no_stage_document_by_an_unsafe_path(worker, job):
    """The stage document's path is built from the job's IDs; one that is not a single segment means no write."""
    worker.queue.jobs["j1"] = job

    await _run(worker, TASKS[1])

    assert worker.queue.failed == [("j1", "invalid_request", WORKER_REFUSED, False)]
    assert worker.stage_failed == []


class _StageRuns:
    def __init__(self, status):
        self.status = status
        self.writes = []

    async def get_direction(self, p, r, d):
        return {"status": self.status}

    async def update_direction(self, p, r, d, fields):
        self.writes.append(("direction", p, r, d, fields))

    async def get_clip(self, *ids):
        return {"status": self.status, "jobId": "j1"}

    async def upsert_clip(self, *args):
        self.writes.append(("clip", *args))


@pytest.mark.asyncio
@pytest.mark.parametrize("status, written", [("running", True), ("ready", False)])
async def test_fail_stage_doc_takes_the_code_it_is_given(monkeypatch, status, written):
    import app.runtime.reaper as reaper
    import app.services.firestore as firestore

    runs = _StageRuns(status)
    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: runs)

    await reaper.fail_stage_doc(STAGE_JOB, WORKER_REFUSED, code="invalid_request")
    clip = {**STAGE_JOB, "type": "rc3_clip", "rc3_storyboard_id": "s1", "rc3_plan_id": "pl", "rc3_shot_id": "sh"}
    await reaper.fail_stage_doc(clip, WORKER_REFUSED, code="invalid_request")
    await reaper.fail_stage_doc(clip, "lost")

    if not written:
        assert runs.writes == []
        return
    assert runs.writes == [
        ("direction", "mine", "r1", "j1", {"status": "failed", "error": WORKER_REFUSED}),
        ("clip", "mine", "r1", "d1", "s1", "pl", "sh",
         {"status": "failed", "error": {"code": "invalid_request", "message": WORKER_REFUSED}}),
        ("clip", "mine", "r1", "d1", "s1", "pl", "sh", {"status": "failed", "error": {"code": "lost_worker", "message": "lost"}}),
    ]


@pytest.mark.asyncio
async def test_worker_stage_document_input_is_plain_and_tolerates_missing_ids(worker):
    """The reaper gets plain values: the job type as its string, and None for an ID or a type the job does not carry."""
    worker.queue.jobs["j1"] = SimpleNamespace(id="j1", user_id="u3", project_id="mine", status=JobStatus.PENDING,
                                              type=models.JobType.RC3_CLIP, rc3_run_id="r1")
    worker.queue.jobs["j2"] = SimpleNamespace(id="j2", user_id="u3", project_id="mine", status=JobStatus.PENDING)
    from app.workers import rc3_job_access

    assert await rc3_job_access.may_run("j1") is False
    assert await rc3_job_access.may_run("j2") is False

    first, second = (job for job, _, _ in worker.stage_failed)
    assert first == {"id": "j1", "project_id": "mine", "rc3_run_id": "r1", "rc3_direction_id": None,
                     "rc3_storyboard_id": None, "rc3_plan_id": None, "rc3_shot_id": None, "type": "rc3_clip"}
    assert type(first["type"]) is str
    assert second["type"] is None and second["rc3_run_id"] is None
