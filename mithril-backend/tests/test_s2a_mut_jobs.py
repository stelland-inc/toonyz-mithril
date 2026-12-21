"""S2-A mutation remediation for the job wiring (the 06 handler's ``shotFacts.transient``; campaign on 688669d22).
CD-106's neutral fixture. Offline and $0."""

from __future__ import annotations

import pytest

from tests.test_s2a_request_fixes import _jobs_on, chain, registered  # noqa: F401

PHONE = [{"sceneId": "SCENE_03", "prop": "prop_phone", "from": "phone with its screen lit", "to": "phone",
          "dropped": ["with its screen lit"]}]


async def _video(monkeypatch, on: bool) -> dict:
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import video_job

    state = video_job(monkeypatch, False, False)
    chain(state.runs.direction)
    _jobs_on(monkeypatch, handler, on=on)
    result = await handler.process_rc3_video_request("plan-1")
    assert result["status"] == "completed", state.queue.failures
    return next(w["shotFacts"] for w in state.runs.writes if "shotFacts" in w)


@pytest.mark.asyncio
async def test_the_video_plan_records_what_a3_dropped(monkeypatch, registered):  # noqa: F811
    record = await _video(monkeypatch, True)
    assert record["transient"] == PHONE
    assert set(record) == {"shots", "skipped", "transient"}


@pytest.mark.asyncio
async def test_the_video_plan_has_no_record_with_the_switch_off(monkeypatch, registered):  # noqa: F811
    assert set(await _video(monkeypatch, False)) == {"shots", "skipped"}
