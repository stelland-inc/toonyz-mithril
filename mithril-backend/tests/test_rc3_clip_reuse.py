"""Batch 13, intent rc3-unchanged-shots-are-paid-again: clips reused by their input digest."""

import pytest

from app.core import rc3_video
from app.workers.handlers import rc3_clip_generation as handler
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401


def test_the_digest_follows_every_input_and_nothing_else():
    submit = {"prompt": "P", "image_url": "https://cdn/f.png", "duration": 5}
    line = ["lipsync", "Run!", "voice-1", "[panicked]"]
    key = rc3_video.clip_input_digest(submit, line, "seedance")
    assert key == rc3_video.clip_input_digest(dict(reversed(list(submit.items()))), list(line), "seedance")
    assert key != rc3_video.clip_input_digest({**submit, "prompt": "Q"}, line, "seedance")
    assert key != rc3_video.clip_input_digest(submit, ["lipsync", "Run!", "voice-2", "[panicked]"], "seedance")
    assert key != rc3_video.clip_input_digest(submit, line, "seedance-2")


def _store(env, monkeypatch, on=True):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_clip_reuse_enabled", on)
    store = {}

    async def get_clip_reuse(project_id, digest):
        return store.get((project_id, digest))

    async def put_clip_reuse(project_id, digest, entry):
        store[(project_id, digest)] = entry

    env.runs.get_clip_reuse = get_clip_reuse
    env.runs.put_clip_reuse = put_clip_reuse
    return store


@pytest.mark.asyncio
async def test_a_chained_clip_is_stored_and_the_same_inputs_later_reuse_it_for_nothing(env, monkeypatch):  # noqa: F811
    store = _store(env, monkeypatch)
    env.job.rc3_chain = True
    await handler.process_rc3_clip("clip-SH1")
    first = dict(env.runs.clips["SH1"])
    ((project_id, _), entry), = store.items()
    assert project_id == "proj-1" and entry["videoKey"] == first["videoKey"]
    assert entry["source"] == {"runId": "run-1", "planId": "plan-1", "shotId": "SH1", "jobId": "clip-SH1"}
    renders = len(FakeSeedance.instances)

    env.runs.clips["SH1"].update({"status": "queued"})
    result = await handler.process_rc3_clip("clip-SH1")

    clip = env.runs.clips["SH1"]
    assert result["reused"] is True and len(FakeSeedance.instances) == renders  # nothing submitted
    assert (clip["status"], clip["videoKey"], clip["costUsd"]) == ("done", first["videoKey"], 0.0)
    assert clip["reusedFrom"] == entry["source"] and clip["history"] == first["history"]


@pytest.mark.asyncio
async def test_a_redo_always_renders_and_the_gate_off_stores_nothing(env, monkeypatch):  # noqa: F811
    store = _store(env, monkeypatch)
    env.job.rc3_chain = True
    await handler.process_rc3_clip("clip-SH1")
    renders = len(FakeSeedance.instances)

    env.job.rc3_chain = False  # Redo
    env.runs.clips["SH1"].update({"status": "queued"})
    await handler.process_rc3_clip("clip-SH1")
    assert len(FakeSeedance.instances) == renders + 1 and "reusedFrom" not in env.runs.clips["SH1"]

    off = _store(env, monkeypatch, on=False)
    env.job.rc3_chain = True
    env.runs.clips["SH1"].update({"status": "queued"})
    await handler.process_rc3_clip("clip-SH1")
    assert off == {} and len(FakeSeedance.instances) == renders + 2
    assert len(store) == 1
