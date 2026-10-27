"""`StoryboardService.update_clip_hard_scene` (#971): write only if the clip still matches what was tagged."""

from __future__ import annotations

import pytest

from app.core.hard_scene import effective_texts
from app.services import firestore as firestore_module
from app.services.firestore import StoryboardService

DA = {
    "staticDescription": "A rooftop at night.",
    "beats": [{"t": 0, "action": "Mina grabs Joon's wrist hard."}],
    "cameraMove": "static",
}
OTHER_DA = {**DA, "beats": [{"t": 0, "action": "Joon walks away slowly."}]}


def _doc(da: dict) -> dict:
    return {"policyVersion": "0.1-m1", "byText": {h: {"status": "assessed", "level": 0} for h in effective_texts(da)}}


class _Snapshot:
    def __init__(self, data):
        self._data, self.exists = data, data is not None

    def to_dict(self):
        return self._data


class _Ref:
    def __init__(self, data):
        self.data = data
        self.reads_in_transaction = 0

    async def get(self, transaction=None):
        assert transaction is not None, "the clip must be read inside the transaction"
        self.reads_in_transaction += 1
        return _Snapshot(self.data)


class _Transaction:
    def __init__(self):
        self.updates: list[tuple[_Ref, dict]] = []

    def update(self, ref, fields):
        self.updates.append((ref, fields))
        for path, value in fields.items():
            head, _, tail = path.partition(".")
            ref.data[head][tail] = value


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(firestore_module.firestore, "async_transactional", lambda fn: fn)
    svc = object.__new__(StoryboardService)
    svc.db = type("Db", (), {"transaction": staticmethod(_Transaction)})()
    svc.flat, svc.part = _Ref({"directionAnalysis": dict(DA)}), _Ref({"directionAnalysis": dict(DA)})
    monkeypatch.setattr(svc, "_clip_ref", lambda *a: svc.flat)
    monkeypatch.setattr(svc, "_part_clip_ref", lambda *a: svc.part)
    return svc


@pytest.mark.asyncio
async def test_matching_hashes_write_only_the_nested_field(service):
    doc = _doc(DA)
    assert await service.update_clip_hard_scene("p", 0, 0, doc) == "written"
    assert service.flat.data["directionAnalysis"]["hardScene"] == doc
    assert service.flat.data["directionAnalysis"]["beats"] == DA["beats"]
    assert set(service.flat.data) == {"directionAnalysis"}
    assert service.part.reads_in_transaction == 0


@pytest.mark.asyncio
async def test_part_path_is_authoritative_and_flat_is_mirrored(service):
    doc = _doc(DA)
    assert await service.update_clip_hard_scene("p", 0, 0, doc, part_index=1) == "written"
    assert service.part.data["directionAnalysis"]["hardScene"] == doc
    assert service.flat.data["directionAnalysis"]["hardScene"] == doc


@pytest.mark.asyncio
async def test_rerun_dropped_the_tagged_text_so_the_write_is_dropped(service):
    service.part.data["directionAnalysis"] = dict(OTHER_DA)
    assert await service.update_clip_hard_scene("p", 0, 0, _doc(DA), part_index=0) == "stale"
    assert "hardScene" not in service.part.data["directionAnalysis"]
    assert "hardScene" not in service.flat.data["directionAnalysis"]


@pytest.mark.asyncio
async def test_flat_clip_of_another_part_is_not_touched(service):
    service.flat.data["directionAnalysis"] = dict(OTHER_DA)
    assert await service.update_clip_hard_scene("p", 0, 0, _doc(DA), part_index=1) == "written"
    assert "hardScene" not in service.flat.data["directionAnalysis"]


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [None, {}, {"directionAnalysis": {}}, {"directionAnalysis": None}])
async def test_missing_clip_or_direction_analysis_is_skipped(service, data):
    service.flat.data = data
    assert await service.update_clip_hard_scene("p", 0, 0, _doc(DA)) == "skipped"


@pytest.mark.asyncio
async def test_a_partial_key_set_is_stale(service):
    doc = _doc(DA)
    doc["byText"]["f" * 64] = {"status": "withheld"}
    assert await service.update_clip_hard_scene("p", 0, 0, doc) == "stale"
