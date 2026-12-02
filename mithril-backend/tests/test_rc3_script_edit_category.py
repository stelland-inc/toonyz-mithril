"""#1072 T1: the correction category on a script edit, behind RC3_CORRECTION_SIGNALS_ENABLED."""
# ruff: noqa: F811

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_script_jobs as route
from app.config import Settings
from app.core import rc3_corrections
from app.models.job import Rc3ScriptEditRequest  # noqa: F401
from tests.test_rc3_script_route import (  # noqa: F401  (fixtures and helpers of the existing edit tests)
    NEW_SCRIPT,
    USER,
    _edit_request,
    _records,
    edit_env,
    run_service,
)

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")


def _plain_settings(monkeypatch):
    """Defaults only (correction chips are always on since intent/1080-rc3-switches-are-too-many-to-set)."""
    monkeypatch.setattr(route, "get_settings", lambda: Settings(_env_file=None))


@pytest.mark.asyncio
async def test_category_reaches_the_service(edit_env, monkeypatch):
    _plain_settings(monkeypatch)
    await route.edit_rc3_script(_edit_request(edit_env, category="speech_level_wrong"), USER)
    assert edit_env.kwargs[0]["category"] == "speech_level_wrong"


@pytest.mark.asyncio
async def test_unknown_category_is_400_and_writes_nothing(edit_env, monkeypatch):
    _plain_settings(monkeypatch)
    with pytest.raises(HTTPException) as exc:
        await route.edit_rc3_script(_edit_request(edit_env, category="made_up"), USER)
    assert exc.value.status_code == 400 and exc.value.detail["code"] == "bad_category"
    assert edit_env.calls == []


@pytest.mark.asyncio
async def test_record_carries_category_only_when_given(run_service):
    await run_service.apply_script_edit(
        "p", "r", "d0", NEW_SCRIPT, {"scriptDigest": "d1"}, _records("text"),
        {"id": "u1", "name": "PD"}, "r", category="invented",
    )
    assert run_service.ref.data["edits"][0]["category"] == "invented"

    await run_service.apply_script_edit(
        "p", "r", "d1", NEW_SCRIPT, {"scriptDigest": "d2"}, _records("text"), {"id": "u1", "name": "PD"}, "r"
    )
    assert "category" not in run_service.ref.data["edits"][1]


def test_categories_are_the_spec_list():
    assert len(rc3_corrections.CATEGORIES) == 14
    assert rc3_corrections.is_category("voice_off") and not rc3_corrections.is_category("nope")
    assert not rc3_corrections.is_category(None)
    assert rc3_corrections.CANDIDATE_EXCLUDED <= set(rc3_corrections.CATEGORIES)
