"""#988: the builder stores the clamped shots as `shotsA-D`, `[]` when a variant has none."""

from app.core.direction_analysis import build_direction_analysis_result

_TWO = [
    {"shot_index": 1, "action": " he draws ", "camera": " MS fixed "},
    {"shot_index": 2, "action": "cut to CU, the blade lands", "camera": "CU fixed"},
]
_BEATS = [{"t": 0, "action": "he draws"}, {"t": 4, "action": "the blade lands"}]


def _build(**over):
    return build_direction_analysis_result({"style_mood": "m", **over}, clip_seconds=12)


def test_shots_stored_per_variant_without_shot_index():
    doc = _build(shots_a=_TWO, shots_c=_TWO)["doc"]
    expected = [
        {"action": "he draws", "camera": "MS fixed"},
        {"action": "cut to CU, the blade lands", "camera": "CU fixed"},
    ]
    assert doc["shotsA"] == expected
    assert doc["shotsC"] == expected
    assert doc["shotsB"] == [] and doc["shotsD"] == []


def test_non_multi_shot_clips_store_empty_lists_in_both_branches():
    for doc in (_build()["doc"], _build(beats=_BEATS)["doc"]):
        assert all(doc[f"shots{v}"] == [] for v in "ABCD")


def test_single_leftover_shot_is_not_stored():
    one = [{"shot_index": 1, "action": "he draws", "camera": "MS"}, {"shot_index": 2, "action": " ", "camera": ""}]
    built = _build(shots_a=one)
    assert built["doc"]["shotsA"] == []
    assert built["shots_a"] is None


def test_shots_a_return_value_is_unchanged():
    built = _build(shots_a=_TWO)
    assert built["shots_a"] == _TWO  # raw dicts, shot_index kept: final_shot's input
