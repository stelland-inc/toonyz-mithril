"""Owner decision 2026-12-20 (``rc4_auto_remake_enabled``): a finished clip that cuts to another view partway through, or
whose room changes, is made once more by the same job; the second take is kept, never a third. Offline, $0."""

from __future__ import annotations

import pytest

from app.core import clip_checks
from app.core import rc4_auto_remake as ar
from app.models.job import JobStatus
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc3_clip_handler import env  # noqa: F401 - the fixture

CUT = {"flags": [clip_checks.IN_CLIP_CUT], "cuts": [5.88, 7.54]}
ROOM = {"kind": "place_stays", "seen": "a door and a shelf appear on the wall", "severity": "hard"}


def done(**more):
    return {"status": "done", "videoKey": "v1", **more}


# --- what counts ---------------------------------------------------------------------------------------------------------


def test_a_cut_the_frames_show_or_a_cut_or_changed_room_the_check_sees_counts():
    assert ar.reasons(done(clipChecks=CUT)) == ["the picture cuts inside the clip at 5.88 s, 7.54 s"]
    assert ar.reasons(done(clipChecks={"flags": [clip_checks.IN_CLIP_CUT]})) == ["the picture cuts inside the clip"]
    assert ar.reasons(done(visualQa={"findings": [ROOM, {"kind": "cut", "correction": "one shot"}]})) == [
        "a door and a shelf appear on the wall", "one shot"]


@pytest.mark.parametrize("clip", [
    None, {}, done(), done(clipChecks={"flags": [clip_checks.FADE_TO_BLACK], "cuts": []}),
    done(visualQa={"findings": [{**ROOM, "unsure": True}]}), done(visualQa={"findings": [{"kind": "outfit", "seen": "x"}]}),
    done(visualQa={"findings": ["odd"]})])
def test_nothing_else_counts(clip):
    assert ar.reasons(clip) == []


def test_only_a_done_new_take_of_this_job_with_nothing_waiting_is_made_again():
    assert ar.due(done(clipChecks=CUT), "J")
    assert not ar.due({**done(clipChecks=CUT), "status": "failed"}, "J")
    assert not ar.due(done(clipChecks=CUT, reusedFrom="clip-x"), "J")
    assert not ar.due(done(clipChecks=CUT, autoRemake={"jobId": "J"}), "J")
    assert ar.due(done(clipChecks=CUT, autoRemake={"jobId": "older"}), "J")
    assert not ar.due(done(clipChecks=CUT, revoice={"status": "queued"}), "J")
    assert not ar.due(done(clipChecks=CUT, revoice={"status": "running"}), "J")
    assert ar.due(done(clipChecks=CUT, revoice={"status": "done"}), "J")
    assert not ar.due(done(), "J") and not ar.due(None, "J")


# --- the job -------------------------------------------------------------------------------------------------------------


@pytest.fixture
def takes(env, monkeypatch):  # noqa: F811 - the fixture
    """``_generate`` stand-in: each take is a done clip; ``env.cuts[n]`` says whether take n cuts, ``env.fail`` raises."""
    env.cuts, env.fail, env.calls, env.remaking, env.started = [True, False], None, [], [], []
    monkeypatch.setattr(handler.settings, "rc4_auto_remake_enabled", True)

    async def generate(job, ids, plan_id, shot_id, update_clip):
        n = len(env.calls)
        env.calls.append(shot_id)
        env.remaking.append(handler._REMAKING.get())
        if env.fail and n == 1:
            await update_clip({"status": "generating", "seedanceTaskId": "task-2"})
            raise env.fail
        await update_clip({"status": "done", "videoKey": f"v{n + 1}", "error": None,
                           "clipChecks": CUT if env.cuts[n] else {"flags": [], "cuts": []}})
        return {"job_id": job.id, "status": "completed", "video_key": f"v{n + 1}"}

    async def start_next(job, ids, plan_id):
        env.started.append(job.id)

    monkeypatch.setattr(handler, "_generate", generate)
    monkeypatch.setattr(handler, "_start_next", start_next)
    return env


@pytest.mark.asyncio
async def test_a_take_that_cuts_is_made_once_more_and_the_second_is_kept(takes):
    result = await handler.process_rc3_clip("clip-SH1")
    clip = takes.runs.clips["SH1"]
    assert takes.calls == ["SH1", "SH1"] and takes.remaking == [False, True] and not handler._REMAKING.get()
    assert result["video_key"] == "v2" and clip["videoKey"] == "v2"
    assert clip["autoRemake"] == ar.record("clip-SH1", ["the picture cuts inside the clip at 5.88 s, 7.54 s"], "v1", ar.MADE, left=[])
    running = [f["autoRemake"]["status"] for _, f in takes.runs.writes if f.get("autoRemake")]
    assert running == [ar.RUNNING, ar.MADE]


@pytest.mark.asyncio
async def test_never_a_third_take_even_when_the_second_cuts_too(takes):
    takes.cuts = [True, True, True]
    await handler.process_rc3_clip("clip-SH1")
    clip = takes.runs.clips["SH1"]
    assert len(takes.calls) == 2 and clip["videoKey"] == "v2"
    assert clip["autoRemake"]["status"] == ar.MADE and clip["autoRemake"]["left"] == ["the picture cuts inside the clip at 5.88 s, 7.54 s"]


@pytest.mark.asyncio
async def test_a_take_that_does_not_cut_is_kept_and_an_earlier_record_is_cleared(takes):
    takes.cuts = [False]
    takes.runs.clips["SH1"]["autoRemake"] = {"jobId": "older", "status": ar.MADE}
    await handler.process_rc3_clip("clip-SH1")
    assert takes.calls == ["SH1"] and takes.runs.clips["SH1"]["autoRemake"] is None


@pytest.mark.asyncio
async def test_a_retry_of_the_job_that_already_made_it_again_does_not_make_it_a_third_time(takes):
    takes.runs.clips["SH1"]["autoRemake"] = {"jobId": "clip-SH1", "status": ar.RUNNING}
    await handler.process_rc3_clip("clip-SH1")
    assert takes.calls == ["SH1"] and takes.runs.clips["SH1"]["autoRemake"] == {"jobId": "clip-SH1", "status": ar.RUNNING}


@pytest.mark.asyncio
async def test_off_one_take_and_no_record(takes, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc4_auto_remake_enabled", False)
    await handler.process_rc3_clip("clip-SH1")
    assert takes.calls == ["SH1"] and "autoRemake" not in takes.runs.clips["SH1"]
    assert not any("autoRemake" in f for _, f in takes.runs.writes)


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", [handler.ClipStopped(handler.BUDGET_REACHED, "Recorded cost reached the cap", chain=False),
                                  RuntimeError("seedance down")])
async def test_a_second_take_that_fails_puts_the_first_back(takes, fail):
    takes.fail = fail
    result = await handler.process_rc3_clip("clip-SH1")
    clip = takes.runs.clips["SH1"]
    assert result["status"] == "completed" and result["video_key"] == "v1"
    assert clip["status"] == "done" and clip["videoKey"] == "v1" and clip["error"] is None
    assert clip["autoRemake"]["status"] == ar.FAILED and clip["autoRemake"]["error"] == str(fail)
    assert takes.queue.statuses[-1] == JobStatus.COMPLETED and not takes.queue.failures


@pytest.mark.asyncio
async def test_a_retry_scheduled_in_the_second_take_waits_as_before(takes):
    takes.fail = handler.RetryScheduled()
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "retrying"
    assert not handler._REMAKING.get()


@pytest.mark.asyncio
async def test_a_chain_goes_on_after_the_second_take(takes):
    takes.queue.jobs["clip-SH1"].rc3_chain = True
    await handler.process_rc3_clip("clip-SH1")
    assert takes.calls == ["SH1", "SH1"] and takes.started == ["clip-SH1"]


@pytest.mark.asyncio
async def test_a_reused_take_is_not_made_again(takes, monkeypatch):
    async def reused(job, ids, plan_id, shot_id, update_clip):
        takes.calls.append(shot_id)
        await update_clip({"status": "done", "videoKey": "old", "clipChecks": CUT, "reusedFrom": "x"})
        return {"job_id": job.id, "status": "completed", "video_key": "old", "reused": True}

    monkeypatch.setattr(handler, "_generate", reused)
    await handler.process_rc3_clip("clip-SH1")
    assert takes.calls == ["SH1"] and "autoRemake" not in takes.runs.clips["SH1"]


# --- the real render ------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_second_take_is_rendered_anew_not_the_reused_first(env, monkeypatch):  # noqa: F811 - the fixture
    """The same request would find the first take in the reuse store: while making it again, nothing is looked up."""
    monkeypatch.setattr(handler.settings, "rc4_auto_remake_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_clip_reuse_enabled", True)
    env.queue.jobs["clip-SH1"].rc3_chain = True
    looked, kept = [], {}

    async def get_reuse(project_id, key):
        looked.append(key)
        return kept.get(key)

    async def keep_for_reuse(runs, ids, plan_id, shot_id, job_id, key):
        kept[key] = {"videoKey": "first-take", "source": job_id}

    async def no_next(job, ids, plan_id):
        return None

    env.runs.get_clip_reuse = get_reuse
    monkeypatch.setattr(handler, "_keep_for_reuse", keep_for_reuse)
    monkeypatch.setattr(handler, "_start_next", no_next)
    checks = iter([CUT, {"flags": [], "cuts": []}])
    monkeypatch.setattr(handler.settings, "rc3_clip_checks_enabled", True)

    async def clip_checks_stub(*args, **kw):
        return next(checks)

    monkeypatch.setattr(handler, "_clip_checks", clip_checks_stub)
    await handler.process_rc3_clip("clip-SH1")
    clip = env.runs.clips["SH1"]
    assert len(looked) == 1 and sum(len(s.submits) for s in clip_tests.FakeSeedance.instances) == 2
    assert clip["status"] == "done" and clip.get("reusedFrom") is None and clip["autoRemake"]["status"] == ar.MADE
    assert clip["autoRemake"]["left"] == [] and len(clip["history"]) == 1
    first = clip["autoRemake"]["firstVideoKey"]  # kept beside the second take, under its own name, in the history
    assert first.endswith("/clip-SH1.mp4") and clip["videoKey"].endswith(f"/clip-SH1{handler.AGAIN}.mp4")
    assert clip["history"][0]["videoKey"] == first and set(env.videos) >= {first, clip["videoKey"]}
