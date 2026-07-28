"""Tests for Gate 7 — PropDesigner style/identity judge (#674)."""

from types import SimpleNamespace

import anyio

from app.workers.handlers import prop_design_judge


def _job(**overrides):
    defaults = dict(
        id="job-1",
        prop_category="character",
        identity_anchors_used=["https://cdn/anchor.png"],
        image_url="https://cdn/generated.png",
        style_pass=True,
        style_drift=None,
        style_reason=None,
        # Drift-retry observability fields the judge surfaces for #674 check 3.
        style_score=0.91,
        style_retry_count=0,
        style_attempt=0,
        style_attempts=[],
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


# ---------------------------------------------------------------------------
# _identity_check
# ---------------------------------------------------------------------------


def test_identity_check_none_for_object_prop():
    job = _job(prop_category="object")
    result = anyio.run(prop_design_judge._identity_check, job)
    assert result is None


def test_identity_check_none_without_identity_anchor():
    job = _job(identity_anchors_used=[])
    result = anyio.run(prop_design_judge._identity_check, job)
    assert result is None


def test_identity_check_none_without_generated_image():
    job = _job(image_url=None)
    result = anyio.run(prop_design_judge._identity_check, job)
    assert result is None


def test_identity_check_none_without_api_key(monkeypatch):
    class FakeSettings:
        gemini_api_key = ""

    monkeypatch.setattr(prop_design_judge, "get_settings", lambda: FakeSettings())
    job = _job()
    result = anyio.run(prop_design_judge._identity_check, job)
    assert result is None


def test_identity_check_none_when_embedding_fails(monkeypatch):
    class FakeSettings:
        gemini_api_key = "key"

    monkeypatch.setattr(prop_design_judge, "get_settings", lambda: FakeSettings())

    async def fake_embed(url, api_key):
        return None

    monkeypatch.setattr(
        "app.services.character_embeddings.embed_character_image_from_url", fake_embed
    )
    job = _job()
    result = anyio.run(prop_design_judge._identity_check, job)
    assert result is None


def test_identity_check_scores_when_embeddings_available(monkeypatch):
    class FakeSettings:
        gemini_api_key = "key"

    monkeypatch.setattr(prop_design_judge, "get_settings", lambda: FakeSettings())

    async def fake_embed(url, api_key):
        return [1.0, 0.0, 0.0] if "generated" in url else [1.0, 0.0, 0.0]

    monkeypatch.setattr(
        "app.services.character_embeddings.embed_character_image_from_url", fake_embed
    )
    job = _job()
    result = anyio.run(prop_design_judge._identity_check, job)
    assert result is not None
    assert result["score"] == 1.0


# ---------------------------------------------------------------------------
# _judge_fn
# ---------------------------------------------------------------------------


def test_judge_fn_missing_job_returns_error(monkeypatch):
    class FakeService:
        async def get_job(self, job_id):
            return None

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )
    result = anyio.run(prop_design_judge._judge_fn, "missing-job")
    assert result["verdict"] == "error"


def test_judge_fn_passes_when_style_ok_and_no_identity_signal(monkeypatch):
    job = _job(prop_category="object")  # no identity check applicable

    class FakeService:
        async def get_job(self, job_id):
            return job

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )
    result = anyio.run(prop_design_judge._judge_fn, "job-1")
    assert result["verdict"] == "pass"
    assert result["model"] == "style_scorer+character_similarity"


def test_judge_fn_fails_on_style_drift(monkeypatch):
    job = _job(prop_category="object", style_pass=False, style_drift="flat shading vs painted")

    class FakeService:
        async def get_job(self, job_id):
            return job

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )
    result = anyio.run(prop_design_judge._judge_fn, "job-1")
    assert result["verdict"] == "fail"
    assert "flat shading vs painted" in result["reason"]


def test_judge_fn_fails_on_identity_mismatch(monkeypatch):
    job = _job()

    class FakeService:
        async def get_job(self, job_id):
            return job

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )

    async def fake_identity_check(_job):
        return {"score": 0.2, "breakdown": {"face": {"weight": 100.0, "score": 0.2}}}

    monkeypatch.setattr(prop_design_judge, "_identity_check", fake_identity_check)

    result = anyio.run(prop_design_judge._judge_fn, "job-1")
    assert result["verdict"] == "fail"
    assert "identity mismatch" in result["reason"]
    # Calibration needs the raw score + threshold, not just the boolean outcome.
    assert result["details"]["identity_score"] == 0.2
    assert result["details"]["identity_threshold"] == prop_design_judge.IDENTITY_MATCH_THRESHOLD


def test_judge_fn_details_report_drift_retry_firing(monkeypatch):
    """#674 check 3: the verdict carries evidence the drift-retry actually ran."""
    job = _job(
        prop_category="object",
        style_retry_count=2,
        style_attempt=2,
        style_score=0.74,
        style_attempts=[{"attempt": 1, "score": 0.41}, {"attempt": 2, "score": 0.74}],
    )

    class FakeService:
        async def get_job(self, job_id):
            return job

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )
    details = anyio.run(prop_design_judge._judge_fn, "job-1")["details"]
    assert details["style_retry_fired"] is True
    assert details["style_retry_count"] == 2
    assert len(details["style_attempts"]) == 2
    assert details["style_score"] == 0.74


def test_judge_fn_details_report_no_retry(monkeypatch):
    job = _job(prop_category="object")

    class FakeService:
        async def get_job(self, job_id):
            return job

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeService()
    )
    details = anyio.run(prop_design_judge._judge_fn, "job-1")["details"]
    assert details["style_retry_fired"] is False
    assert details["identity_score"] is None


# ---------------------------------------------------------------------------
# run_gate7_judge — respects the B1 harness enable/sample contract
# ---------------------------------------------------------------------------


def test_run_gate7_judge_noop_when_disabled(monkeypatch):
    called = {"judge_fn": False}

    class FakeSettings:
        judge_gate7_enabled = False
        judge_gate7_sample_rate = 1.0

    monkeypatch.setattr(prop_design_judge, "get_settings", lambda: FakeSettings())

    async def fake_judge_fn(job_id):
        called["judge_fn"] = True
        return {"verdict": "pass", "reason": "ok", "model": "m"}

    monkeypatch.setattr(prop_design_judge, "_judge_fn", fake_judge_fn)

    anyio.run(prop_design_judge.run_gate7_judge, "job-1")
    assert called["judge_fn"] is False
