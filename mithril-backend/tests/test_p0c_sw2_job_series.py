"""Phase 0 P0C-SW-2 (SR-26 class, jobs): job-time readers of the series a project points at.

Six job-time readers took the project's ``seriesId`` and read that series' records with only the job's project checked
(P0-4e): the frame job's camera shadow and the direction job's Bible rooms (the series' Background Bible), the script
job's series canon (its master characters, into the prompt), the voice lookup and resolve of the video-request, clip and
cut jobs (its masters, from which ``resolve`` picks and may draft a profile voice), and the glossary job (its registries,
and location aliases on save). The project's owner can set ``seriesId``, so owning the project gave another owner's
series. Now:

- the 9 RC3 job submit routes check the project's series (``require_series_of_project_access``: the series' owner, or an
  admin by ``mithrilUsers``; no series, no series check), and the glossary submit does with a registry switch on;
- each RC3 job's check (``rc3_job_access.may_run``) checks the series the project names now for the job's stored user,
  records it for the job's task (P0-4i), and refuses the job when it fails (``series_forbidden``, a plain text);
- the readers compare the link they read with the recorded one (``match_checked_series``) before any series read: a link
  changed since is not read (rooms: a failed read; canon: none; voices: none picked or drafted; lookup: the job fails);
- the glossary job uses its stored series only while its user may use it (``_usable_series``).

Offline and $0: every store is an in-memory stand-in."""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

import app.api.rc3_access as access
import app.services.credits as credits
from app.api.routes import (
    id_converter_jobs,
    rc3_clip_jobs,
    rc3_cut_jobs,
    rc3_direction_jobs,
    rc3_frame_jobs,
    rc3_music_jobs,
    rc3_script_jobs,
    rc3_semantic_review_jobs,
    rc3_storyboard_jobs,
    rc3_video_request_jobs,
)
from app.config import get_settings
from app.core.series_link import SeriesLinkChanged, match_checked_series
from app.models import job as models
from app.models.job import JobStatus
from app.workers import rc3_job_access

OWNER = SimpleNamespace(uid="u1", role=None)
ADMIN = SimpleNamespace(uid="a1", role=None)  # an admin by mithrilUsers
FORGED = SimpleNamespace(uid="u9", role="admin")  # the proxy says admin; mithrilUsers does not
ADMINS = {"a1"}
SERIES = {"s-own": "u1", "s-own2": "u1", "s-theirs": "u2", "s-ownerless": None}
PROJECTS = {
    "solo": {"ownerId": "u1"},
    "empty-link": {"ownerId": "u1", "seriesId": ""},
    "own-series": {"ownerId": "u1", "seriesId": "s-own"},
    "foreign-series": {"ownerId": "u1", "seriesId": "s-theirs"},  # u1's project pointed at u2's series
    "ownerless-series": {"ownerId": "u1", "seriesId": "s-ownerless"},
    "missing-series": {"ownerId": "u1", "seriesId": "s-gone"},
    "bad-series": {"ownerId": "u1", "seriesId": "a/b"},
    "odd-series": {"ownerId": "u1", "seriesId": 7},
    "forged-series": {"ownerId": "u9", "seriesId": "s-theirs"},  # u9 owns the project, not the series
    "theirs-in-series": {"ownerId": "u2", "seriesId": "s-theirs"},  # an admin works on it
}
NOT_THE_CALLERS = ["foreign-series", "ownerless-series", "missing-series", "bad-series", "odd-series"]
NOT_THE_CALLERS_IDS = ["foreign", "ownerless", "missing", "malformed", "not-a-string"]
SERIES_FORBIDDEN = {"code": "forbidden", "message": "Only the series' owner or an admin can do this"}
ROOMS = {"L_HOME": {"envId": "env1", "roomId": "room1", "layoutVersion": 2, "approval": {"state": "approved"}}}
MASTERS = {"s-own": [{"id": "m1", "name": "에이", "voiceId": "vOwnMaster"}],
           "s-own2": [{"id": "m2", "name": "에이", "voiceId": "vOwn2Master"}],
           "s-theirs": [{"id": "m9", "name": "에이", "voiceId": "vTheirMaster"}]}


class Store:
    """Projects (mutable: a test moves a link), series owners and ``mithrilUsers``, with every read recorded."""

    def __init__(self):
        self.projects = {k: dict(v) for k, v in PROJECTS.items()}
        self.reads: list[tuple[str, Any]] = []
        self.fail: set[str] = set()

    async def get_project(self, project_id):
        self.reads.append(("project", project_id))
        if "project" in self.fail:
            raise RuntimeError("project read failed")
        project = self.projects.get(project_id)
        return dict(project) if project is not None else None

    async def series_owner(self, series_id):
        self.reads.append(("series", series_id))
        if "series" in self.fail:
            raise RuntimeError("series read failed")
        return SERIES.get(series_id) if isinstance(series_id, str) else None

    async def get_run(self, project_id, run_id):
        return {"script": {"scenes": [{"scene_id": "S1", "location_ref": "L_HOME"}]}}

    def series_reads(self):
        return [v for kind, v in self.reads if kind == "series"]


class Bible:
    roots: list[str] = []

    def __init__(self, db):
        self.db = db

    async def rooms_by_place(self, root):
        Bible.roots.append(root)
        return dict(ROOMS)

    async def camera_room(self, root, env_id, room_id):
        Bible.roots.append(f"camera:{root}")
        return {"views": [], "room": {}}


@pytest.fixture
def env(monkeypatch):
    store = Store()
    Bible.roots = []
    admin_reads: list[str] = []
    masters_read: list[Any] = []

    async def is_admin(uid):
        admin_reads.append(uid)
        return uid in ADMINS

    async def load_masters(series_id):
        masters_read.append(series_id)
        return [dict(m) for m in MASTERS.get(series_id, [])]

    import app.services.firestore as fs
    import app.services.rc3_background_bible as bible
    from app.workers.handlers import character_canon

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))
    monkeypatch.setattr(access, "get_rc3_run_service", lambda: store)
    monkeypatch.setattr(fs, "get_db", lambda: "db")
    monkeypatch.setattr(bible, "BibleStore", Bible)
    monkeypatch.setattr(character_canon, "_load_masters", load_masters)
    return SimpleNamespace(store=store, admin_reads=admin_reads, masters_read=masters_read)


async def _attempt(call):
    """Run in its own task (as a request or a job is), so what a check records does not outlive it; the outcome."""
    try:
        return await asyncio.create_task(call)
    except Exception as exc:  # noqa: BLE001 - the outcome is examined by the test
        return exc


async def _checked_then(project_id, user, read, *, moved_to: Any = "unchanged"):
    """The series check a route or job makes (recorded for this task), then the link moved (unless "unchanged"), then
    the reader."""
    await access.require_series_of_project_access(project_id, user)
    if moved_to != "unchanged":
        store = access.get_rc3_run_service()
        store.projects[project_id]["seriesId"] = moved_to
    return await read()


# ======================================================================================================== the job check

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
]
TASK_IDS = [t[0] for t in TASKS]
TYPES = {"process_rc3_script_job": "RC3_SCRIPT", "process_rc3_direction_job": "RC3_DIRECTION",
         "process_rc3_storyboard_job": "RC3_STORYBOARD", "process_rc3_frame_job": "RC3_FRAME",
         "process_rc3_video_request_job": "RC3_VIDEO_REQUEST", "process_rc3_clip_job": "RC3_CLIP",
         "process_rc3_cut_job": "RC3_CUT", "process_rc3_semantic_review_job": "RC3_SEMANTIC_REVIEW",
         "process_rc3_music_job": "RC3_MUSIC"}


class Queue:
    """The job queue: jobs by ID, failures recorded, and the RC3 job creators a worker chains with."""

    def __init__(self):
        self.jobs: dict[str, Any] = {}
        self.failed: list[tuple] = []
        self.created: list[tuple[str, str, Any]] = []

    async def get_job(self, job_id):
        return self.jobs.get(job_id)

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failed.append((job_id, code, message, retryable))

    async def begin_frame_job(self, job_id):
        return "run"  # this delivery takes the job (tests/test_rc3_keyframe_start.py)

    def _create(self, kind, request, user_id, **extra):
        job_id = f"{kind}-{len(self.created) + 1}"
        job = job_of(user_id, request.project_id, kind=kind, id=job_id, rc3_run_id=request.run_id,
                     rc3_direction_id=request.direction_id, rc3_storyboard_id=request.storyboard_id,
                     rc3_shot_id=request.shot_id, rc3_plan_id=getattr(request, "plan_id", None),
                     rc3_revoice=bool(getattr(request, "revoice", False)))
        job.created_at = datetime.now(UTC)
        self.jobs[job_id] = job
        self.created.append((kind, user_id, request))
        return job

    async def create_rc3_frame_job(self, request, user_id, **extra):
        return self._create("RC3_FRAME", request, user_id, **extra)

    async def create_rc3_clip_job(self, request, user_id, **extra):
        return self._create("RC3_CLIP", request, user_id, **extra)


def job_of(user_id, project_id, *, kind="RC3_DIRECTION", status=JobStatus.PENDING, **fields):
    base = {"id": "j1", "rc3_run_id": "r1", "rc3_direction_id": None, "rc3_storyboard_id": None, "rc3_plan_id": None,
            "rc3_shot_id": None}
    base.update(fields)
    return SimpleNamespace(type=getattr(models.JobType, kind), user_id=user_id, project_id=project_id, status=status,
                           **base)


@pytest.fixture
def worker(env, monkeypatch):
    """The tasks with their handlers replaced (``install``), on the recording queue; the stage documents failed are
    recorded. A handler may read inside the job's task."""
    import app.runtime.lease as lease
    import app.runtime.reaper as reaper
    import app.services.firestore as firestore
    from app.workers import tasks

    state = SimpleNamespace(queue=Queue(), handled=[], stage_failed=[], tasks=tasks, env=env)
    monkeypatch.setattr(firestore, "get_job_queue_service", lambda: state.queue)

    async def fail_stage_doc(job, message, code="lost_worker"):
        state.stage_failed.append((job["id"], message, code))

    @contextlib.asynccontextmanager
    async def no_lease(job_id):
        yield

    monkeypatch.setattr(reaper, "fail_stage_doc", fail_stage_doc)
    monkeypatch.setattr(lease, "job_lease", no_lease)

    def install(task, body=None):
        _, module_name, function = task

        async def handler(job_id, *args, **kwargs):
            job = state.queue.jobs[job_id]
            state.handled.append((job_id, job.user_id))
            got = await body(job) if body else None
            return {"job_id": job_id, "status": "completed", "got": got}

        monkeypatch.setattr(importlib.import_module(module_name), function, handler)

    async def run(task_name, job_id="j1"):
        return await asyncio.create_task(getattr(tasks, task_name)(job_id))

    state.install, state.run = install, run
    return state


def _task(name):
    return next(t for t in TASKS if t[0] == name)


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
@pytest.mark.parametrize("project_id", NOT_THE_CALLERS, ids=NOT_THE_CALLERS_IDS)
async def test_a_job_whose_project_names_a_series_its_user_may_not_use_is_refused_before_the_handler(
        worker, task, project_id):
    worker.queue.jobs["j1"] = job_of("u1", project_id, kind=TYPES[task[0]])
    worker.install(task)

    result = await worker.run(task[0])

    assert worker.handled == []
    assert worker.queue.failed == [("j1", "series_forbidden", rc3_job_access.SERIES_REFUSED, False)]
    assert worker.stage_failed == [("j1", rc3_job_access.SERIES_REFUSED, "series_forbidden")]
    assert result == {"job_id": "j1", "status": "failed", "error": rc3_job_access.SERIES_REFUSED}


def test_the_series_refusal_is_plain_words_with_a_code_of_its_own():
    assert rc3_job_access.SERIES_REFUSED_CODE == "series_forbidden"
    assert rc3_job_access.SERIES_REFUSED == "This project is in a series you don't have access to, so this job was stopped"
    assert rc3_job_access.SERIES_REFUSED != rc3_job_access.REFUSED


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
async def test_a_job_refused_for_its_project_keeps_its_own_code_and_text(worker, task):
    worker.queue.jobs["j1"] = job_of("u3", "own-series", kind=TYPES[task[0]])  # a stranger, before any series check
    worker.install(task)

    result = await worker.run(task[0])

    assert worker.queue.failed == [("j1", "invalid_request", rc3_job_access.REFUSED, False)]
    assert result["error"] == rc3_job_access.REFUSED
    assert worker.env.store.series_reads() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=TASK_IDS)
@pytest.mark.parametrize("project_id, user_id, series", [
    ("own-series", "u1", "s-own"),
    ("theirs-in-series", "a1", "s-theirs"),  # an admin by mithrilUsers, on another owner's project and series
    ("solo", "u1", None),
    ("empty-link", "u1", None),
], ids=["owner", "admin", "no-series", "empty-link"])
async def test_the_owner_s_or_an_admin_s_job_runs_with_the_series_it_checked_recorded(
        worker, task, project_id, user_id, series):
    async def body(job):
        match_checked_series(project_id, series)  # the series checked: no refusal
        try:
            match_checked_series(project_id, "s-other")
        except SeriesLinkChanged:
            return "another series refused"
        return "another series allowed"

    worker.queue.jobs["j1"] = job_of(user_id, project_id, kind=TYPES[task[0]])
    worker.install(task, body)

    result = await worker.run(task[0])

    assert worker.handled == [("j1", user_id)]
    assert result["got"] == "another series refused"
    assert worker.queue.failed == []
    assert worker.env.store.series_reads() == ([series] if series else [])


@pytest.mark.asyncio
async def test_a_job_s_admin_is_one_by_mithril_users_not_by_any_role(worker):
    worker.queue.jobs["j1"] = job_of("u9", "forged-series")  # u9 owns the project; the proxy once called u9 admin
    worker.install(_task("process_rc3_direction_job"))

    await worker.run("process_rc3_direction_job")

    assert worker.handled == []
    assert worker.queue.failed == [("j1", "series_forbidden", rc3_job_access.SERIES_REFUSED, False)]
    assert "u9" in worker.env.admin_reads


@pytest.mark.asyncio
async def test_a_job_from_before_this_check_is_checked_the_same_way_and_loses_nothing(worker, monkeypatch):
    """Old jobs carry no stored series; every job carries its user, which is all the check needs."""
    old = job_of("u1", "own-series")
    assert not hasattr(old, "checkedSeriesId") and not hasattr(old, "series_id")
    worker.queue.jobs["j1"] = old

    from app.workers.handlers import rc3_direction_generation as direction

    monkeypatch.setattr(direction, "get_rc3_run_service", access.get_rc3_run_service)

    async def body(job):
        return await direction._bible_room_read(job.project_id)

    worker.install(_task("process_rc3_direction_job"), body)
    result = await worker.run("process_rc3_direction_job")

    assert result["got"] == (ROOMS, False)
    assert Bible.roots == ["series/s-own"]


@pytest.mark.asyncio
async def test_a_link_moved_before_the_job_runs_to_another_series_of_the_same_owner_is_read(worker, monkeypatch):
    """No boundary is crossed (decision recorded in the packet): the job checks the series the project names when it
    runs, for its user, and reads that one; the series named at submit is not kept on the job."""
    from app.workers.handlers import rc3_direction_generation as direction

    monkeypatch.setattr(direction, "get_rc3_run_service", access.get_rc3_run_service)
    worker.env.store.projects["own-series"]["seriesId"] = "s-own2"  # moved after the submit, before the job
    worker.queue.jobs["j1"] = job_of("u1", "own-series")

    async def body(job):
        return await direction._bible_room_read(job.project_id)

    worker.install(_task("process_rc3_direction_job"), body)
    result = await worker.run("process_rc3_direction_job")

    assert result["got"] == (ROOMS, False)
    assert Bible.roots == ["series/s-own2"]


@pytest.mark.asyncio
async def test_a_failed_series_read_is_an_error_never_access(worker):
    worker.queue.jobs["j1"] = job_of("u1", "own-series")
    worker.install(_task("process_rc3_direction_job"))
    worker.env.store.fail.add("series")

    result = await worker.run("process_rc3_direction_job")

    assert worker.handled == []
    assert result["status"] == "error"
    assert worker.queue.failed == []  # not ended as refused: the job may run once the read works


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED])
async def test_a_finished_job_refused_for_its_series_is_not_rewritten(worker, status):
    worker.queue.jobs["j1"] = job_of("u1", "foreign-series", status=status)
    worker.install(_task("process_rc3_direction_job"))

    result = await worker.run("process_rc3_direction_job")

    assert worker.handled == []
    assert worker.queue.failed == [] and worker.stage_failed == []
    assert result["error"] == rc3_job_access.SERIES_REFUSED


@pytest.mark.asyncio
async def test_a_series_refusal_logs_the_job_and_user_only(worker, caplog):
    worker.queue.jobs["j1"] = job_of("u1", "foreign-series")
    worker.install(_task("process_rc3_direction_job"))
    with caplog.at_level(logging.WARNING, logger="app.workers.rc3_job_access"):
        await worker.run("process_rc3_direction_job")
    messages = [r.getMessage() for r in caplog.records if r.name == "app.workers.rc3_job_access"]
    assert messages == ["[RC3-ACCESS] Job j1 refused before any read: user 'u1' may not use the series its project "
                        "names"]


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id, allowed", [("foreign-series", False), ("own-series", True), ("solo", True)])
async def test_may_run_answers_exactly_true_or_false_for_the_series(worker, project_id, allowed):
    worker.queue.jobs["j1"] = job_of("u1", project_id)
    assert await asyncio.create_task(rc3_job_access.may_run("j1")) is allowed


# ========================================================================================================== the readers


def _shadow(project_id):
    from app.services import rc3_camera_shadow as shadow

    async def read():
        direction = {"direction": {"shots": [{"shot_id": "sh1", "scene_id": "S1"}]}}
        return await shadow.shadow_for_frame(access.get_rc3_run_service(), project_id, "r1", direction, "sh1", db="db")

    return read


@pytest.fixture
def solved(monkeypatch):
    from app.services import rc3_camera_shadow as shadow

    monkeypatch.setattr(shadow.rc3_camera, "first_frame", lambda direction, shot: {"shot": shot})
    monkeypatch.setattr(shadow.rc3_camera, "solve", lambda first, room, views: {"status": shadow.rc3_camera.SOLVED})
    monkeypatch.setattr(shadow.rc3_camera, "visible_set_block", lambda state: "SET")
    monkeypatch.setattr(shadow.rc3_camera, "camera_questions", lambda state: [])


def _rooms(monkeypatch, project_id):
    from app.workers.handlers import rc3_direction_generation as direction

    monkeypatch.setattr(direction, "get_rc3_run_service", access.get_rc3_run_service)
    return lambda: direction._bible_room_read(project_id)


def _canon(monkeypatch, project_id):
    from app.workers.handlers import rc3_script_generation as script

    monkeypatch.setattr(script, "get_rc3_run_service", access.get_rc3_run_service)
    job = SimpleNamespace(id="j1", project_id=project_id, user_id="u1")
    glossary = [{"name": "에이", "type": "CHARACTER", "variants": [{"id": "C_A"}]}]
    return lambda: script._series_canon(job, glossary)


@pytest.mark.asyncio
async def test_frame_shadow_reads_the_owner_s_own_series(env, solved):
    record = await _attempt(_checked_then("own-series", OWNER, _shadow("own-series")))
    assert record["status"] == "solved"
    assert Bible.roots == ["series/s-own", "camera:series/s-own"]


@pytest.mark.asyncio
@pytest.mark.parametrize("moved_to", ["s-theirs", "s-own2", "", None], ids=["foreign", "own-other", "empty", "none"])
async def test_frame_shadow_reads_no_series_whose_link_changed_after_the_check(env, solved, moved_to):
    record = await _attempt(_checked_then("own-series", OWNER, _shadow("own-series"), moved_to=moved_to))
    assert record["status"] == "error"
    assert record["error"].startswith("SeriesLinkChanged: ")
    assert Bible.roots == []


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["solo", "empty-link"])
async def test_frame_shadow_without_a_series_reads_the_project_and_no_series(env, solved, project_id):
    record = await _attempt(_checked_then(project_id, OWNER, _shadow(project_id)))
    assert record["status"] == "solved"
    assert Bible.roots == [f"projects/{project_id}", f"camera:projects/{project_id}"]
    assert env.store.series_reads() == []


@pytest.mark.asyncio
async def test_frame_shadow_refuses_a_series_linked_after_a_no_series_check(env, solved):
    record = await _attempt(_checked_then("solo", OWNER, _shadow("solo"), moved_to="s-theirs"))
    assert record["status"] == "error" and Bible.roots == []


@pytest.mark.asyncio
async def test_direction_rooms_read_the_owner_s_own_series(env, monkeypatch):
    got = await _attempt(_checked_then("own-series", OWNER, _rooms(monkeypatch, "own-series")))
    assert got == (ROOMS, False)
    assert Bible.roots == ["series/s-own"]


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id, moved_to", [("own-series", "s-theirs"), ("own-series", "s-own2"),
                                                  ("own-series", None), ("solo", "s-theirs")],
                         ids=["foreign", "own-other", "unlinked", "linked-after-no-series"])
async def test_direction_rooms_whose_link_changed_are_a_failed_read_never_roomless(env, monkeypatch, project_id,
                                                                                   moved_to):
    got = await _attempt(_checked_then(project_id, OWNER, _rooms(monkeypatch, project_id), moved_to=moved_to))
    assert got == ({}, True)  # every script place ROOM_UNAVAILABLE, never "no room here"
    assert Bible.roots == []


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["solo", "empty-link"])
async def test_direction_rooms_without_a_series_are_the_project_s(env, monkeypatch, project_id):
    got = await _attempt(_checked_then(project_id, OWNER, _rooms(monkeypatch, project_id)))
    assert got == (ROOMS, False)
    assert Bible.roots == [f"projects/{project_id}"]
    assert env.store.series_reads() == []


@pytest.mark.asyncio
async def test_script_canon_reads_the_owner_s_own_series(env, monkeypatch):
    canon = await _attempt(_checked_then("own-series", OWNER, _canon(monkeypatch, "own-series")))
    assert canon and env.masters_read == ["s-own"]


@pytest.mark.asyncio
@pytest.mark.parametrize("moved_to", ["s-theirs", "s-own2", None], ids=["foreign", "own-other", "unlinked"])
async def test_script_canon_of_a_changed_link_is_none_and_reads_no_master(env, monkeypatch, moved_to, caplog):
    with caplog.at_level(logging.WARNING):
        canon = await _attempt(_checked_then("own-series", OWNER, _canon(monkeypatch, "own-series"), moved_to=moved_to))
    assert canon == []
    assert env.masters_read == []
    assert any("series canon skipped" in r.getMessage() for r in caplog.records)  # the reason is logged


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["solo", "empty-link"])
async def test_script_canon_without_a_series_is_none_and_reads_no_master(env, monkeypatch, project_id):
    canon = await _attempt(_checked_then(project_id, OWNER, _canon(monkeypatch, project_id)))
    assert canon == [] and env.masters_read == []


class VoiceRuns:
    def __init__(self, store):
        self.store = store
        self.created: list[dict] = []
        self.listed: list[str] = []

    async def get_project(self, project_id):
        return await self.store.get_project(project_id)

    async def list_voice_profiles(self, project_id):
        self.listed.append(project_id)
        return []

    async def create_voice_profile(self, project_id, profile):
        self.created.append(profile)
        return {**profile, "docId": "new"}

    async def note_voice_profile_use(self, project_id, doc_id, union):
        return None

    async def list_cast_voices(self, project_id):
        return {}


@pytest.fixture
def voices(env, monkeypatch):
    from app.workers.handlers import rc3_voices

    runs = VoiceRuns(env.store)

    async def get_data(project_id):
        return {"glossary": [{"name": "에이", "type": "CHARACTER", "variants": [{"id": "C_A"}]}]}

    monkeypatch.setattr(rc3_voices, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc3_voices, "get_id_converter_service", lambda: SimpleNamespace(get_data=get_data))
    return SimpleNamespace(module=rc3_voices, runs=runs)


@pytest.mark.asyncio
async def test_voice_resolve_drafts_from_the_owner_s_own_series_master(env, voices):
    choice = await _attempt(_checked_then("own-series", OWNER, lambda: voices.module.resolve("own-series", "C_A")))
    assert choice.voice_id == "vOwnMaster"
    assert env.masters_read == ["s-own"]
    assert [p["masterId"] for p in voices.runs.created] == ["m1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("moved_to", ["s-theirs", "s-own2", None], ids=["foreign", "own-other", "unlinked"])
async def test_voice_resolve_of_a_changed_link_picks_and_drafts_nothing(env, voices, moved_to):
    choice = await _attempt(_checked_then("own-series", OWNER, lambda: voices.module.resolve("own-series", "C_A"),
                                          moved_to=moved_to))
    assert choice is None  # the caller's fallback
    assert env.masters_read == [] and voices.runs.listed == [] and voices.runs.created == []


@pytest.mark.asyncio
async def test_voice_resolve_without_a_series_drafts_from_the_pool_and_reads_no_master(env, voices):
    choice = await _attempt(_checked_then("solo", OWNER, lambda: voices.module.resolve("solo", "C_A")))
    assert choice is not None and choice.voice_id != "vOwnMaster"
    assert env.masters_read == [] and env.store.series_reads() == []


@pytest.mark.asyncio
async def test_voice_resolve_refuses_a_series_linked_after_a_no_series_check(env, voices):
    choice = await _attempt(_checked_then("solo", OWNER, lambda: voices.module.resolve("solo", "C_A"),
                                          moved_to="s-theirs"))
    assert choice is None and env.masters_read == [] and voices.runs.created == []


@pytest.mark.asyncio
async def test_voice_lookup_reads_the_owner_s_own_series(env, voices):
    found = await _attempt(_checked_then("own-series", OWNER, lambda: voices.module.lookup("own-series", ["C_A"])))
    assert found == {"C_A": None}
    assert env.masters_read == ["s-own"] and voices.runs.listed == ["own-series"]


@pytest.mark.asyncio
@pytest.mark.parametrize("moved_to", ["s-theirs", "s-own2", None], ids=["foreign", "own-other", "unlinked"])
async def test_voice_lookup_of_a_changed_link_fails_the_job_before_any_read(env, voices, moved_to):
    outcome = await _attempt(_checked_then("own-series", OWNER, lambda: voices.module.lookup("own-series", ["C_A"]),
                                           moved_to=moved_to))
    assert isinstance(outcome, SeriesLinkChanged)
    assert env.masters_read == [] and voices.runs.listed == [] and voices.runs.created == []


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", ["solo", "empty-link"])
async def test_voice_lookup_without_a_series_reads_no_master(env, voices, project_id):
    found = await _attempt(_checked_then(project_id, OWNER, lambda: voices.module.lookup(project_id, ["C_A"])))
    assert found == {"C_A": None} and env.masters_read == []


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", NOT_THE_CALLERS, ids=NOT_THE_CALLERS_IDS)
async def test_through_the_job_check_another_owner_s_series_drafts_no_voice(worker, voices, project_id):
    """The Medium case end to end: a clip job on a project pointed at a series that is not its user's."""
    worker.queue.jobs["j1"] = job_of("u1", project_id, kind="RC3_CLIP")

    async def body(job):
        return await voices.module.resolve(job.project_id, "C_A")

    worker.install(_task("process_rc3_clip_job"), body)
    result = await worker.run("process_rc3_clip_job")

    assert result["error"] == rc3_job_access.SERIES_REFUSED
    assert worker.env.masters_read == [] and voices.runs.created == [] and voices.runs.listed == []


# ======================================================================================================= submit routes

_RUN = {"run_id": "r"}
_DIR = {**_RUN, "direction_id": "d"}
_SB = {**_DIR, "storyboard_id": "s"}
ROUTE_MODULES = (rc3_script_jobs, rc3_direction_jobs, rc3_storyboard_jobs, rc3_frame_jobs, rc3_video_request_jobs,
                 rc3_clip_jobs, rc3_cut_jobs, rc3_music_jobs, rc3_semantic_review_jobs, id_converter_jobs)
DOWNSTREAM = ("enforce_spend", "get_job_queue_service", "get_rc3_run_service", "_require_ready_providers", "enqueue")
ROUTES = [
    ("script", rc3_script_jobs, "submit_rc3_script_job", models.Rc3ScriptJobSubmitRequest,
     {"text": "이야기", "brief": {}}),
    ("direction", rc3_direction_jobs, "submit_rc3_direction_job", models.Rc3DirectionJobSubmitRequest, _RUN),
    ("storyboard", rc3_storyboard_jobs, "submit_rc3_storyboard_job", models.Rc3StoryboardJobSubmitRequest, _DIR),
    ("frame", rc3_frame_jobs, "submit_rc3_frame_job", models.Rc3FrameJobSubmitRequest, {**_SB, "shot_id": "sh"}),
    ("frames-readiness", rc3_frame_jobs, "rc3_frames_readiness", models.Rc3FramesReadinessRequest, _SB),
    ("frames-start", rc3_frame_jobs, "start_rc3_frames", models.Rc3FramesStartRequest, {**_SB, "shot_ids": ["sh"]}),
    ("video-request", rc3_video_request_jobs, "submit_rc3_video_request_job",
     models.Rc3VideoRequestJobSubmitRequest, {**_SB, "budget_usd": 1.0}),
    ("clip", rc3_clip_jobs, "submit_rc3_clip_job", models.Rc3ClipJobSubmitRequest,
     {**_SB, "plan_id": "pl", "shot_id": "sh"}),
    ("revoice", rc3_clip_jobs, "submit_rc3_clip_job", models.Rc3ClipJobSubmitRequest,
     {**_SB, "plan_id": "pl", "shot_id": "sh", "revoice": True}),
    ("cut", rc3_cut_jobs, "submit_rc3_cut_job", models.Rc3CutJobSubmitRequest,
     {**_SB, "plan_id": "pl", "clips": [{"shot_id": "sh", "video_key": "v.mp4"}]}),
    ("music", rc3_music_jobs, "submit_rc3_music_job", models.Rc3MusicJobSubmitRequest,
     {**_SB, "plan_id": "pl", "length_sec": 10.0}),
    ("semantic-review", rc3_semantic_review_jobs, "submit_rc3_semantic_review_job",
     models.Rc3SemanticReviewJobSubmitRequest, {**_RUN, "script_digest": "g"}),
]
GLOSSARY = ("glossary", id_converter_jobs, "submit_glossary_analysis_job", models.IdConverterGlossaryJobSubmitRequest,
            {"original_text": "이야기"})
ROUTE_IDS = [r[0] for r in ROUTES]


class Proceeded(Exception):
    pass


@pytest.fixture
def routes(env, monkeypatch):
    proceeded: list[str] = []

    def downstream(name):
        def proceed(*args, **kwargs):
            proceeded.append(name)
            raise Proceeded(name)

        return proceed

    for module in ROUTE_MODULES:
        for name in DOWNSTREAM:
            if hasattr(module, name):
                monkeypatch.setattr(module, name, downstream(name))
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_provider_readiness_enabled", True)
    monkeypatch.setattr(settings, "character_registry_enabled", False, raising=False)
    monkeypatch.setattr(settings, "place_registry_enabled", False, raising=False)
    return SimpleNamespace(proceeded=proceeded, settings=settings)


def _submit(route, project_id, user):
    _, module, endpoint, model, fields = route
    return getattr(module, endpoint)(model(project_id=project_id, **fields), user)


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
@pytest.mark.parametrize("project_id", NOT_THE_CALLERS, ids=NOT_THE_CALLERS_IDS)
async def test_a_job_submit_on_a_series_that_is_not_the_callers_is_refused_before_anything_else(env, routes, route,
                                                                                              project_id):
    outcome = await _attempt(_submit(route, project_id, OWNER))
    assert isinstance(outcome, HTTPException) and outcome.status_code == 403
    assert outcome.detail == SERIES_FORBIDDEN
    assert routes.proceeded == []


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
@pytest.mark.parametrize("project_id, user", [("own-series", OWNER), ("theirs-in-series", ADMIN), ("solo", OWNER),
                                              ("empty-link", OWNER)],
                         ids=["owner", "admin", "no-series", "empty-link"])
async def test_a_job_submit_by_the_series_owner_or_an_admin_goes_on(env, routes, route, project_id, user):
    outcome = await _attempt(_submit(route, project_id, user))
    assert isinstance(outcome, Proceeded), outcome
    series = PROJECTS[project_id].get("seriesId")
    assert env.store.series_reads() == ([series] if series else [])


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=ROUTE_IDS)
async def test_a_job_submit_s_admin_is_one_by_mithril_users(env, routes, route):
    outcome = await _attempt(_submit(route, "forged-series", FORGED))
    assert isinstance(outcome, HTTPException) and outcome.status_code == 403
    assert routes.proceeded == []


@pytest.mark.asyncio
@pytest.mark.parametrize("registry", ["character_registry_enabled", "place_registry_enabled"])
async def test_the_glossary_submit_checks_the_series_with_a_registry_on(env, routes, registry, monkeypatch):
    monkeypatch.setattr(routes.settings, registry, True, raising=False)
    refused = await _attempt(_submit(GLOSSARY, "foreign-series", OWNER))
    assert isinstance(refused, HTTPException) and refused.detail == SERIES_FORBIDDEN
    assert routes.proceeded == []
    assert isinstance(await _attempt(_submit(GLOSSARY, "own-series", OWNER)), Proceeded)


@pytest.mark.asyncio
async def test_the_glossary_submit_with_the_registries_off_stores_no_series_and_checks_none(env, routes):
    outcome = await _attempt(_submit(GLOSSARY, "foreign-series", OWNER))
    assert isinstance(outcome, Proceeded)
    assert env.store.series_reads() == []


# ===================================================================================================== the glossary job


class Glossary:
    """The glossary handler on stand-ins (as ``test_id_converter_character_registry.Wiring``), with the series owners
    and ``mithrilUsers`` of this file."""

    def __init__(self, monkeypatch, env, *, series_id, user_id="u1", registries=True):
        from tests.test_id_converter_character_registry import REPORT, Wiring

        self.resolve = AsyncMock(return_value=({}, REPORT))
        self.place = AsyncMock(return_value=({}, {"joins": [], "registered": [], "skipped": []}))
        self.wiring = Wiring(monkeypatch, gate=registries, series_id=series_id, resolve=self.resolve)
        self.wiring.job.user_id = user_id
        from app.workers.handlers import id_converter_generation as h

        self.h = h
        monkeypatch.setattr(h, "get_place_registry_service", lambda: SimpleNamespace(resolve=self.place))
        monkeypatch.setattr(h.settings, "place_registry_enabled", registries, raising=False)
        monkeypatch.setattr(access, "get_rc3_run_service", lambda: env.store)
        monkeypatch.setattr(credits, "get_credits_service",
                            lambda: SimpleNamespace(is_admin=AsyncMock(side_effect=lambda uid: uid in ADMINS),
                                                    record_credit=AsyncMock()))

    async def run(self):
        result = await self.h.process_glossary_analysis("job1")
        completed = self.wiring.completed_kwargs()
        return SimpleNamespace(result=result, character=completed["character_registry_report"],
                               place=completed["place_registry_report"],
                               saved_series=self.wiring.converter.update_glossary.call_args.kwargs["series_id"])


@pytest.mark.asyncio
@pytest.mark.parametrize("series_id, user_id", [("s-own", "u1"), ("s-theirs", "a1")], ids=["owner", "admin"])
async def test_the_glossary_job_uses_a_series_its_user_may_use(env, monkeypatch, series_id, user_id):
    g = Glossary(monkeypatch, env, series_id=series_id, user_id=user_id)
    got = await g.run()
    assert got.result["status"] == "completed"
    assert g.resolve.await_args.args[0] == series_id and g.place.await_args.args[0] == series_id
    assert got.saved_series == series_id


@pytest.mark.asyncio
@pytest.mark.parametrize("series_id", ["s-theirs", "s-ownerless", "s-gone", "a/b"])
@pytest.mark.parametrize("user_id", ["u1", "u9", None])
async def test_the_glossary_job_never_uses_a_series_its_user_may_not_use(env, monkeypatch, series_id, user_id, caplog):
    g = Glossary(monkeypatch, env, series_id=series_id, user_id=user_id)
    with caplog.at_level(logging.WARNING, logger="app.workers.handlers.id_converter_generation"):
        got = await g.run()
    assert ("[ID-CONV-GLOSSARY] job1 - the job's series was not used (SeriesForbidden): its user may not use it, or "
            "that could not be read") in [r.getMessage() for r in caplog.records]
    assert got.result["status"] == "completed"  # as with no series
    g.resolve.assert_not_called()
    g.place.assert_not_called()
    assert got.saved_series is None  # no location aliases into that series
    assert got.character == got.place == {"error": "SeriesForbidden"}


@pytest.mark.asyncio
async def test_the_glossary_job_with_the_registries_off_records_no_report_but_saves_no_unchecked_series(env,
                                                                                                    monkeypatch):
    g = Glossary(monkeypatch, env, series_id="s-theirs", registries=False)
    got = await g.run()
    assert got.character is None and got.place is None
    assert got.saved_series is None


@pytest.mark.asyncio
async def test_the_glossary_job_s_failed_series_read_uses_no_series(env, monkeypatch):
    g = Glossary(monkeypatch, env, series_id="s-own")
    env.store.fail.add("series")
    got = await g.run()
    assert got.result["status"] == "completed"
    g.resolve.assert_not_called()
    assert got.character == got.place == {"error": "RuntimeError"}
    assert got.saved_series is None


@pytest.mark.asyncio
async def test_the_glossary_job_without_a_series_reads_none(env, monkeypatch):
    g = Glossary(monkeypatch, env, series_id=None)
    got = await g.run()
    assert got.character is None and got.place is None and got.saved_series is None
    assert env.store.series_reads() == [] and env.admin_reads == []


@pytest.mark.asyncio
async def test_may_use_series_is_no_without_a_user(env):
    assert await access.may_use_series("s-own", "u1") is True
    assert await access.may_use_series("s-own", None) is False
    assert await access.may_use_series("s-own", "") is False
    assert env.store.series_reads() == ["s-own"]


@pytest.mark.asyncio
@pytest.mark.parametrize("series_id, user_id, allowed", [
    ("s-own", "u1", True), ("s-theirs", "a1", True),  # the owner; an admin by mithrilUsers
    ("s-theirs", "u1", False), ("s-ownerless", "u1", False), ("s-gone", "u1", False), ("a/b", "u1", False),
    (7, "u1", False), ("s-theirs", "u9", False),
])
async def test_may_use_series_answers_exactly_yes_or_no_as_the_series_check(env, series_id, user_id, allowed):
    assert await access.may_use_series(series_id, user_id) is allowed


@pytest.mark.asyncio
async def test_may_use_series_raises_a_failed_read(env):
    env.store.fail.add("series")
    with pytest.raises(RuntimeError):
        await access.may_use_series("s-own", "u1")


# ======================================================================================================== chained jobs


@pytest.mark.asyncio
@pytest.mark.parametrize("submitter", ["u1", "a1"], ids=["owner", "admin"])
async def test_started_frames_run_under_the_submitter_and_keep_the_series(worker, monkeypatch, solved, submitter):
    """2026-12-17: a person starts the keyframes (the storyboard job queued them before). Each frame job is created under
    the user who started it, passes the series check for that user, and its camera shadow reads the series' rooms."""
    from app.services import rc3_keyframe_start as keyframes

    project_id = "own-series" if submitter == "u1" else "theirs-in-series"
    series = PROJECTS[project_id]["seriesId"]
    monkeypatch.setattr(keyframes.get_settings(), "rc3_sequential_keyframes_enabled", False)
    shots = [{"shotId": s, "order": i, "state": "ready", "reasons": []} for i, s in enumerate(("sh1", "sh2"))]

    async def load(queue, runs, ids):
        return {"direction": {}, "storyboard": {}, "shot_ids": ["sh1", "sh2"], "frames": {}, "facts": {},
                "reached": set(), "readiness": {"storyboardDigest": "g", "shots": shots}}

    monkeypatch.setattr(keyframes, "_load", load)
    frame_results = []

    async def enqueue(job_id):  # the broker: the frame task in its own task
        frame_results.append(await worker.run("process_rc3_frame_job", job_id))

    async def pay(count):
        assert count == 2

    async def frame_body(job):
        return (await _shadow(job.project_id)())["status"]

    worker.install(_task("process_rc3_frame_job"), frame_body)

    result = await keyframes.start(worker.queue, SimpleNamespace(), submitter, project_id, "r1", "d1", "sb1", "g",
                                   ["sh1", "sh2"], pay=pay, enqueue=enqueue)

    assert result == {"queued": ["sh1", "sh2"], "waiting": [], "skipped": [], "failed": []}
    assert [(kind, user) for kind, user, _ in worker.queue.created] == [("RC3_FRAME", submitter)] * 2
    assert [r["got"] for r in frame_results] == ["solved", "solved"]
    assert Bible.roots.count(f"series/{series}") == 2  # each frame read the series' rooms
    assert worker.queue.failed == []


@pytest.mark.asyncio
async def test_frame_to_next_frame_runs_under_the_submitter_and_keeps_the_series(worker, monkeypatch, solved):
    from app.core import rc3_storyboard
    from app.workers.handlers import rc3_frame_generation as frame

    monkeypatch.setattr(rc3_storyboard, "scene_neighbours", lambda direction, shot: ("sh0", "sh2"))
    next_results = []

    async def enqueue_frame(job_id):
        next_results.append(await worker.run("process_rc3_frame_job", job_id))

    monkeypatch.setattr(frame, "enqueue_frame", enqueue_frame)

    class Runs:
        async def get_direction(self, *ids):
            return {"direction": {}}

        async def get_frame(self, *ids):
            return {"status": "queued", "waitingFor": "previous_shot"}  # started by a person, waiting its turn

    async def frame_body(job):
        status = (await _shadow(job.project_id)())["status"]
        if job.id == "j1":
            await frame._start_next_frame(job, Runs(), worker.queue)
        return status

    worker.install(_task("process_rc3_frame_job"), frame_body)
    worker.queue.jobs["j1"] = job_of("u1", "own-series", kind="RC3_FRAME", rc3_direction_id="d1",
                                     rc3_storyboard_id="sb1", rc3_shot_id="sh1")

    first = await worker.run("process_rc3_frame_job")

    assert first["got"] == "solved"
    assert [(kind, user) for kind, user, _ in worker.queue.created] == [("RC3_FRAME", "u1")]
    assert [r["got"] for r in next_results] == ["solved"]
    assert worker.handled == [("j1", "u1"), ("RC3_FRAME-1", "u1")]
    assert Bible.roots.count("series/s-own") == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("submitter", ["u1", "a1"], ids=["owner", "admin"])
async def test_clip_to_next_clip_runs_under_the_submitter_and_keeps_the_series_voice(worker, voices, monkeypatch,
                                                                                     submitter):
    from app.workers.handlers import rc3_clip_generation as clip

    project_id = "own-series" if submitter == "u1" else "theirs-in-series"
    master_voice = MASTERS[PROJECTS[project_id]["seriesId"]][0]["voiceId"]
    next_results = []

    async def enqueue_clip(job_id):
        next_results.append(await worker.run("process_rc3_clip_job", job_id))

    monkeypatch.setattr(clip, "enqueue_clip", enqueue_clip)
    monkeypatch.setattr(clip, "get_job_queue_service", lambda: worker.queue)

    async def clip_body(job):
        choice = await voices.module.resolve(job.project_id, "C_A")
        if job.id == "j1":
            await clip._start_shot(job, (job.project_id, "r1", "d1", "sb1"), "pl", "sh2")
        return choice.voice_id if choice else None

    worker.install(_task("process_rc3_clip_job"), clip_body)
    worker.queue.jobs["j1"] = job_of(submitter, project_id, kind="RC3_CLIP")

    first = await worker.run("process_rc3_clip_job")

    assert first["got"] == master_voice
    assert [(kind, user) for kind, user, _ in worker.queue.created] == [("RC3_CLIP", submitter)]
    assert worker.queue.created[0][2].chain is True
    assert [r["got"] for r in next_results] == [master_voice]  # the chained clip kept the series' master voice
    assert worker.queue.failed == []


@pytest.mark.asyncio
async def test_a_chained_job_whose_link_moved_to_another_owner_s_series_is_refused(worker, monkeypatch):
    """A chain started on the owner's series, then the project pointed at another owner's: the next job is refused."""
    from app.workers.handlers import rc3_clip_generation as clip

    next_results = []

    async def enqueue_clip(job_id):
        next_results.append(await worker.run("process_rc3_clip_job", job_id))

    monkeypatch.setattr(clip, "enqueue_clip", enqueue_clip)
    monkeypatch.setattr(clip, "get_job_queue_service", lambda: worker.queue)

    async def clip_body(job):
        if job.id == "j1":
            worker.env.store.projects["own-series"]["seriesId"] = "s-theirs"
            await clip._start_shot(job, (job.project_id, "r1", "d1", "sb1"), "pl", "sh2")

    worker.install(_task("process_rc3_clip_job"), clip_body)
    worker.queue.jobs["j1"] = job_of("u1", "own-series", kind="RC3_CLIP")

    await worker.run("process_rc3_clip_job")

    assert [r["error"] for r in next_results] == [rc3_job_access.SERIES_REFUSED]
    assert worker.queue.failed == [("RC3_CLIP-1", "series_forbidden", rc3_job_access.SERIES_REFUSED, False)]


@pytest.mark.asyncio
async def test_a_revoice_job_is_submitted_and_runs_under_its_submitter_with_the_series_voice(env, routes, worker, voices,
                                                                                            monkeypatch):
    """Re-voicing goes through the clip submit (``revoice``): the route checks the series, and the revoice job (a clip
    job) runs under the submitter with the series' master voice; on another owner's series it is refused at submit."""
    revoice = next(r for r in ROUTES if r[0] == "revoice")
    refused = await _attempt(_submit(revoice, "foreign-series", OWNER))
    assert isinstance(refused, HTTPException) and refused.status_code == 403 and routes.proceeded == []

    monkeypatch.setattr(rc3_clip_jobs, "enforce_spend", AsyncMock())
    monkeypatch.setattr(rc3_clip_jobs, "_require_ready_providers", AsyncMock())
    monkeypatch.setattr(rc3_clip_jobs, "get_job_queue_service", lambda: worker.queue)
    monkeypatch.setattr(rc3_clip_jobs, "process_rc3_clip_job",
                        SimpleNamespace(kiq=AsyncMock(side_effect=lambda job_id: None)))

    async def clip_body(job):
        assert job.rc3_revoice is True
        choice = await voices.module.resolve(job.project_id, "C_A")
        return choice.voice_id if choice else None

    worker.install(_task("process_rc3_clip_job"), clip_body)
    response = await _attempt(_submit(revoice, "own-series", OWNER))
    assert response.job_id == "RC3_CLIP-1"
    assert [(kind, user, request.revoice) for kind, user, request in worker.queue.created] == [("RC3_CLIP", "u1", True)]

    result = await worker.run("process_rc3_clip_job", "RC3_CLIP-1")
    assert result["got"] == "vOwnMaster"



# ============================================================================== a changed link over HTTP (the router)


def _client(module):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import deps

    application = FastAPI()
    application.include_router(module.router)
    application.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(uid="u1", role=None)
    return TestClient(application, raise_server_exceptions=False)


HTTP_ROUTES = [r for r in ROUTES if r[0] != "revoice"]


@pytest.mark.parametrize("route", HTTP_ROUTES, ids=[r[0] for r in HTTP_ROUTES])
def test_over_http_a_link_changed_after_a_submit_s_check_is_the_series_shared_403(env, routes, route, monkeypatch):
    """Each RC3 job router answers ``SeriesLinkChanged`` (a link changed after the route's check, seen by the store
    while the job is created) with the series' shared 403, as the series check answers (``SeriesCheckedRoute``)."""
    name, module, endpoint, model, fields = route

    def changed(*args, **kwargs):
        raise SeriesLinkChanged("own-series")

    for downstream in DOWNSTREAM:
        if hasattr(module, downstream):
            monkeypatch.setattr(module, downstream, changed)
    path = next(r.path for r in module.router.routes if getattr(r, "endpoint", None) is getattr(module, endpoint))
    body = model(project_id="own-series", **fields).model_dump(mode="json")
    response = _client(module).post(path, json=body)
    assert (response.status_code, response.json().get("detail")) == (403, SERIES_FORBIDDEN)
