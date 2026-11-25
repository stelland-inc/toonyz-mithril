"""Batch 9, intent rc3-clips-render-one-at-a-time: bounded parallel clips with budget reservation."""

import pytest

from app.core import rc3_video
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_video_route as route_tests
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401
from tests.test_rc3_staging import staging_reply
from tests.test_rc3_transitions import doc_for, with_kinds

PLAN = {"jobs": [{"job_id": f"VJ-{s}", "shot_ids": [s], "request_duration_sec": d}
                 for s, d in (("SH1", 5), ("SH2", 8), ("SH3", 5), ("SH4", 5), ("SH5", 10))]}


def clip(shot, status, job_id=None):
    out = {"shotId": shot, "status": status}
    if job_id:
        out["jobId"] = job_id
    return out


def test_free_lanes_take_queued_shots_in_order_and_a_chained_shot_waits():
    clips = [
        clip("SH1", "generating"), clip("SH2", "queued", "claim:j1"), clip("SH3", "queued"),
        clip("SH4", "queued"), clip("SH5", "queued"),
    ]
    assert rc3_video.startable_shots(PLAN, clips, {"SH4": "SH3"}, lanes=4) == ["SH3", "SH5"]
    assert rc3_video.startable_shots(PLAN, clips, {}, lanes=3) == ["SH3"]
    assert rc3_video.startable_shots(PLAN, clips, {}, lanes=2) == []
    done = [clip("SH3", "done"), clip("SH4", "queued")]
    assert rc3_video.startable_shots(PLAN, done, {"SH4": "SH3"}, lanes=2) == ["SH4"]
    assert rc3_video.busy(clip("SH2", "queued", "claim:j1")) and not rc3_video.busy(clip("SH3", "queued"))


def test_reserved_cost_counts_every_other_clip_in_flight():
    clips = [clip("SH1", "generating"), clip("SH2", "queued", "claim:j1"), clip("SH3", "submitting"),
             clip("SH4", "done")]
    assert rc3_video.reserved_usd(PLAN, clips, "SH3", 0.1) == pytest.approx(1.3)  # 5 s + 8 s


def test_continuous_shots_depend_on_the_shot_before_only_with_the_chaining_gates(monkeypatch):
    graph = with_kinds(staging_reply("SC1", ("SH1", "SH2", "SH3")), "establishing", "continuous", "cut_in")
    plan = {"jobs": PLAN["jobs"][:3]}
    for gate in ("rc3_transitions_enabled", "rc3_scene_graph_enabled", "rc3_first_frame_mode_enabled"):
        monkeypatch.setattr(handler.settings, gate, True)
    assert handler._chain_dependencies(plan, doc_for(graph)) == {"SH2": "SH1"}
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", False)
    assert handler._chain_dependencies(plan, doc_for(graph)) == {}


def _lanes(env, monkeypatch, lanes):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_clip_lanes", lanes)
    claims = []

    async def claim_clips(project_id, run_id, direction_id, storyboard_id, plan_id, pick, claimer):
        clips = await env.runs.list_clips()
        shots = pick(clips)
        for shot in shots:
            env.runs.clips[shot]["jobId"] = f"claim:{claimer}"
        claims.append((claimer, shots))
        return shots

    env.runs.claim_clips = claim_clips
    return claims


@pytest.mark.asyncio
async def test_a_chained_clip_fills_the_free_lanes_before_it_renders_and_again_when_it_ends(env, monkeypatch):  # noqa: F811
    claims = _lanes(env, monkeypatch, 2)
    env.runs.clips["SH1"]["jobId"] = "clip-SH1"  # Generate queued SH1 with its job
    env.job.rc3_chain = True

    await handler.process_rc3_clip("clip-SH1")

    # At its start SH1 takes one lane and claims SH2 for the other; when it ends SH2 still holds
    # a lane (its job has not run here), so SH3 fills the lane SH1 freed.
    assert claims == [("clip-SH1", ["SH2"]), ("clip-SH1", ["SH3"])]
    assert [(r.shot_id, r.chain, r.lane) for r in env.queue.created] == [("SH2", True, True), ("SH3", True, True)]
    assert env.runs.clips["SH1"]["status"] == "done"


@pytest.mark.asyncio
async def test_one_lane_keeps_the_one_at_a_time_chain(env, monkeypatch):  # noqa: F811
    claims = _lanes(env, monkeypatch, 1)
    env.job.rc3_chain = True
    await handler.process_rc3_clip("clip-SH1")
    assert claims == [] and [(r.shot_id, r.lane) for r in env.queue.created] == [("SH2", False)]


@pytest.mark.asyncio
async def test_the_cap_reserves_the_cost_of_clips_in_flight(env, monkeypatch):  # noqa: F811
    _lanes(env, monkeypatch, 3)
    monkeypatch.setattr(handler.settings, "rc3_clip_reserve_usd_per_sec", 0.121)
    env.runs.plan["budgetUsd"] = 1.5
    env.runs.clips["SH2"].update({"status": "generating"})
    env.runs.clips["SH3"].update({"status": "queued", "jobId": "claim:x"})

    result = await handler.process_rc3_clip("clip-SH1")

    # 8 s + 8 s in flight at $0.121/s = $1.94 reserved, past the $1.50 cap: nothing is submitted.
    assert result["status"] == "failed" and FakeSeedance.instances == []
    assert env.runs.clips["SH1"]["error"]["code"] == "BUDGET_REACHED"
    assert "reserved for clips in flight" in env.runs.clips["SH1"]["error"]["message"]


@pytest.mark.asyncio
async def test_a_lane_job_queues_no_other_shot(monkeypatch):
    runs = route_tests._ClipRuns(clips=[{"shotId": "SH1", "status": "queued"}, {"shotId": "SH2", "status": "failed"}])
    service, _ = route_tests._service(monkeypatch, runs)
    await service.create_rc3_clip_job(route_tests.CLIP_REQUEST.model_copy(update={"lane": True}), "u1")
    assert [s for s, _ in runs.upserts] == ["SH1"]


@pytest.mark.asyncio
async def test_generate_clears_the_old_job_of_a_requeued_shot_so_a_lane_can_take_it(monkeypatch):
    runs = route_tests._ClipRuns(clips=[{"shotId": "SH1", "status": "done"},
                                        {"shotId": "SH2", "status": "failed", "jobId": "claim:dead-worker"}])
    service, _ = route_tests._service(monkeypatch, runs)
    job = await service.create_rc3_clip_job(route_tests.CLIP_REQUEST, "u1")
    queued = {shot: fields for shot, fields in runs.upserts}
    assert queued["SH1"]["jobId"] == job.id and queued["SH2"]["jobId"] is None
    clips = [{"shotId": "SH1", "status": "queued", "jobId": job.id}, {"shotId": "SH2", "status": "queued", "jobId": None}]
    plan = {"jobs": PLAN["jobs"][:2]}
    assert rc3_video.startable_shots(plan, clips, {}, lanes=2) == ["SH2"]
