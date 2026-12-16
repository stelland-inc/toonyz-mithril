"""#1053 plan step 6: the RC3 submit gate. OFF = no change; ON = 402 before any job doc."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.api import rc3_spend
from app.core.credit_limit import FRAME_USD
from app.api.deps import CurrentUser, get_current_user
from app.api.routes import rc3_script_jobs

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")


def _settings(enabled: bool):
    return patch.object(rc3_spend, "get_settings", return_value=SimpleNamespace(credit_limit_enabled=enabled))


@pytest.fixture(autouse=True)
def _nothing_running():
    """#1053 step 16: no unfinished jobs unless a test sets ``committed``."""
    mock = AsyncMock(return_value=0.0)
    with patch.object(rc3_spend, "committed_usd", mock):
        yield mock


def _credits(doc: dict | None, admin: bool = False):
    svc = MagicMock()
    svc.is_admin = AsyncMock(return_value=admin)
    svc.get_user_summary = AsyncMock(return_value=doc or {})
    return patch.object(rc3_spend, "get_credits_service", return_value=svc), svc


@pytest.mark.asyncio
async def test_gate_off_does_nothing_and_reads_nothing():
    cm, svc = _credits(None)
    with _settings(False), cm:
        await rc3_spend.enforce_spend("u", "rc3_clip", AsyncMock())
    svc.is_admin.assert_not_called()
    svc.get_user_summary.assert_not_called()


@pytest.mark.asyncio
async def test_no_grant_is_refused_with_no_credits():
    cm, _ = _credits({"total_used_usd": 3.0})
    with _settings(True), cm, pytest.raises(HTTPException) as exc:
        await rc3_spend.enforce_spend("u", "rc3_script")
    assert exc.value.status_code == 402
    assert exc.value.detail["code"] == "no_credits"
    assert exc.value.detail["balanceUsd"] is None


@pytest.mark.asyncio
async def test_low_balance_is_refused_with_amounts():
    cm, _ = _credits({"granted_usd": 0.05})
    with _settings(True), cm, pytest.raises(HTTPException) as exc:
        await rc3_spend.enforce_spend("u", "rc3_script")
    detail = exc.value.detail
    assert exc.value.status_code == 402 and detail["code"] == "balance_too_low"
    assert detail["balanceUsd"] == pytest.approx(0.05)
    assert detail["estimateUsd"] == pytest.approx(0.17)
    assert "$0.05" in detail["message"]


@pytest.mark.asyncio
async def test_enough_balance_passes():
    cm, _ = _credits({"granted_usd": 5.0})
    with _settings(True), cm:
        await rc3_spend.enforce_spend("u", "rc3_script")


@pytest.mark.asyncio
async def test_admin_passes_with_no_grant_and_skips_ctx():
    cm, svc = _credits(None, admin=True)
    loader = AsyncMock(return_value={})
    with _settings(True), cm:
        await rc3_spend.enforce_spend("u", "rc3_clip", loader)
    loader.assert_not_called()
    svc.get_user_summary.assert_not_called()


@pytest.mark.asyncio
async def test_cut_is_never_checked():
    cm, svc = _credits(None)
    with _settings(True), cm:
        await rc3_spend.enforce_spend("u", "rc3_cut")
    svc.is_admin.assert_not_called()


@pytest.mark.asyncio
async def test_a_storyboard_is_checked_for_its_text_and_the_started_frames_for_their_count():
    # 2026-12-17: the storyboard's check covered 40 frames it fanned out; it draws none now, and the frames a person
    # starts are checked together when they start them.
    cm, _ = _credits({"granted_usd": 1.0})
    with _settings(True), cm:
        await rc3_spend.enforce_spend("u", "rc3_storyboard")
        with pytest.raises(HTTPException) as exc:
            await rc3_spend.enforce_spend("u", "rc3_frame", {"count": 40})
    assert exc.value.status_code == 402 and exc.value.detail["estimateUsd"] == pytest.approx(40 * FRAME_USD)


@pytest.mark.asyncio
async def test_clip_estimate_uses_plan_duration():
    cm, _ = _credits({"granted_usd": 0.5})
    with _settings(True), cm, pytest.raises(HTTPException) as exc:
        await rc3_spend.enforce_spend("u", "rc3_clip", {"duration_sec": 5})
    assert exc.value.detail["estimateUsd"] == pytest.approx(5 * 0.121968)


@pytest.mark.asyncio
async def test_clip_ctx_reads_the_planned_seconds():
    plan = {"plan": {"jobs": [{"shot_ids": ["s1"], "request_duration_sec": 8}]}}
    runs = MagicMock()
    runs.get_video_plan = AsyncMock(return_value=plan)
    req = SimpleNamespace(
        project_id="p", run_id="r", direction_id="d", storyboard_id="sb", plan_id="pl", shot_id="s1"
    )
    with patch.object(rc3_spend, "get_rc3_run_service", return_value=runs):
        assert await rc3_spend.clip_ctx(req)() == {"duration_sec": 8.0}
        req.shot_id = "missing"
        assert await rc3_spend.clip_ctx(req)() == {"duration_sec": 0.0}


def test_refused_submit_creates_no_job_doc():
    app = FastAPI()
    app.include_router(rc3_script_jobs.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(uid="u")
    jobs = MagicMock()
    jobs.create_rc3_script_job = AsyncMock()
    cm, _ = _credits({"granted_usd": 0.01})
    body = {"project_id": "p", "text": "hello", "brief": {}}
    with _settings(True), cm, patch.object(rc3_script_jobs, "get_job_queue_service", return_value=jobs):
        res = TestClient(app).post("/rc3-script-jobs/submit", json=body)
    assert res.status_code == 402
    assert res.json()["detail"]["code"] == "balance_too_low"
    jobs.create_rc3_script_job.assert_not_called()


@pytest.mark.asyncio
async def test_jobs_still_running_are_held_against_the_balance(_nothing_running):
    """Step 16 B2: $0.86 left and one clip ($0.61) rendering, so a second $0.61 clip is refused."""
    _nothing_running.return_value = 0.60984
    cm, _ = _credits({"granted_usd": 0.86})
    with _settings(True), cm, pytest.raises(HTTPException) as exc:
        await rc3_spend.enforce_spend("u", "rc3_clip", AsyncMock(return_value={"duration_sec": 5.0}))
    detail = exc.value.detail
    assert detail["code"] == "balance_too_low"
    assert detail["balanceUsd"] == pytest.approx(0.86)
    assert detail["committedUsd"] == pytest.approx(0.60984)
    assert detail["estimateUsd"] == pytest.approx(0.60984)
    assert "held by jobs still running" in detail["message"]
    _nothing_running.assert_awaited_once_with("u")


@pytest.mark.asyncio
async def test_no_grant_does_not_read_running_jobs(_nothing_running):
    cm, _ = _credits({"total_used_usd": 3.0})
    with _settings(True), cm, pytest.raises(HTTPException):
        await rc3_spend.enforce_spend("u", "rc3_script")
    _nothing_running.assert_not_called()
