"""Tests for Gate 10 — WebnovelTrailer frame-sample camera judge (#676)."""

from types import SimpleNamespace

import anyio

from app.workers.handlers import webnovel_trailer_judge as wtj


def _job(**overrides):
    defaults = dict(
        id="job-1",
        video_url="https://cdn/clip.mp4",
        prompt="push in slowly on the character's face",
        duration=8,
        error_code=None,
        error_message=None,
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
# _detect_instructed_technique
# ---------------------------------------------------------------------------


def test_detect_push_in():
    assert wtj._detect_instructed_technique("Camera: push in on her eyes") == "push_in"


def test_detect_pull_out():
    assert wtj._detect_instructed_technique("slow pull out revealing the room") == "pull_out"


def test_detect_tracking():
    assert wtj._detect_instructed_technique("tracking shot following the runner") == "tracking"


def test_detect_fixed():
    assert wtj._detect_instructed_technique("fixed shot, locked off") == "fixed"


def test_detect_none():
    assert wtj._detect_instructed_technique("a quiet room, no camera notes") is None


def test_detect_none_on_empty():
    assert wtj._detect_instructed_technique("") is None


# ---------------------------------------------------------------------------
# _deterministic_checks
# ---------------------------------------------------------------------------


def test_deterministic_checks_pass_within_tolerance():
    job = _job(duration=8)
    ok, problems = wtj._deterministic_checks(job, actual_duration=8.4)
    assert ok is True
    assert problems == []


def test_deterministic_checks_fail_on_duration_drift():
    job = _job(duration=8)
    ok, problems = wtj._deterministic_checks(job, actual_duration=12.0)
    assert ok is False
    assert any("drifts" in p for p in problems)


def test_deterministic_checks_fail_on_provider_error():
    job = _job(error_code="provider_error")
    ok, problems = wtj._deterministic_checks(job, actual_duration=8.0)
    assert ok is False
    assert any("provider error" in p for p in problems)


# ---------------------------------------------------------------------------
# _judge_fn
# ---------------------------------------------------------------------------


def test_judge_fn_missing_job_returns_error(monkeypatch):
    _patch_job(monkeypatch, None)
    result = anyio.run(wtj._judge_fn, "missing-job")
    assert result["verdict"] == "error"


def test_judge_fn_missing_video_url_returns_error(monkeypatch):
    job = _job(video_url=None)
    _patch_job(monkeypatch, job)
    result = anyio.run(wtj._judge_fn, "job-1")
    assert result["verdict"] == "error"


def test_judge_fn_probe_failure_returns_error(monkeypatch):
    job = _job()
    _patch_job(monkeypatch, job)

    async def fake_download(url, path):
        return None

    monkeypatch.setattr(wtj, "_download_video", fake_download)

    def fake_probe(path):
        raise RuntimeError("ffprobe crashed")

    monkeypatch.setattr(wtj, "_run_ffprobe_duration", fake_probe)

    result = anyio.run(wtj._judge_fn, "job-1")
    assert result["verdict"] == "error"
    assert "video probe failed" in result["reason"]


def test_judge_fn_not_applicable_when_no_technique(monkeypatch):
    """No camera keyword in the prompt = the camera judge never ran.

    That must not be reported as a clean pass, or calibration reads unjudged clips
    as agreement.
    """
    job = _job(prompt="a quiet still moment", duration=8)
    _patch_job(monkeypatch, job)

    class FakeSettings:
        gemini_api_key = "key"

    monkeypatch.setattr(wtj, "get_settings", lambda: FakeSettings())

    async def fake_download(url, path):
        return None

    monkeypatch.setattr(wtj, "_download_video", fake_download)
    monkeypatch.setattr(wtj, "_run_ffprobe_duration", lambda path: 8.1)

    result = anyio.run(wtj._judge_fn, "job-1")
    assert result["verdict"] == "not_applicable"
    assert "no camera technique named" in result["reason"]
    assert result["details"]["camera_checked"] is False
    assert result["details"]["instructed_technique"] is None


def test_judge_fn_fails_on_deterministic_duration_drift(monkeypatch):
    job = _job(prompt="a quiet still moment", duration=8)
    _patch_job(monkeypatch, job)

    class FakeSettings:
        gemini_api_key = "key"

    monkeypatch.setattr(wtj, "get_settings", lambda: FakeSettings())

    async def fake_download(url, path):
        return None

    monkeypatch.setattr(wtj, "_download_video", fake_download)
    monkeypatch.setattr(wtj, "_run_ffprobe_duration", lambda path: 15.0)

    result = anyio.run(wtj._judge_fn, "job-1")
    assert result["verdict"] == "fail"
    assert "drifts" in result["reason"]


def test_judge_fn_fails_when_camera_motion_not_observed(monkeypatch):
    job = _job(prompt="push in on her face", duration=8)
    _patch_job(monkeypatch, job)

    class FakeSettings:
        gemini_api_key = "key"

    monkeypatch.setattr(wtj, "get_settings", lambda: FakeSettings())

    async def fake_download(url, path):
        return None

    monkeypatch.setattr(wtj, "_download_video", fake_download)
    monkeypatch.setattr(wtj, "_run_ffprobe_duration", lambda path: 8.0)
    monkeypatch.setattr(wtj, "_extract_frames", lambda path, duration: [b"frame1", b"frame2"])

    async def fake_score(frames, technique, api_key):
        return {"observed": False, "reason": "no visible motion change"}

    monkeypatch.setattr(wtj, "_score_camera_motion", fake_score)

    result = anyio.run(wtj._judge_fn, "job-1")
    assert result["verdict"] == "fail"
    assert "not observed" in result["reason"]


def test_judge_fn_passes_when_camera_motion_observed(monkeypatch):
    job = _job(prompt="push in on her face", duration=8)
    _patch_job(monkeypatch, job)

    class FakeSettings:
        gemini_api_key = "key"

    monkeypatch.setattr(wtj, "get_settings", lambda: FakeSettings())

    async def fake_download(url, path):
        return None

    monkeypatch.setattr(wtj, "_download_video", fake_download)
    monkeypatch.setattr(wtj, "_run_ffprobe_duration", lambda path: 8.0)
    monkeypatch.setattr(wtj, "_extract_frames", lambda path, duration: [b"frame1", b"frame2"])

    async def fake_score(frames, technique, api_key):
        return {"observed": True, "reason": "clear push-in"}

    monkeypatch.setattr(wtj, "_score_camera_motion", fake_score)

    result = anyio.run(wtj._judge_fn, "job-1")
    assert result["verdict"] == "pass"


def test_judge_fn_skips_vision_judge_without_api_key(monkeypatch):
    job = _job(prompt="push in on her face", duration=8)
    _patch_job(monkeypatch, job)

    class FakeSettings:
        gemini_api_key = ""

    monkeypatch.setattr(wtj, "get_settings", lambda: FakeSettings())

    async def fake_download(url, path):
        return None

    monkeypatch.setattr(wtj, "_download_video", fake_download)
    monkeypatch.setattr(wtj, "_run_ffprobe_duration", lambda path: 8.0)

    called = {"extract": False}

    def fake_extract(path, duration):
        called["extract"] = True
        return [b"frame"]

    monkeypatch.setattr(wtj, "_extract_frames", fake_extract)

    result = anyio.run(wtj._judge_fn, "job-1")
    assert result["verdict"] == "not_applicable"
    assert "no gemini api key" in result["reason"]
    assert called["extract"] is False
    # The instruction was still detected — only the scoring was unavailable.
    assert result["details"]["instructed_technique"] == "push_in"
    assert result["details"]["camera_checked"] is False


def test_judge_fn_not_applicable_when_scoring_fails_open(monkeypatch):
    """A fail-open scoring skip is not evidence the motion happened."""
    job = _job(prompt="push in on her face", duration=8)
    _patch_job(monkeypatch, job)

    class FakeSettings:
        gemini_api_key = "key"

    monkeypatch.setattr(wtj, "get_settings", lambda: FakeSettings())

    async def fake_download(url, path):
        return None

    monkeypatch.setattr(wtj, "_download_video", fake_download)
    monkeypatch.setattr(wtj, "_run_ffprobe_duration", lambda path: 8.0)
    monkeypatch.setattr(wtj, "_extract_frames", lambda path, duration: [b"frame1", b"frame2"])

    async def fake_score(frames, technique, api_key):
        return {"observed": True, "reason": "scoring_skipped"}

    monkeypatch.setattr(wtj, "_score_camera_motion", fake_score)

    result = anyio.run(wtj._judge_fn, "job-1")
    assert result["verdict"] == "not_applicable"
    assert result["details"]["camera_checked"] is False


def test_judge_fn_deterministic_failure_outranks_not_applicable(monkeypatch):
    """A duration drift still fails even when the camera check never ran."""
    job = _job(prompt="a quiet still moment", duration=8)
    _patch_job(monkeypatch, job)

    class FakeSettings:
        gemini_api_key = "key"

    monkeypatch.setattr(wtj, "get_settings", lambda: FakeSettings())

    async def fake_download(url, path):
        return None

    monkeypatch.setattr(wtj, "_download_video", fake_download)
    monkeypatch.setattr(wtj, "_run_ffprobe_duration", lambda path: 15.0)

    result = anyio.run(wtj._judge_fn, "job-1")
    assert result["verdict"] == "fail"
    assert result["details"]["camera_checked"] is False
    assert result["details"]["actual_duration"] == 15.0


def test_every_camera_technique_has_a_description():
    """Guards the gap that left dutch_angle/handheld described by their bare slug."""
    for technique in wtj._CAMERA_TECHNIQUE_PATTERNS:
        assert wtj._technique_description(technique) != technique


def test_no_unmapped_camera_techniques():
    """Reconciliation is soft at import; assert it here instead of at module scope."""
    assert wtj._UNMAPPED_TECHNIQUES == set()


# ---------------------------------------------------------------------------
# run_gate10_judge — respects the B1 harness enable/sample contract
# ---------------------------------------------------------------------------


def test_run_gate10_judge_noop_when_disabled(monkeypatch):
    called = {"judge_fn": False}

    class FakeSettings:
        judge_gate10_enabled = False
        judge_gate10_sample_rate = 1.0

    monkeypatch.setattr(wtj, "get_settings", lambda: FakeSettings())

    async def fake_judge_fn(job_id):
        called["judge_fn"] = True
        return {"verdict": "pass", "reason": "ok", "model": "m"}

    monkeypatch.setattr(wtj, "_judge_fn", fake_judge_fn)

    anyio.run(wtj.run_gate10_judge, "job-1")
    assert called["judge_fn"] is False
