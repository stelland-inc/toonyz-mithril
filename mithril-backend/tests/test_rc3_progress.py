"""Audit P2.2 (PERF-20, PERF-T32 in code): every running RC3 job shows its phase and ETA, and stuck
or retried work is counted and alerted. No Redis or Firestore: both are faked here."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core import rc3_profiles
from app.runtime import health, progress
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_rc3_frame_handler import env  # noqa: F401

NOW = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


def test_the_eta_is_the_start_plus_the_median_and_only_while_ahead():
    started = NOW - timedelta(seconds=20)
    assert progress.record("drawing", started, NOW, 50.0) == {
        "phase": "drawing", "phaseStartedAt": NOW.isoformat(), "etaAt": (started + timedelta(seconds=50)).isoformat()}
    assert progress.record("drawing", started, NOW, None)["etaAt"] is None
    assert progress.record("drawing", started, NOW, 10.0)["etaAt"] is None  # past its median: no ETA


class FakeQueue:
    def __init__(self):
        self.updates = []

    async def update_job(self, job_id, **fields):
        self.updates.append((job_id, fields))


@pytest.fixture
def on(monkeypatch):
    from app.services import firestore

    settings = progress.get_settings()
    monkeypatch.setattr(settings, "rc3_progress_enabled", True)
    queue = FakeQueue()
    monkeypatch.setattr(firestore, "get_job_queue_service", lambda: queue)

    async def median(job_type):
        return 120.0

    monkeypatch.setattr(progress, "median_seconds", median)
    return queue


@pytest.mark.asyncio
async def test_a_phase_goes_on_the_job_and_its_stage_doc(on):
    job = SimpleNamespace(id="j1", type=SimpleNamespace(value="rc3_frame"))
    written = []

    async def write(fields):
        written.append(fields)

    await progress.mark(job, "references", write)
    await progress.mark(job, "drawing", write)
    assert [u[1]["phase"] for u in on.updates] == ["references", "drawing"]
    assert written[-1]["progress"]["phase"] == "drawing" and written[-1]["progress"]["etaAt"]
    # One start per job: the ETA does not move when a phase changes.
    assert written[0]["progress"]["etaAt"] == written[1]["progress"]["etaAt"]


@pytest.mark.asyncio
async def test_an_unknown_eta_removes_the_last_phases_eta_from_the_job(on, monkeypatch):
    async def none(job_type):
        return None

    monkeypatch.setattr(progress, "median_seconds", none)
    await progress.mark(SimpleNamespace(id="j2", type="rc3_script"), "checking")
    _, fields = on.updates[-1]
    assert fields["eta_at"] is None and fields["unset_fields"] == ["eta_at"]


@pytest.mark.asyncio
async def test_without_the_switch_nothing_is_written(monkeypatch):
    monkeypatch.setattr(progress.get_settings(), "rc3_progress_enabled", False)
    written = []

    async def write(fields):
        written.append(fields)

    await progress.mark(SimpleNamespace(id="j1", type="rc3_frame"), "drawing", write)
    assert written == []


def test_retries_are_counted_by_their_leading_code():
    assert health.retry_class("provider_error: 504 Gateway") == "provider_error"
    assert health.retry_class("Server disconnected without sending a response") == "other"
    assert health.retry_class(None) == "other"


def test_running_rc3_jobs_show_their_phase_and_a_run_out_lease():
    jobs = [
        {"id": "a", "type": "rc3_clip", "status": "generating", "phase": "rendering",
         "phase_started_at": "2026-11-15T11:58:00+00:00", "lease_until": "2026-11-15T11:59:00+00:00"},
        {"id": "b", "type": "image_generation", "status": "generating"},
    ]
    assert health.running(jobs, NOW) == [{"jobId": "a", "type": "rc3_clip", "status": "generating",
                                          "phase": "rendering", "phaseStartedAt": "2026-11-15T11:58:00+00:00",
                                          "etaAt": None, "leaseExpired": True}]


@pytest.mark.asyncio
async def test_a_reaped_job_is_counted_and_alerted(monkeypatch):
    from app import observability

    monkeypatch.setattr(health.get_settings(), "rc3_progress_enabled", True)
    counted, alerts = [], []

    async def count(event, label):
        counted.append((event, label))

    monkeypatch.setattr(health, "count", count)
    monkeypatch.setattr(observability, "capture_health_alert", lambda message, level, tags: alerts.append((level, tags)))
    await health.reaped({"id": "j9", "type": "rc3_frame", "project_id": "p"}, "fail")
    assert counted == [("reaped", "fail")]
    assert alerts == [("error", {"alert": "rc3_stuck_job", "job_type": "rc3_frame", "action": "fail", "project_id": "p"})]


@pytest.mark.asyncio
async def test_a_keyframe_records_its_phases(env, monkeypatch, on):  # noqa: F811
    phases = []
    real = progress.mark

    async def mark(job, phase, write=None):
        phases.append(phase)
        await real(job, phase, write)

    monkeypatch.setattr(progress, "mark", mark)
    await frame_handler.process_rc3_frame("frame-1")
    assert phases[:2] == ["references", "drawing"]
    assert env.runs.frame["progress"]["phase"] in ("drawing", "checking")


def test_progress_is_in_rc3_v3_only():
    assert rc3_profiles.PROFILES["rc3.v3"]["rc3_progress_enabled"] is True
    assert "rc3_progress_enabled" not in rc3_profiles.PROFILES["rc3.v2"]
