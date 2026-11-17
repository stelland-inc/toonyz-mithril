"""Tests for Gate 3 — CharacterLabeling role-classification judge (#675)."""

from types import SimpleNamespace

import anyio

from app.workers.handlers import character_labeling_judge


def _job(**overrides):
    defaults = dict(
        id="job-1",
        extracted_characters=[
            {"name": "Mira", "role": "protagonist", "is_protagonist": True, "background_story": "leads the rebellion"},
        ],
        character_labeling_text="Mira leads the rebellion against the empire.",
        character_labeling_text_s3_key=None,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _patch_job(monkeypatch, job):
    class FakeService:
        async def get_job(self, job_id):
            return job

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )


# ---------------------------------------------------------------------------
# _judge_fn
# ---------------------------------------------------------------------------


def test_judge_fn_missing_job_returns_error(monkeypatch):
    _patch_job(monkeypatch, None)
    result = anyio.run(character_labeling_judge._judge_fn, "missing-job")
    assert result["verdict"] == "error"


def test_judge_fn_no_characters_passes_without_llm_call(monkeypatch):
    job = _job(extracted_characters=[])
    _patch_job(monkeypatch, job)
    result = anyio.run(character_labeling_judge._judge_fn, "job-1")
    assert result["verdict"] == "pass"
    assert result["model"] is None


def test_judge_fn_no_api_key_returns_error(monkeypatch):
    job = _job()
    _patch_job(monkeypatch, job)

    class FakeSettings:
        gemini_api_key = ""

    monkeypatch.setattr(character_labeling_judge, "get_settings", lambda: FakeSettings())
    result = anyio.run(character_labeling_judge._judge_fn, "job-1")
    assert result["verdict"] == "error"
    assert "api key" in result["reason"]


def test_judge_fn_no_episode_text_passes_without_llm_call(monkeypatch):
    job = _job(character_labeling_text="", character_labeling_text_s3_key=None)
    _patch_job(monkeypatch, job)

    class FakeSettings:
        gemini_api_key = "key"

    monkeypatch.setattr(character_labeling_judge, "get_settings", lambda: FakeSettings())
    result = anyio.run(character_labeling_judge._judge_fn, "job-1")
    assert result["verdict"] == "pass"
    assert result["model"] is None


def test_judge_fn_calls_llm_and_returns_pass(monkeypatch):
    job = _job()
    _patch_job(monkeypatch, job)

    class FakeSettings:
        gemini_api_key = "key"

    monkeypatch.setattr(character_labeling_judge, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(
        "app.workers.handlers.character_labeling._load_episode_text",
        lambda job: _async_return(job.character_labeling_text),
    )

    async def fake_call_gemini(client, prompt, schema, **kwargs):
        return {"verdict": "pass", "reason": "roles reflect plot effect", "misclassified": []}, None

    monkeypatch.setattr("app.services.gemini.call_gemini", fake_call_gemini)

    class FakeClient:
        def __init__(self, api_key):
            pass

    monkeypatch.setattr("google.genai.Client", FakeClient)

    result = anyio.run(character_labeling_judge._judge_fn, "job-1")
    assert result["verdict"] == "pass"
    assert result["reason"] == "roles reflect plot effect"
    assert result["model"] == "gemini-3.8-flash"


def test_judge_fn_calls_llm_and_returns_fail_with_misclassified_names(monkeypatch):
    job = _job()
    _patch_job(monkeypatch, job)

    class FakeSettings:
        gemini_api_key = "key"

    monkeypatch.setattr(character_labeling_judge, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(
        "app.workers.handlers.character_labeling._load_episode_text",
        lambda job: _async_return(job.character_labeling_text),
    )

    async def fake_call_gemini(client, prompt, schema, **kwargs):
        return {
            "verdict": "fail",
            "reason": "frequency used instead of plot effect",
            "misclassified": [
                {
                    "name": "Mira",
                    "assigned_role": "protagonist",
                    "suggested_role": "supporting",
                    "reason": "appears often but does not drive the plot",
                }
            ],
        }, None

    monkeypatch.setattr("app.services.gemini.call_gemini", fake_call_gemini)

    class FakeClient:
        def __init__(self, api_key):
            pass

    monkeypatch.setattr("google.genai.Client", FakeClient)

    result = anyio.run(character_labeling_judge._judge_fn, "job-1")
    assert result["verdict"] == "fail"
    assert "Mira" in result["reason"]


async def _async_return(value):
    return value


# ---------------------------------------------------------------------------
# run_gate3_judge — respects the B1 harness enable/sample contract
# ---------------------------------------------------------------------------


def test_run_gate3_judge_noop_when_disabled(monkeypatch):
    called = {"judge_fn": False}

    class FakeSettings:
        judge_gate3_enabled = False
        judge_gate3_sample_rate = 1.0

    monkeypatch.setattr(character_labeling_judge, "get_settings", lambda: FakeSettings())

    async def fake_judge_fn(job_id):
        called["judge_fn"] = True
        return {"verdict": "pass", "reason": "ok", "model": "m"}

    monkeypatch.setattr(character_labeling_judge, "_judge_fn", fake_judge_fn)

    anyio.run(character_labeling_judge.run_gate3_judge, "job-1")
    assert called["judge_fn"] is False
