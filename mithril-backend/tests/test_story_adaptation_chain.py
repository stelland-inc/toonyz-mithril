""""Generate all parts" — Story Adaptation part chaining.

A run is one submitted job carrying the queue of remaining parts. Each completed
job creates the next one with identical settings; a failed or cancelled job ends
the run.
"""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.job import (
    JobDocument,
    JobStatus,
    JobType,
    StoryAdaptationChainPart,
    StoryAdaptationJobSubmitRequest,
)
from app.services.firestore import JobQueueService
from app.workers.handlers import story_adaptation_generation as handler


def _fake_service() -> tuple[JobQueueService, dict]:
    """Service whose `_job_ref(id).set(data)` records writes into a dict."""
    service = JobQueueService.__new__(JobQueueService)
    written: dict[str, dict] = {}

    def _job_ref(job_id: str):
        ref = MagicMock()

        async def _set(data):
            written[job_id] = data

        ref.set = _set
        return ref

    service._job_ref = _job_ref
    return service, written


def _job(**overrides) -> JobDocument:
    now = datetime.now(timezone.utc)
    fields = dict(
        id="job-0",
        type=JobType.STORY_ADAPTATION,
        project_id="p1",
        scene_index=0,
        clip_index=0,
        provider_id="gemini",
        prompt="",
        aspect_ratio="",
        api_key_hash="hash",
        status=JobStatus.COMPLETED,
        created_at=now,
        updated_at=now,
        user_id="u1",
        part_index=0,
        story_adaptation_text_s3_key="story-adaptation/p1/job-0/source.txt",
        genre_hint="Romance",
        target_duration="90",
        custom_instruction="keep it tense",
        story_adaptation_mode="animation",
        series_id="s1",
        project_type="text-to-video",
        llm_provider="anthropic",
    )
    fields.update(overrides)
    return JobDocument(**fields)


class TestCreateStoryAdaptationJobChain:
    @pytest.mark.asyncio
    async def test_uploads_each_queued_part_and_stores_the_queue(self):
        service, written = _fake_service()
        request = StoryAdaptationJobSubmitRequest(
            project_id="p1",
            text="part one",
            part_index=0,
            chain_parts=[
                StoryAdaptationChainPart(part_index=1, text="part two"),
                StoryAdaptationChainPart(part_index=3, text="part four"),
            ],
        )

        with patch("app.services.s3.upload_text_object", new=AsyncMock()) as upload:
            job = await service.create_story_adaptation_job(request, "u1")

        uploaded = {call.args[0]: call.args[1] for call in upload.await_args_list}
        assert uploaded[f"story-adaptation/p1/{job.id}/chain_part_1.txt"] == "part two"
        assert uploaded[f"story-adaptation/p1/{job.id}/chain_part_3.txt"] == "part four"
        assert [c["part_index"] for c in written[job.id]["story_adaptation_chain"]] == [1, 3]

    @pytest.mark.asyncio
    async def test_single_part_submit_has_no_queue(self):
        service, written = _fake_service()
        request = StoryAdaptationJobSubmitRequest(project_id="p1", text="part one", part_index=0)

        with patch("app.services.s3.upload_text_object", new=AsyncMock()) as upload:
            job = await service.create_story_adaptation_job(request, "u1")

        assert upload.await_count == 1
        assert written[job.id]["story_adaptation_chain"] == []


class TestCreateChainedStoryAdaptationJob:
    @pytest.mark.asyncio
    async def test_next_job_takes_the_head_and_carries_the_tail(self):
        service, written = _fake_service()
        previous = _job(story_adaptation_chain=[
            {"part_index": 1, "text_s3_key": "k1"},
            {"part_index": 2, "text_s3_key": "k2"},
        ])

        nxt = await service.create_chained_story_adaptation_job(previous)

        assert nxt is not None
        assert nxt.part_index == 1
        assert nxt.story_adaptation_text_s3_key == "k1"
        assert nxt.story_adaptation_chain == [{"part_index": 2, "text_s3_key": "k2"}]
        assert nxt.chained_from_job_id == "job-0"
        assert nxt.status == JobStatus.PENDING
        assert nxt.id in written

    @pytest.mark.asyncio
    async def test_next_job_keeps_every_setting(self):
        service, _ = _fake_service()
        previous = _job(story_adaptation_chain=[{"part_index": 1, "text_s3_key": "k1"}])

        nxt = await service.create_chained_story_adaptation_job(previous)

        for field in (
            "project_id", "user_id", "api_key_hash", "genre_hint", "target_duration",
            "custom_instruction", "story_adaptation_mode", "skip_rag", "persist_result",
            "series_id", "project_type", "llm_provider",
        ):
            assert getattr(nxt, field) == getattr(previous, field), field

    @pytest.mark.asyncio
    async def test_empty_queue_ends_the_run(self):
        service, written = _fake_service()

        assert await service.create_chained_story_adaptation_job(_job()) is None
        assert written == {}


class TestContinuePartChain:
    @pytest.mark.asyncio
    async def test_completed_job_enqueues_next_part_with_same_api_key(self):
        nxt = _job(id="job-1", part_index=1, status=JobStatus.PENDING)
        service = MagicMock()
        service.get_job = AsyncMock(return_value=_job(
            story_adaptation_chain=[{"part_index": 1, "text_s3_key": "k1"}],
        ))
        service.create_chained_story_adaptation_job = AsyncMock(return_value=nxt)
        task = MagicMock()
        task.kiq = AsyncMock()

        with patch.object(handler, "get_job_queue_service", return_value=service), \
             patch("app.workers.tasks.process_story_adaptation_job", task):
            await handler._continue_part_chain("job-0", "user-key")

        task.kiq.assert_awaited_once_with("job-1", "user-key")

    @pytest.mark.asyncio
    async def test_cancel_at_completion_stops_the_run(self):
        service = MagicMock()
        service.get_job = AsyncMock(return_value=_job(
            cancellation_requested=True,
            story_adaptation_chain=[{"part_index": 1, "text_s3_key": "k1"}],
        ))
        service.create_chained_story_adaptation_job = AsyncMock()

        with patch.object(handler, "get_job_queue_service", return_value=service):
            await handler._continue_part_chain("job-0", None)

        service.create_chained_story_adaptation_job.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_chaining_failure_never_raises(self):
        service = MagicMock()
        service.get_job = AsyncMock(side_effect=RuntimeError("firestore down"))

        with patch.object(handler, "get_job_queue_service", return_value=service):
            await handler._continue_part_chain("job-0", None)
