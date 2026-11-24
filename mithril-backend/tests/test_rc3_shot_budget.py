"""Batch 2, intent rc3-shot-count-ignores-target-duration: shot budget and 4-10 s clip lengths."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core import rc3_video
from app.models.provider import VideoSubmitRequest
from app.prompts import rc3_templates
from app.prompts.rc3_shot_budget import (
    BUDGET_REQUEST_DURATIONS_SEC,
    RC3_SHOT_BUDGET_RULES,
    budget_report,
    over_target,
    shot_budget,
)
from app.prompts.rc3_shot_rules import RC3_ONE_FRAMING_RULES
from app.providers.seedance import SeedanceProvider
from app.workers.handlers import rc3_direction_generation as direction_handler
from tests.test_rc3_direction_handler import _process, direction_reply, env  # noqa: F401

# --- budget ------------------------------------------------------------------------------


def test_sixty_seconds_is_ten_to_fourteen_shots():
    assert shot_budget(60) == (10, 14)
    assert shot_budget(30) == (5, 7)
    assert shot_budget(5) == (1, 2)


@pytest.mark.parametrize("target", [None, 0, -5, "60", float("nan"), True])
def test_no_budget_without_a_usable_target(target):
    assert shot_budget(target) is None
    assert budget_report({"shots": []}, target) is None
    assert over_target(999, target) is False


def test_report_counts_the_direction_against_the_budget():
    # The batch 1 run: 28 shots for a 60 s target.
    over = budget_report({"shots": [{}] * 28}, 60)
    assert over == {"targetSec": 60, "low": 10, "high": 14, "shots": 28, "over": True, "under": False}
    assert budget_report({"shots": [{}] * 12}, 60)["over"] is False
    assert budget_report({"shots": [{}] * 6}, 60)["under"] is True
    assert budget_report(None, 60)["shots"] == 0


def test_over_target_is_more_than_fifteen_percent_over():
    assert over_target(69, 60) is False
    assert over_target(70, 60) is True
    assert over_target(140, 60) is True


# --- templates ---------------------------------------------------------------------------


def test_budget_templates_append_the_block_last():
    plain = rc3_templates.ACTIVE_RC3_DIRECTION_PROMPT.render()
    framed = rc3_templates.ACTIVE_RC3_DIRECTION_ONE_FRAMING_PROMPT.render()
    assert rc3_templates.ACTIVE_RC3_DIRECTION_BUDGET_PROMPT.render() == (
        plain + "\n\n" + RC3_SHOT_BUDGET_RULES
    )
    both = rc3_templates.ACTIVE_RC3_DIRECTION_ONE_FRAMING_BUDGET_PROMPT.render()
    assert both == framed + "\n\n" + RC3_SHOT_BUDGET_RULES
    assert both.index(RC3_ONE_FRAMING_RULES) < both.index(RC3_SHOT_BUDGET_RULES)
    assert "target_duration_sec" in RC3_SHOT_BUDGET_RULES


def test_direction_template_follows_the_gates():
    pick = rc3_templates.direction_template
    assert pick(False, False) is rc3_templates.ACTIVE_RC3_DIRECTION_PROMPT
    assert pick(True, False) is rc3_templates.ACTIVE_RC3_DIRECTION_ONE_FRAMING_PROMPT
    assert pick(False, True) is rc3_templates.ACTIVE_RC3_DIRECTION_BUDGET_PROMPT
    assert pick(True, True) is rc3_templates.ACTIVE_RC3_DIRECTION_ONE_FRAMING_BUDGET_PROMPT


@pytest.mark.asyncio
async def test_direction_asks_for_the_budget_and_records_the_count_with_the_gate(
    env, monkeypatch  # noqa: F811
):
    monkeypatch.setattr(direction_handler.settings, "rc3_shot_budget_enabled", True)
    monkeypatch.setattr(direction_handler.settings, "rc3_one_framing_enabled", False)
    env.runs.run["brief"] = {**env.runs.run.get("brief", {}), "target_duration_sec": 60}

    await _process(env, [direction_reply()])

    assert RC3_SHOT_BUDGET_RULES in env.provider.calls[0]["system_instruction"]
    report = env.runs.doc["shotBudget"]
    assert (report["low"], report["high"], report["targetSec"]) == (10, 14, 60)
    assert report["shots"] == len(env.runs.doc["direction"]["shots"])


@pytest.mark.asyncio
async def test_direction_has_no_budget_with_the_gate_off(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(direction_handler.settings, "rc3_shot_budget_enabled", False)
    await _process(env, [direction_reply()])
    assert RC3_SHOT_BUDGET_RULES not in env.provider.calls[0]["system_instruction"]
    assert "shotBudget" not in env.runs.doc


# --- lengths -----------------------------------------------------------------------------


def _script(estimate):
    return {"scenes": [{"scene_id": "S1", "estimated_duration_sec": estimate}]}


def _direction(n):
    return {"shots": [{"shot_id": f"SH{i}", "scene_id": "S1"} for i in range(1, n + 1)]}


def test_lengths_snap_to_any_whole_second_from_four_to_ten_with_the_budget():
    durations = BUDGET_REQUEST_DURATIONS_SEC
    assert durations == [4, 5, 6, 7, 8, 9, 10]
    # 20 s over 3 shots = 6.67 s: the grid gives 8, the budget lengths give 7.
    assert set(rc3_video.shot_lengths(_script(20), _direction(3)).values()) == {8}
    assert set(rc3_video.shot_lengths(_script(20), _direction(3), durations).values()) == {7}
    assert set(rc3_video.shot_lengths(_script(14), _direction(4), durations).values()) == {4}
    # No estimate: 5 s, as on the grid.
    assert set(rc3_video.shot_lengths(_script(None), _direction(2), durations).values()) == {5}


def test_fill_lengthens_one_second_at_a_time_with_the_budget():
    lengths = {"SH1": 4, "SH2": 4}
    shares = {"SH1": 4.5, "SH2": 4.5}
    filled, changed = rc3_video.fill_to_target(lengths, shares, 10, BUDGET_REQUEST_DURATIONS_SEC)
    assert sum(filled.values()) == 10 and set(filled.values()) == {5}
    assert changed == {"SH1": 4, "SH2": 4}
    # The grid still jumps 5 -> 8.
    grid, _ = rc3_video.fill_to_target({"SH1": 5, "SH2": 5}, shares, 11)
    assert sorted(grid.values()) == [5, 8]


def test_profile_lists_the_lengths_the_plan_may_use():
    assert rc3_video.seedance_profile()["request_durations_sec"] == [5, 8, 10]
    overlay = rc3_video.brief_overlay({}, 15, BUDGET_REQUEST_DURATIONS_SEC)
    assert overlay["provider_profile"]["request_durations_sec"] == [4, 5, 6, 7, 8, 9, 10]


# --- provider ----------------------------------------------------------------------------


def _sent_duration(**kwargs) -> int:
    response = MagicMock()
    response.status_code = 200
    response.is_success = True
    response.json.return_value = {"id": "ark-task-1"}
    client = MagicMock()
    client.post = AsyncMock(return_value=response)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    request = VideoSubmitRequest(
        prompt="p", aspect_ratio="16:9", image_url="https://cdn.example.com/s.jpg", **kwargs
    )
    with patch("app.providers.seedance.httpx.AsyncClient", return_value=client):
        asyncio.run(SeedanceProvider().submit_job(request, api_key="k"))
    call = client.post.call_args
    return (call.kwargs.get("json") or call.args[1])["duration"]


def test_seedance_sends_an_exact_length_only_when_asked_and_in_range():
    assert _sent_duration(duration=6) == 5  # snapped to the grid, as before
    assert _sent_duration(duration=6, exact_duration=True) == 6
    assert _sent_duration(duration=4, exact_duration=True) == 4
    assert _sent_duration(duration=3, exact_duration=True) == 5  # below 4: snapped
    assert _sent_duration(duration=20, exact_duration=True) == 15  # above 15: snapped


@pytest.mark.asyncio
async def test_rc3_clips_ask_for_the_plan_length_exactly(monkeypatch):
    from app.workers.handlers import rc3_clip_generation as clip_handler
    from tests import test_rc3_clip_handler as clip_tests

    clip_tests.env.__wrapped__(monkeypatch)
    await clip_handler.process_rc3_clip("clip-SH1")
    request, _ = clip_tests.FakeSeedance.instances[-1].submits[0]
    assert request.exact_duration is True
