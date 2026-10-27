"""#977 FR9: each job that renders an in-scope template records whether the common rules
were on, in the meta it already writes next to `prompt_version`.

Extended per stage as the storyboard and direction-analysis wiring lands.
"""

import inspect
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.job import JobDocument, JobStatus, JobType
from app.workers.handlers import story_adaptation_generation as handler


def _job() -> JobDocument:
    now = datetime.now(UTC)
    return JobDocument(
        id="job-0", type=JobType.STORY_ADAPTATION, project_id="p1", scene_index=0, clip_index=0,
        provider_id="gemini", prompt="", aspect_ratio="", api_key_hash="hash",
        status=JobStatus.GENERATING, created_at=now, updated_at=now, user_id="u1",
    )


def _scenes() -> list[dict]:
    return [{"sceneTitle": "Rooftop", "narrativeBeat": "dread",
             "clips": [{"clipIndex": 0, "action": "She steps to the edge", "emotionalBeat": "dread"}]}]


class _Provider:
    def __init__(self):
        self.calls: list[dict] = []

    async def generate_structured(self, model, prompt, schema, **kwargs):
        self.calls.append({"prompt": prompt, "meta": kwargs["meta"]})
        return {"scenes": []}, None


async def _run(coro_factory):
    provider = _Provider()
    credits = MagicMock()
    credits.record_credit = AsyncMock()
    with (
        patch.object(handler, "get_llm_provider", return_value=provider),
        patch.object(handler, "resolve_stage_llm", return_value=("gemini", "gemini-2.5-flash")),
        patch.object(handler, "get_credits_service", return_value=credits),
        patch.object(handler, "get_text_cost_from_usage", return_value=0.0),
        patch.object(handler, "record_prompt_call", new=AsyncMock()),
        patch.object(handler, "get_job_queue_service", return_value=MagicMock()),
    ):
        await coro_factory()
    return provider.calls


@pytest.mark.asyncio
@pytest.mark.parametrize("flag", [False, True])
async def test_reasoning_meta_and_prompt_follow_the_flag(flag):
    calls = await _run(lambda: handler._generate_scene_reasoning(
        "job-0", _job(), "key", _scenes(), None, flag))
    (call,) = calls
    assert call["meta"]["common_rules"] is flag
    assert ("[공통 필수 규칙" in call["prompt"]) is flag


@pytest.mark.asyncio
@pytest.mark.parametrize("flag", [False, True])
async def test_action_script_meta_and_prompt_follow_the_flag(flag):
    calls = await _run(lambda: handler._generate_action_script(
        "job-0", _job(), "key", _scenes(), {}, None, flag))
    (call,) = calls
    assert call["meta"]["common_rules"] is flag
    assert ("[공통 필수 규칙" in call["prompt"]) is flag


@pytest.mark.asyncio
async def test_action_script_and_direction_forwards_the_flag():
    action = AsyncMock()
    with (
        patch.object(handler, "_generate_action_script", action),
        patch.object(handler, "_generate_direction", AsyncMock()),
    ):
        await handler._generate_action_script_and_direction(
            "job-0", _job(), "key", _scenes(), {}, None, True)
    assert action.await_args.args[-1] is True


def test_gate_defaults_off():
    from app.config import Settings
    assert Settings.model_fields["common_prompt_rules_enabled"].default is False


def test_main_phase_reads_the_gate_once_and_records_it():
    """The main-phase meta and builder call share one read at job start."""
    src = inspect.getsource(handler.process_story_adaptation)
    assert src.count("settings.common_prompt_rules_enabled") == 1
    assert "common_rules=common_rules" in src
    assert '"common_rules": common_rules' in src


def test_enrichment_phase_reads_the_gate_once_and_passes_it_on():
    src = inspect.getsource(handler.process_story_adaptation_enrichment)
    assert src.count("settings.common_prompt_rules_enabled") == 1
    assert "degeneration_records, common_rules" in src


# ---------------------------------------------------------------------------
# Storyboard (Stage 5): every render site passes the gate and records it in meta.
# ---------------------------------------------------------------------------

from app.workers.handlers import storyboard_generation as storyboard_handler  # noqa: E402

STORYBOARD_SITES = [
    ("_generate_template_storyboard_with_gemini", 1, '"stage": "storyboard_slot"'),
    ("_derive_clip_variants", 1, '"stage": "storyboard_derive"'),
    ("_generate_storyboard_with_gemini", 1, '"stage": "storyboard_free_form"'),
]


@pytest.mark.parametrize("name,reads,stage", STORYBOARD_SITES)
def test_storyboard_site_reads_the_gate_once_and_records_it(name, reads, stage):
    src = inspect.getsource(getattr(storyboard_handler, name))
    assert src.count("settings.common_prompt_rules_enabled") == reads
    assert "common_rules=common_rules" in src
    assert stage in src
    assert "common_rules\": common_rules" in src


def test_storyboard_trailer_passes_the_gate_at_both_render_sites():
    src = inspect.getsource(storyboard_handler._generate_trailer_storyboard_with_gemini)
    assert src.count("settings.common_prompt_rules_enabled") == 1
    assert src.count("common_rules=common_rules") == 2  # single call and batched
    assert src.count("common_rules\": common_rules") == 2


# ---------------------------------------------------------------------------
# Direction Analysis (Stages 9 and 10): one read per job feeds both passes and every retry.
# ---------------------------------------------------------------------------

from app.workers.handlers import direction_analysis_generation as da_handler  # noqa: E402


def _da_source() -> str:
    return inspect.getsource(da_handler)


def test_da_reads_the_gate_once_per_job():
    src = _da_source()
    assert src.count("settings.common_prompt_rules_enabled") == 1
    # The read sits before the retry loop, so a mid-job flip cannot mix texts.
    assert src.index("settings.common_prompt_rules_enabled") < src.index("for attempt in range(max_retries)")


def test_da_passes_the_gate_to_both_builders():
    src = _da_source()
    assert "clips, adapted_scenes_by_index or None, clip_narrative_lookup, common_rules=common_rules" in src
    video_call = src.split("video_prompt = _build_video_prompt_input(")[1].split("batch_results")[0]
    assert "common_rules=common_rules" in video_call


@pytest.mark.parametrize("stage", ["direction_analysis_story", "direction_analysis_video"])
def test_da_records_the_gate_in_each_llm_meta(stage):
    src = _da_source()
    line = next(l for l in src.splitlines() if f'"stage": "{stage}"' in l)
    assert '"common_rules": common_rules' in line
