"""Stage 1 of image generation records which references loaded (#967)."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

from app.models.job import JobDocument, JobStatus, JobType
from app.workers.handlers import image_generation as handler


def make_job(**overrides) -> JobDocument:
    base = dict(
        id="job1", type=JobType.IMAGE, project_id="p", scene_index=0, clip_index=0, provider_id="gemini", prompt="x",
        aspect_ratio="16:9", status=JobStatus.PENDING, user_id="u",
        created_at="2026-10-20T00:00:00+00:00", updated_at="2026-10-20T00:00:00+00:00",
    )
    return JobDocument(**{**base, **overrides})


def run_prepare(monkeypatch, job, failing=()):
    service = MagicMock()
    service.update_job_status = AsyncMock()
    service.update_job = AsyncMock()
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: service)

    async def fake_download(url):
        if url in failing:
            raise RuntimeError("404")
        return url.encode()

    monkeypatch.setattr(handler, "download_image", fake_download)
    state_machine = MagicMock()
    result = asyncio.run(handler._stage_prepare(job, state_machine))
    return result, service


def test_failed_download_is_recorded_and_job_continues(monkeypatch):
    job = make_job(
        reference_urls=["u1", "u2", "u3"],
        reference_labels=["a", "b", "c"],
        reference_roles=["sheet", "background", "prior_frame"],
    )
    (images, labels, roles), service = run_prepare(monkeypatch, job, failing={"u2"})
    assert images == [b"u1", b"u3"]
    assert labels == ["a", "c"]
    assert roles == ["sheet", "prior_frame"]  # stays parallel to the images that loaded
    service.update_job.assert_awaited_with("job1", progress=0.2, reference_loaded=[True, False, True])


def test_old_job_without_roles_still_prepares(monkeypatch):
    job = make_job(reference_urls=["u1"], reference_labels=["a"])
    (images, labels, roles), service = run_prepare(monkeypatch, job)
    assert images == [b"u1"] and labels == ["a"] and roles == []
    service.update_job.assert_awaited_with("job1", progress=0.2, reference_loaded=[True])


def test_job_with_no_references_writes_no_loaded_list(monkeypatch):
    (images, _labels, roles), service = run_prepare(monkeypatch, make_job())
    assert images == [] and roles == []
    service.update_job.assert_awaited_with("job1", progress=0.2)
