"""Storyboard handler: per-part save happens before COMPLETED and the DA chain (#956)."""

import importlib
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.job import JobDocument, JobStatus, JobType
from app.workers.handlers import storyboard_generation as _sg


def _job(**kwargs) -> JobDocument:
    now = datetime.now(timezone.utc)
    defaults = dict(
        id=str(uuid.uuid4()),
        type=JobType.STORYBOARD,
        project_id="proj-956",
        scene_index=0,
        clip_index=0,
        provider_id="gemini",
        prompt="",
        aspect_ratio="16:9",
        status=JobStatus.PENDING,
        created_at=now,
        updated_at=now,
        user_id="user-956",
        source_text="Some story text",
        clip_count=2,
        skip_rag=True,
        part_index=0,
    )
    defaults.update(kwargs)
    return JobDocument(**defaults)


def _clip(tag: str, at: str) -> dict:
    # The fields validate_storyboard_result requires.
    return {"story": tag, "imagePrompt": f"p-{tag}", "length": "8s", "accumulatedTime": at, "backgroundPrompt": "alley"}


def _result() -> dict:
    return {
        "scenes": [{"sceneTitle": "s0", "clips": [_clip("a", "00:08"), _clip("b", "00:16")]}],
        "voicePrompts": [],
        "characterIdSummary": [],
        "genre": "drama",
    }


def _run(monkeypatch, job: JobDocument, save_part: AsyncMock) -> tuple[list[str], MagicMock, AsyncMock]:
    calls: list[str] = []

    svc = MagicMock()
    svc.get_job = AsyncMock(return_value=job)
    svc.get_character_ref_format = AsyncMock(return_value=None)
    svc.update_job = AsyncMock()

    async def _update_status(job_id, status, **kwargs):
        calls.append(f"status:{status.value}")

    svc.update_job_status = AsyncMock(side_effect=_update_status)

    async def _create_da(request, user_id):
        calls.append("da_created")
        return MagicMock(id="da-job")

    svc.create_direction_analysis_job = AsyncMock(side_effect=_create_da)

    async def _save_part(**kwargs):
        calls.append("save_part")
        await save_part(**kwargs)

    storyboard_service = MagicMock()
    storyboard_service.save_storyboard_part = AsyncMock(side_effect=_save_part)

    kiq = AsyncMock()
    monkeypatch.setattr(_sg, "get_job_queue_service", lambda: svc)
    monkeypatch.setattr(_sg, "_generate_storyboard_with_gemini", AsyncMock(return_value=(_result(), MagicMock(prompt_token_count=0, candidates_token_count=0))))
    monkeypatch.setattr(_sg, "_save_storyboard", AsyncMock())
    monkeypatch.setattr(_sg, "check_cancellation", AsyncMock())
    monkeypatch.setattr("app.services.firestore.get_storyboard_service", lambda: storyboard_service)
    # When test_worker_validation_failure has stubbed taskiq, every task in app.workers.tasks
    # is one shared MagicMock: patch live eval first so the DA kiq wins, and assert on the
    # DA call arguments rather than on the call count.
    tasks = importlib.import_module("app.workers.tasks")
    monkeypatch.setattr(tasks.run_live_eval_job, "kiq", AsyncMock())
    monkeypatch.setattr(tasks.process_direction_analysis_job, "kiq", kiq)
    # Keep the run off the network: credits, location registry, series guide.
    credits = MagicMock(record_credit=AsyncMock())
    monkeypatch.setattr("app.services.credits.get_credits_service", lambda: credits)
    monkeypatch.setattr(_sg, "get_location_registry_service", lambda: MagicMock(allocate=AsyncMock(return_value={})))
    monkeypatch.setattr(_sg, "load_series_video_guide", AsyncMock(return_value=None))

    import asyncio

    result = asyncio.run(_sg.process_storyboard(job.id, custom_api_key="test-key"))
    assert result.get("status") != "failed", result
    return calls, svc, kiq


def test_per_part_save_runs_before_completed_and_da_chain(monkeypatch):
    calls, _svc, kiq = _run(monkeypatch, _job(), AsyncMock())

    assert "save_part" in calls and "da_created" in calls
    assert calls.index("save_part") < calls.index("status:completed") < calls.index("da_created")
    kiq.assert_any_await("da-job", "test-key")


def test_failed_per_part_save_skips_da_and_records_reason(monkeypatch):
    calls, svc, kiq = _run(monkeypatch, _job(), AsyncMock(side_effect=RuntimeError("firestore down")))

    assert "status:completed" in calls
    assert "da_created" not in calls
    assert ("da-job", "test-key") not in [c.args for c in kiq.await_args_list]
    completed = [c for c in svc.update_job_status.await_args_list if c.args[1] == JobStatus.COMPLETED]
    assert completed[0].kwargs["direction_analysis_skipped_reason"] == "per_part_save_failed"


def test_successful_save_records_no_skip_reason(monkeypatch):
    _calls, svc, _kiq = _run(monkeypatch, _job(), AsyncMock())

    completed = [c for c in svc.update_job_status.await_args_list if c.args[1] == JobStatus.COMPLETED]
    assert "direction_analysis_skipped_reason" not in completed[0].kwargs
