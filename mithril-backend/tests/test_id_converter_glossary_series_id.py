"""#984/#985: the glossary job carries the project's seriesId, only when a registry gate is on."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.job import IdConverterGlossaryJobSubmitRequest
from app.services import firestore as fs


def _service(project: dict | None, monkeypatch, gate: bool, place_gate: bool = False):
    service = object.__new__(fs.JobQueueService)
    snap = MagicMock(exists=project is not None)
    snap.to_dict.return_value = project
    projects = MagicMock()
    projects.document.return_value.get = AsyncMock(return_value=snap)
    service.db = MagicMock()
    service.db.collection.return_value = projects
    set_mock = AsyncMock()
    monkeypatch.setattr(service, "_job_ref", lambda _id: MagicMock(set=set_mock))
    monkeypatch.setattr(fs, "get_settings", lambda: MagicMock(
        character_registry_enabled=gate, place_registry_enabled=place_gate))
    return service, projects


REQUEST = IdConverterGlossaryJobSubmitRequest(project_id="p1", source_key="k")


@pytest.mark.asyncio
async def test_gate_on_job_carries_project_series(monkeypatch):
    service, _ = _service({"seriesId": " s1 "}, monkeypatch, gate=True)
    job = await service.create_id_converter_glossary_job(REQUEST, "u")
    assert job.series_id == "s1"


@pytest.mark.asyncio
async def test_gate_on_project_without_series(monkeypatch):
    service, _ = _service({}, monkeypatch, gate=True)
    assert (await service.create_id_converter_glossary_job(REQUEST, "u")).series_id is None


@pytest.mark.asyncio
async def test_place_gate_alone_carries_project_series(monkeypatch):
    service, _ = _service({"seriesId": "s1"}, monkeypatch, gate=False, place_gate=True)
    assert (await service.create_id_converter_glossary_job(REQUEST, "u")).series_id == "s1"


@pytest.mark.asyncio
async def test_gate_off_reads_nothing(monkeypatch):
    service, projects = _service({"seriesId": "s1"}, monkeypatch, gate=False)
    job = await service.create_id_converter_glossary_job(REQUEST, "u")
    assert job.series_id is None
    projects.document.assert_not_called()
