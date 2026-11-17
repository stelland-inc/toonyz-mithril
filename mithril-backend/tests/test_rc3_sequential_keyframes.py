"""Batch 3, spec S4: keyframes drawn in order within a scene, each seeing the previous shot."""

from types import SimpleNamespace

import pytest

from app.core import rc3_storyboard
from app.prompts.image import ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT, PREVIOUS_SHOT_NOTE
from app.workers.handlers import rc3_frame_generation as frame_handler
from app.workers.handlers import rc3_storyboard_generation as sb_handler
from tests.test_rc3_frame_handler import env  # noqa: F401

DIRECTION = {
    "shots": [
        {"shot_id": "A1", "scene_id": "S1"},
        {"shot_id": "A2", "scene_id": "S1"},
        {"shot_id": "A3", "scene_id": "S1"},
        {"shot_id": "B1", "scene_id": "S2"},
        {"shot_id": "B2", "scene_id": "S2"},
    ]
}


def test_neighbours_stay_inside_the_scene():
    assert rc3_storyboard.scene_neighbours(DIRECTION, "A1") == (None, "A2")
    assert rc3_storyboard.scene_neighbours(DIRECTION, "A3") == ("A2", None)
    assert rc3_storyboard.scene_neighbours(DIRECTION, "B1") == (None, "B2")
    assert rc3_storyboard.scene_neighbours(DIRECTION, "ZZ") == (None, None)
    assert rc3_storyboard.scene_starts(DIRECTION, ["A1", "A2", "A3", "B1", "B2"]) == ["A1", "B1"]


def test_previous_shot_role_says_what_to_keep_and_older_roles_read_as_before():
    render = ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT.render
    assert render(part="intro", index=2, label="previous shot", role="previous_shot") == (
        f"Reference 3 — previous shot (previous shot: {PREVIOUS_SHOT_NOTE}):"
    )
    assert render(part="intro", index=0, label="Narin", role="sheet") == "Reference 1 — Narin (sheet):"
    assert render(part="intro", index=1, label="old", role="prior_frame") == "Reference 2 — old (earlier frame):"


# --- queueing --------------------------------------------------------------------------------


class _Queue:
    def __init__(self):
        self.requests = []

    async def create_rc3_frame_job(self, request, user_id):
        self.requests.append(request)
        return SimpleNamespace(id=f"job-{request.shot_id}")


class _Runs:
    def __init__(self):
        self.frames = {}

    async def get_direction(self, *ids):
        return {"direction": DIRECTION}

    async def upsert_frame(self, project_id, run_id, direction_id, storyboard_id, shot_id, fields):
        self.frames.setdefault(shot_id, {}).update(fields)


STORYBOARD = {"frames": [{"shot_id": s["shot_id"]} for s in DIRECTION["shots"]]}


@pytest.mark.asyncio
async def test_with_the_gate_only_scene_starts_are_queued_and_the_rest_wait(monkeypatch):
    monkeypatch.setattr(sb_handler.settings, "rc3_sequential_keyframes_enabled", True)
    enqueued = []

    async def enqueue(job_id):
        enqueued.append(job_id)

    monkeypatch.setattr(sb_handler, "enqueue_frame", enqueue)
    queue, runs = _Queue(), _Runs()

    queued, failed = await sb_handler.queue_storyboard_frames(queue, runs, "u1", "p", "r", "d", "sb", STORYBOARD)

    assert [r.shot_id for r in queue.requests] == ["A1", "B1"]
    assert all(r.chain for r in queue.requests)
    assert queued == ["A1", "B1"] and failed == [] and enqueued == ["job-A1", "job-B1"]
    assert runs.frames["A2"] == {"order": 1, "status": "queued", "waitingFor": "previous_shot", "error": None}


@pytest.mark.asyncio
async def test_without_the_gate_every_frame_is_queued_at_once(monkeypatch):
    monkeypatch.setattr(sb_handler.settings, "rc3_sequential_keyframes_enabled", False)

    async def enqueue(job_id):
        return None

    monkeypatch.setattr(sb_handler, "enqueue_frame", enqueue)
    queue = _Queue()
    await sb_handler.queue_storyboard_frames(queue, _Runs(), "u1", "p", "r", "d", "sb", STORYBOARD)
    assert [r.shot_id for r in queue.requests] == ["A1", "A2", "A3", "B1", "B2"]
    assert not any(r.chain for r in queue.requests)


# --- frame handler ---------------------------------------------------------------------------


def _chain_env(env, monkeypatch, previous_status="done"):  # noqa: F811
    """The frame fixture's SH1 becomes the second shot of a scene after SH0, followed by SH2."""
    monkeypatch.setattr(frame_handler.settings, "rc3_sequential_keyframes_enabled", True)
    env.runs.direction["direction"] = {
        "shots": [
            {"shot_id": "SH0", "scene_id": "S1"},
            {"shot_id": "SH1", "scene_id": "S1"},
            {"shot_id": "SH2", "scene_id": "S1"},
        ]
    }
    others = {
        "SH0": {"status": previous_status, "imageUrl": "https://cdn/sh0.png", "imageKey": "k/sh0.png"},
        "SH2": {"status": "queued", "waitingFor": "previous_shot"},
    }
    real_get = env.runs.get_frame

    async def get_frame(project_id, run_id, direction_id, storyboard_id, shot_id):
        if shot_id in others:
            return others[shot_id]
        return await real_get(project_id, run_id, direction_id, storyboard_id, shot_id)

    env.runs.get_frame = get_frame
    created, enqueued = [], []

    async def create(request, user_id):
        created.append(request)
        return SimpleNamespace(id=f"job-{request.shot_id}")

    async def enqueue(job_id):
        enqueued.append(job_id)

    env.queue.create_rc3_frame_job = create
    monkeypatch.setattr(frame_handler, "enqueue_frame", enqueue)
    env.job.rc3_chain = True
    env.job.user_id = "u1"
    return others, created, enqueued


@pytest.mark.asyncio
async def test_a_chained_frame_sees_the_previous_shot_and_starts_the_next(env, monkeypatch):  # noqa: F811
    _, created, enqueued = _chain_env(env, monkeypatch)

    await frame_handler.process_rc3_frame("frame-1")

    request, _ = env.provider.requests[0]
    assert request.reference_roles == ["sheet", "background", "previous_shot"]
    assert request.reference_labels[-1] == "previous shot"
    assert env.downloads[-1] == "https://cdn/sh0.png"
    assert env.runs.frame["previousShot"] == {"shotId": "SH0", "imageKey": "k/sh0.png"}
    assert [(r.shot_id, r.chain) for r in created] == [("SH2", True)] and enqueued == ["job-SH2"]


@pytest.mark.asyncio
async def test_a_failed_frame_still_starts_the_next_and_a_drawn_one_is_left_alone(env, monkeypatch):  # noqa: F811
    others, created, _ = _chain_env(env, monkeypatch, previous_status="failed")
    env.provider.error = RuntimeError("image model down")

    result = await frame_handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed"
    assert [r.shot_id for r in created] == ["SH2"]  # the scene does not stall

    others["SH2"]["status"] = "done"
    created.clear()
    env.provider.error = None
    await frame_handler.process_rc3_frame("frame-1")
    assert created == []


@pytest.mark.asyncio
async def test_without_the_gate_no_previous_shot_and_no_chain(env, monkeypatch):  # noqa: F811
    _, created, _ = _chain_env(env, monkeypatch)
    monkeypatch.setattr(frame_handler.settings, "rc3_sequential_keyframes_enabled", False)

    await frame_handler.process_rc3_frame("frame-1")

    request, _ = env.provider.requests[0]
    assert request.reference_roles == ["sheet", "background"]
    assert created == [] and env.runs.frame["previousShot"] is None
