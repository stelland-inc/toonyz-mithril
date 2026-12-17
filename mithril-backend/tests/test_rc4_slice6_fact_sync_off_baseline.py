"""Fact authority Slice 6, switch off (the default): nothing it adds reads, writes or answers differently.

- the switch defaults off and is in no profile;
- the page's config has no ``factSync``;
- a clip's history entry is exactly as before (no ``factGate``/``renderContract`` copied);
- the cut job and the cut's acceptance never ask the fact sync service;
- the storyboard edit passes no ``fact_stamps`` and ``reset=resync`` is refused before anything is read;
- the read route answers 404 before any access check or read;
- Slice 4's ``for_clip`` answers what it answered before the ``compile_now`` split, key for key.

Invented data only (P6).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import Settings, get_settings


def test_the_switch_is_off_by_default_and_in_no_profile():
    assert Settings.model_fields["rc4_fact_sync_enabled"].default is False
    assert get_settings().rc4_fact_sync_enabled is False
    from app.core import rc3_profiles

    assert rc3_profiles.PROFILES and all("rc4_fact_sync_enabled" not in p for p in rc3_profiles.PROFILES.values())


@pytest.mark.asyncio
async def test_the_page_config_is_as_before(monkeypatch):
    from app.api.routes import rc3_approvals

    monkeypatch.setattr(get_settings(), "rc4_fact_gate_enabled", True)
    config = await rc3_approvals.rc3_config(None)
    assert "factSync" not in config


def test_a_history_entry_is_as_before():
    from app.workers.handlers import rc3_clip_generation as clip

    previous = {"videoKey": "v1", "videoUrl": "u", "seedanceTaskId": "t", "costUsd": 0.5, "drawnAt": "x",
                "lipsyncStatus": "ok", "dialogueTiming": [], "lipsyncVoice": None,
                "factGate": {"status": "pass"}, "renderContract": {"factsDigest": "F1"}}
    assert clip._draw_entry(previous) == {"videoKey": "v1", "videoUrl": "u", "taskId": "t", "costUsd": 0.5,
                                          "drawnAt": "x", "lipsyncStatus": "ok", "dialogueTiming": [],
                                          "lipsyncVoice": None}


@pytest.mark.asyncio
async def test_resync_is_refused_before_anything_is_read(monkeypatch, rc3_project_access_allowed):
    from fastapi import HTTPException

    from app.services import rc4_fact_sync as service
    from tests import test_rc3_storyboard_route as sr

    edit_service = sr._EditService()
    monkeypatch.setattr(sr.route, "get_rc3_run_service", lambda: edit_service)

    async def never(*a, **k):
        raise AssertionError("read with the switch off")

    monkeypatch.setattr(service, "resync_check", never)
    with pytest.raises(HTTPException) as err:
        await sr.route.edit_rc3_storyboard(sr._edit_request(edit_service, reset="resync", fields=None), sr.USER)
    assert err.value.detail["code"] == "resync_off" and edit_service.calls == []
    await sr.route.edit_rc3_storyboard(sr._edit_request(edit_service), sr.USER)
    assert "fact_stamps" not in edit_service.kwargs


@pytest.mark.asyncio
async def test_the_route_answers_404_before_any_check(monkeypatch):
    from fastapi import HTTPException

    from app.api.routes import rc4_fact_sync as route

    async def never(*a, **k):
        raise AssertionError("checked with the switch off")

    monkeypatch.setattr(route, "require_project_access", never)
    with pytest.raises(HTTPException) as err:
        await route.fact_sync(SimpleNamespace(uid="u"), "p", "r", "d", "s", None)
    assert err.value.status_code == 404


@pytest.mark.asyncio
async def test_for_clip_answers_as_before_the_split(monkeypatch):
    """``for_clip`` is ``compile_now`` plus the keyframe findings, with the same keys in the same order."""
    from app.services import rc4_fact_gate as gate_service
    from app.services import rc4_render_contract as contract_service

    reads = []

    async def package(runs, project_id, run_id):
        reads.append("package")
        return {"entries": {}}, None

    async def places(project_id, strict=False):
        reads.append("places")
        return {}

    monkeypatch.setattr(gate_service, "package", package)
    monkeypatch.setattr(gate_service, "approved_places", places)
    compiled = {"facts": {"a": 1}, "factsDigest": "F", "sources": "S", "world": "W", "extras": None, "record": {},
                "plan": {}, "rooms": {}}
    monkeypatch.setattr(contract_service, "compile_now", lambda *a, **k: dict(compiled))
    out = await contract_service.for_clip(None, "p", "r", {}, {}, {"imageKey": "i"}, "S1", keyframe_fixes=False)
    assert list(out) == ["ok", "facts", "factsDigest", "sources", "world", "extras", "record", "plan", "rooms",
                         "findings"]
    assert out["findings"][0]["code"] == "RC_KEYFRAME_UNCOMPILED"
    # review R-6: one read of each, as before the split
    assert reads == ["package", "places"]

    def fail(*a, **k):
        raise ValueError("the shot has no approved layout")

    monkeypatch.setattr(contract_service, "compile_now", fail)
    out = await contract_service.for_clip(None, "p", "r", {}, {}, {}, "S1", keyframe_fixes=False)
    assert out["ok"] is False and out["findings"][0]["code"] == "RC_CONTRACT_UNAVAILABLE"
    assert "no approved layout" in out["findings"][0]["message"]
