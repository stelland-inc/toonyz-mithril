"""#1053 plan step 3: is_admin lookup and require_admin dependency."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.api.deps import CurrentUser, require_admin
from app.services.credits import CreditsService


def _service(snap):
    svc = CreditsService.__new__(CreditsService)
    svc.db = MagicMock()
    svc.db.collection.return_value.document.return_value.get = AsyncMock(return_value=snap)
    return svc


def _snap(exists, data=None):
    return SimpleNamespace(exists=exists, to_dict=lambda: data)


@pytest.mark.asyncio
async def test_is_admin_true_only_for_admin_role():
    assert await _service(_snap(True, {"role": "admin"})).is_admin("u")
    assert not await _service(_snap(True, {"role": "user"})).is_admin("u")
    assert not await _service(_snap(True, {})).is_admin("u")


@pytest.mark.asyncio
async def test_missing_user_doc_is_non_admin():
    assert not await _service(_snap(False)).is_admin("u")


@pytest.mark.asyncio
async def test_require_admin_403_for_non_admin_and_passes_admin():
    user = CurrentUser(uid="u1")
    with patch("app.services.credits.get_credits_service") as g:
        g.return_value.is_admin = AsyncMock(return_value=False)
        with pytest.raises(HTTPException) as exc:
            await require_admin(user)
        assert exc.value.status_code == 403
        g.return_value.is_admin = AsyncMock(return_value=True)
        assert await require_admin(user) is user
