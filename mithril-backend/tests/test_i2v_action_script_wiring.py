"""Tests for #647 fail-open wiring of the I2V action-script pass into the handler."""

import types
from datetime import datetime, timezone

import pytest

from app.models.job import JobDocument, JobStatus, JobType
from app.workers.handlers.i2v_storyboard_generation import _generate_i2v_action_script


def _fake_job() -> JobDocument:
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
    )


def _fake_scenes():
    return [
        {"clips": [{"story": "ALICE walks in.", "dialogue": "", "sfx": ""}]},
    ]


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


@pytest.mark.asyncio
async def test_success_applies_action_script_and_records_credit(monkeypatch):
    job = _fake_job()
    scenes = _fake_scenes()
    raw_data = {
        "scenes": [
            {
                "scene_index": 0,
                "action_script": "ALICE walks in, scanning the room.",
                "clips": [{"clip_index": 0, "clip_narrative": "ALICE walks in, scanning the room."}],
            }
        ]
    }
    fake_credits = _FakeCreditsService()

    import app.workers.handlers.i2v_storyboard_generation as mod
    monkeypatch.setattr(mod, "get_llm_provider", lambda provider: _FakeProvider(raw_data=raw_data))

    fake_credits_module = types.SimpleNamespace(
        get_credits_service=lambda: fake_credits,
        get_text_cost_from_usage=lambda model, usage: 0.001,
    )
    monkeypatch.setitem(__import__("sys").modules, "app.services.credits", fake_credits_module)

    await _generate_i2v_action_script(job, "fake-api-key", scenes)

    assert scenes[0]["actionScript"] == "ALICE walks in, scanning the room."
    assert scenes[0]["clips"][0]["clipNarrative"] == "ALICE walks in, scanning the room."
    assert len(fake_credits.recorded) == 1
    assert fake_credits.recorded[0]["job_id"] == "job-1"


@pytest.mark.asyncio
async def test_forced_failure_is_fail_open(monkeypatch):
    job = _fake_job()
    scenes = _fake_scenes()

    import app.workers.handlers.i2v_storyboard_generation as mod
    monkeypatch.setattr(mod, "get_llm_provider", lambda provider: _FakeProvider(raise_error=True))

    await _generate_i2v_action_script(job, "fake-api-key", scenes)

    assert "actionScript" not in scenes[0]
    assert "clipNarrative" not in scenes[0]["clips"][0]


@pytest.mark.asyncio
async def test_skips_when_no_clips():
    job = _fake_job()
    scenes = [{"clips": []}]

    # No provider mocked — would raise AttributeError on get_llm_provider(None) if
    # reached, proving the early-return guard fired.
    await _generate_i2v_action_script(job, "fake-api-key", scenes)

    assert scenes == [{"clips": []}]
