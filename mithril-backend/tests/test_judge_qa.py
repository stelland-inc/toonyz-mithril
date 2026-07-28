"""Tests for the shared warn-only judge-QA harness (#673)."""

import anyio
import pytest

from app.core.judge_sampling import should_sample
from app.workers.handlers.judge_qa import run_judge_gate


# ---------------------------------------------------------------------------
# should_sample (pure sampling function)
# ---------------------------------------------------------------------------


def test_sample_rate_zero_never_samples():
    assert should_sample("job-1", 0.0) is False
    assert should_sample("job-2", 0.0) is False


def test_sample_rate_one_always_samples():
    assert should_sample("job-1", 1.0) is True
    assert should_sample("job-2", 1.0) is True


def test_deterministic_for_same_job_id_and_rate():
    for _ in range(5):
        assert should_sample("stable-job-id", 0.3) == should_sample("stable-job-id", 0.3)


def test_negative_rate_never_samples():
    assert should_sample("job-1", -0.5) is False


def test_rate_above_one_always_samples():
    assert should_sample("job-1", 1.5) is True


def test_sampling_rate_roughly_matches_over_many_ids():
    rate = 0.3
    n = 2000
    sampled = sum(1 for i in range(n) if should_sample(f"job-{i}", rate))
    fraction = sampled / n
    assert abs(fraction - rate) < 0.05


# ---------------------------------------------------------------------------
# run_judge_gate
# ---------------------------------------------------------------------------


def test_disabled_gate_skips_judge_fn_and_write(monkeypatch):
    called = {"judge_fn": False, "write": False}

    async def judge_fn():
        called["judge_fn"] = True
        return {"verdict": "pass", "reason": "ok", "model": "gpt-4o"}

    class FakeService:
        async def write_judge_verdict(self, job_id, gate, verdict_doc):
            called["write"] = True

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )

    anyio.run(
        run_judge_gate, "job-1", "gate7", judge_fn, False, 1.0
    )

    assert called["judge_fn"] is False
    assert called["write"] is False


def test_enabled_but_not_sampled_skips_judge_fn_and_write(monkeypatch):
    called = {"judge_fn": False, "write": False}

    async def judge_fn():
        called["judge_fn"] = True
        return {"verdict": "pass", "reason": "ok", "model": "gpt-4o"}

    class FakeService:
        async def write_judge_verdict(self, job_id, gate, verdict_doc):
            called["write"] = True

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )

    anyio.run(
        run_judge_gate, "job-1", "gate7", judge_fn, True, 0.0
    )

    assert called["judge_fn"] is False
    assert called["write"] is False


def test_enabled_and_sampled_calls_judge_fn_and_writes_verdict(monkeypatch):
    written = {}

    async def judge_fn():
        return {"verdict": "pass", "reason": "style consistent", "model": "gpt-4o"}

    class FakeService:
        async def write_judge_verdict(self, job_id, gate, verdict_doc):
            written["job_id"] = job_id
            written["gate"] = gate
            written["verdict_doc"] = verdict_doc

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )

    anyio.run(
        run_judge_gate, "job-1", "gate7", judge_fn, True, 1.0
    )

    assert written["job_id"] == "job-1"
    assert written["gate"] == "gate7"
    assert written["verdict_doc"]["sampled"] is True
    assert written["verdict_doc"]["verdict"] == "pass"
    assert written["verdict_doc"]["reason"] == "style consistent"
    assert written["verdict_doc"]["model"] == "gpt-4o"
    assert written["verdict_doc"]["gate"] == "gate7"
    assert "evaluated_at" in written["verdict_doc"]


def test_judge_fn_raising_never_raises_and_writes_error_verdict(monkeypatch):
    written = {}

    async def judge_fn():
        raise RuntimeError("provider timeout")

    class FakeService:
        async def write_judge_verdict(self, job_id, gate, verdict_doc):
            written["verdict_doc"] = verdict_doc

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )

    # Must not raise.
    anyio.run(run_judge_gate, "job-1", "gate7", judge_fn, True, 1.0)

    assert written["verdict_doc"]["verdict"] == "error"
    assert "provider timeout" in written["verdict_doc"]["reason"]


def test_firestore_write_failure_never_raises(monkeypatch):
    async def judge_fn():
        return {"verdict": "pass", "reason": "ok", "model": "gpt-4o"}

    class FakeService:
        async def write_judge_verdict(self, job_id, gate, verdict_doc):
            raise RuntimeError("firestore unavailable")

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )

    # Must not raise even though the Firestore write fails.
    anyio.run(run_judge_gate, "job-1", "gate7", judge_fn, True, 1.0)
