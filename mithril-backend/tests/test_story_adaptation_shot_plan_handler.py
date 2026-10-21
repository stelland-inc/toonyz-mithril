"""#969 child 4: `_generate_direction` picks the template + schema by STORY_ADAPTATION_SHOT_PLAN_ENABLED,
and the flag reaches the storyboard hint and the eval re-derivation."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.shot_spec import build_shot_spec
from app.models.job import JobDocument, JobStatus, JobType
from app.prompts.story_adaptation import (
    ACTIVE_STORY_ADAPTATION_DIRECTION_PROMPT,
    ACTIVE_STORY_ADAPTATION_DIRECTION_SHOT_PLAN_PROMPT,
    DIRECTION_PASS_SCHEMA,
    DIRECTION_SHOT_PLAN_SCHEMA,
    _build_direction_prompt,
    _build_direction_shot_plan_prompt,
)
from app.prompts.storyboard_clip_spec import build_clip_spec_block
from app.workers.handlers import story_adaptation_generation as handler


def _job() -> JobDocument:
    now = datetime.now(UTC)
    return JobDocument(
        id="job-0", type=JobType.STORY_ADAPTATION, project_id="p1", scene_index=0, clip_index=0,
        provider_id="gemini", prompt="", aspect_ratio="", api_key_hash="hash",
        status=JobStatus.GENERATING, created_at=now, updated_at=now, user_id="u1",
    )


def _scenes() -> list[dict]:
    return [{
        "sceneTitle": "Rooftop", "directionType": "emotional",
        "clips": [{"clipIndex": 0, "action": "She steps to the edge", "emotionalBeat": "dread",
                   "shotType": "medium", "cameraMovement": "static", "transitionOut": "cut"}],
    }]


RESPONSE = {"scenes": [{"scene_index": 0, "clips": [
    {"clip_index": 0, "shot_size": "wide", "camera_movement": "tracking", "transition_out": "fade"}]}]}


class _Provider:
    def __init__(self):
        self.calls: list[dict] = []

    async def generate_structured(self, model, prompt, schema, **kwargs):
        self.calls.append({"prompt": prompt, "schema": schema, "meta": kwargs["meta"]})
        return RESPONSE, None


async def _run(plan_enabled: bool):
    provider, scenes, record = _Provider(), _scenes(), AsyncMock()
    credits = MagicMock()
    credits.record_credit = AsyncMock()
    with (
        patch.object(handler.settings, "story_adaptation_shot_plan_enabled", plan_enabled),
        patch.object(handler, "get_llm_provider", return_value=provider),
        patch.object(handler, "resolve_stage_llm", return_value=("gemini", "gemini-2.5-flash")),
        patch.object(handler, "get_credits_service", return_value=credits),
        patch.object(handler, "get_text_cost_from_usage", return_value=0.0),
        patch.object(handler, "record_prompt_call", new=record),
        patch.object(handler, "get_job_queue_service", return_value=MagicMock()),
    ):
        await handler._generate_direction("job-0", _job(), "key", scenes)
    return provider.calls, scenes, record


class TestGenerateDirectionGate:
    @pytest.mark.asyncio
    async def test_gate_off_is_the_v1_prompt_schema_and_merge(self):
        calls, scenes, record = await _run(False)
        (call,) = calls
        assert call["prompt"] == _build_direction_prompt(_scenes())
        assert call["schema"] is DIRECTION_PASS_SCHEMA
        assert call["meta"]["prompt_version"] == ACTIVE_STORY_ADAPTATION_DIRECTION_PROMPT.version
        assert record.await_args.args[2] is ACTIVE_STORY_ADAPTATION_DIRECTION_PROMPT
        clip = scenes[0]["clips"][0]
        assert clip["transitionOut"] == "fade"
        assert clip["shotType"] == "medium" and clip["cameraMovement"] == "static"
        assert "shotPlanSource" not in clip

    @pytest.mark.asyncio
    async def test_gate_on_uses_the_sibling_template_and_merges_the_plan(self):
        calls, scenes, record = await _run(True)
        (call,) = calls
        assert call["prompt"] == _build_direction_shot_plan_prompt(_scenes())
        assert call["schema"] is DIRECTION_SHOT_PLAN_SCHEMA
        assert call["meta"]["stage"] == "story_adaptation_direction"
        assert call["meta"]["prompt_version"] == ACTIVE_STORY_ADAPTATION_DIRECTION_SHOT_PLAN_PROMPT.version
        assert record.await_args.args[2] is ACTIVE_STORY_ADAPTATION_DIRECTION_SHOT_PLAN_PROMPT
        clip = scenes[0]["clips"][0]
        assert (clip["shotType"], clip["cameraMovement"], clip["shotPlanSource"]) == (
            "wide", "tracking", "pass_b")


def _planned_scene():
    return {
        "directionArchetype": "atmosphere", "movement": "pan",
        "clips": [{"action": "x", "estimatedDurationSeconds": 10, "shotType": "close_up",
                   "cameraMovement": "dolly", "shotPlanSource": "pass_b"}],
    }


class TestFlagReachesTheStoryboardAndEval:
    def test_clip_spec_block_follows_the_plan_only_when_asked(self):
        off = build_clip_spec_block([_planned_scene()])
        on = build_clip_spec_block([_planned_scene()], honor_shot_plan=True)
        assert "Shot: extreme_wide / dolly" in off
        assert "Shot: close_up / dolly" in on

    def test_clip_spec_block_default_is_unchanged_for_unplanned_scenes(self):
        scene = {"directionArchetype": "atmosphere",
                 "clips": [{"action": "x", "estimatedDurationSeconds": 10, "shotType": "medium",
                            "cameraMovement": "static"}]}
        assert build_clip_spec_block([scene]) == build_clip_spec_block([scene], honor_shot_plan=False)

    def test_shot_spec_rederives_with_the_same_flag(self):
        scene = _planned_scene()
        clip = scene["clips"][0]
        off = build_shot_spec({}, adapted_clip=clip, scene=scene)
        on = build_shot_spec({}, adapted_clip=clip, scene=scene, honor_plan=True)
        assert (off.shot_type, off.camera_movement) == ("extreme_wide", "dolly")
        assert (on.shot_type, on.camera_movement) == ("close_up", "dolly")
