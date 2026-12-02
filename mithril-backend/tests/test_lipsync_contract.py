"""#1009 additive contract: job fields load from old docs, both flags default OFF."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.models.job import JobDocument, JobSubmitRequest

LIPSYNC_FIELDS = (
    "lipsync_status",
    "lipsync_attempts",
    "seedance_raw_s3_file_name",
    "lipsync_report_s3_key",
    "revoice_delivery",
)


def test_old_job_docs_load_without_the_new_fields(sample_job_document):
    data = sample_job_document.model_dump()
    for field in LIPSYNC_FIELDS:
        data.pop(field, None)
    loaded = JobDocument.model_validate(data)
    assert all(getattr(loaded, f) is None for f in LIPSYNC_FIELDS)
    assert loaded.revoice_applied is False


def test_lipsync_fields_round_trip(sample_job_document):
    data = sample_job_document.model_dump()
    data.update(
        lipsync_status="fallback",
        lipsync_attempts=[{"attempt": 1, "reason": "wrong_line"}],
        seedance_raw_s3_file_name="projects/p/raw.mp4",
        lipsync_report_s3_key="projects/p/report.json",
        revoice_delivery="angry",
    )
    loaded = JobDocument.model_validate(data)
    assert loaded.lipsync_attempts == [{"attempt": 1, "reason": "wrong_line"}]
    assert loaded.revoice_delivery == "angry"


def test_lipsync_status_rejects_unknown_value(sample_job_document):
    data = {**sample_job_document.model_dump(), "lipsync_status": "maybe"}
    with pytest.raises(ValidationError):
        JobDocument.model_validate(data)


def test_submit_request_delivery_is_optional(sample_job_request):
    assert sample_job_request.revoice_delivery is None
    data = {**sample_job_request.model_dump(), "revoice_delivery": "whispering"}
    assert JobSubmitRequest.model_validate(data).revoice_delivery == "whispering"


def test_flags_default_off_and_thresholds_match_the_spec():
    s = Settings(_env_file=None)
    assert s.dialogue_lipsync_enabled is False
    assert "rc3_dialogue_lipsync_enabled" not in Settings.model_fields  # RC3 always lip-syncs
    assert s.lipsync_max_regenerations == 2
    assert (s.lipsync_stretch_min, s.lipsync_stretch_max) == (0.70, 1.35)
    assert (s.lipsync_max_audio_early_ms, s.lipsync_max_audio_late_ms) == (45, 125)
    assert s.lipsync_word_cer_max == 0.15
    assert s.lipsync_verify_sample_rate == 1.0


def test_core_defaults_agree_with_config():
    from app.core import lipsync_warp as w

    s = Settings(_env_file=None)
    assert (w.STRETCH_MIN, w.STRETCH_MAX) == (s.lipsync_stretch_min, s.lipsync_stretch_max)
    assert (w.MAX_AUDIO_EARLY_MS, w.MAX_AUDIO_LATE_MS) == (
        s.lipsync_max_audio_early_ms, s.lipsync_max_audio_late_ms
    )
    assert w.WORD_CER_MAX == s.lipsync_word_cer_max
