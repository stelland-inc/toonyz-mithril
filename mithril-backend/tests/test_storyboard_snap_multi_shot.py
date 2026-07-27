"""Regression tests for the stage-06 snap clamping multi-shot clips (#667/#668).

Stage 05 assigns a `shotCount >= 2` clip the 12s slot, but the storyboard
handler's deterministic safety net re-snapped every clip against the 5/8/10
grid, silently clamping it back to 10s before DirectionAnalysis rendered
`Shot 1:`/`Shot 2:` into it — exactly the compression the multi-shot slots
exist to prevent.
"""

from app.core.clip_duration import snap_to_grid
from app.workers.handlers.storyboard_generation import _snap_clip_lengths_to_grid


def _result(length: str, *, estimated: int | None = None, clips: int = 1) -> dict:
    clip: dict = {"length": length}
    if estimated is not None:
        clip["estimatedDurationSeconds"] = estimated
    return {"scenes": [{"clips": [dict(clip) for _ in range(clips)]}]}


def _adapted(shot_count: int, clips: int = 1) -> list[dict]:
    return [{"clips": [{"shotCount": shot_count} for _ in range(clips)]}]


# --- snap_to_grid itself -----------------------------------------------------


def test_snap_to_grid_single_shot_unchanged():
    assert snap_to_grid(12) == 10
    assert snap_to_grid(8) == 8
    assert snap_to_grid(4) == 5


def test_snap_to_grid_multi_shot_uses_multi_shot_grid():
    assert snap_to_grid(12, shot_count=2) == 12
    assert snap_to_grid(10, shot_count=2) == 12
    assert snap_to_grid(15, shot_count=2) == 15


def test_snap_to_grid_multi_shot_non_numeric_falls_back_to_multi_shot_slot():
    assert snap_to_grid(None, shot_count=2) == 12
    assert snap_to_grid("bad", shot_count=2) == 12
    assert snap_to_grid(None) == 8


# --- the handler safety net --------------------------------------------------


def test_multi_shot_clip_survives_stage_06_snap():
    result = _result("12초", estimated=12)
    changed = _snap_clip_lengths_to_grid(result, _adapted(shot_count=2))
    clip = result["scenes"][0]["clips"][0]
    assert clip["length"] == "12초"
    assert clip["estimatedDurationSeconds"] == 12
    assert changed == 0


def test_single_shot_clip_still_snaps_to_legacy_grid():
    result = _result("12초", estimated=12)
    changed = _snap_clip_lengths_to_grid(result, _adapted(shot_count=1))
    clip = result["scenes"][0]["clips"][0]
    assert clip["length"] == "10초"
    assert clip["estimatedDurationSeconds"] == 10
    assert changed == 1


def test_no_adapted_scenes_keeps_single_shot_behaviour():
    """The trailer path authors its own durations and passes no adapted scenes."""
    result = _result("12초", estimated=12)
    _snap_clip_lengths_to_grid(result)
    assert result["scenes"][0]["clips"][0]["length"] == "10초"


def test_clip_count_mismatch_skips_scene_rather_than_misaligning():
    """Storyboard split the scene into 2 clips, adaptation had 1 — indices no
    longer correspond, so the multi-shot mapping must not be applied."""
    result = _result("12초", estimated=12, clips=2)
    _snap_clip_lengths_to_grid(result, _adapted(shot_count=2, clips=1))
    for clip in result["scenes"][0]["clips"]:
        assert clip["length"] == "10초"


def test_multi_shot_maps_to_the_right_clip_within_a_scene():
    result = {"scenes": [{"clips": [
        {"length": "8초", "estimatedDurationSeconds": 8},
        {"length": "12초", "estimatedDurationSeconds": 12},
    ]}]}
    adapted = [{"clips": [{"shotCount": 1}, {"shotCount": 2}]}]
    _snap_clip_lengths_to_grid(result, adapted)
    clips = result["scenes"][0]["clips"]
    assert clips[0]["length"] == "8초"
    assert clips[1]["length"] == "12초"


def test_malformed_shot_count_degrades_to_single_shot():
    result = _result("12초", estimated=12)
    _snap_clip_lengths_to_grid(result, [{"clips": [{"shotCount": "two"}]}])
    assert result["scenes"][0]["clips"][0]["length"] == "10초"


def test_snap_is_idempotent_for_multi_shot():
    result = _result("12초", estimated=12)
    adapted = _adapted(shot_count=2)
    _snap_clip_lengths_to_grid(result, adapted)
    changed = _snap_clip_lengths_to_grid(result, adapted)
    assert changed == 0
    assert result["scenes"][0]["clips"][0]["length"] == "12초"
