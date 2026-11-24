"""#1053 plan step 4: record_credit books balance fields in a transaction, with a batch fallback."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services import credits as credits_mod
from app.services.credits import CreditsService


class _FakeTxn:
    def __init__(self) -> None:
        self.sets: dict[str, dict] = {}

    def set(self, ref, data, merge=False):
        self.sets[ref.name] = data


class _FakeBatch:
    def __init__(self) -> None:
        self.sets: dict[str, dict] = {}
        self.committed = False

    def set(self, ref, data, merge=False):
        self.sets[ref.name] = data

    async def commit(self):
        self.committed = True


def _ref(name: str, user_doc: dict | None = None):
    ref = MagicMock()
    ref.name = name
    snap = SimpleNamespace(exists=user_doc is not None, to_dict=lambda: user_doc)
    ref.get = AsyncMock(return_value=snap)
    ref.update = AsyncMock()
    return ref


def _service(monkeypatch, user_doc: dict | None, *, txn_raises: bool = False):
    monkeypatch.setattr(credits_mod.firestore, "async_transactional", lambda f: f)
    svc = CreditsService.__new__(CreditsService)
    txn, batch = _FakeTxn(), _FakeBatch()
    refs: dict[str, MagicMock] = {}

    project_ref = _ref("project")
    user_ref = _ref("user", user_doc)
    user_ref.collection.return_value.document.return_value = project_ref

    def collection(name):
        col = MagicMock()
        if name == "credit_transactions":
            col.document.side_effect = lambda _id: _ref("tx")
        elif name == "user_credits":
            col.document.return_value = user_ref
        elif name == "credit_stats":
            col.document.return_value = _ref("global")
        else:
            col.document.return_value = _ref(name)
        return col

    db = MagicMock()
    db.collection.side_effect = collection
    db.batch.return_value = batch
    if txn_raises:
        user_ref.get = AsyncMock(side_effect=RuntimeError("aborted"))
    db.transaction.return_value = txn
    svc.db = db
    return svc, txn, batch


@pytest.mark.asyncio
async def test_balance_fields_with_a_grant(monkeypatch):
    doc = {"granted_usd": 10.0, "total_used_usd": 7.0, "baseline_used_usd": 5.0}
    svc, txn, batch = _service(monkeypatch, doc)
    await svc.record_credit("u", "p", "j", "rc3_frame", "gemini", 0.5)
    row = txn.sets["tx"]
    assert row["used_after_usd"] == pytest.approx(7.5)
    assert row["balance_after_usd"] == pytest.approx(10.0 - (7.5 - 5.0))
    assert "user" in txn.sets and "project" in txn.sets
    assert txn.sets["project"]["project_id"] == "p"
    # global stats stay outside the transaction
    assert set(batch.sets) == {"global"} and batch.committed


@pytest.mark.asyncio
async def test_balance_null_without_a_grant(monkeypatch):
    svc, txn, _ = _service(monkeypatch, {"total_used_usd": 2.0})
    await svc.record_credit("u", "p", "j", "rc3_frame", "gemini", 0.5)
    row = txn.sets["tx"]
    assert row["used_after_usd"] == pytest.approx(2.5)
    assert row["balance_after_usd"] is None


@pytest.mark.asyncio
async def test_new_user_doc(monkeypatch):
    svc, txn, _ = _service(monkeypatch, None)
    await svc.record_credit("u", "p", "j", "rc3_frame", "gemini", 0.25)
    assert txn.sets["tx"]["used_after_usd"] == pytest.approx(0.25)
    assert txn.sets["tx"]["balance_after_usd"] is None


@pytest.mark.asyncio
async def test_fallback_batch_when_transaction_raises(monkeypatch):
    svc, txn, batch = _service(monkeypatch, {"granted_usd": 1.0}, txn_raises=True)
    await svc.record_credit("u", "p", "j", "rc3_frame", "gemini", 0.5)
    assert txn.sets == {}
    row = batch.sets["tx"]
    assert row["cost_usd"] == 0.5
    assert "balance_after_usd" not in row and "used_after_usd" not in row
    assert {"user", "project", "global"} <= set(batch.sets)
    assert batch.committed


@pytest.mark.asyncio
async def test_estimated_flag_survives_transaction(monkeypatch):
    svc, txn, _ = _service(monkeypatch, {"granted_usd": 1.0})
    await svc.record_credit("u", "p", "j", "rc3_clip", "seedance", 0.6, estimated=True)
    assert txn.sets["tx"]["estimated"] is True
