"""Audit P0.2 (PERF-03/04/05/06/07/11, STY-14, UX-10; intent rc3-a-lost-worker-loses-the-job).

The broker has no acknowledgement and cleanup_stale_jobs did nothing, so a job whose worker died
stayed "generating" and its page loaded forever; a poll blip lost a paid render; a 504, a dropped
connection or S3 being unreachable failed a frame for the PD to redraw (2026-11-14 R8: SH008, SH011,
SH012); and the download guard refused our own CloudFront host when the sandbox resolver added an
IPv6 ULA. With RC3_DURABLE_RUNTIME_ENABLED: leases, a reaper, stored retries, a clip that resumes
its Seedance task, and a guard that accepts a first-party host with a public address.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.runtime import errors, lease, reaper
from app.services import s3
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_cost_ledger import db  # noqa: F401
from tests.test_rc3_clip_handler import (  # noqa: F401  (``env``: ``native``'s own fixture)
    FakeSeedance,
    env,
)
from tests.test_rc3_clip_handler import env as clip_env  # noqa: F401
from tests.test_rc3_clip_lipsync import lip  # noqa: F401
from tests.test_rc3_clip_native import _words, native  # noqa: F401
from tests.test_rc3_frame_handler import env as frame_env  # noqa: F401

NOW = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize("exc,cls", [
    (RuntimeError("504 Gateway Timeout"), errors.TRANSIENT),
    (RuntimeError("Server disconnected without sending a response."), errors.TRANSIENT),
    (ConnectionError("reset"), errors.TRANSIENT),
    (TimeoutError(), errors.TRANSIENT),
    (ValueError("Empty response from Gemini API"), errors.TRANSIENT),
    (RuntimeError("Could not connect to the endpoint URL: https://bucket.s3.amazonaws.com"), errors.TRANSIENT),
    (RuntimeError("429 Too Many Requests"), errors.RATE_LIMITED),
    (RuntimeError("RESOURCE_EXHAUSTED"), errors.RATE_LIMITED),
    (RuntimeError("401 Unauthorized"), errors.PERMANENT),
    (RuntimeError("API key not valid"), errors.PERMANENT),
    (RuntimeError("The request was rejected by content moderation"), errors.POLICY),
    (ValueError("bad shape"), errors.PERMANENT),
])
def test_errors_are_classified(exc, cls):
    assert errors.classify(exc) == cls


def _job(**kw):
    return {"id": "j1", "type": "rc3_frame", "status": "generating", **kw}


def test_the_reaper_decides_from_the_lease_and_the_retry():
    assert reaper.decide(_job(lease_until=(NOW + timedelta(seconds=30)).isoformat()), NOW) is None
    assert reaper.decide(_job(lease_until=(NOW - timedelta(seconds=1)).isoformat()), NOW) == reaper.REQUEUE
    assert reaper.decide(_job(lease_until=(NOW - timedelta(seconds=1)).isoformat(), reclaim_count=3), NOW) == reaper.FAIL
    # No lease: queued and never started is run; started before the runtime is failed, never re-run
    # (its provider call may still be running and paid); a day-old job is history.
    hour_ago = (NOW - timedelta(hours=1)).isoformat()
    assert reaper.decide(_job(status="pending", updated_at=hour_ago), NOW) == reaper.REQUEUE
    assert reaper.decide(_job(updated_at=hour_ago), NOW) == reaper.FAIL
    assert reaper.decide(_job(updated_at=(NOW - timedelta(minutes=5)).isoformat()), NOW) is None
    assert reaper.decide(_job(updated_at=(NOW - timedelta(days=2)).isoformat()), NOW) is None
    assert reaper.decide(_job(status="pending", updated_at=(NOW - timedelta(days=2)).isoformat()), NOW) is None
    due = _job(status="pending", next_attempt_at=(NOW - timedelta(seconds=1)).isoformat())
    assert reaper.decide(due, NOW) == reaper.RETRY
    assert reaper.decide({**due, "next_attempt_at": (NOW + timedelta(minutes=1)).isoformat()}, NOW) is None
    for other in (_job(status="completed"), _job(type="video"), _job(cancellation_requested=True,
                                                                    updated_at=(NOW - timedelta(hours=1)).isoformat())):
        assert reaper.decide(other, NOW) is None


@pytest.mark.asyncio
async def test_a_reaper_pass_requeues_retries_and_fails(monkeypatch):
    jobs = [
        _job(id="lost", lease_until=(NOW - timedelta(minutes=1)).isoformat()),
        _job(id="due", status="pending", next_attempt_at=(NOW - timedelta(seconds=5)).isoformat()),
        _job(id="dead", lease_until=(NOW - timedelta(minutes=1)).isoformat(), reclaim_count=3),
        _job(id="busy", lease_until=(NOW + timedelta(minutes=1)).isoformat()),
        _job(id="raced", lease_until=(NOW - timedelta(minutes=1)).isoformat()),
    ]
    enqueued, failed = [], []

    async def list_active_jobs(statuses, limit=300):
        return jobs

    async def reclaim_rc3_job(job_id, now, action, decide, finished=False):
        return None if job_id == "raced" else action  # "raced" moved before the transaction

    async def get_frame(p, r, d, s, shot):
        return {"status": "drawing", "jobId": "dead"}

    monkeypatch.setattr("app.services.firestore.get_job_queue_service",
                        lambda: SimpleNamespace(list_active_jobs=list_active_jobs, reclaim_rc3_job=reclaim_rc3_job))

    async def enqueue(job_type, job_id):
        enqueued.append(job_id)

    async def fail_stage_doc(job, message):
        failed.append((job["id"], message))

    monkeypatch.setattr(reaper, "enqueue", enqueue)
    monkeypatch.setattr(reaper, "fail_stage_doc", fail_stage_doc)
    monkeypatch.setattr("app.services.firestore.get_rc3_run_service", lambda: SimpleNamespace(get_frame=get_frame))
    counts = await reaper.reap(NOW)
    assert counts == {"retry": 1, "requeue": 1, "fail": 1, "closed": 0}
    assert enqueued == ["lost", "due"]
    assert failed == [("dead", reaper.LOST_MESSAGE.format(n=3))]


@pytest.mark.asyncio
async def test_a_lease_is_held_refreshed_and_released(monkeypatch):
    writes = []

    async def update_job(job_id, **fields):
        writes.append(fields)

    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: SimpleNamespace(update_job=update_job))
    monkeypatch.setattr(lease.get_settings(), "rc3_durable_runtime_enabled", True)
    monkeypatch.setattr(lease, "HEARTBEAT_SEC", 0.01)
    async with lease.job_lease("j1"):
        await asyncio.sleep(0.05)
    assert "lease_until" in writes[0] and writes[0]["lease_worker"] == lease.WORKER_ID
    assert len([w for w in writes if "lease_until" in w]) >= 2  # refreshed
    assert writes[-1] == {"unset_fields": ["lease_until", "lease_worker"]}


@pytest.mark.asyncio
async def test_without_the_gate_nothing_is_written(monkeypatch):
    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: pytest.fail("no writes"))
    async with lease.job_lease("j1"):
        pass


@pytest.mark.asyncio
async def test_a_retry_is_stored_not_slept(monkeypatch):
    writes = []

    async def update_job(job_id, **fields):
        writes.append((job_id, fields))

    monkeypatch.setattr("app.services.firestore.get_job_queue_service", lambda: SimpleNamespace(update_job=update_job))
    assert await lease.schedule_retry("j1", 1, "504") is True
    _, fields = writes[0]
    assert fields["status"] == "pending" and fields["retry_count"] == 1 and fields["next_attempt_at"]
    assert await lease.schedule_retry("j1", lease.MAX_RETRIES + 1, "504") is False


# --- the clip resumes its Seedance task -------------------------------------------------------

@pytest.fixture
def retries(monkeypatch):
    stored = []

    async def schedule_retry(job_id, attempt, reason):
        stored.append((job_id, attempt, reason))
        return True

    monkeypatch.setattr(lease, "schedule_retry", schedule_retry)
    return stored


@pytest.mark.asyncio
async def test_a_rerun_clip_polls_its_task_instead_of_paying_again(clip_env, monkeypatch):  # noqa: F811
    """PERF-T07. A silent draft; a clip with sound is below."""
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    clip_env.runs.plan = {**clip_env.runs.plan, "audioMode": "silent_draft"}
    clip_env.runs.clips["SH1"].update({"status": "generating", "seedanceTaskId": "task-old", "jobId": clip_env.job.id})
    await clip_handler.process_rc3_clip(clip_env.job.id)
    seedance = FakeSeedance.instances[0]
    assert seedance.submits == [] and seedance.polls >= 1
    assert clip_env.runs.clips["SH1"]["status"] == "done"


class WorkerGone(BaseException):
    """The worker is stopped: nothing of the handler runs after it, its ``except Exception`` included."""


def _on_seedance(state, **fields):
    state.runs.clips["SH1"].update(
        {"status": "generating", "seedanceTaskId": "task-old", "jobId": state.job.id, **fields})


def _renders_charged(state):
    return len([r for r in state.credits.rows if r["provider_id"] == "seedance"])


@pytest.fixture
def polled(monkeypatch):
    """The tasks asked for, in order."""
    asked, real = [], FakeSeedance.check_status

    async def check_status(self, job_id, api_key):
        asked.append(job_id)
        return await real(self, job_id, api_key)

    monkeypatch.setattr(FakeSeedance, "check_status", check_status)
    return asked


@pytest.mark.asyncio
async def test_a_rerun_clip_with_sound_polls_its_task_instead_of_paying_again(native, monkeypatch, polled):  # noqa: F811
    """2026-12-20: the worker was stopped just after a submit, and the rerun of the job asked for a second render."""
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    native.heard = [_words("도와줘")]
    _on_seedance(native)
    await clip_handler.process_rc3_clip(native.job.id)
    assert FakeSeedance.instances[0].submits == [] and polled == ["task-old"]
    clip = native.runs.clips["SH1"]
    assert (clip["status"], clip["seedanceTaskId"], clip["audioSource"]) == ("done", "task-old", "native")
    assert clip["nativeReason"] is None and _renders_charged(native) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["switch_off", "another_job", "not_generating", "no_task"])
async def test_only_this_jobs_own_running_task_is_polled(native, monkeypatch, polled, case):  # noqa: F811
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", case != "switch_off")
    native.heard = [_words("도와줘")]
    _on_seedance(native, **{"another_job": {"jobId": "another-job"}, "not_generating": {"status": "done"},
                            "no_task": {"seedanceTaskId": None}}.get(case, {}))
    await clip_handler.process_rc3_clip(native.job.id)
    assert len(FakeSeedance.instances[0].submits) == 1 and polled == ["task-1"]


@pytest.mark.asyncio
async def test_a_later_render_of_a_resumed_clip_is_submitted(native, monkeypatch, polled):  # noqa: F811
    """The task on Seedance was refused for its audio: the render without the voice references is a new one."""
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    native.heard = [_words("도와줘")]
    FakeSeedance.statuses = ["failed", "completed"]
    _on_seedance(native)
    await clip_handler.process_rc3_clip(native.job.id)
    [(request, _)] = FakeSeedance.instances[0].submits
    assert request.reference_audio_urls == [] and polled == ["task-old", "task-1"]
    clip = native.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["seedanceTaskId"] == "task-1"
    assert _renders_charged(native) == 1  # the refused task is not charged


@pytest.mark.asyncio
async def test_a_resumed_render_without_voice_references_says_so(native, monkeypatch, polled):  # noqa: F811
    """The worker is stopped while the second render (no voice references) is on Seedance: the rerun polls that one, and
    the clip does not claim the references' voices."""
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    native.heard = [_words("도와줘")]
    seen, counted = [], FakeSeedance.check_status

    async def stopped_on_the_second(self, job_id, api_key):
        if len(self.submits) == 2:
            raise WorkerGone
        FakeSeedance.statuses = ["failed"]
        return await counted(self, job_id, api_key)

    real_trace = clip_handler._voice_trace
    monkeypatch.setattr(clip_handler, "_voice_trace",
                        lambda ref, dropped=False: (seen.append(dropped), real_trace(ref, dropped))[1])
    with monkeypatch.context() as first:
        first.setattr(FakeSeedance, "check_status", stopped_on_the_second)
        with pytest.raises(WorkerGone):
            await clip_handler.process_rc3_clip(native.job.id)
    FakeSeedance.statuses = None
    await clip_handler.process_rc3_clip(native.job.id)
    assert FakeSeedance.instances[1].submits == []
    clip = native.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["nativeReason"] == clip_handler.native_core.REASON_REFUSED
    assert seen and all(seen)


@pytest.mark.asyncio
@pytest.mark.parametrize("silent", [False, True])
async def test_a_clip_stopped_twice_still_has_its_task(clip_env, monkeypatch, polled, silent):  # noqa: F811
    """The rerun is stopped too, before it asks Seedance: the third run still polls the first one's render."""
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    if silent:
        clip_env.runs.plan = {**clip_env.runs.plan, "audioMode": "silent_draft"}
    _on_seedance(clip_env)

    def stopped():
        raise WorkerGone

    with monkeypatch.context() as second:
        second.setattr(clip_handler, "SeedanceProvider", stopped)
        with pytest.raises(WorkerGone):
            await clip_handler.process_rc3_clip(clip_env.job.id)
    await clip_handler.process_rc3_clip(clip_env.job.id)
    assert FakeSeedance.instances[0].submits == [] and polled == ["task-old"]


@pytest.mark.asyncio
@pytest.mark.parametrize("silent", [False, True])
@pytest.mark.parametrize("resumed", [False, True])
async def test_a_resumed_clip_that_waits_for_a_slot_stays_generating(clip_env, monkeypatch, silent, resumed):  # noqa: F811
    """``queued_for_provider`` would hide its task from the next restart; a new render shows it as before."""
    import contextlib

    from app.runtime import limits

    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    monkeypatch.setattr(clip_handler.settings, "rc3_throughput_enabled", True)
    if silent:
        clip_env.runs.plan = {**clip_env.runs.plan, "audioMode": "silent_draft"}

    @contextlib.asynccontextmanager
    async def busy(*args, on_wait=None, **kwargs):
        if on_wait is not None:
            await on_wait()
        yield

    monkeypatch.setattr(limits, "slot", busy)
    if resumed:
        _on_seedance(clip_env)
    await clip_handler.process_rc3_clip(clip_env.job.id)
    said = [fields["status"] for _shot, fields in clip_env.runs.writes if "status" in fields]
    assert said == (["generating", "generating", "done"] if resumed
                    else ["submitting", "queued_for_provider", "generating", "done"])


@pytest.mark.asyncio
async def test_a_render_booked_before_the_worker_stopped_is_charged_once(clip_env, db, monkeypatch):  # noqa: F811
    """The real credits service over an in-memory Firestore: both runs book the task, one credit row stands."""
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    db.docs[("job_queue", clip_env.job.id)] = {}

    async def stopped(self, job_id, api_key):
        raise WorkerGone

    with monkeypatch.context() as first:
        first.setattr(FakeSeedance, "download_video", stopped)
        with pytest.raises(WorkerGone):
            await clip_handler.process_rc3_clip(clip_env.job.id)
    assert len(db.rows()) == 1
    await clip_handler.process_rc3_clip(clip_env.job.id)
    assert FakeSeedance.instances[1].submits == []
    [doc], [row] = db.ledger(), db.rows()
    assert doc["provider_request_id"] == "task-1" and row["cost_usd"] == pytest.approx(doc["cost_usd"])
    clip = clip_env.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["costUsd"] == pytest.approx(row["cost_usd"])
    assert not any(h.get("costUsd") for h in clip["history"])


async def _blip(self, job_id, api_key):
    raise ConnectionError("Server disconnected")


@pytest.mark.asyncio
@pytest.mark.parametrize("silent", [False, True])
@pytest.mark.parametrize("why", ["blip", "timed_out"])
async def test_a_poll_blip_becomes_a_retry_and_keeps_the_task(clip_env, monkeypatch, retries, polled, silent, why):  # noqa: F811
    """The render is still Seedance's: the retry polls it and the clip is done, with one submit in all."""
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    if silent:
        clip_env.runs.plan = {**clip_env.runs.plan, "audioMode": "silent_draft"}
    with monkeypatch.context() as first:
        if why == "blip":
            first.setattr(FakeSeedance, "check_status", _blip)
        else:
            first.setattr(FakeSeedance, "statuses", ["running"])
        result = await clip_handler.process_rc3_clip(clip_env.job.id)
    assert result["status"] == "retrying" and retries and retries[0][1] == 1
    clip = clip_env.runs.clips["SH1"]
    assert (clip["status"], clip["seedanceTaskId"]) == ("generating", "task-1")
    assert clip_env.enqueued == [] and clip_env.queue.failures == []  # the chain waits for the retry
    assert clip_env.credits.rows == []
    polled.clear()
    await clip_handler.process_rc3_clip(clip_env.job.id)
    assert FakeSeedance.instances[1].submits == [] and polled == ["task-1"]
    assert clip_env.runs.clips["SH1"]["status"] == "done" and _renders_charged(clip_env) == 1


@pytest.mark.asyncio
async def test_a_blip_on_the_render_without_voice_references_keeps_that_one(native, monkeypatch, retries, polled):  # noqa: F811
    """The second render of a clip is kept as the first one is: the retry polls it."""
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    native.heard = [_words("도와줘")]
    real = FakeSeedance.check_status

    async def refused_then_blip(self, job_id, api_key):
        if len(self.submits) == 2:
            raise ConnectionError("Server disconnected")
        return await real(self, job_id, api_key)

    with monkeypatch.context() as first:
        first.setattr(FakeSeedance, "statuses", ["failed"])
        first.setattr(FakeSeedance, "check_status", refused_then_blip)
        assert (await clip_handler.process_rc3_clip(native.job.id))["status"] == "retrying"
    await clip_handler.process_rc3_clip(native.job.id)
    assert FakeSeedance.instances[1].submits == []
    clip = native.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["nativeReason"] == clip_handler.native_core.REASON_REFUSED


@pytest.mark.asyncio
@pytest.mark.parametrize("silent", [False, True])
async def test_a_download_blip_becomes_a_retry_and_is_charged_once(clip_env, db, monkeypatch, retries, silent):  # noqa: F811
    """The render is finished, paid and booked: the retry fetches it again, and neither renders nor charges it again."""
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    db.docs[("job_queue", clip_env.job.id)] = {}
    if silent:
        clip_env.runs.plan = {**clip_env.runs.plan, "audioMode": "silent_draft"}
    with monkeypatch.context() as first:
        first.setattr(FakeSeedance, "download_video", _blip)
        result = await clip_handler.process_rc3_clip(clip_env.job.id)
    assert result["status"] == "retrying" and len(retries) == 1 and clip_env.queue.failures == []
    clip = clip_env.runs.clips["SH1"]
    assert (clip["status"], clip["seedanceTaskId"]) == ("generating", "task-1")
    await clip_handler.process_rc3_clip(clip_env.job.id)
    assert FakeSeedance.instances[1].submits == []
    assert clip_env.runs.clips["SH1"]["status"] == "done" and len(db.rows()) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("silent", [False, True])
@pytest.mark.parametrize("why", ["switch_off", "gone"])
async def test_a_download_that_a_retry_cannot_help_fails_as_before(clip_env, monkeypatch, retries, silent, why):  # noqa: F811
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", why != "switch_off")
    if silent:
        clip_env.runs.plan = {**clip_env.runs.plan, "audioMode": "silent_draft"}

    async def gone(self, job_id, api_key):
        raise Exception("Failed to download Seedance video: status 404")

    monkeypatch.setattr(FakeSeedance, "download_video", _blip if why == "switch_off" else gone)
    assert (await clip_handler.process_rc3_clip(clip_env.job.id))["status"] == "failed"
    assert retries == []


@pytest.mark.asyncio
@pytest.mark.parametrize("call", ["check_status", "download_video"])
@pytest.mark.parametrize("code,again", [(503, True), (502, True), (400, False), (404, False)])
async def test_a_seedance_server_error_is_worth_a_retry(monkeypatch, call, code, again):
    """The provider's own words must let the classifier tell a server error; a gateway's page is not JSON."""
    import httpx

    from app.providers import seedance

    real = httpx.AsyncClient

    def answer(request):
        return httpx.Response(code, text="<html>") if code >= 500 else httpx.Response(code, json={"message": "no"})

    monkeypatch.setattr(seedance.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    with pytest.raises(Exception) as caught:  # noqa: PT011
        await getattr(seedance.SeedanceProvider(), call)("task-1", "key")
    assert errors.retryable(caught.value) is again


@pytest.mark.asyncio
@pytest.mark.parametrize("code,again", [(503, True), (404, False)])
async def test_a_server_error_on_the_video_itself_is_worth_a_retry(monkeypatch, code, again):
    import httpx

    from app.providers import seedance

    real = httpx.AsyncClient

    def answer(request):
        if request.url.host == "cdn.test":
            return httpx.Response(code)
        return httpx.Response(200, json={"content": {"video_url": "https://cdn.test/v.mp4"}})

    monkeypatch.setattr(seedance.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    with pytest.raises(Exception) as caught:  # noqa: PT011
        await seedance.SeedanceProvider().download_video("task-1", "key")
    assert errors.retryable(caught.value) is again


@pytest.mark.asyncio
@pytest.mark.parametrize("silent", [False, True])
async def test_a_blip_with_no_retry_left_fails_the_clip(clip_env, monkeypatch, silent):  # noqa: F811
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    if silent:
        clip_env.runs.plan = {**clip_env.runs.plan, "audioMode": "silent_draft"}

    async def none_left(job_id, attempt, reason):
        return False

    monkeypatch.setattr(lease, "schedule_retry", none_left)
    monkeypatch.setattr(FakeSeedance, "check_status", _blip)
    assert (await clip_handler.process_rc3_clip(clip_env.job.id))["status"] == "failed"
    assert clip_env.runs.clips["SH1"]["status"] == "failed"


@pytest.mark.asyncio
async def test_without_the_gate_a_poll_blip_fails_as_before(clip_env, monkeypatch):  # noqa: F811
    async def blip(self, job_id, api_key):
        raise ConnectionError("Server disconnected")

    monkeypatch.setattr(FakeSeedance, "check_status", blip)
    result = await clip_handler.process_rc3_clip(clip_env.job.id)
    assert result["status"] == "failed"


# --- a transient frame failure is a retry ------------------------------------------------------

@pytest.mark.asyncio
async def test_a_504_on_a_frame_is_retried_later(frame_env, monkeypatch, retries):  # noqa: F811
    monkeypatch.setattr(frame_handler.settings, "rc3_durable_runtime_enabled", True)
    frame_env.provider.error = RuntimeError("504 Gateway Timeout")
    result = await frame_handler.process_rc3_frame("frame-1")
    assert result["status"] == "retrying" and frame_env.runs.frame["status"] == "queued"
    assert frame_env.queue.failures == []


@pytest.mark.asyncio
async def test_a_permanent_frame_error_still_fails(frame_env, monkeypatch, retries):  # noqa: F811
    monkeypatch.setattr(frame_handler.settings, "rc3_durable_runtime_enabled", True)
    frame_env.provider.error = RuntimeError("API key not valid")
    result = await frame_handler.process_rc3_frame("frame-1")
    assert result["status"] == "failed" and retries == []


# --- the download guard ------------------------------------------------------------------------

def _resolve(*ips):
    return lambda host, port: [(None, None, None, None, (ip, 0)) for ip in ips]


def test_a_first_party_host_with_a_public_address_is_fetched(monkeypatch):
    """PERF-11: the sandbox resolver added fd00:: to our CloudFront host."""
    monkeypatch.setattr(s3, "_get_trusted_hostnames", lambda: {"d1.cloudfront.net"})
    monkeypatch.setattr(s3.get_settings(), "rc3_durable_runtime_enabled", True)
    monkeypatch.setattr(s3.socket, "getaddrinfo", _resolve("13.35.1.2", "fd00::1"))
    assert s3.assert_allowed_url("https://d1.cloudfront.net/a.png")
    monkeypatch.setattr(s3.socket, "getaddrinfo", _resolve("10.0.0.5", "fd00::1"))
    with pytest.raises(ValueError):
        s3.assert_allowed_url("https://d1.cloudfront.net/a.png")


def test_without_the_gate_any_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(s3, "_get_trusted_hostnames", lambda: {"d1.cloudfront.net"})
    monkeypatch.setattr(s3.socket, "getaddrinfo", _resolve("13.35.1.2", "fd00::1"))
    with pytest.raises(ValueError):
        s3.assert_allowed_url("https://d1.cloudfront.net/a.png")


@pytest.mark.asyncio
async def test_a_finished_or_newer_stage_doc_is_never_failed(monkeypatch):
    frames = {"done": {"status": "done", "jobId": "j1"}, "drawing": {"status": "drawing", "jobId": "j1"},
              "redrawn": {"status": "drawing", "jobId": "j2"}}
    written = []

    async def get_frame(p, r, d, s, shot):
        return frames[shot]

    async def upsert_frame(p, r, d, s, shot, fields):
        written.append((shot, fields["status"]))

    monkeypatch.setattr("app.services.firestore.get_rc3_run_service",
                        lambda: SimpleNamespace(get_frame=get_frame, upsert_frame=upsert_frame))
    for shot in frames:
        await reaper.fail_stage_doc(_job(rc3_shot_id=shot, project_id="p", rc3_run_id="r"), "lost")
    assert written == [("drawing", "failed")]


@pytest.mark.asyncio
async def test_a_job_whose_frame_is_done_is_closed_not_failed(monkeypatch):
    """The sandbox case of 2026-11-14: SH009's frame was done, its job left "generating"."""
    job = _job(id="j9", rc3_shot_id="SH009", updated_at=(NOW - timedelta(hours=4)).isoformat())
    calls, failed = [], []

    async def list_active_jobs(statuses, limit=300):
        return [job]

    async def reclaim_rc3_job(job_id, now, action, decide, finished=False):
        calls.append((action, finished))
        return action

    async def get_frame(p, r, d, s, shot):
        return {"status": "done", "jobId": "j9"}

    async def fail_stage_doc(job, message):
        failed.append(job["id"])

    monkeypatch.setattr("app.services.firestore.get_job_queue_service",
                        lambda: SimpleNamespace(list_active_jobs=list_active_jobs, reclaim_rc3_job=reclaim_rc3_job))
    monkeypatch.setattr("app.services.firestore.get_rc3_run_service", lambda: SimpleNamespace(get_frame=get_frame))
    monkeypatch.setattr(reaper, "fail_stage_doc", fail_stage_doc)
    counts = await reaper.reap(NOW)
    assert calls == [("fail", True)] and counts["closed"] == 1 and failed == []

