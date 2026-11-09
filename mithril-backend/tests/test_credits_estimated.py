"""#1014: record_credit writes ``estimated`` only when set."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services import credits as credits_mod
from app.services.credits import CreditsService, SEEDANCE_ESTIMATE_PER_SECOND


class _FakeBatch:
    def __init__(self) -> None:
        self.sets: list[tuple[object, dict]] = []

    def set(self, ref, data, merge=False):
        self.sets.append((ref, data))

    async def commit(self):
        return None


def _service() -> tuple[CreditsService, _FakeBatch]:
    svc = CreditsService.__new__(CreditsService)
    batch = _FakeBatch()
    db = MagicMock()
    db.batch.return_value = batch
    db.collection.return_value.document.return_value.update = AsyncMock()
    svc.db = db
    return svc, batch


def _tx(batch: _FakeBatch) -> dict:
    return batch.sets[0][1]


@pytest.mark.asyncio
async def test_default_call_has_no_estimated_field():
    svc, batch = _service()
    await svc.record_credit("u", "p", "j", "image", "gemini", 0.039)
    assert "estimated" not in _tx(batch)
    assert _tx(batch)["cost_usd"] == 0.039


@pytest.mark.asyncio
async def test_estimated_true_is_written():
    svc, batch = _service()
    await svc.record_credit("u", "p", "j", "rc3_clip", "seedance", 0.6, estimated=True)
    assert _tx(batch)["estimated"] is True


@pytest.mark.asyncio
async def test_estimated_false_is_not_written():
    svc, batch = _service()
    await svc.record_credit("u", "p", "j", "rc3_clip", "seedance", 0.6, estimated=False)
    assert "estimated" not in _tx(batch)


def test_seedance_estimate_matches_measured_five_second_clip():
    assert credits_mod.SEEDANCE_ESTIMATE_PER_SECOND == SEEDANCE_ESTIMATE_PER_SECOND
    assert round(SEEDANCE_ESTIMATE_PER_SECOND * 5, 5) == 0.60984
