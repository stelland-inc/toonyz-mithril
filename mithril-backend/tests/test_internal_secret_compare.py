"""SP-1 review I1: the internal service secret is compared in constant time (``hmac.compare_digest``) in both places
``app/api/deps.py`` checks it, and the answers are unchanged: the secret itself passes; anything else, or no secret
configured, is 401."""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.api import deps
from app.config import get_settings

SECRET = "internal-secret-for-compare-tests"
DEPS = Path(deps.__file__)


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(get_settings(), "internal_service_secret", SECRET)
    return get_settings()


def test_the_proxys_secret_identifies_the_named_user(configured):
    user = asyncio.run(deps.get_current_user(None, SECRET, "u1", "u1@example.invalid", None))
    assert user.uid == "u1" and user.email == "u1@example.invalid"


@pytest.mark.parametrize("given", ["wrong", SECRET + " ", SECRET[:-1], SECRET.upper(), "비밀"])
def test_any_other_secret_is_refused(configured, given):
    with pytest.raises(HTTPException) as caught:
        asyncio.run(deps.get_current_user(None, given, "u1", None, None))
    assert caught.value.status_code == 401
    with pytest.raises(HTTPException) as caught:
        deps.require_internal_secret(given)
    assert caught.value.status_code == 401


def test_internal_only_routes_take_the_secret_and_refuse_its_absence(configured, monkeypatch):
    assert deps.require_internal_secret(SECRET) is None
    for given in (None, ""):
        with pytest.raises(HTTPException) as caught:
            deps.require_internal_secret(given)
        assert caught.value.status_code == 401
    monkeypatch.setattr(configured, "internal_service_secret", "")
    with pytest.raises(HTTPException):
        deps.require_internal_secret("")
    with pytest.raises(HTTPException) as caught:
        asyncio.run(deps.get_current_user(None, SECRET, "u1", None, None))
    assert caught.value.status_code == 401


def test_the_secret_is_never_compared_with_equality_operators():
    """Constant time: no ``==`` or ``!=`` with the configured secret on either side, in the whole module."""
    tree = ast.parse(DEPS.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and any(isinstance(op, ast.Eq | ast.NotEq) for op in node.ops):
            assert "internal_service_secret" not in ast.unparse(node)
            assert "x_internal_secret" not in ast.unparse(node)
