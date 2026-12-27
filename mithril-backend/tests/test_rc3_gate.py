"""#991 — RC3 kill-switch: every RC3 route 404s unless `rc3_enabled` is ON."""

import re
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import deps
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.rc3_gate import include_rc3_routers
from app.config import Settings

RC3_PREFIXES = (
    "/api/v1/rc3-script-jobs",
    "/api/v1/rc3-direction-jobs",
    "/api/v1/rc3-storyboard-jobs",
    "/api/v1/rc3-frame-jobs",
    "/api/v1/rc3-video-request-jobs",
    "/api/v1/rc3-clip-jobs",
    "/api/v1/rc3-review",
    "/api/v1/rc3-voice-bible",
    "/api/v1/rc3-world",
    "/api/v1/rc3-approvals",
    "/api/v1/rc3-fidelity",
    "/api/v1/rc3-bible",
    "/api/v1/rc3-blocking",
    "/api/v1/rc4-room-records",
    "/api/v1/rc4-sheet-looks",
    "/api/v1/rc4-picture-pins",  # CC-1
    "/api/v1/rc4-step3-impact",  # CC-14
    "/api/v1/rc4-fact-sync",  # Slice 6
    # Mounted through include_rc3_routers but missing from this list while the route scan was blind (FastAPI 0.165).
    "/api/v1/rc3-cut-jobs",
    "/api/v1/rc3-health",
    "/api/v1/rc3-identity",
    "/api/v1/rc3-music-jobs",
    "/api/v1/rc3-places",
    "/api/v1/rc3-semantic-review-jobs",
    "/api/v1/rc3-series-assets",
    "/api/v1/rc3-step3-records",
    "/api/v1/rc3-finished-video-jobs",  # #1186
    "/api/v1/rc3-duration-advice",  # production overhaul 2026-12-18: the optional length suggestion
)


def test_default_is_off():
    assert Settings.model_fields["rc3_enabled"].default is False


def test_off_raises_404(monkeypatch):
    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=False))
    with pytest.raises(HTTPException) as exc:
        deps.require_rc3_enabled()
    assert exc.value.status_code == 404


def test_on_passes(monkeypatch):
    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=True))
    assert deps.require_rc3_enabled() is None


def _app():
    app = FastAPI()
    include_rc3_routers(app)
    return app


def _rc3_operations() -> list[tuple[str, str]]:
    """Every (method, path) the RC3 routers mount, read from the public OpenAPI schema.

    FastAPI 0.165 keeps included routers as private ``_IncludedRouter`` entries, so ``app.routes`` no longer lists the
    RC3 routes and the old scan found none (the test was blind). The schema is public and lists every operation.
    """
    paths = _app().openapi()["paths"]
    return sorted((method.upper(), path) for path, item in paths.items() for method in item
                  if method in {"get", "post", "put", "patch", "delete"})


def _filled(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "x", path)


def test_the_rc3_routers_mount_every_prefix():
    ops = _rc3_operations()
    assert len(ops) >= len(RC3_PREFIXES)
    assert {p for p in RC3_PREFIXES if any(path.startswith(p) for _, path in ops)} == set(RC3_PREFIXES)
    assert all(path.startswith(RC3_PREFIXES) for _, path in ops), [path for _, path in ops
                                                                   if not path.startswith(RC3_PREFIXES)]


def test_no_rc3_or_rc4_route_of_the_app_is_outside_the_gate():
    """The whole app mounts no RC3/RC4 operation that bypasses include_rc3_routers (and so the kill switch)."""
    from app.main import app

    paths = app.openapi()["paths"]
    mounted = {(method.upper(), path) for path, item in paths.items() for method in item
               if method in {"get", "post", "put", "patch", "delete"}}
    outside = sorted(op for op in mounted - set(_rc3_operations()) if "/rc3" in op[1] or "/rc4" in op[1])
    assert not outside, outside


@pytest.mark.parametrize("enabled", [False, True])
def test_every_rc3_route_is_gated(monkeypatch, enabled):
    """Off: every RC3 operation answers 404 before auth. On: none answers 404, so the 404 was the gate's."""
    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=enabled))
    client = TestClient(_app(), raise_server_exceptions=False)
    wrong = []
    for method, path in _rc3_operations():
        status = client.request(method, _filled(path), json={}).status_code
        if (status == 404) != (not enabled):
            wrong.append((method, path, status))
    assert not wrong, wrong


def test_off_route_returns_404_before_auth(monkeypatch):
    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=False))
    res = TestClient(_app()).post("/api/v1/rc3-script-jobs/submit", json={})
    assert res.status_code == 404


def test_on_route_reaches_auth(monkeypatch):
    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=True))
    res = TestClient(_app()).post("/api/v1/rc3-script-jobs/submit", json={})
    assert res.status_code != 404
