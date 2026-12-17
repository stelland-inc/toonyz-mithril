"""Stream C: the Step 6 video request handler sizes a direction made with the beat allocation from it (switch on only).

Invented stories only; every provider is a fake; $0.
"""

from __future__ import annotations

import pytest

from tests.test_rc3_video_request_handler import (  # noqa: F401
    _process,
    env,
    generation_reply,
    handler,
)

RECORD = {"scenes": [{"sceneId": "SC1", "rank": 3, "protected": True, "climax": True, "seconds": 6, "shots": 1,
                      "shotLengthsSec": [6]}]}


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_step6_sizes_from_the_allocation_only_with_the_switch(env, monkeypatch, on):  # noqa: F811
    env.runs.run["brief"] = {**env.runs.run["brief"], "target_duration_sec": 6}
    env.runs.direction["beatAllocation"] = RECORD
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", on)
    await _process(env, [generation_reply()])
    doc = env.runs.doc
    if on:
        assert doc["totalSec"] == 6 and doc["plan"]["jobs"][0]["request_duration_sec"] == 6
        assert doc["beatFit"]["withinTolerance"] and doc["beatFit"]["protectedShots"] == ["SH1"]
    else:
        # Off: the script's 8 s estimate, as before, and no record.
        assert doc["totalSec"] == 8 and "beatFit" not in doc
    assert doc["planChecks"] == []


@pytest.mark.asyncio
async def test_step6_without_a_stored_allocation_is_unchanged_with_the_switch_on(env, monkeypatch):  # noqa: F811
    env.runs.run["brief"] = {**env.runs.run["brief"], "target_duration_sec": 10}
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", True)
    await _process(env, [generation_reply()])
    doc = env.runs.doc
    assert (doc["totalSec"], doc["lengthsFilled"]) == (10, {"SH1": 8}) and "beatFit" not in doc


@pytest.mark.asyncio
async def test_step6_fills_a_short_allocated_plan_to_the_target(env, monkeypatch):  # noqa: F811
    env.runs.run["brief"] = {**env.runs.run["brief"], "target_duration_sec": 9}
    env.runs.direction["beatAllocation"] = {"scenes": [{**RECORD["scenes"][0], "seconds": 5}]}
    monkeypatch.setattr(handler.settings, "rc4_beat_shot_allocation_enabled", True)
    await _process(env, [generation_reply()])
    doc = env.runs.doc
    assert doc["totalSec"] == 9 and doc["beatFit"]["filled"] == {"SH1": 5} and doc["planChecks"] == []
