"""Surviving mutants of ``rc3_inflight`` (bugfix mutation run 2, 2026-12-17): what an account's unfinished RC3 jobs hold
against its balance. Invented data only. Offline and $0: Firestore and the run service are fakes."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core import credit_limit
from app.core.credit_limit import FRAME_USD, JOB_ESTIMATE_USD
from app.services import rc3_inflight
from tests.test_rc3_inflight import _db, runs  # noqa: F401 - the run service fake is a fixture

LOGGER = "app.services.rc3_inflight"


def _bare(job_id: str, **fields):
    """A job document exactly as given: no ``created_at`` unless one is passed."""
    return SimpleNamespace(id=job_id, to_dict=lambda: dict(fields))


@pytest.mark.asyncio
async def test_a_job_with_no_start_time_is_counted(monkeypatch, runs):  # noqa: F811
    """A job whose ``created_at`` is missing or unreadable cannot be shown stuck: it holds its estimate."""
    db, _ = _db([_bare("s1", type="rc3_script"), _bare("s2", type="rc3_script", created_at="not a time")])
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)

    assert await rc3_inflight.committed_usd("u") == pytest.approx(2 * JOB_ESTIMATE_USD["rc3_script"])


@pytest.mark.asyncio
async def test_a_job_type_the_check_never_asks_about_holds_nothing_whatever_its_price(monkeypatch, runs):  # noqa: F811
    """``UNCHECKED_JOB_TYPES`` is left out by type, not by happening to cost nothing today."""
    monkeypatch.setitem(credit_limit.JOB_ESTIMATE_USD, "rc3_cut", 1.0)
    db, _ = _db([_bare("cut", type="rc3_cut", created_at=datetime.now(UTC)),
                 _bare("s1", type="rc3_script", created_at=datetime.now(UTC))])
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)

    assert await rc3_inflight.committed_usd("u") == pytest.approx(JOB_ESTIMATE_USD["rc3_script"])


@pytest.mark.asyncio
async def test_the_total_is_rounded_to_six_places(monkeypatch, runs):  # noqa: F811
    def estimate(job_type, ctx=None):
        return 0.1234567 if job_type == "rc3_script" else 0.0

    monkeypatch.setattr(credit_limit, "estimate_usd", estimate)
    db, _ = _db([_bare("s1", type="rc3_script", created_at=datetime.now(UTC))])
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)

    assert await rc3_inflight.committed_usd("u") == 0.123457


@pytest.mark.asyncio
async def test_an_unreadable_queue_is_logged_with_its_traceback(monkeypatch, runs, caplog):  # noqa: F811
    db, _ = _db(error=RuntimeError("index missing"))
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert await rc3_inflight.committed_usd("user-7") == 0.0

    records = [r for r in caplog.records if r.name == LOGGER]
    assert [r.getMessage() for r in records] == ["[RC3-SPEND] unfinished jobs unreadable for user-7; counting none"]
    assert records[0].levelno == logging.WARNING
    assert records[0].exc_info is not None and isinstance(records[0].exc_info[1], RuntimeError)


@pytest.mark.asyncio
async def test_unreadable_waiting_keyframes_are_logged_with_their_traceback(monkeypatch, runs, caplog):  # noqa: F811
    db, _ = _db([_bare("a", type="rc3_frame", project_id="p", rc3_run_id="r", rc3_direction_id="d",
                       rc3_storyboard_id="board-1", rc3_shot_id="A", rc3_chain=True, created_at=datetime.now(UTC))])
    runs.get_direction = AsyncMock(return_value={"direction": {}})
    runs.list_frames = AsyncMock(side_effect=RuntimeError("frames gone"))
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert await rc3_inflight.committed_usd("u") == round(FRAME_USD, 6)  # the job itself; nothing ahead of it

    records = [r for r in caplog.records if r.name == LOGGER]
    assert [r.getMessage() for r in records] == [
        "[RC3-SPEND] the keyframes waiting in board-1 are unreadable; counting none"]
    assert records[0].exc_info is not None and isinstance(records[0].exc_info[1], RuntimeError)
