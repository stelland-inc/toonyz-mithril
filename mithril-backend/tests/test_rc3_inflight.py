"""#1053 step 16: what an account's unfinished RC3 jobs hold against its balance."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.credit_limit import FRAME_USD, JOB_ESTIMATE_USD, clip_estimate_usd
from app.services import rc3_inflight

NOW = datetime.now(UTC)


def _doc(job_id: str, **fields):
    return SimpleNamespace(id=job_id, to_dict=lambda: {"created_at": NOW.isoformat(), **fields})


def _db(docs=None, error: Exception | None = None):
    async def stream():
        if error:
            raise error
        for doc in docs or []:
            yield doc

    query = MagicMock()
    query.where.return_value = query
    query.stream = stream
    db = MagicMock()
    db.collection.return_value = query
    return db, query


def _plan(duration: float):
    return {"plan": {"jobs": [{"shot_ids": ["SH1"], "request_duration_sec": duration}]}}


CLIP = dict(
    type="rc3_clip", project_id="p", rc3_run_id="r", rc3_direction_id="d",
    rc3_storyboard_id="s", rc3_plan_id="plan1", rc3_shot_id="SH1",
)


@pytest.fixture
def runs(monkeypatch):
    service = MagicMock()
    service.get_video_plan = AsyncMock(return_value=_plan(5.0))
    monkeypatch.setattr(rc3_inflight, "get_rc3_run_service", lambda: service)
    return service


@pytest.mark.asyncio
async def test_sums_unfinished_rc3_jobs_and_reads_each_plan_once(monkeypatch, runs):
    db, query = _db([
        _doc("c1", **CLIP),
        _doc("c2", **CLIP),
        _doc("f1", type="rc3_frame"),
        _doc("s1", type="rc3_script"),
        _doc("x1", type="story_adaptation"),  # not RC3
        _doc("cut", type="rc3_cut"),  # free
    ])
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)

    total = await rc3_inflight.committed_usd("u")

    expected = 2 * clip_estimate_usd(5.0) + FRAME_USD + JOB_ESTIMATE_USD["rc3_script"]
    assert total == pytest.approx(expected)
    runs.get_video_plan.assert_awaited_once_with("p", "r", "d", "s", "plan1")
    where = [call.args for call in query.where.call_args_list]
    assert ("user_id", "==", "u") in where
    assert ("status", "in", rc3_inflight.UNFINISHED) in where


@pytest.mark.asyncio
async def test_leaves_out_the_asking_job_and_stuck_jobs(monkeypatch, runs):
    old = (NOW - rc3_inflight.STUCK_AFTER - timedelta(minutes=1)).isoformat()
    db, _ = _db([
        _doc("me", **CLIP),
        _doc("stuck", type="rc3_frame", created_at=old),
        _doc("f1", type="rc3_frame", created_at=NOW),  # Firestore timestamp form
    ])
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)

    assert await rc3_inflight.committed_usd("u", exclude_job_id="me") == pytest.approx(FRAME_USD)


@pytest.mark.asyncio
async def test_unreadable_plan_counts_the_longest_clip(monkeypatch, runs):
    runs.get_video_plan.side_effect = RuntimeError("boom")
    db, _ = _db([_doc("c1", **CLIP)])
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)

    assert await rc3_inflight.committed_usd("u") == pytest.approx(clip_estimate_usd(rc3_inflight.MAX_CLIP_SEC))


@pytest.mark.asyncio
async def test_query_error_counts_nothing(monkeypatch, runs):
    db, _ = _db(error=RuntimeError("index missing"))
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)

    assert await rc3_inflight.committed_usd("u") == 0.0


@pytest.mark.asyncio
async def test_direction_test_video_jobs_are_held(monkeypatch, runs):
    """#1165: an unfinished `direction-test` video job counts at its estimate; nothing else of type video does."""
    old = (NOW - rc3_inflight.STUCK_AFTER - timedelta(minutes=1)).isoformat()
    db, _ = _db([
        _doc("t1", type="video", project_id="direction-test", duration=8),
        _doc("t2", type="video", project_id="direction-test", duration=5),
        _doc("other", type="video", project_id="some-project", duration=10),
        _doc("stuck", type="video", project_id="direction-test", duration=10, created_at=old),
    ])
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)

    total = await rc3_inflight.committed_usd("u")

    assert total == pytest.approx(clip_estimate_usd(8) + clip_estimate_usd(5))
    assert await rc3_inflight.committed_usd("u", exclude_job_id="t1") == pytest.approx(clip_estimate_usd(5))


@pytest.mark.asyncio
async def test_finished_direction_test_job_is_not_asked_for(monkeypatch, runs):
    """Finished jobs never reach the sum: the query asks only for unfinished statuses."""
    db, query = _db([])
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: db)

    assert await rc3_inflight.committed_usd("u") == 0.0
    assert ("status", "in", rc3_inflight.UNFINISHED) in [c.args for c in query.where.call_args_list]
    assert "completed" not in rc3_inflight.UNFINISHED
