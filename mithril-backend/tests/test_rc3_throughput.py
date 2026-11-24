"""Audit P2.1 (PERF-09/12/15/16/18; PERF-T01..T02, T17, T21..T22, T25..T31 in code): throughput.

The limiter tests run against a real Redis (a Lua script cannot be faked here); they run only when
RC3_TEST_REDIS_URL is set, on database 15 by convention. Everything else is plain.
"""

import asyncio
import contextlib
import os

import pytest
import pytest_asyncio

from app.core import rc3_profiles, rc3_video
from app.runtime import limits
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_rc3_clip_handler import env  # noqa: F401
from tests.test_rc3_frame_handler import env as frame_env  # noqa: F401

REDIS_URL = os.environ.get("RC3_TEST_REDIS_URL")
live = pytest.mark.skipif(not REDIS_URL, reason="needs RC3_TEST_REDIS_URL (a throwaway Redis database)")


@pytest_asyncio.fixture(loop_scope="function")
async def redis():
    import redis.asyncio as aioredis

    client = aioredis.from_url(REDIS_URL, decode_responses=True)
    for key in await client.keys(f"{limits.PREFIX}:test*"):
        await client.delete(key)
    yield client
    for key in await client.keys(f"{limits.PREFIX}:test*"):
        await client.delete(key)
    await client.aclose()


@live
@pytest.mark.asyncio
async def test_never_more_than_the_limit_in_flight(redis):
    """PERF-T01: 20 concurrent acquires against a limit of 3."""
    results = await asyncio.gather(*(limits.acquire(redis, "test.a", 3, f"h{i}", "p", 60, now=1000.0) for i in range(20)))
    assert sum(results) == 3 and await redis.zcard(limits.keys("test.a")[0]) == 3


@live
@pytest.mark.asyncio
async def test_projects_take_turns(redis):
    """PERF-T02: project A was served twice this hour, so B's waiter goes first."""
    assert await limits.acquire(redis, "test.b", 1, "a1", "A", 60, now=1000.0)
    await limits.release(redis, "test.b", "a1")
    assert await limits.acquire(redis, "test.b", 1, "a2", "A", 60, now=1001.0)
    # Both wait while a2 holds the only slot: A's next waiter joins first, B's second.
    assert not await limits.acquire(redis, "test.b", 1, "a3", "A", 60, now=1002.0)
    assert not await limits.acquire(redis, "test.b", 1, "b1", "B", 60, now=1003.0)
    await limits.release(redis, "test.b", "a2")
    assert not await limits.acquire(redis, "test.b", 1, "a3", "A", 60, now=1004.0)
    assert await limits.acquire(redis, "test.b", 1, "b1", "B", 60, now=1005.0)


@live
@pytest.mark.asyncio
async def test_a_dead_holder_expires_and_a_live_one_keeps_its_slot(redis):
    assert await limits.acquire(redis, "test.c", 1, "dead", "p", 30, now=1000.0)
    assert await limits.acquire(redis, "test.c", 1, "alive", "p", 30, now=1031.0)  # dead expired at 1030
    assert await limits.heartbeat(redis, "test.c", "alive", 30, now=1050.0)  # now holds until 1080
    assert not await limits.acquire(redis, "test.c", 1, "other", "p", 30, now=1070.0)
    assert not await limits.heartbeat(redis, "test.c", "dead", 30, now=1070.0)


@live
@pytest.mark.asyncio
async def test_a_waiter_that_stopped_asking_does_not_block_the_queue(redis):
    assert await limits.acquire(redis, "test.d", 1, "h", "p", 600, now=1000.0)
    assert not await limits.acquire(redis, "test.d", 1, "gone", "p", 600, now=1001.0)
    assert not await limits.acquire(redis, "test.d", 1, "next", "q", 600, now=1002.0)
    await limits.release(redis, "test.d", "h")
    assert await limits.acquire(redis, "test.d", 1, "next", "q", 600, now=1040.0)  # "gone" went stale at 1031


# --- the budget (PERF-09) -------------------------------------------------------------------------

PLAN = {"jobs": [{"shot_ids": ["A"], "request_duration_sec": 5}, {"shot_ids": ["B"], "request_duration_sec": 10},
                 {"shot_ids": ["C"], "request_duration_sec": 8}]}
CLIPS = [{"shotId": "A", "status": "generating"}, {"shotId": "B", "status": "queued_for_provider"},
         {"shotId": "C", "status": "queued"}]


def test_the_reservation_counts_waiting_clips_lipsync_renders_and_this_clip():
    assert rc3_video.reserved_usd(PLAN, CLIPS, "C", 0.1) == pytest.approx(1.5)  # A and B (B waits for a slot)
    renders = rc3_video.lipsync_renders({"duration": {"shots": [{"shotId": "B", "kind": "dialogue"}]}}, 3)
    assert rc3_video.reserved_usd(PLAN, CLIPS, "C", 0.1, renders=renders, include_own=True) == pytest.approx(
        0.5 + 3.0 + 0.8)
    assert rc3_video.lipsync_renders({}, 3)("A") == 3  # no dialogue record: never under-count


# --- slots in the clip handler (PERF-18) ----------------------------------------------------------

@pytest.mark.asyncio
async def test_a_render_holds_a_seedance_slot_and_shows_it_waited(env, monkeypatch):  # noqa: F811
    from app.runtime import limits as runtime_limits

    monkeypatch.setattr(clip_handler.settings, "rc3_throughput_enabled", True)
    taken = []

    @contextlib.asynccontextmanager
    async def slot(name, limit, holder, project, *, ttl=120.0, poll=2.0, on_wait=None, redis=None):
        taken.append((name, limit, holder, project))
        await on_wait()
        statuses.append(env.runs.clips["SH1"]["status"])
        yield

    statuses = []
    monkeypatch.setattr(runtime_limits, "slot", slot)
    await clip_handler.process_rc3_clip("clip-SH1")
    assert taken == [("seedance.inflight", 3, "clip-SH1", "proj-1")]
    assert statuses == ["queued_for_provider"] and env.runs.clips["SH1"]["status"] == "done"


@pytest.mark.asyncio
async def test_without_the_gate_no_slot_is_taken(env, monkeypatch):  # noqa: F811
    from app.runtime import limits as runtime_limits

    monkeypatch.setattr(clip_handler.settings, "rc3_throughput_enabled", False)
    monkeypatch.setattr(runtime_limits, "slot", lambda *a, **k: pytest.fail("no slot without the gate"))
    await clip_handler.process_rc3_clip("clip-SH1")
    assert env.runs.clips["SH1"]["status"] == "done"


# --- parallel reference fetches (PERF-12) ---------------------------------------------------------

@pytest.mark.asyncio
async def test_a_keyframe_fetches_its_references_together(frame_env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(frame_handler.settings, "rc3_throughput_enabled", True)
    await frame_handler.process_rc3_frame("frame-1")
    assert frame_env.runs.frame["status"] == "done" and len(frame_env.downloads) >= 2


def test_throughput_is_in_rc3_v3_only():
    v3 = rc3_profiles.PROFILES["rc3.v3"]
    assert v3["rc3_throughput_enabled"] is True and v3["rc3_clip_lanes"] == 3
    assert "rc3_throughput_enabled" not in rc3_profiles.PROFILES["rc3.v2"]
