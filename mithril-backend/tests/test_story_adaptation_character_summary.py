"""characterSummary is derived from the part's own scenes, never the model's free text.

The model's `character_summary` listed characters absent from the part it adapted, and
the guided flow designs characters from this list — so it must be exactly the cast
that `charactersFeatured` names, scene- and clip-level, in first-appearance order.
"""

from app.workers.handlers.story_adaptation_generation import _to_camel_case_result


def _clip(index: int, featured: list[str]) -> dict:
    return {
        "clip_index": index,
        "action": "a",
        "emotional_beat": "b",
        "characters_featured": featured,
        "movement_speed": "static",
        "lighting_style": "natural",
        "estimated_duration_seconds": 5,
    }


def _raw(scenes: list[dict], model_summary: list[str]) -> dict:
    return {
        "adapted_scenes": scenes,
        "genre": "romance",
        "adaptation_notes": "",
        "estimated_total_duration": "30s",
        "character_summary": model_summary,
    }


def test_model_summary_is_ignored_in_favor_of_featured_cast() -> None:
    raw = _raw(
        [{"scene_title": "s1", "characters_featured": ["민준"], "clips": [_clip(0, ["민준", "서연"])]}],
        model_summary=["민준", "서연", "황제"],
    )
    assert _to_camel_case_result(raw)["characterSummary"] == ["민준", "서연"]


def test_cast_is_deduped_in_first_appearance_order_across_scenes() -> None:
    raw = _raw(
        [
            {"scene_title": "s1", "characters_featured": ["서연"], "clips": [_clip(0, ["서연", " 민준 "])]},
            {"scene_title": "s2", "characters_featured": [], "clips": [_clip(1, ["지호", "민준", ""])]},
        ],
        model_summary=[],
    )
    assert _to_camel_case_result(raw)["characterSummary"] == ["서연", "민준", "지호"]


def test_no_featured_characters_yields_empty_summary() -> None:
    raw = _raw(
        [{"scene_title": "s1", "characters_featured": [], "clips": [_clip(0, [])]}],
        model_summary=["황제"],
    )
    assert _to_camel_case_result(raw)["characterSummary"] == []
