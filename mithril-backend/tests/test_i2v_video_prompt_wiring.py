"""Tests for #648 fail-open wiring of the Pass-2 videoPrompt regen into the handler."""

import types
from datetime import datetime, timezone

import pytest

from app.models.job import JobDocument, JobType
from app.workers.handlers.i2v_storyboard_generation import _generate_i2v_video_prompts


def _fake_job(camera_compositions=None) -> JobDocument:
    now = datetime.now(timezone.utc)
    return JobDocument(
        id="job-1",
        type=JobType.I2V_STORYBOARD,
        project_id="proj-1",
        scene_index=0,
        clip_index=0,
        provider_id="gemini",
        prompt="",
        aspect_ratio="9:16",
        user_id="user-1",
        created_at=now,
        updated_at=now,
        camera_compositions=camera_compositions or [],
    )


def _fake_result():
    return {
        "scenes": [
            {
                "clips": [
                    {
                        "story": "BOB slaps ALICE.",
                        "dialogue": "",
                        "sfx": "짝!",
                        "clipNarrative": "ALICE reels back after the slap, stunned.",
                        "backgroundId": "1-1",
                        "videoPrompt": "monolith generic still videoPrompt",
                    },
                ]
            },
        ]
    }


class _FakeUsage:
    prompt_token_count = 10
    candidates_token_count = 10


class _FakeProvider:
    def __init__(self, raw_data=None, raise_error=False):
        self._raw_data = raw_data
        self._raise_error = raise_error

    async def generate_structured(self, *args, **kwargs):
        if self._raise_error:
            raise RuntimeError("boom")
        return self._raw_data, _FakeUsage()


class _FakeCreditsService:
    def __init__(self):
        self.recorded = []

    async def record_credit(self, **kwargs):
        self.recorded.append(kwargs)


def _patch_credits(monkeypatch, fake_credits):
    fake_credits_module = types.SimpleNamespace(
        get_credits_service=lambda: fake_credits,
        get_text_cost_from_usage=lambda model, usage: 0.001,
    )
    monkeypatch.setitem(__import__("sys").modules, "app.services.credits", fake_credits_module)


@pytest.mark.asyncio
async def test_success_overwrites_video_prompt_and_records_credit(monkeypatch):
    job = _fake_job()
    result = _fake_result()
    raw_data = {
        "scenes": [
            {
                "scene_index": 0,
                "clips": [
                    {
                        "clip_index": 0,
                        "video_prompt": (
                            "Preserve composition and identity. She reels back, stunned, "
                            "camera fixed, locked-off. Soft light. Avoid jitter."
                        ),
                    }
                ],
            }
        ]
    }
    fake_credits = _FakeCreditsService()

    import app.workers.handlers.i2v_storyboard_generation as mod
    monkeypatch.setattr(mod, "get_llm_provider", lambda provider: _FakeProvider(raw_data=raw_data))
    _patch_credits(monkeypatch, fake_credits)

    await _generate_i2v_video_prompts(job, "fake-api-key", result)

    prompt = result["scenes"][0]["clips"][0]["videoPrompt"]
    assert "reels back" in prompt
    assert "monolith generic still videoPrompt" not in prompt
    assert len(fake_credits.recorded) == 1


@pytest.mark.asyncio
async def test_forced_failure_is_fail_open_keeps_monolith_prompt(monkeypatch):
    job = _fake_job()
    result = _fake_result()

    import app.workers.handlers.i2v_storyboard_generation as mod
    monkeypatch.setattr(mod, "get_llm_provider", lambda provider: _FakeProvider(raise_error=True))

    await _generate_i2v_video_prompts(job, "fake-api-key", result)

    assert result["scenes"][0]["clips"][0]["videoPrompt"] == "monolith generic still videoPrompt"


@pytest.mark.asyncio
async def test_skips_when_no_clip_narrative_present():
    job = _fake_job()
    result = _fake_result()
    result["scenes"][0]["clips"][0]["clipNarrative"] = ""

    # No provider mocked — would raise AttributeError on get_llm_provider(None) if
    # reached, proving the early-return guard fired.
    await _generate_i2v_video_prompts(job, "fake-api-key", result)

    assert result["scenes"][0]["clips"][0]["videoPrompt"] == "monolith generic still videoPrompt"


@pytest.mark.asyncio
async def test_camera_composition_keeps_final_say_over_regen(monkeypatch):
    job = _fake_job(camera_compositions=[{"shotSize": "CU", "impliedMovement": "push-in"}])
    result = _fake_result()
    raw_data = {
        "scenes": [
            {
                "scene_index": 0,
                "clips": [
                    {
                        "clip_index": 0,
                        "video_prompt": "She reels back, camera tracking shot, stunned.",
                    }
                ],
            }
        ]
    }
    fake_credits = _FakeCreditsService()

    import app.workers.handlers.i2v_storyboard_generation as mod
    monkeypatch.setattr(mod, "get_llm_provider", lambda provider: _FakeProvider(raw_data=raw_data))
    _patch_credits(monkeypatch, fake_credits)

    await _generate_i2v_video_prompts(job, "fake-api-key", result)

    prompt = result["scenes"][0]["clips"][0]["videoPrompt"]
    assert "camera tracking shot" not in prompt
    assert "close-up" in prompt and "camera slow push-in" in prompt
