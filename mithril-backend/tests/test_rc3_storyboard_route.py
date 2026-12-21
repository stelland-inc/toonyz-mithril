"""#982 steps 3-4 — RC3 storyboard and frame routes, submit guards and service guards."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_frame_jobs as frame_route
from app.api.routes import rc3_storyboard_jobs as route
from app.models.job import (
    JobStatus,
    JobType,
    Rc3FrameJobSubmitRequest,
    Rc3StoryboardJobSubmitRequest,
)
from app.prompts.rc3 import contracts
from app.services import firestore as fs
from tests import rc3_sheet_pin_support as pin_support
from tests.rc3_lock_fakes import LockFakes
from app.services.firestore import (
    JobQueueService,
    Rc3RunService,
    Rc3StoryboardRefused,
)

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

USER = SimpleNamespace(uid="u1")
REQUEST = Rc3StoryboardJobSubmitRequest(project_id="p", run_id="r", direction_id="d")
FRAME_REQUEST = Rc3FrameJobSubmitRequest(
    project_id="p", run_id="r", direction_id="d", storyboard_id="s", shot_id="SH1"
)
TESTS = contracts.ROOT / "tests"
SCRIPT = json.loads((TESTS / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((TESTS / "direction_fixture.json").read_text(encoding="utf-8"))


class _RouteQueue:
    def __init__(self, job=None, refuse=None):
        self.created = []
        self.job = job
        self.refuse = refuse

    async def _create(self, request, user_id):
        if self.refuse:
            raise self.refuse
        self.created.append((request, user_id))
        return SimpleNamespace(id="job-1", status=JobStatus.PENDING, created_at=datetime.now(UTC))

    create_rc3_storyboard_job = _create
    create_rc3_frame_job = _create

    async def get_job(self, job_id):
        return self.job


class _Task:
    def __init__(self):
        self.queued = []

    async def kiq(self, job_id):
        self.queued.append(job_id)


@pytest.fixture
def tasks(monkeypatch):
    storyboard, frame = _Task(), _Task()
    monkeypatch.setattr(route, "process_rc3_storyboard_job", storyboard)
    monkeypatch.setattr(frame_route, "process_rc3_frame_job", frame)
    return SimpleNamespace(storyboard=storyboard, frame=frame)


@pytest.mark.asyncio
async def test_storyboard_submit_creates_and_queues(monkeypatch, tasks):
    queue = _RouteQueue()
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    response = await route.submit_rc3_storyboard_job(REQUEST, USER)

    assert response.job_id == "job-1" and queue.created[0][1] == "u1"
    assert tasks.storyboard.queued == ["job-1"]


@pytest.mark.asyncio
async def test_frame_submit_creates_and_queues(monkeypatch, tasks):
    queue = _RouteQueue()
    monkeypatch.setattr(frame_route, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(frame_route, "get_rc3_run_service", lambda: None)

    response = await frame_route.submit_rc3_frame_job(FRAME_REQUEST, USER)

    assert response.job_id == "job-1" and queue.created[0][0].shot_id == "SH1"
    assert tasks.frame.queued == ["job-1"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, code",
    [
        ("direction_not_approved", 409),
        ("script_changed", 409),
        ("direction_not_found", 404),
        ("run_not_found", 404),
    ],
)
async def test_storyboard_refusal_maps_to_http_and_queues_nothing(
    monkeypatch, tasks, reason, code
):
    queue = _RouteQueue(refuse=Rc3StoryboardRefused(reason, "nope"))
    monkeypatch.setattr(route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_storyboard_job(REQUEST, USER)

    assert exc.value.status_code == code and tasks.storyboard.queued == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, code",
    [
        ("storyboard_not_ready", 409),
        ("script_changed", 409),
        ("direction_changed", 409),
        ("frame_drawing", 409),
        ("storyboard_not_found", 404),
        ("shot_not_found", 404),
    ],
)
async def test_frame_refusal_maps_to_http_and_queues_nothing(monkeypatch, tasks, reason, code):
    queue = _RouteQueue(refuse=Rc3StoryboardRefused(reason, "nope"))
    monkeypatch.setattr(frame_route, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await frame_route.submit_rc3_frame_job(FRAME_REQUEST, USER)

    assert exc.value.status_code == code and tasks.frame.queued == []


@pytest.mark.asyncio
async def test_status_rejects_other_users_and_other_job_types(monkeypatch):
    for module, job_type, call in [
        (route, JobType.RC3_STORYBOARD, route.get_rc3_storyboard_job_status),
        (frame_route, JobType.RC3_FRAME, frame_route.get_rc3_frame_job_status),
    ]:
        other_user = SimpleNamespace(type=job_type, user_id="someone-else")
        monkeypatch.setattr(module, "get_job_queue_service", lambda j=other_user: _RouteQueue(j))
        with pytest.raises(HTTPException) as exc:
            await call("j", USER)
        assert exc.value.status_code == 403

        wrong_type = SimpleNamespace(type=JobType.RC3_SCRIPT, user_id="u1")
        monkeypatch.setattr(module, "get_job_queue_service", lambda j=wrong_type: _RouteQueue(j))
        with pytest.raises(HTTPException) as exc:
            await call("j", USER)
        assert exc.value.status_code == 400


# --- service guards ---------------------------------------------------------------------


def _direction_doc(**overrides):
    doc = {
        "direction": DIRECTION,
        "directionDigest": "dd",
        "approval": {"directionDigest": "dd", "approvedBy": "x"},
        "assets": [],
    }
    return {**doc, **overrides}


def _storyboard_doc(**overrides):
    doc = {
        "status": "ready",
        "checkErrors": [],
        "storyboard": {"frames": [{"shot_id": "SH1"}]},
    }
    return {**doc, **overrides}


class _FakeRuns(LockFakes):
    def __init__(self, direction=None, storyboard=None, frame=None, run=True, storyboards=None):
        self._init_locks()
        self.storyboards = storyboards or []
        self.art_style = ""
        self.run = {"script": SCRIPT, "brief": {"style": "brief style"}, "model": {"provider": "gemini", "model": "m"}} if run else None
        self.direction = direction
        self.storyboard = storyboard
        self.frame = frame
        self.created = []
        self.frames = []

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_direction(self, project_id, run_id, direction_id):
        return self.direction

    async def get_image_gen_settings(self, project_id):
        return {"stylePrompt": "ink", "aspectRatio": "9:16"}

    async def get_project(self, project_id):
        return {"aspectRatio": "1:1"}

    async def get_rc3_art_style(self, project_id):
        if isinstance(self.art_style, Exception):
            raise self.art_style
        return self.art_style

    async def list_storyboards(self, project_id, run_id, direction_id):
        return self.storyboards

    async def create_storyboard(self, project_id, run_id, direction_id, storyboard_id, data):
        self.created.append((project_id, run_id, direction_id, storyboard_id, data))

    async def get_storyboard(self, project_id, run_id, direction_id, storyboard_id):
        return self.storyboard

    async def get_frame(self, project_id, run_id, direction_id, storyboard_id, shot_id):
        return self.frame

    async def upsert_frame(self, project_id, run_id, direction_id, storyboard_id, shot_id, fields):
        self.frames.append((storyboard_id, shot_id, fields))

    def _frame_ref(self, project_id, run_id, direction_id, storyboard_id, shot_id):
        return project_id, run_id, direction_id, storyboard_id, shot_id


class _FakeJobRef:
    def __init__(self):
        self.docs = []

    async def set(self, doc):
        self.docs.append(doc)


def _service(monkeypatch, runs):
    ref = _FakeJobRef()
    service = JobQueueService.__new__(JobQueueService)  # no Firestore client needed
    service._job_ref = lambda job_id: ref

    # 2026-12-17: the job and its frame are always claimed in one transaction (they were two plain writes with the QA
    # calibration switch off). What is written is pinned here; the claim itself in tests/test_rc3_keyframe_start.py.
    async def claim(frame_ref, job, fields, only_undrawn=False):
        await ref.set(job.model_dump(mode="json"))
        await runs.upsert_frame(*frame_ref, fields)

    service._claim_frame = claim
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    return service, ref


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "runs, reason",
    [
        (_FakeRuns(run=False), "run_not_found"),
        (_FakeRuns(direction=None), "direction_not_found"),
        (_FakeRuns(direction=_direction_doc(approval=None)), "direction_not_approved"),
        (
            _FakeRuns(direction=_direction_doc(approval={"directionDigest": "old"})),
            "direction_not_approved",
        ),
        (_FakeRuns(direction=_direction_doc(direction=None)), "direction_not_approved"),
        (_FakeRuns(direction=_direction_doc(directionDigest=None)), "direction_not_approved"),
    ],
)
async def test_storyboard_create_refuses_unapproved_or_stale_direction(monkeypatch, runs, reason):
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_storyboard_job(REQUEST, "u1")

    assert exc.value.reason == reason
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_storyboard_create_records_settings_profile_and_running_doc(monkeypatch):
    runs = _FakeRuns(direction=_direction_doc())
    service, ref = _service(monkeypatch, runs)

    job = await service.create_rc3_storyboard_job(REQUEST, "u1")

    assert job.type == JobType.RC3_STORYBOARD
    assert (job.rc3_run_id, job.rc3_direction_id) == ("r", "d")
    _, _, direction_id, storyboard_id, data = runs.created[0]
    assert (direction_id, storyboard_id) == ("d", job.id)
    assert data["status"] == "running" and data["directionDigest"] == "dd"
    assert data["model"] == {"provider": "gemini", "model": "m"}
    assert data["imageSettings"] == {
        "stylePrompt": "ink",
        "stylePromptSource": "imageGen",
        "aspectRatio": "9:16",
        "aspectSource": "imageGen",
    }
    assert data["providerProfile"]["aspect_ratio"] == "9:16"
    assert "approval" not in data and "continueWithHeld" not in data
    assert ref.docs[0]["rc3_direction_id"] == "d"


@pytest.mark.asyncio
async def test_storyboard_create_takes_the_projects_drawing_style_first(monkeypatch):
    runs = _FakeRuns(direction=_direction_doc())
    runs.art_style = " watercolor "
    service, _ = _service(monkeypatch, runs)

    await service.create_rc3_storyboard_job(REQUEST, "u1")

    settings = runs.created[0][4]["imageSettings"]
    assert (settings["stylePrompt"], settings["stylePromptSource"]) == ("watercolor", "project")


@pytest.mark.asyncio
async def test_storyboard_create_stops_when_the_drawing_style_cannot_be_read(monkeypatch):
    runs = _FakeRuns(direction=_direction_doc())
    runs.art_style = RuntimeError("firestore down")
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(RuntimeError):
        await service.create_rc3_storyboard_job(REQUEST, "u1")

    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "runs, reason",
    [
        (_FakeRuns(direction=None), "direction_not_found"),
        (_FakeRuns(direction=_direction_doc(), storyboard=None), "storyboard_not_found"),
        (
            _FakeRuns(direction=_direction_doc(), storyboard=_storyboard_doc(status="review")),
            "storyboard_not_ready",
        ),
        (
            _FakeRuns(
                direction=_direction_doc(),
                storyboard=_storyboard_doc(checkErrors=["FRAME_COVERAGE_OR_ORDER"]),
            ),
            "storyboard_not_ready",
        ),
        (
            _FakeRuns(direction=_direction_doc(), storyboard=_storyboard_doc(storyboard=None)),
            "storyboard_not_ready",
        ),
        (
            _FakeRuns(
                direction=_direction_doc(),
                storyboard=_storyboard_doc(storyboard={"frames": [{"shot_id": "OTHER"}]}),
            ),
            "shot_not_found",
        ),
        # A frame being drawn is refused by the claim's own transaction, by its job (tests/test_rc3_keyframe_start.py).
    ],
)
async def test_frame_create_refusals(monkeypatch, runs, reason):
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    assert exc.value.reason == reason
    assert ref.docs == [] and runs.frames == []


@pytest.mark.asyncio
async def test_frame_create_upserts_a_queued_frame_with_missing_sheets(monkeypatch):
    runs = _FakeRuns(
        direction=_direction_doc(), storyboard=_storyboard_doc(), frame={"status": "done"}
    )
    service, ref = _service(monkeypatch, runs)

    job = await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    assert job.type == JobType.RC3_FRAME
    assert (job.rc3_storyboard_id, job.rc3_shot_id) == ("s", "SH1")
    storyboard_id, shot_id, fields = runs.frames[0]
    assert (storyboard_id, shot_id) == ("s", "SH1")
    assert fields == {
        "order": 0,
        "status": "queued",
        "missing": ["P1", "L1"],
        "jobId": job.id,
        "error": None,
    }
    assert ref.docs[0]["rc3_shot_id"] == "SH1"


# --- Rc3RunService -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_backend_never_writes_a_storyboard_or_frame_approval():
    service = Rc3RunService.__new__(Rc3RunService)  # no Firestore client needed
    with pytest.raises(ValueError):
        await service.update_storyboard("p", "r", "d", "s", {"approval": {"approvedBy": "x"}})
    with pytest.raises(ValueError):
        await service.upsert_frame("p", "r", "d", "s", "SH1", {"approval": {"approvedBy": "x"}})


# --- #995: a direction made from an edited-away script is refused ---------------------------


def _stale(runs):
    """The run's script moved on (digest ``new``); the direction still pins ``old``."""
    runs.run["views"] = {"scriptDigest": "new"}
    runs.direction["scriptDigest"] = "old"
    return runs


@pytest.mark.asyncio
async def test_storyboard_create_refuses_a_direction_from_an_older_script(monkeypatch):
    runs = _stale(_FakeRuns(direction=_direction_doc()))
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_storyboard_job(REQUEST, "u1")

    assert exc.value.reason == "script_changed"
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_frame_create_refuses_a_direction_from_an_older_script(monkeypatch):
    runs = _stale(_FakeRuns(direction=_direction_doc(), storyboard=_storyboard_doc()))
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    assert exc.value.reason == "script_changed"
    assert ref.docs == [] and runs.frames == []


@pytest.mark.asyncio
async def test_a_current_or_unpinned_direction_still_creates(monkeypatch):
    runs = _FakeRuns(direction=_direction_doc(scriptDigest="d0"))
    runs.run["views"] = {"scriptDigest": "d0"}
    service, ref = _service(monkeypatch, runs)
    await service.create_rc3_storyboard_job(REQUEST, "u1")
    assert len(ref.docs) == 1


# --------------------------------------------------------------------------- #996 D8


@pytest.mark.asyncio
async def test_frame_create_refuses_a_storyboard_from_an_older_direction(monkeypatch):
    runs = _FakeRuns(
        direction=_direction_doc(), storyboard=_storyboard_doc(directionDigest="old")
    )
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    assert exc.value.reason == "direction_changed"
    assert ref.docs == [] and runs.frames == []



# --------------------------------------------------------------------------- #997 edit

import copy  # noqa: E402

from app.core import rc3_storyboard as sb_core  # noqa: E402
from app.models.job import Rc3StoryboardEditRequest  # noqa: E402
from app.services.firestore import Rc3StoryboardEditRefused  # noqa: E402

EDITOR = {"id": "u1", "name": "PD"}
E_STORYBOARD = {
    "frames": [
        {
            "shot_id": shot["shot_id"],
            "asset_ids": list(shot.get("asset_ids") or []),
            "start_state": f"Start {shot['shot_id']}.",
            "visual_instruction": f"Draw {shot['shot_id']}.",
        }
        for shot in DIRECTION["shots"]
    ]
}
FIRST = E_STORYBOARD["frames"][0]["shot_id"]


class _EditService:
    def __init__(self):
        self.run = {"script": SCRIPT, "views": {"scriptDigest": "s0"}}
        self.direction = {
            "direction": copy.deepcopy(DIRECTION),
            "assets": [
                {"asset_id": i} for frame in E_STORYBOARD["frames"] for i in frame["asset_ids"]
            ],
            "scriptDigest": "s0",
            "directionDigest": "dd",
        }
        self.doc = {
            "status": "ready",
            "storyboard": copy.deepcopy(E_STORYBOARD),
            "storyboardDigest": sb_core.storyboard_digest(E_STORYBOARD),
            "directionDigest": "dd",
            "checkErrors": [],
            "providerProfile": {"reference_limit": 10},
        }
        self.plans = []
        self.calls = []
        self.refuse = None

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_direction(self, *ids):
        return self.direction

    async def get_storyboard(self, *ids):
        return self.doc

    async def list_video_plans(self, *ids):
        return self.plans

    async def apply_storyboard_edit(self, *args, **kwargs):
        if self.refuse:
            raise Rc3StoryboardEditRefused(self.refuse, self.refuse)
        self.calls.append(args)
        self.kwargs = kwargs
        return len(args[5])


@pytest.fixture
def edit_env(monkeypatch):
    service = _EditService()
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    return service


def _edit_request(service, **overrides):
    fields = dict(
        project_id="p", run_id="r", direction_id="d", storyboard_id="s", editor=EDITOR,
        base_digest=(service.doc or {}).get("storyboardDigest", "x"), shot_id=FIRST,
        fields={"start_state": "New start."},
    )
    fields.update(overrides)
    return Rc3StoryboardEditRequest(**fields)


async def _refusal(service, **overrides):
    with pytest.raises(HTTPException) as exc:
        await route.edit_rc3_storyboard(_edit_request(service, **overrides), USER)
    return exc.value


@pytest.mark.asyncio
async def test_edit_accepted_returns_new_digest_and_passes_the_new_storyboard(edit_env):
    old = edit_env.doc["storyboardDigest"]
    response = await route.edit_rc3_storyboard(_edit_request(edit_env), USER)

    assert response.edits_appended == 1 and response.storyboard_digest != old
    (args,) = edit_env.calls
    assert args[3:5] == ("s", old)
    assert args[5]["frames"][0]["start_state"] == "New start."
    assert args[6] == response.storyboard_digest == sb_core.storyboard_digest(args[5])
    assert args[8] == EDITOR and args[9] is None
    assert [r["field"] for r in args[7]] == ["start_state"]


@pytest.mark.asyncio
async def test_edit_passes_a_frame_sheet_the_direction_holds_but_the_shot_does_not_link(edit_env):
    # #1004: the frame names an asset in the direction's assets that its shot's asset_ids lack
    edit_env.direction["assets"].append({"asset_id": "CHAR:C_EXTRA"})
    edit_env.doc["storyboard"]["frames"][0]["asset_ids"].append("CHAR:C_EXTRA")
    response = await route.edit_rc3_storyboard(_edit_request(edit_env), USER)
    assert response.edits_appended == 1


@pytest.mark.asyncio
async def test_edit_while_a_frame_is_drawing_is_allowed(edit_env):
    edit_env.doc["frames"] = [{"shotId": FIRST, "status": "drawing"}]  # not read by the route
    response = await route.edit_rc3_storyboard(_edit_request(edit_env), USER)
    assert response.edits_appended == 1


@pytest.mark.asyncio
async def test_edit_empty_text_is_422_and_writes_nothing(edit_env):
    for fields in ({"start_state": ""}, {"visual_instruction": "   "}):
        exc = await _refusal(edit_env, fields=fields)
        assert exc.status_code == 422 and exc.detail["code"] == "empty_text"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_failing_the_schema_check_is_422_check_failed_and_writes_nothing(edit_env, monkeypatch):
    monkeypatch.setattr(route.rc3_storyboard, "apply_frame_edit", lambda *a: (
        {"frames": [{**E_STORYBOARD["frames"][0], "start_state": ""}]},
        [{"kind": "edit", "shotId": FIRST, "field": "start_state", "before": "a", "after": ""}],
    ))
    exc = await _refusal(edit_env)
    assert exc.status_code == 422 and exc.detail["code"] == "check_failed"
    assert any(e.startswith("SCHEMA:") for e in exc.detail["errors"])
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_failing_check_frames_is_422_check_failed(edit_env, monkeypatch):
    monkeypatch.setattr(route.rc3_storyboard, "check_frames", lambda *a: ["REFERENCE_LIMIT"])
    exc = await _refusal(edit_env)
    assert exc.status_code == 422 and exc.detail["errors"] == ["REFERENCE_LIMIT"]
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_unknown_field_shot_and_nothing_to_change(edit_env):
    for name in ("shot_id", "asset_ids", "other"):
        exc = await _refusal(edit_env, fields={name: "x"})
        assert exc.status_code == 422 and exc.detail["code"] == "unknown_field"
    exc = await _refusal(edit_env, shot_id="SH9")
    assert exc.status_code == 404 and exc.detail["code"] == "shot_not_found"
    exc = await _refusal(edit_env, fields={"start_state": E_STORYBOARD["frames"][0]["start_state"]})
    assert exc.status_code == 422 and exc.detail["code"] == "nothing_to_change"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_stale_digest_is_409_storyboard_changed(edit_env):
    exc = await _refusal(edit_env, base_digest="other")
    assert exc.status_code == 409 and exc.detail["code"] == "storyboard_changed"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [{"status": "review"}, {"status": "failed"}, {"checkErrors": ["REFERENCE_LIMIT"]}, {"storyboard": None},
     {"providerProfile": None}, {"providerProfile": {}}],
)
async def test_edit_not_ready_failing_or_without_profile_is_not_editable(edit_env, change):
    edit_env.doc.update(change)
    exc = await _refusal(edit_env, base_digest=edit_env.doc["storyboardDigest"])
    assert exc.status_code == 409 and exc.detail["code"] == "storyboard_not_editable"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_stale_direction_or_storyboard_is_409(edit_env):
    edit_env.run["views"] = {"scriptDigest": "s1"}
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "script_changed"
    edit_env.run["views"] = {"scriptDigest": "s0"}
    edit_env.direction["directionDigest"] = "dd2"
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "direction_changed"


@pytest.mark.asyncio
async def test_edit_blocked_while_a_video_plan_runs(edit_env):
    edit_env.plans = [{"id": "p1", "status": "running"}]
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "storyboard_busy"
    edit_env.plans = [{"id": "p1", "status": "ready"}, {"id": "p2", "status": "failed"}]
    await route.edit_rc3_storyboard(_edit_request(edit_env), USER)
    assert len(edit_env.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reason, code",
    [("storyboard_changed", 409), ("edit_limit", 409), ("script_changed", 409),
     ("direction_changed", 409), ("storyboard_not_found", 404)],
)
async def test_edit_service_refusal_maps_to_http(edit_env, reason, code):
    edit_env.refuse = reason
    exc = await _refusal(edit_env)
    assert exc.status_code == code and exc.detail["code"] == reason


@pytest.mark.asyncio
async def test_edit_missing_storyboard_is_404(edit_env):
    edit_env.doc = None
    exc = await _refusal(edit_env)
    assert exc.status_code == 404 and exc.detail["code"] == "storyboard_not_found"


@pytest.mark.asyncio
async def test_reset_before_any_edit_is_422_no_model_storyboard(edit_env):
    exc = await _refusal(edit_env, reset="all", shot_id=None, fields=None)
    assert exc.status_code == 422 and exc.detail["code"] == "no_model_storyboard"
    exc = await _refusal(edit_env, reset="shot", fields=None)
    assert exc.detail["code"] == "no_model_storyboard"
    exc = await _refusal(edit_env, reset="shot", shot_id=None, fields=None)
    assert exc.status_code == 404 and exc.detail["code"] == "shot_not_found"


@pytest.mark.asyncio
async def test_reset_all_and_shot_restore_the_model_storyboard(edit_env):
    edited = copy.deepcopy(E_STORYBOARD)
    edited["frames"][0]["start_state"] = "changed"
    edit_env.doc["storyboard"] = edited
    edit_env.doc["storyboardDigest"] = sb_core.storyboard_digest(edited)
    edit_env.doc["modelStoryboard"] = copy.deepcopy(E_STORYBOARD)

    response = await route.edit_rc3_storyboard(_edit_request(edit_env, reset="all", shot_id=None, fields=None), USER)
    assert response.storyboard_digest == sb_core.storyboard_digest(E_STORYBOARD)
    assert edit_env.calls[-1][7][0]["kind"] == "reset_all"

    await route.edit_rc3_storyboard(_edit_request(edit_env, reset="shot", fields=None), USER)
    assert edit_env.calls[-1][5] == E_STORYBOARD and edit_env.calls[-1][7][0]["kind"] == "reset_shot"


# --- what happens during the shot, edited on the same card (owner, 2026-12-20) ---


def _moving_env(env):
    shot = next(s for s in env.direction["direction"]["shots"] if s["shot_id"] == FIRST)
    shot.update(entry_state="She sleeps.", composition="From above.", focus="Her face.", exit_state="She sits up.",
                acting=[{"actor_ref": "C_X", "beat_id": "b", "instruction": "Grips the phone."}])
    env.doc["frameWords"] = "direction"
    return env


@pytest.mark.asyncio
async def test_what_happens_is_stored_beside_the_frames_and_inside_the_digest(edit_env):
    env = _moving_env(edit_env)
    moved = {"acting": ["Wakes and reaches for the phone beside her."]}
    response = await route.edit_rc3_storyboard(_edit_request(env, fields=moved), USER)
    stored = env.kwargs["movement"]
    assert stored == {FIRST: {"acting": {"of": ["Grips the phone."], "now": moved["acting"]}}}
    assert env.calls[-1][5] == E_STORYBOARD and response.edits_appended == 1
    assert response.storyboard_digest == sb_core.storyboard_digest(E_STORYBOARD, stored) != env.doc["storyboardDigest"]

    env.doc.update(frameMovement=stored, storyboardDigest=response.storyboard_digest)
    again = await route.edit_rc3_storyboard(_edit_request(env), USER)  # another field: the movement stays, in the digest too
    assert "movement" not in env.kwargs and again.storyboard_digest == sb_core.storyboard_digest(env.calls[-1][5], stored)

    await route.edit_rc3_storyboard(_edit_request(env, reset="shot", fields=None), USER)
    assert env.kwargs["movement"] == {} and env.calls[-1][7][0]["kind"] == "reset_shot"
    assert env.calls[-1][6] == sb_core.storyboard_digest(E_STORYBOARD)
    await route.edit_rc3_storyboard(_edit_request(env, reset="all", shot_id=None, fields=None), USER)
    assert env.kwargs["movement"] == {} and env.calls[-1][7][0]["kind"] == "reset_all"


@pytest.mark.asyncio
async def test_both_kinds_of_words_are_saved_in_one_press(edit_env):
    env = _moving_env(edit_env)
    same = env.doc["storyboard"]["frames"][0]["start_state"]
    await route.edit_rc3_storyboard(_edit_request(env, fields={"start_state": "N.", "exit_state": "She stands."}), USER)
    assert [r["field"] for r in env.calls[-1][7]] == ["start_state", "exit_state"]
    assert env.kwargs["source_ko_change"]["fields"] == {"start_state": "N."}
    await route.edit_rc3_storyboard(_edit_request(env, fields={"start_state": same, "exit_state": "She stands."}), USER)
    assert [r["field"] for r in env.calls[-1][7]] == ["exit_state"]


@pytest.mark.asyncio
async def test_what_happens_is_refused_as_any_other_words_are(edit_env):
    assert (await _refusal(edit_env, fields={"acting": ["x"]})).detail["code"] == "unknown_field"  # a retelling's card
    env = _moving_env(edit_env)
    assert (await _refusal(env, fields={"acting": [" "]})).detail["code"] == "empty_text"
    assert (await _refusal(env, fields={"exit_state": "She sits up."})).detail["code"] == "nothing_to_change"
    assert env.calls == []


# --- service transaction (fake Firestore) ---


class _Snap:
    def __init__(self, data):
        self.exists = data is not None
        self._data = data

    def to_dict(self):
        return copy.deepcopy(self._data)


class _Ref:
    def __init__(self, name, data):
        self.name = name
        self.data = data

    async def get(self, transaction=None):
        return _Snap(self.data)


class _Txn:
    def __init__(self):
        self.updates = []

    def update(self, ref, fields):
        self.updates.append((ref.name, fields))


def _txn_service(monkeypatch, env):
    refs = {
        "run": _Ref("run", env.run),
        "direction": _Ref("direction", env.direction),
        "storyboard": _Ref("storyboard", env.doc),
    }
    txn = _Txn()
    service = Rc3RunService.__new__(Rc3RunService)
    service.db = SimpleNamespace(transaction=lambda: txn)
    service._doc_ref = lambda *a: refs["run"]
    service._direction_ref = lambda *a: refs["direction"]
    service._storyboard_ref = lambda *a: refs["storyboard"]
    monkeypatch.setattr(fs.firestore, "async_transactional", lambda fn: (lambda t: fn(t)))
    return service, txn


async def _apply(service, env, **overrides):
    new, records = sb_core.apply_frame_edit(env.doc["storyboard"], FIRST, {"start_state": "New start."})
    args = dict(
        base_digest=env.doc["storyboardDigest"], new_storyboard=new,
        new_digest=sb_core.storyboard_digest(new), records=records, editor=EDITOR, reason="typo",
    )
    source_ko_change = overrides.pop("source_ko_change", None)
    args.update(overrides)
    return await service.apply_storyboard_edit(
        "p", "r", "d", "s", args["base_digest"], args["new_storyboard"], args["new_digest"],
        args["records"], args["editor"], args["reason"], source_ko_change=source_ko_change,
        **({"movement": args["movement"]} if "movement" in args else {}),
    )


@pytest.mark.asyncio
async def test_service_writes_storyboard_digest_log_and_model_copy_once_never_approval(monkeypatch):
    env = _EditService()
    env.doc["approval"] = {"storyboardDigest": "x"}
    service, txn = _txn_service(monkeypatch, env)

    assert await _apply(service, env) == 1

    (name, fields), = txn.updates
    assert name == "storyboard"
    assert fields["storyboard"]["frames"][0]["start_state"] == "New start."
    assert fields["storyboardDigest"] != env.doc["storyboardDigest"]
    assert fields["checkErrors"] == [] and fields["edited"] is True
    assert fields["modelStoryboard"] == E_STORYBOARD
    assert "approval" not in fields and "frames" not in fields
    (record,) = fields["edits"].values
    assert record["field"] == "start_state" and record["reason"] == "typo"
    assert record["by"] == EDITOR and record["baseDigest"] == env.doc["storyboardDigest"]

    env.doc["modelStoryboard"] = {"frames": ["keep"]}
    txn.updates.clear()
    await _apply(service, env)
    assert "modelStoryboard" not in txn.updates[0][1]


@pytest.mark.asyncio
@pytest.mark.parametrize("movement", [None, {}, {"SH1": {"exit_state": {"of": "a", "now": "b"}}}])
async def test_service_writes_what_happens_during_the_shots_only_when_it_changed(monkeypatch, movement):
    env = _EditService()
    service, txn = _txn_service(monkeypatch, env)
    await _apply(service, env, **({} if movement is None else {"movement": movement}))
    fields = txn.updates[0][1]
    assert ("frameMovement" in fields) is (movement is not None)
    if movement is not None:
        assert fields["frameMovement"] == (movement or fs.firestore.DELETE_FIELD)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "setup, reason",
    [
        (lambda e: e.doc.update(storyboardDigest="moved"), "storyboard_changed"),
        (lambda e: e.doc.update(status="review"), "storyboard_not_editable"),
        (lambda e: e.doc.update(status="failed"), "storyboard_not_editable"),
        (lambda e: e.doc.update(checkErrors=["REFERENCE_LIMIT"]), "storyboard_not_editable"),
        (lambda e: e.run.update(views={"scriptDigest": "s1"}), "script_changed"),
        (lambda e: e.direction.update(directionDigest="dd2"), "direction_changed"),
        (lambda e: e.doc.update(edits=[{}] * 500), "edit_limit"),
    ],
)
async def test_service_refusals_write_nothing(monkeypatch, setup, reason):
    env = _EditService()
    base = env.doc["storyboardDigest"]
    service, txn = _txn_service(monkeypatch, env)
    setup(env)

    with pytest.raises(Rc3StoryboardEditRefused) as exc:
        await _apply(service, env, base_digest=base)

    assert exc.value.reason == reason and txn.updates == []


@pytest.mark.asyncio
async def test_service_501st_record_is_edit_limit_and_500th_is_allowed(monkeypatch):
    env = _EditService()
    env.doc["edits"] = [{}] * 499
    service, txn = _txn_service(monkeypatch, env)
    assert await _apply(service, env) == 1
    env.doc["edits"] = [{}] * 500
    with pytest.raises(Rc3StoryboardEditRefused) as exc:
        await _apply(service, env)
    assert exc.value.reason == "edit_limit"


@pytest.mark.asyncio
async def test_service_missing_storyboard_is_not_found(monkeypatch):
    env = _EditService()
    service, _ = _txn_service(monkeypatch, env)
    service._storyboard_ref = lambda *a: _Ref("storyboard", None)
    with pytest.raises(Rc3StoryboardEditRefused) as exc:
        await _apply(service, env)
    assert exc.value.reason == "storyboard_not_found"


@pytest.mark.asyncio
async def test_list_video_plans_reads_the_plans_collection():
    class _Coll:
        async def stream(self):
            for doc_id, data in (("a", {"status": "ready"}), ("b", {"status": "running"})):
                yield SimpleNamespace(id=doc_id, to_dict=lambda d=data: d)

    service = Rc3RunService.__new__(Rc3RunService)
    service._storyboard_ref = lambda *a: SimpleNamespace(collection=lambda name: _Coll() if name == "videoPlans" else None)

    plans = await service.list_video_plans("p", "r", "d", "s")
    assert plans == [{"status": "ready", "id": "a"}, {"status": "running", "id": "b"}]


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
async def test_storyboard_create_refuses_a_direction_with_a_changed_sheet(monkeypatch):
    runs = _sheet_docs(_FakeRuns(direction=_direction_doc(**SHEET_PIN)))
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_storyboard_job(REQUEST, "u1")

    assert exc.value.reason == "sheets_changed" and "CHAR:A" in str(exc.value)
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_frame_create_refuses_a_direction_with_a_changed_sheet(monkeypatch):
    runs = _sheet_docs(
        _FakeRuns(direction=_direction_doc(**SHEET_PIN), storyboard=_storyboard_doc())
    )
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    assert exc.value.reason == "sheets_changed" and ref.docs == [] and runs.frames == []


@pytest.mark.asyncio
async def test_a_pinned_direction_with_unchanged_sheets_still_creates(monkeypatch):
    runs = _sheet_docs(_FakeRuns(direction=_direction_doc(**SHEET_PIN)), description=" tall ")
    service, ref = _service(monkeypatch, runs)
    await service.create_rc3_storyboard_job(REQUEST, "u1")
    assert len(ref.docs) == 1


@pytest.mark.asyncio
async def test_a_direction_without_a_pin_reads_no_sheets(monkeypatch):
    runs = _FakeRuns(direction=_direction_doc())  # no list_* methods: any read would raise
    service, ref = _service(monkeypatch, runs)
    await service.create_rc3_storyboard_job(REQUEST, "u1")
    assert len(ref.docs) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("module, name", [(route, "storyboard"), (frame_route, "frame")])
async def test_submit_maps_sheets_changed_to_409(monkeypatch, tasks, module, name):
    queue = _RouteQueue(refuse=Rc3StoryboardRefused("sheets_changed", "nope"))
    monkeypatch.setattr(module, "get_job_queue_service", lambda: queue)
    call = route.submit_rc3_storyboard_job if name == "storyboard" else frame_route.submit_rc3_frame_job
    request = REQUEST if name == "storyboard" else FRAME_REQUEST

    with pytest.raises(HTTPException) as exc:
        await call(request, USER)

    assert exc.value.status_code == 409 and getattr(tasks, name).queued == []


@pytest.mark.asyncio
async def test_edit_with_a_changed_sheet_is_409_sheets_changed(edit_env):
    edit_env.direction.update(SHEET_PIN)
    _sheet_docs(edit_env)
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "sheets_changed"
    assert "CHAR:A" in exc.detail["message"] and edit_env.calls == []


@pytest.mark.asyncio
async def test_service_edit_with_a_changed_sheet_writes_nothing(monkeypatch):
    env = _EditService()
    env.direction.update(SHEET_PIN)
    base = env.doc["storyboardDigest"]
    service, txn = _txn_service(monkeypatch, env)
    _sheet_docs(service)

    with pytest.raises(Rc3StoryboardEditRefused) as exc:
        await _apply(service, env, base_digest=base)

    assert exc.value.reason == "sheets_changed" and txn.updates == []


# --- S3-007: the pinned image (owner decisions O-7..O-10) ----------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_storyboard_create_with_the_image_pin_enforced(monkeypatch, fields, address, refused):
    pin_support.enforce(monkeypatch)
    runs = pin_support.image_docs(_FakeRuns(direction=_direction_doc(**pin_support.pin(fields))), address)
    service, ref = _service(monkeypatch, runs)
    if refused:
        with pytest.raises(Rc3StoryboardRefused) as exc:
            await service.create_rc3_storyboard_job(REQUEST, "u1")
        assert exc.value.reason == "sheets_changed" and "CHAR:A" in str(exc.value)
        assert ref.docs == [] and runs.created == []
    else:
        await service.create_rc3_storyboard_job(REQUEST, "u1")
        assert len(ref.docs) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_frame_create_with_the_image_pin_enforced(monkeypatch, fields, address, refused):
    pin_support.enforce(monkeypatch)
    runs = pin_support.image_docs(
        _FakeRuns(
            direction=_direction_doc(**pin_support.pin(fields)),
            storyboard=_storyboard_doc(),
            frame={"status": "done"},
        ),
        address,
    )
    service, ref = _service(monkeypatch, runs)
    if refused:
        with pytest.raises(Rc3StoryboardRefused) as exc:
            await service.create_rc3_frame_job(FRAME_REQUEST, "u1")
        assert exc.value.reason == "sheets_changed" and ref.docs == [] and runs.frames == []
    else:
        await service.create_rc3_frame_job(FRAME_REQUEST, "u1")
        assert len(ref.docs) == 1 and len(runs.frames) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_storyboard_edit_route_with_the_image_pin_enforced(monkeypatch, edit_env, fields, address, refused):
    pin_support.enforce(monkeypatch)
    edit_env.direction.update(pin_support.pin(fields))
    pin_support.image_docs(edit_env, address)
    if refused:
        exc = await _refusal(edit_env)
        assert exc.status_code == 409 and exc.detail["code"] == "sheets_changed"
        assert "CHAR:A" in exc.detail["message"] and edit_env.calls == []
    else:
        await route.edit_rc3_storyboard(_edit_request(edit_env), USER)
        assert len(edit_env.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_service_storyboard_edit_with_the_image_pin_enforced(monkeypatch, fields, address, refused):
    pin_support.enforce(monkeypatch)
    env = _EditService()
    env.direction.update(pin_support.pin(fields))
    service, txn = _txn_service(monkeypatch, env)
    pin_support.image_docs(service, address)
    if refused:
        with pytest.raises(Rc3StoryboardEditRefused) as exc:
            await _apply(service, env)
        assert exc.value.reason == "sheets_changed" and txn.updates == []
    else:
        assert await _apply(service, env) == 1


# --- sourceKo reading copies (#1010 D6) ---


@pytest.mark.asyncio
async def test_edit_forwards_source_ko_and_digest_is_unchanged_by_it(edit_env):
    plain = await route.edit_rc3_storyboard(_edit_request(edit_env), USER)
    with_ko = await route.edit_rc3_storyboard(
        _edit_request(edit_env, source_ko={"start_state": "새 시작."}), USER
    )

    # The Korean copy is not part of the digested storyboard.
    assert plain.storyboard_digest == with_ko.storyboard_digest
    assert edit_env.kwargs["source_ko_change"] == {
        "reset": None, "shot_id": FIRST, "fields": {"start_state": "New start."},
        "source_ko": {"start_state": "새 시작."},
    }


@pytest.mark.asyncio
async def test_request_without_source_ko_still_passes(edit_env):
    response = await route.edit_rc3_storyboard(_edit_request(edit_env), USER)
    assert response.edits_appended == 1
    assert edit_env.kwargs["source_ko_change"]["source_ko"] is None


@pytest.mark.asyncio
async def test_source_ko_for_a_field_not_edited_or_with_reset_is_refused(edit_env):
    exc = await _refusal(edit_env, source_ko={"visual_instruction": "x"})
    assert exc.status_code == 422 and exc.detail["code"] == "invalid_source_ko"
    exc = await _refusal(edit_env, reset="shot", fields=None, source_ko={"start_state": "x"})
    assert exc.detail["code"] == "invalid_source_ko"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_service_stores_and_clears_text_source_ko(monkeypatch):
    env = _EditService()
    service, txn = _txn_service(monkeypatch, env)

    change = {
        "reset": None, "shot_id": FIRST, "fields": {"start_state": "New start."},
        "source_ko": {"start_state": "새 시작."},
    }
    await _apply(service, env, source_ko_change=change)
    assert txn.updates[0][1]["textSourceKo"] == {FIRST: {"start_state": "새 시작."}}

    # An English edit of the same field drops its stale Korean copy; the other field stays.
    env.doc["textSourceKo"] = {FIRST: {"start_state": "옛것", "visual_instruction": "유지"}}
    txn.updates.clear()
    await _apply(service, env, source_ko_change=dict(change, source_ko=None))
    assert txn.updates[0][1]["textSourceKo"] == {FIRST: {"visual_instruction": "유지"}}

    # Reset of the only remaining shot, or of all, deletes the field.
    txn.updates.clear()
    reset_shot = {"reset": "shot", "shot_id": FIRST, "fields": None, "source_ko": None}
    await _apply(service, env, source_ko_change=reset_shot)
    assert txn.updates[0][1]["textSourceKo"] == fs.firestore.DELETE_FIELD
    env.doc["textSourceKo"] = {FIRST: {"start_state": "a"}, "OTHER": {"start_state": "b"}}
    txn.updates.clear()
    reset_all = {"reset": "all", "shot_id": None, "fields": None, "source_ko": None}
    await _apply(service, env, source_ko_change=reset_all)
    assert txn.updates[0][1]["textSourceKo"] == fs.firestore.DELETE_FIELD


@pytest.mark.asyncio
async def test_service_leaves_text_source_ko_alone_without_a_change(monkeypatch):
    env = _EditService()
    env.doc["textSourceKo"] = {FIRST: {"start_state": "유지"}}
    service, txn = _txn_service(monkeypatch, env)

    await _apply(service, env)
    assert "textSourceKo" not in txn.updates[0][1]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "existing, expected",
    [
        # pre-ship frame, drawn: its prompt is its image's text (#1019 S2)
        ({"status": "done", "imageKey": "k", "prompt": "TEXT"}, {"imagePrompt": "TEXT"}),
        # already has one: left alone
        ({"status": "done", "imageKey": "k", "prompt": "NEW", "imagePrompt": "OLD"}, {}),
        # failed draw: prompt belongs to an image that was never made
        ({"status": "failed", "imageKey": "k", "prompt": "NEW"}, {}),
        # no image
        ({"status": "done", "prompt": "TEXT"}, {}),
    ],
)
async def test_frame_create_records_the_text_of_the_image_in_place(monkeypatch, existing, expected):
    runs = _FakeRuns(direction=_direction_doc(), storyboard=_storyboard_doc(), frame=existing)
    service, _ = _service(monkeypatch, runs)

    await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    _, _, fields = runs.frames[0]
    assert {k: v for k, v in fields.items() if k == "imagePrompt"} == expected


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
async def test_storyboard_create_refuses_a_direction_with_a_new_sheet(monkeypatch):
    runs = _new_sheet_docs(_FakeRuns(direction=_direction_doc(**NEW_SHEET)))
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_storyboard_job(REQUEST, "u1")

    assert exc.value.reason == "sheets_changed" and "CHAR:C_NEW" in str(exc.value)
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_frame_create_refuses_a_direction_with_a_new_sheet(monkeypatch):
    runs = _new_sheet_docs(
        _FakeRuns(direction=_direction_doc(**NEW_SHEET), storyboard=_storyboard_doc())
    )
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    assert exc.value.reason == "sheets_changed" and ref.docs == [] and runs.frames == []


@pytest.mark.asyncio
async def test_storyboard_create_still_works_while_the_entity_has_no_sheet(monkeypatch):
    runs = _new_sheet_docs(
        _FakeRuns(direction=_direction_doc(**NEW_SHEET)), with_sheet=False
    )
    service, ref = _service(monkeypatch, runs)
    await service.create_rc3_storyboard_job(REQUEST, "u1")
    assert len(ref.docs) == 1


@pytest.mark.asyncio
async def test_storyboard_edit_with_a_new_sheet_is_409_sheets_changed(edit_env):
    edit_env.direction.update(NEW_SHEET)
    _new_sheet_docs(edit_env)
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "sheets_changed"
    assert "CHAR:C_NEW" in exc.detail["message"] and edit_env.calls == []


# --- #1027 S5: edit / reset / keep clear the frame's direction note --------------------------


def _noted(service):
    """A new storyboard whose every frame pinned direction text that has since changed."""
    service.doc["shotDirections"] = {f["shot_id"]: "OLD" for f in service.doc["storyboard"]["frames"]}


@pytest.mark.asyncio
async def test_keep_frame_writes_one_keep_record_changes_nothing_and_refreshes_one_pin(edit_env):
    _noted(edit_env)
    old = edit_env.doc["storyboardDigest"]

    response = await route.edit_rc3_storyboard(_edit_request(edit_env, reset="keep", fields=None), USER)

    assert response.edits_appended == 1 and response.storyboard_digest == old
    (args,) = edit_env.calls
    assert args[5] == edit_env.doc["storyboard"]
    assert [(r["kind"], r["shotId"]) for r in args[7]] == [("keep", FIRST)]
    assert edit_env.kwargs["shot_directions"] == {
        FIRST: sb_core.shot_directions(edit_env.direction["direction"])[FIRST]
    }
    assert edit_env.kwargs["source_ko_change"] is None


@pytest.mark.asyncio
async def test_keep_frame_without_a_note_or_pins_is_nothing_to_change(edit_env):
    exc = await _refusal(edit_env, reset="keep", fields=None)  # old storyboard: no pins
    assert exc.detail["code"] == "nothing_to_change"
    edit_env.doc["shotDirections"] = sb_core.shot_directions(edit_env.direction["direction"])
    exc = await _refusal(edit_env, reset="keep", fields=None)
    assert exc.detail["code"] == "nothing_to_change"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_edit_refreshes_only_the_edited_frames_direction_pin(edit_env):
    _noted(edit_env)
    await route.edit_rc3_storyboard(_edit_request(edit_env), USER)
    assert list(edit_env.kwargs["shot_directions"]) == [FIRST]


@pytest.mark.asyncio
async def test_reset_all_refreshes_every_frames_direction_pin(edit_env):
    _noted(edit_env)
    model = copy.deepcopy(edit_env.doc["storyboard"])
    model["frames"][0]["start_state"] = "The model's start."
    edit_env.doc["modelStoryboard"] = model
    await route.edit_rc3_storyboard(_edit_request(edit_env, reset="all", fields=None), USER)
    assert list(edit_env.kwargs["shot_directions"]) == [
        f["shot_id"] for f in edit_env.doc["storyboard"]["frames"]
    ]


@pytest.mark.asyncio
async def test_edit_on_an_old_storyboard_passes_no_pin(edit_env):
    await route.edit_rc3_storyboard(_edit_request(edit_env), USER)
    assert edit_env.kwargs["shot_directions"] is None


@pytest.mark.asyncio
async def test_service_merges_direction_pins_and_a_keep_changes_no_storyboard(monkeypatch):
    env = _EditService()
    env.doc["shotDirections"] = {FIRST: "old"}
    service, txn = _txn_service(monkeypatch, env)
    keep = [{"kind": "keep", "shotId": FIRST, "field": None, "before": None, "after": None}]

    await service.apply_storyboard_edit(
        "p", "r", "d", "s", env.doc["storyboardDigest"], env.doc["storyboard"],
        env.doc["storyboardDigest"], keep, EDITOR, None, shot_directions={FIRST: "new"},
    )

    (name, fields), = txn.updates
    assert fields["shotDirections"] == {FIRST: "new"}
    assert set(fields) == {"edits", "shotDirections"}  # no storyboard, digest, edited or model copy


@pytest.mark.asyncio
async def test_service_edit_merges_direction_pins_and_skips_an_old_storyboard(monkeypatch):
    env = _EditService()
    env.doc["shotDirections"] = {FIRST: "old"}
    service, txn = _txn_service(monkeypatch, env)
    new, records = sb_core.apply_frame_edit(env.doc["storyboard"], FIRST, {"start_state": "N."})
    await service.apply_storyboard_edit(
        "p", "r", "d", "s", env.doc["storyboardDigest"], new, sb_core.storyboard_digest(new),
        records, EDITOR, None, shot_directions={FIRST: "new"},
    )
    assert txn.updates[0][1]["shotDirections"] == {FIRST: "new"}
    assert txn.updates[0][1]["edited"] is True

    env2 = _EditService()
    service, txn = _txn_service(monkeypatch, env2)
    await service.apply_storyboard_edit(
        "p", "r", "d", "s", env2.doc["storyboardDigest"], new, sb_core.storyboard_digest(new),
        records, EDITOR, None, shot_directions={FIRST: "new"},
    )
    assert "shotDirections" not in txn.updates[0][1]


# --- #1027 S3, S5: a noted shot waits for the PD (audit: both block) -------------------------


def _beats_pinned(stale):
    from app.core import rc3_direction

    pins = rc3_direction.shot_beats(DIRECTION, SCRIPT)
    return {sid: ("OLD" if stale else text) for sid, text in pins.items()}


@pytest.mark.asyncio
async def test_storyboard_create_refuses_while_a_shot_shows_a_beat_note(monkeypatch):
    runs = _FakeRuns(direction=_direction_doc(shotBeats=_beats_pinned(stale=True)))
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_storyboard_job(REQUEST, "u1")

    assert exc.value.reason == "shot_input_changed" and "SH1" in str(exc.value)
    assert ref.docs == [] and runs.created == []


@pytest.mark.asyncio
async def test_a_refused_auto_start_for_a_beat_note_leaves_no_lock(monkeypatch):
    from app.models.job import Rc3AutoStart

    runs = _FakeRuns(direction=_direction_doc(shotBeats=_beats_pinned(stale=True)))
    service, ref = _service(monkeypatch, runs)
    request = Rc3StoryboardJobSubmitRequest(
        project_id="p", run_id="r", direction_id="d", auto=Rc3AutoStart(trigger="direction_approval")
    )

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_storyboard_job(request, "u1")

    assert exc.value.reason == "shot_input_changed"
    assert runs.locks == {} and ref.docs == []


@pytest.mark.asyncio
async def test_storyboard_create_goes_ahead_without_a_note_or_without_pins(monkeypatch):
    for direction in (
        _direction_doc(shotBeats=_beats_pinned(stale=False)),  # a keep cleared it
        _direction_doc(),  # a direction made before #1027
    ):
        runs = _FakeRuns(direction=direction)
        service, ref = _service(monkeypatch, runs)
        await service.create_rc3_storyboard_job(REQUEST, "u1")
        assert len(ref.docs) == 1


@pytest.mark.asyncio
async def test_frame_create_refuses_only_the_frame_that_shows_a_direction_note(monkeypatch):
    from app.core import rc3_storyboard

    pins = rc3_storyboard.shot_directions(DIRECTION)
    runs = _FakeRuns(
        direction=_direction_doc(),
        storyboard=_storyboard_doc(shotDirections={**pins, "SH1": "OLD"}),
    )
    service, ref = _service(monkeypatch, runs)

    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_frame_job(FRAME_REQUEST, "u1")

    assert exc.value.reason == "shot_input_changed"
    assert ref.docs == [] and runs.frames == []


@pytest.mark.asyncio
async def test_frame_create_goes_ahead_when_the_note_is_cleared_or_unpinned(monkeypatch):
    from app.core import rc3_storyboard

    for pins in (rc3_storyboard.shot_directions(DIRECTION), None):
        board = _storyboard_doc(**({"shotDirections": pins} if pins is not None else {}))
        runs = _FakeRuns(direction=_direction_doc(), storyboard=board)
        service, ref = _service(monkeypatch, runs)
        await service.create_rc3_frame_job(FRAME_REQUEST, "u1")
        assert len(runs.frames) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "module, name, request_",
    [
        (route, "submit_rc3_storyboard_job", REQUEST),
        (frame_route, "submit_rc3_frame_job", FRAME_REQUEST),
    ],
)
async def test_submit_maps_shot_input_changed_to_409(monkeypatch, tasks, module, name, request_):
    queue = _RouteQueue(refuse=Rc3StoryboardRefused("shot_input_changed", "noted"))
    monkeypatch.setattr(module, "get_job_queue_service", lambda: queue)

    with pytest.raises(HTTPException) as exc:
        await getattr(module, name)(request_, USER)

    assert exc.value.status_code == 409
