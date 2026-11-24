"""#1053 plan step 5: grants set the fresh-start baseline once; routes are admin only."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.deps import CurrentUser, get_current_user
from app.api.routes import credits as credits_routes
from app.services import credits as credits_mod
from app.services.credits import CreditsService


class _Txn:
    def __init__(self) -> None:
        self.sets: dict[str, tuple[dict, bool]] = {}

    def set(self, ref, data, merge=False):
        self.sets[ref.name] = (data, merge)


def _service(monkeypatch, user_doc):
    monkeypatch.setattr(credits_mod.firestore, "async_transactional", lambda f: f)
    svc = CreditsService.__new__(CreditsService)
    txn = _Txn()
    user_ref, grant_ref = MagicMock(), MagicMock()
    user_ref.name, grant_ref.name = "user", "grant"
    user_ref.get = AsyncMock(
        return_value=SimpleNamespace(exists=user_doc is not None, to_dict=lambda: user_doc)
    )
    db = MagicMock()
    db.collection.side_effect = lambda n: MagicMock(
        document=MagicMock(return_value=user_ref if n == "user_credits" else grant_ref)
    )
    db.transaction.return_value = txn
    svc.db = db
    return svc, txn


@pytest.mark.asyncio
async def test_first_grant_sets_baseline(monkeypatch):
    svc, txn = _service(monkeypatch, {"total_used_usd": 12.5})
    row = await svc.grant("u", 10.0, "pilot", "admin1")
    update, merge = txn.sets["user"]
    assert merge and update["baseline_used_usd"] == 12.5 and update["first_grant_at"]
    assert txn.sets["grant"][0] == row
    assert row["amount_usd"] == 10.0 and row["granted_by"] == "admin1" and row["note"] == "pilot"


@pytest.mark.asyncio
async def test_first_grant_on_new_account_baseline_zero(monkeypatch):
    svc, txn = _service(monkeypatch, None)
    await svc.grant("u", 5.0, "", "a")
    assert txn.sets["user"][0]["baseline_used_usd"] == 0.0


@pytest.mark.asyncio
async def test_second_grant_leaves_baseline(monkeypatch):
    svc, txn = _service(
        monkeypatch,
        {
            "total_used_usd": 20.0,
            "granted_usd": 10.0,
            "baseline_used_usd": 12.5,
            "first_grant_at": "t",
        },
    )
    await svc.grant("u", 5.0, "", "a")
    update = txn.sets["user"][0]
    assert "baseline_used_usd" not in update and "first_grant_at" not in update


@pytest.mark.asyncio
async def test_negative_amount_works(monkeypatch):
    svc, txn = _service(monkeypatch, {"first_grant_at": "t", "granted_usd": 10.0})
    row = await svc.grant("u", -3.0, "correction", "a")
    assert row["amount_usd"] == -3.0


@contextmanager
def _client(admin: bool):
    app = FastAPI()
    app.include_router(credits_routes.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(uid="a1")
    svc = MagicMock()
    svc.is_admin = AsyncMock(return_value=admin)
    svc.grant = AsyncMock(return_value={"id": "g"})
    svc.list_grants = AsyncMock(return_value=[{"id": "g"}])
    svc.list_balances = AsyncMock(return_value=[])
    with patch("app.services.credits.get_credits_service", return_value=svc), patch.object(
        credits_routes, "get_credits_service", return_value=svc
    ):
        yield TestClient(app), svc


@pytest.mark.parametrize(
    "method,url,body",
    [
        ("post", "/credits/grants", {"user_id": "u", "amount_usd": 5}),
        ("get", "/credits/grants?user_id=u", None),
        ("get", "/credits/balances", None),
    ],
)
def test_routes_refuse_non_admin(method, url, body):
    with _client(admin=False) as (client, svc):
        r = getattr(client, method)(url, **({"json": body} if body else {}))
        assert r.status_code == 403
        svc.grant.assert_not_called()


def test_admin_can_grant_and_zero_is_refused():
    with _client(admin=True) as (client, svc):
        r = client.post("/credits/grants", json={"user_id": "u", "amount_usd": -2})
        assert r.status_code == 200
        svc.grant.assert_awaited_with("u", -2.0, "", "a1")
        r = client.post("/credits/grants", json={"user_id": "u", "amount_usd": 0})
        assert r.status_code == 422
        assert client.get("/credits/grants?user_id=u").json() == {"grants": [{"id": "g"}]}
        assert client.get("/credits/balances").status_code == 200
