"""Tests for #667: multi-shot duration grid (12/15) pinned in rebalancing."""

from app.core.clip_duration import (
    assign_clip_duration,
    rebalance_to_budget,
    apply_clip_durations,
)


def test_shot_count_two_pins_twelve_seconds_regardless_of_tier():
    assert assign_clip_duration("filler", 5, shot_count=2) == 12
    assert assign_clip_duration("core", 5, shot_count=2) == 12


def test_shot_count_one_or_absent_uses_existing_heuristic():
    assert assign_clip_duration("core", 5, shot_count=1) == 8
    assert assign_clip_duration("core", 5) == 8


def test_shot_count_three_capped_to_two_shot_slot():
    assert assign_clip_duration("standard", 5, shot_count=3) == 12


def test_rebalance_never_touches_multi_shot_clip():
    # One 12s multi-shot clip + one 10s core clip; overshoot should only ever
    # step the 10s clip down, never the pinned 12s one.
    durations = [12, 10, 10]
    tiers = ["standard", "core", "core"]
    result, _budget_info = rebalance_to_budget(durations, tiers, target_seconds=20)
    assert result[0] == 12


def test_apply_clip_durations_reads_shot_count_from_clip():
    scenes = [{
        "sceneTier": "standard",
        "clips": [
            {"estimatedDurationSeconds": 5, "shotCount": 2},
            {"estimatedDurationSeconds": 5},
        ],
    }]
    apply_clip_durations(scenes, target_duration=None)
    clips = scenes[0]["clips"]
    assert clips[0]["estimatedDurationSeconds"] == 12
    assert clips[1]["estimatedDurationSeconds"] == 8
