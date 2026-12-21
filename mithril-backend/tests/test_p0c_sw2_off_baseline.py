"""Phase 0 P0C-SW-2: with every job-time series path unused (a project with no series, or an empty link), what the
series readers, the job check and the submit routes do is byte-identical to the base (integration ``fc971c030``).

Recorded first on a ``git archive`` of the base with ``P0CSW2_WRITE_OFF_BASELINE=1`` (this file only), then compared
on the fix. Recorded: each reader's result and what it read or wrote (the Bible roots, the masters asked for, the voice
drafts created), the worker's job check (its answer, any job failed, whether the handler ran), where each job submit
route went after its checks, and the glossary job's saved and chained glossary and registry reports. Not recorded: how
many times the project document is read (the fix reads it once more at submit and at the job check). Offline and $0:
every store is an in-memory stand-in."""

from __future__ import annotations

import contextlib
import dataclasses
import importlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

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
from app.models import job as models
from app.models.job import JobStatus

FIXTURE = Path(__file__).parent / "fixtures" / "p0c_sw2_off_baseline.json"
WRITE = os.environ.get("P0CSW2_WRITE_OFF_BASELINE") == "1"
BASE = "fc971c030"

# No series, and an empty link (no series, as the series check reads it).
PROJECTS = {"solo": {"ownerId": "u1"}, "empty-link": {"ownerId": "u1", "seriesId": ""}}
CASES = sorted(PROJECTS)
ROOMS = {"L_HOME": {"envId": "env1", "roomId": "room1", "layoutVersion": 2, "approval": {"state": "approved"}}}


class Store:
    """The project store (``get_project``); series owners are never needed without a series."""

    def __init__(self):
        self.series_asked: list[Any] = []

    async def get_project(self, project_id):
        project = PROJECTS.get(project_id)
        return dict(project) if project is not None else None

    async def series_owner(self, series_id):
        self.series_asked.append(series_id)
        return None

    async def get_run(self, project_id, run_id):
        return {"script": {"scenes": [{"scene_id": "S1", "location_ref": "L_HOME"}]}}


class Bible:
    roots: list[str] = []

    def __init__(self, db):
        self.db = db

    async def rooms_by_place(self, root):
        Bible.roots.append(root)
        return dict(ROOMS)

    async def camera_room(self, root, env_id, room_id):
        Bible.roots.append(f"camera:{root}/{env_id}/{room_id}")
        return {"views": [{"viewId": "v1"}], "room": {"masterSelection": {"viewId": "v1"}}}


@pytest.fixture
def world(monkeypatch):
    store = Store()
    Bible.roots = []
    admins: list[str] = []

    async def is_admin(uid):
        admins.append(uid)
        return uid == "a1"

    import app.services.firestore as fs
    import app.services.rc3_background_bible as bible

    monkeypatch.setattr(credits, "get_credits_service", lambda: SimpleNamespace(is_admin=is_admin))
    monkeypatch.setattr(access, "get_rc3_run_service", lambda: store)
    monkeypatch.setattr(fs, "get_db", lambda: "db")
    monkeypatch.setattr(bible, "BibleStore", Bible)
    return SimpleNamespace(store=store, admins=admins)


def recorded() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _check(name: str, got: Any) -> None:
    got = json.loads(json.dumps(got, ensure_ascii=False, sort_keys=True, default=str))
    if WRITE:
        data = recorded() if FIXTURE.exists() else {"base": BASE, "cases": {}}
        data["cases"][name] = got
        FIXTURE.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        return
    assert got == recorded()["cases"][name]


def test_the_off_baseline_was_recorded_on_the_base():
    if WRITE:
        pytest.skip("recording")
    assert recorded()["base"] == BASE


# --- the readers --------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", CASES)
async def test_camera_shadow(world, monkeypatch, project_id):
    from app.services import rc3_camera_shadow as shadow

    monkeypatch.setattr(shadow.rc3_camera, "first_frame", lambda direction, shot: {"shot": shot})
    monkeypatch.setattr(shadow.rc3_camera, "solve",
                        lambda first, room, views: {"status": shadow.rc3_camera.SOLVED, "room": room, "views": views})
    monkeypatch.setattr(shadow.rc3_camera, "visible_set_block", lambda state: "SET")
    monkeypatch.setattr(shadow.rc3_camera, "camera_questions", lambda state: ["q"])
    direction = {"direction": {"shots": [{"shot_id": "sh1", "scene_id": "S1"}]}}
    record = await shadow.shadow_for_frame(world.store, project_id, "r1", direction, "sh1", db="db")
    record.pop("at")
    _check(f"camera_shadow/{project_id}", {"record": record, "roots": Bible.roots,
                                           "seriesAsked": world.store.series_asked})


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", CASES)
async def test_direction_bible_room_read(world, monkeypatch, project_id):
    from app.workers.handlers import rc3_direction_generation as direction

    monkeypatch.setattr(direction, "get_rc3_run_service", lambda: world.store)
    rooms, failed = await direction._bible_room_read(project_id)
    wrapped = await direction._bible_rooms(project_id)
    _check(f"direction_rooms/{project_id}", {"rooms": rooms, "failed": failed, "wrapped": wrapped,
                                             "roots": Bible.roots, "seriesAsked": world.store.series_asked})


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", CASES)
async def test_script_series_canon(world, monkeypatch, project_id):
    from app.workers.handlers import character_canon
    from app.workers.handlers import rc3_script_generation as script

    asked: list[Any] = []

    async def masters(series_id):
        asked.append(series_id)
        return [{"id": "m1", "name": "유라"}]

    monkeypatch.setattr(script, "get_rc3_run_service", lambda: world.store)
    monkeypatch.setattr(character_canon, "_load_masters", masters)
    job = SimpleNamespace(id="j1", project_id=project_id, user_id="u1")
    canon = await script._series_canon(job, [{"name": "유라", "type": "CHARACTER", "variants": [{"id": "C_YURA"}]}])
    _check(f"series_canon/{project_id}", {"canon": canon, "mastersAsked": asked,
                                          "seriesAsked": world.store.series_asked})


class VoiceRuns:
    """The voice store: one stored profile (for B), the old cast (A), and every write recorded."""

    def __init__(self, store):
        self.store = store
        self.created: list[dict] = []
        self.noted: list[tuple] = []
        self.profiles = [{"docId": "p-b", "characterKey": "name:비", "status": "approved", "version": 2,
                          "names": ["비"], "variantIds": ["C_B"], "projects": ["solo", "empty-link"],
                          "voice": {"providerVoiceId": "vB", "model": "eleven_v3"}}]

    async def get_project(self, project_id):
        return await self.store.get_project(project_id)

    async def list_voice_profiles(self, project_id):
        return [dict(p) for p in self.profiles]

    async def create_voice_profile(self, project_id, profile):
        self.created.append(profile)
        return {**profile, "docId": f"new-{len(self.created)}"}

    async def note_voice_profile_use(self, project_id, doc_id, union):
        self.noted.append((project_id, doc_id, union))

    async def list_cast_voices(self, project_id):
        return {"에이": "vA"}


GLOSSARY = [
    {"name": "에이", "type": "CHARACTER", "variants": [{"id": "C_A", "description": "a woman"}]},
    {"name": "비", "type": "CHARACTER", "variants": [{"id": "C_B", "description": "a man"}]},
]


@pytest.fixture
def voices(world, monkeypatch):
    from app.workers.handlers import character_canon, rc3_voices

    runs = VoiceRuns(world.store)
    asked: list[Any] = []

    async def masters(series_id):
        asked.append(series_id)
        return [{"id": "m1", "name": "에이", "voiceId": "vMaster"}]

    async def get_data(project_id):
        return {"glossary": GLOSSARY}

    monkeypatch.setattr(rc3_voices, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc3_voices, "get_id_converter_service", lambda: SimpleNamespace(get_data=get_data))
    monkeypatch.setattr(rc3_voices, "now_iso", lambda: "2026-12-05T00:00:00+00:00")
    monkeypatch.setattr(character_canon, "_load_masters", masters)
    return SimpleNamespace(module=rc3_voices, runs=runs, asked=asked)


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", CASES)
async def test_voice_lookup(world, voices, project_id):
    found = await voices.module.lookup(project_id, ["C_A", "C_B", "C_X"])
    _check(f"voice_lookup/{project_id}", {"found": found, "mastersAsked": voices.asked,
                                          "created": voices.runs.created, "noted": voices.runs.noted,
                                          "seriesAsked": world.store.series_asked})


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id", CASES)
async def test_voice_resolve(world, voices, project_id):
    picked = {}
    for speaker in ("C_A", "C_B"):
        choice = await voices.module.resolve(project_id, speaker)
        picked[speaker] = dataclasses.asdict(choice) if choice else None
    _check(f"voice_resolve/{project_id}", {"picked": picked, "mastersAsked": voices.asked,
                                           "created": voices.runs.created, "noted": voices.runs.noted,
                                           "seriesAsked": world.store.series_asked})


# --- the worker's job check ---------------------------------------------------------------------------------------------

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


@pytest.mark.asyncio
@pytest.mark.parametrize("task", TASKS, ids=[t[0] for t in TASKS])
@pytest.mark.parametrize("project_id, user_id", [("solo", "u1"), ("empty-link", "u1"), ("solo", "a1"),
                                                 ("solo", "u3")])
async def test_worker_job_check(world, monkeypatch, task, project_id, user_id):
    import app.runtime.lease as lease
    import app.runtime.reaper as reaper
    import app.services.firestore as firestore
    from app.workers import tasks

    failed, stage_failed, handled = [], [], []
    job = SimpleNamespace(id="j1", type=models.JobType.RC3_DIRECTION, user_id=user_id, project_id=project_id,
                          status=JobStatus.PENDING, rc3_run_id="r1", rc3_direction_id=None, rc3_storyboard_id=None,
                          rc3_plan_id=None, rc3_shot_id=None)

    async def get_job(job_id):
        return job

    async def fail_job(job_id, code, message, retryable=False):
        failed.append([job_id, code, message, retryable])

    async def fail_stage_doc(stage_job, message, code="lost_worker"):
        stage_failed.append([stage_job, message, code])

    @contextlib.asynccontextmanager
    async def no_lease(job_id):
        yield

    async def begin_frame_job(job_id):
        return "run"  # this delivery takes the job: a step of its own (tests/test_rc3_keyframe_start.py)

    monkeypatch.setattr(firestore, "get_job_queue_service", lambda: SimpleNamespace(
        get_job=get_job, fail_job=fail_job, begin_frame_job=begin_frame_job))
    monkeypatch.setattr(reaper, "fail_stage_doc", fail_stage_doc)
    monkeypatch.setattr(lease, "job_lease", no_lease)
    _, module_name, function = task

    async def handler(job_id, *args, **kwargs):
        handled.append(job_id)
        return {"job_id": job_id, "status": "completed"}

    monkeypatch.setattr(importlib.import_module(module_name), function, handler)
    result = await getattr(tasks, task[0])("j1")
    _check(f"worker/{task[0]}/{project_id}/{user_id}", {"result": result, "failed": failed,
                                                         "stageFailed": stage_failed, "handled": handled,
                                                         "seriesAsked": world.store.series_asked})


# --- the job submit routes ----------------------------------------------------------------------------------------------

_RUN = {"run_id": "r"}
_DIR = {**_RUN, "direction_id": "d"}
_SB = {**_DIR, "storyboard_id": "s"}
ROUTE_MODULES = (rc3_script_jobs, rc3_direction_jobs, rc3_storyboard_jobs, rc3_frame_jobs, rc3_video_request_jobs,
                 rc3_clip_jobs, rc3_cut_jobs, rc3_music_jobs, rc3_semantic_review_jobs, id_converter_jobs)
DOWNSTREAM = ("enforce_spend", "get_job_queue_service", "get_rc3_run_service", "_require_ready_providers", "enqueue")
ROUTES = [
    ("script-submit", rc3_script_jobs, "submit_rc3_script_job", models.Rc3ScriptJobSubmitRequest,
     {"text": "이야기", "brief": {}}),
    ("direction-submit", rc3_direction_jobs, "submit_rc3_direction_job", models.Rc3DirectionJobSubmitRequest, _RUN),
    ("storyboard-submit", rc3_storyboard_jobs, "submit_rc3_storyboard_job", models.Rc3StoryboardJobSubmitRequest, _DIR),
    ("frame-submit", rc3_frame_jobs, "submit_rc3_frame_job", models.Rc3FrameJobSubmitRequest, {**_SB, "shot_id": "sh"}),
    ("video-request-submit", rc3_video_request_jobs, "submit_rc3_video_request_job",
     models.Rc3VideoRequestJobSubmitRequest, {**_SB, "budget_usd": 1.0}),
    ("clip-submit", rc3_clip_jobs, "submit_rc3_clip_job", models.Rc3ClipJobSubmitRequest,
     {**_SB, "plan_id": "pl", "shot_id": "sh"}),
    ("cut-submit", rc3_cut_jobs, "submit_rc3_cut_job", models.Rc3CutJobSubmitRequest,
     {**_SB, "plan_id": "pl", "clips": [{"shot_id": "sh", "video_key": "v.mp4"}]}),
    ("music-submit", rc3_music_jobs, "submit_rc3_music_job", models.Rc3MusicJobSubmitRequest,
     {**_SB, "plan_id": "pl", "length_sec": 10.0}),
    ("semantic-review-submit", rc3_semantic_review_jobs, "submit_rc3_semantic_review_job",
     models.Rc3SemanticReviewJobSubmitRequest, {**_RUN, "script_digest": "g"}),
    ("glossary-submit", id_converter_jobs, "submit_glossary_analysis_job", models.IdConverterGlossaryJobSubmitRequest,
     {"original_text": "이야기"}),
]


class Proceeded(Exception):
    pass


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ROUTES, ids=[r[0] for r in ROUTES])
@pytest.mark.parametrize("registries", [False, True], ids=["registries-off", "registries-on"])
@pytest.mark.parametrize("project_id", CASES)
async def test_submit_route(world, monkeypatch, route, registries, project_id):
    proceeded: list[str] = []

    def downstream(name):
        def proceed(*args, **kwargs):
            proceeded.append(name)
            raise Proceeded(name)

        return proceed

    for module in ROUTE_MODULES:
        for name in DOWNSTREAM:
            if hasattr(module, name):
                monkeypatch.setattr(module, name, downstream(f"{module.__name__.rsplit('.', 1)[1]}.{name}"))
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_provider_readiness_enabled", True)
    monkeypatch.setattr(settings, "character_registry_enabled", registries, raising=False)
    monkeypatch.setattr(settings, "place_registry_enabled", registries, raising=False)
    _, module, endpoint, model, fields = route
    user = SimpleNamespace(uid="u1", role=None)
    try:
        await getattr(module, endpoint)(model(project_id=project_id, **fields), user)
        outcome = "returned"
    except Proceeded as went:
        outcome = f"proceeded:{went}"
    _check(f"route/{route[0]}/{project_id}/{'on' if registries else 'off'}",
           {"outcome": outcome, "proceeded": proceeded, "seriesAsked": world.store.series_asked})


# --- the glossary job ---------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("registries", [False, True], ids=["registries-off", "registries-on"])
async def test_glossary_job(world, monkeypatch, registries):
    from app.workers.handlers import id_converter_generation as h
    from tests.test_id_converter_character_registry import REPORT, Wiring

    resolve = AsyncMock(return_value=({"C_YOORA_PRESENT": "C_YURA_PRESENT"}, REPORT))
    w = Wiring(monkeypatch, gate=registries, series_id=None, resolve=resolve)
    place = AsyncMock(return_value=({}, {"joins": [], "registered": [], "skipped": []}))
    monkeypatch.setattr(h, "get_place_registry_service", lambda: SimpleNamespace(resolve=place))
    monkeypatch.setattr(h.settings, "place_registry_enabled", registries, raising=False)
    result = await h.process_glossary_analysis("job1")
    completed = w.completed_kwargs()
    _check(f"glossary_job/{'on' if registries else 'off'}", {
        "status": result["status"], "saved": w.saved_ids(), "chained": w.chained_ids(),
        "savedSeries": w.converter.update_glossary.call_args.kwargs.get("series_id"),
        "characterReport": completed.get("character_registry_report"),
        "placeReport": completed.get("place_registry_report"),
        "resolved": resolve.await_count, "placeResolved": place.await_count,
        "seriesAsked": world.store.series_asked,
    })
