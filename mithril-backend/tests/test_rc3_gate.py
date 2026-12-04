"""#991 — RC3 kill-switch: every RC3 route 404s unless `rc3_enabled` is ON."""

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


def test_every_rc3_route_is_gated():
    app = _app()
    rc3_routes = [r for r in app.routes if getattr(r, "path", "").startswith(RC3_PREFIXES)]
    assert {p for p in RC3_PREFIXES if any(r.path.startswith(p) for r in rc3_routes)} == set(RC3_PREFIXES)
    for r in rc3_routes:
        calls = [d.call for d in r.dependant.dependencies]
        assert deps.require_rc3_enabled in calls, r.path


def test_off_route_returns_404_before_auth(monkeypatch):
    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=False))
    res = TestClient(_app()).post("/api/v1/rc3-script-jobs/submit", json={})
    assert res.status_code == 404


def test_on_route_reaches_auth(monkeypatch):
    monkeypatch.setattr(deps, "get_settings", lambda: SimpleNamespace(rc3_enabled=True))
    res = TestClient(_app()).post("/api/v1/rc3-script-jobs/submit", json={})
    assert res.status_code != 404
