"""#716 — prompt provenance stamping on Firestore job docs."""

from unittest.mock import AsyncMock

import pytest
from google.cloud import firestore

from app.prompts.base import PromptTemplate
from app.services.firestore import JobQueueService
from app.services.prompt_provenance import record_prompt_call


def _fake_service() -> JobQueueService:
    service = JobQueueService.__new__(JobQueueService)
    service.update_job = AsyncMock()
    return service


class TestAppendPromptProvenance:
    @pytest.mark.asyncio
    async def test_writes_full_entry_and_flat_stamp(self):
        service = _fake_service()

        await service.append_prompt_provenance(
            "job-1",
            prompt_id="storyboard_slot",
            prompt_version="v1",
            prompt_hash="a3f9c21e88b0",
            prompt_model="gemini-2.5-pro",
        )

        service.update_job.assert_awaited_once()
        args, kwargs = service.update_job.call_args
        assert args == ("job-1",)

        provenance_union = kwargs["promptProvenance"]
        stamps_union = kwargs["promptStamps"]
        assert isinstance(provenance_union, firestore.ArrayUnion)
        assert isinstance(stamps_union, firestore.ArrayUnion)
        assert provenance_union.values == [
            {
                "promptId": "storyboard_slot",
                "promptVersion": "v1",
                "promptHash": "a3f9c21e88b0",
                "promptModel": "gemini-2.5-pro",
            }
        ]
        assert stamps_union.values == ["storyboard_slot@v1"]

    @pytest.mark.asyncio
    async def test_each_call_appends_independently(self):
        # Multi-call stages (story_adaptation: 6 calls, storyboard: 3+) must
        # each get their own ArrayUnion append, not overwrite one another.
        service = _fake_service()

        await service.append_prompt_provenance(
            "job-1", prompt_id="a", prompt_version="v1", prompt_hash="h1", prompt_model="m1"
        )
        await service.append_prompt_provenance(
            "job-1", prompt_id="b", prompt_version="v2", prompt_hash="h2", prompt_model="m2"
        )

        assert service.update_job.await_count == 2
        first_call, second_call = service.update_job.call_args_list
        assert first_call.kwargs["promptProvenance"].values[0]["promptId"] == "a"
        assert second_call.kwargs["promptProvenance"].values[0]["promptId"] == "b"


class TestRecordPromptCall:
    @pytest.mark.asyncio
    async def test_uses_resolved_model_not_declared_model(self):
        """promptModel must reflect the resolved (possibly overridden) model,
        not PromptTemplate.model — the declared default that {STAGE}_LLM_MODEL
        env overrides silently bypass at runtime."""
        service = _fake_service()
        template = PromptTemplate(
            id="direction_analysis_story",
            version="v1",
            model="gemini-2.5-pro",  # declared default
            _render=lambda **_: "irrelevant",
        )
        overridden_model = "gemini-2.5-flash"  # e.g. DIRECTION_ANALYSIS_LLM_MODEL=gemini-2.5-flash

        await record_prompt_call(service, "job-1", template, overridden_model)

        kwargs = service.update_job.call_args.kwargs
        entry = kwargs["promptProvenance"].values[0]
        assert entry["promptModel"] == overridden_model
        assert entry["promptModel"] != template.model
        assert entry["promptHash"] == template.content_hash
