"""Gate and job field for the series character registry (#984)."""

from app.config import Settings
from app.models.job import JobDocument


def test_gate_defaults_off():
    assert Settings.model_fields["character_registry_enabled"].default is False


def test_job_document_report_is_optional_and_additive():
    assert "character_registry_report" in JobDocument.model_fields
    assert JobDocument.model_fields["character_registry_report"].default is None
