"""Story Adaptation — Pass A (action script) and Pass B (direction) run concurrently.

The two post-hoc passes are independent, so the handler gathers them. These tests pin
that: both LLM calls are in flight at once, the result matches running them in order
(A first), and one failing pass does not stop the other.
"""

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.job import JobDocument, JobStatus, JobType
from app.workers.handlers import story_adaptation_generation as handler

ACTION_STAGE = "story_adaptation_action_script"
DIRECTION_STAGE = "story_adaptation_direction"


def _job() -> JobDocument:
    now = datetime.now(UTC)
    return JobDocument(
        id="job-0",
        type=JobType.STORY_ADAPTATION,
        project_id="p1",
        scene_index=0,
        clip_index=0,
        provider_id="gemini",
        prompt="",
        aspect_ratio="",
        api_key_hash="hash",
        status=JobStatus.GENERATING,
        created_at=now,
        updated_at=now,
        user_id="u1",
    )


def _scenes() -> list[dict]:
    return [{
        "sceneTitle": "Rooftop",
        "clips": [
            {"clipIndex": 0, "action": "She steps to the edge", "emotionalBeat": "dread",
             "transitionOut": "cut"},
        ],
    }]


ACTION_RESPONSE = {
    "scenes": [{"scene_index": 0, "action_script": ["She steps to the edge."],
                "clips": [{"clip_index": 0, "clip_narrative": "She hesitates."}]}],
    "episode_goal": "Survive the night",
    "emotion_curve": "dread to resolve",
}
DIRECTION_RESPONSE = {
    "scenes": [{"scene_index": 0, "clips": [{"clip_index": 0, "transition_out": "smash_cut"}]}],
}


class _FakeProvider:
    """Answers per stage; optionally holds every call until both stages are in flight."""

    def __init__(self, *, require_overlap: bool, fail_stage: str | None = None):
        self.prompts: dict[str, str] = {}
        self._both_started = asyncio.Event()
        self._require_overlap = require_overlap
        self._fail_stage = fail_stage

    async def generate_structured(self, model, prompt, schema, **kwargs):
        stage = kwargs["meta"]["stage"]
        self.prompts[stage] = prompt
        if len(self.prompts) == 2:
            self._both_started.set()
        if self._require_overlap:
            # Deadlocks (then times out) if the passes run one after the other.
            await asyncio.wait_for(self._both_started.wait(), timeout=2)
        if stage == self._fail_stage:
            raise RuntimeError("provider exploded")
        response = ACTION_RESPONSE if stage == ACTION_STAGE else DIRECTION_RESPONSE
        return response, None


def _patches(provider: _FakeProvider):
    credits = MagicMock()
    credits.record_credit = AsyncMock()
    return (
        patch.object(handler, "get_llm_provider", return_value=provider),
        patch.object(handler, "resolve_stage_llm", return_value=("gemini", "gemini-2.5-flash")),
        patch.object(handler, "get_credits_service", return_value=credits),
        patch.object(handler, "get_text_cost_from_usage", return_value=0.0),
        patch.object(handler, "record_prompt_call", new=AsyncMock()),
        patch.object(handler, "get_job_queue_service", return_value=MagicMock()),
    )


async def _run(provider: _FakeProvider) -> tuple[list[dict], dict]:
    scenes, result = _scenes(), {}
    p1, p2, p3, p4, p5, p6 = _patches(provider)
    with p1, p2, p3, p4, p5, p6:
        await handler._generate_action_script_and_direction("job-0", _job(), "key", scenes, result)
    return scenes, result


class TestActionScriptAndDirectionRunConcurrently:
    @pytest.mark.asyncio
    async def test_both_llm_calls_are_in_flight_at_once(self):
        provider = _FakeProvider(require_overlap=True)
        scenes, result = await _run(provider)

        # A timeout inside either call would have been swallowed by fail-open and left
        # its fields unset, so applied output from both proves they overlapped.
        assert scenes[0]["actionScript"] == ["She steps to the edge."]
        assert scenes[0]["clips"][0]["transitionOut"] == "smash_cut"

    @pytest.mark.asyncio
    async def test_result_matches_running_action_script_first(self):
        provider = _FakeProvider(require_overlap=True)
        scenes, result = await _run(provider)

        # Action script still sees the main call's transitionOut, not direction's.
        assert "transition_out: cut" in provider.prompts[ACTION_STAGE]
        assert "transition_out: smash_cut" not in provider.prompts[ACTION_STAGE]
        assert scenes[0]["clips"][0]["clipNarrative"] == "She hesitates."
        assert result == {"episodeGoal": "Survive the night", "emotionCurve": "dread to resolve"}

    @pytest.mark.asyncio
    async def test_failed_direction_keeps_action_script(self):
        provider = _FakeProvider(require_overlap=False, fail_stage=DIRECTION_STAGE)
        scenes, _ = await _run(provider)

        assert scenes[0]["actionScript"] == ["She steps to the edge."]
        assert scenes[0]["clips"][0]["transitionOut"] == "cut"

    @pytest.mark.asyncio
    async def test_failed_action_script_keeps_direction(self):
        provider = _FakeProvider(require_overlap=False, fail_stage=ACTION_STAGE)
        scenes, result = await _run(provider)

        assert "actionScript" not in scenes[0]
        assert result == {}
        assert scenes[0]["clips"][0]["transitionOut"] == "smash_cut"
