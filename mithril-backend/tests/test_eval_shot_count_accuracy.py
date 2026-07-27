"""Tests for the pure (no-LLM-call) helpers in scripts/eval_shot_count_accuracy.py."""

from scripts.eval_shot_count_accuracy import _flatten_clips, _recall_candidates


def test_flatten_clips_across_scenes():
    scenes = [
        {"clips": [{"action": "a"}, {"action": "b"}]},
        {"clips": [{"action": "c"}]},
        {},  # no clips key
    ]
    flat = _flatten_clips(scenes)
    assert [c["action"] for c in flat] == ["a", "b", "c"]


def test_recall_candidates_excludes_shot_count_two():
    clips = [
        {"action": "one", "shotCount": 1, "estimatedDurationSeconds": 5, "movementSpeed": "static"},
        {"action": "two", "shotCount": 2, "estimatedDurationSeconds": 12, "movementSpeed": "run_fast"},
    ]
    result = _recall_candidates(clips, limit=10)
    assert [c["action"] for c in result] == ["one"]


def test_recall_candidates_biases_toward_longer_faster_clips():
    clips = [
        {"action": "slow_short", "estimatedDurationSeconds": 5, "movementSpeed": "static"},
        {"action": "fast_long", "estimatedDurationSeconds": 10, "movementSpeed": "erratic"},
        {"action": "mid", "estimatedDurationSeconds": 8, "movementSpeed": "walk_slow"},
    ]
    result = _recall_candidates(clips, limit=10)
    assert [c["action"] for c in result] == ["fast_long", "mid", "slow_short"]


def test_recall_candidates_respects_limit():
    clips = [{"action": str(i), "estimatedDurationSeconds": i} for i in range(10)]
    assert len(_recall_candidates(clips, limit=3)) == 3
