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
from tests.test_rc3_clip_handler import FakeSeedance
from tests.test_rc3_clip_handler import env as clip_env  # noqa: F401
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
    """PERF-T07. A silent draft: with native audio (always on) a voiced clip does not resume its task yet."""
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    clip_env.runs.plan = {**clip_env.runs.plan, "audioMode": "silent_draft"}
    clip_env.runs.clips["SH1"].update({"status": "generating", "seedanceTaskId": "task-old", "jobId": clip_env.job.id})
    await clip_handler.process_rc3_clip(clip_env.job.id)
    seedance = FakeSeedance.instances[0]
    assert seedance.submits == [] and seedance.polls >= 1
    assert clip_env.runs.clips["SH1"]["status"] == "done"


@pytest.mark.asyncio
async def test_a_poll_blip_becomes_a_retry_and_keeps_the_task(clip_env, monkeypatch, retries):  # noqa: F811
    """A silent draft, as above."""
    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    clip_env.runs.plan = {**clip_env.runs.plan, "audioMode": "silent_draft"}

    async def blip(self, job_id, api_key):
        raise ConnectionError("Server disconnected")

    monkeypatch.setattr(FakeSeedance, "check_status", blip)
    result = await clip_handler.process_rc3_clip(clip_env.job.id)
    assert result["status"] == "retrying" and retries and retries[0][1] == 1
    assert clip_env.runs.clips["SH1"]["status"] == "generating"
    assert clip_env.runs.clips["SH1"]["seedanceTaskId"]
    assert clip_env.enqueued == []  # the chain waits for the retry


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

