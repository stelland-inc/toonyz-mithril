"""Tests for backgroundId slug -> numeric normalization in the storyboard handler.

The storyboard prompt lets the model reuse ID-Converter location codes directly
as the backgroundId location (e.g. "L_HANGYEOUL_NEWLYWED_HOME-3"). The rest of
the pipeline and the frontend expect the numeric "{location}-{angle}" scheme.
_normalize_background_ids maps each distinct location key to a number while
preserving cross-part consistency by seeding from the detected-locations order.
"""

import pytest

from app.services.firestore import LocationRegistryService
from app.workers.handlers import storyboard_generation as handler
from app.workers.handlers.storyboard_generation import (
    _collect_background_location_keys,
    _fix_background_id_conflicts,
    _normalize_background_ids,
    _split_background_id,
)


class _FakeRegistry:
    """In-memory stand-in with the real pure rules: `_apply` and `_reserve`."""

    def __init__(self):
        self.doc: dict = {}
        self.reserve_calls = 0

    @property
    def slugs(self) -> dict:
        return self.doc.get("slugs", {})

    async def allocate(self, series_id, raw_keys):
        keys = [k for k in dict.fromkeys(raw_keys) if k and not k.isdigit()]
        if not series_id or not keys:
            return {}
        result, update = LocationRegistryService._apply(self.doc, keys)
        if update is not None:
            self.doc.update(update)
        return result

    async def reserve(self, series_id, count):
        self.reserve_calls += 1
        if not series_id or count <= 0:
            return []
        numbers, update = LocationRegistryService._reserve(self.doc, count)
        self.doc.update(update)
        return numbers


def _clip(**fields):
    return dict(fields)


def _result(clips):
    return {"scenes": [{"sceneTitle": "s", "clips": clips}]}


def test_split_handles_slug_and_numeric_and_missing_angle():
    assert _split_background_id("1-3") == ("1", "3")
    assert _split_background_id("L_HANGYEOUL_NEWLYWED_HOME-3") == (
        "L_HANGYEOUL_NEWLYWED_HOME",
        "3",
    )
    # No trailing angle -> default Front View angle "1".
    assert _split_background_id("L_HOME") == ("L_HOME", "1")
    assert _split_background_id("") is None
    assert _split_background_id("   ") is None


def test_slug_ids_mapped_to_numbers_with_angles_preserved():
    detected = [
        {"id": "L_HANGYEOUL_NEWLYWED_HOME"},
        {"id": "L_CAFE_DOWNTOWN"},
    ]
    result = _result(
        [
            _clip(backgroundId="L_CAFE_DOWNTOWN-5", backgroundIdA="L_CAFE_DOWNTOWN-1"),
            _clip(backgroundId="L_HANGYEOUL_NEWLYWED_HOME-3"),
        ]
    )
    rewritten, _ = _normalize_background_ids(result, detected)

    clips = result["scenes"][0]["clips"]
    # Seeded from detected order: HOME -> 1, CAFE -> 2. Angles untouched.
    assert clips[0]["backgroundId"] == "2-5"
    assert clips[0]["backgroundIdA"] == "2-1"
    assert clips[1]["backgroundId"] == "1-3"
    assert rewritten == 3


def test_same_location_maps_to_same_number_across_parts():
    # detected_locations is the full-novel list passed identically to each part,
    # so the same slug must resolve to the same number regardless of which parts
    # actually reference it.
    detected = [{"id": "L_A"}, {"id": "L_B"}, {"id": "L_C"}]

    part1 = _result([_clip(backgroundId="L_C-2"), _clip(backgroundId="L_A-1")])
    part2 = _result([_clip(backgroundId="L_C-7")])
    _normalize_background_ids(part1, detected)
    _normalize_background_ids(part2, detected)

    # L_C is index 2 in the list -> 3 in both parts.
    assert part1["scenes"][0]["clips"][0]["backgroundId"] == "3-2"
    assert part2["scenes"][0]["clips"][0]["backgroundId"] == "3-7"
    # L_A is index 0 -> 1.
    assert part1["scenes"][0]["clips"][1]["backgroundId"] == "1-1"


def test_unlisted_slug_appended_after_detected():
    detected = [{"id": "L_A"}]
    result = _result([_clip(backgroundId="L_A-1"), _clip(backgroundId="L_INVENTED-4")])
    _normalize_background_ids(result, detected)
    clips = result["scenes"][0]["clips"]
    assert clips[0]["backgroundId"] == "1-1"
    assert clips[1]["backgroundId"] == "2-4"


def test_numeric_ids_are_left_unchanged_and_idempotent():
    result = _result(
        [
            _clip(backgroundId="1-3"),
            _clip(backgroundId="2-6"),
            _clip(backgroundId="1-1"),
        ]
    )
    rewritten, _ = _normalize_background_ids(result, None)
    assert rewritten == 0
    clips = result["scenes"][0]["clips"]
    assert [c["backgroundId"] for c in clips] == ["1-3", "2-6", "1-1"]

    # Running again is a no-op (already numeric).
    assert _normalize_background_ids(result, None)[0] == 0


def test_seed_map_wins_over_detected_locations_order():
    # seed_map stands in for the series registry (#769) — its numbers must be
    # used as-is, even when they disagree with detected_locations' order.
    detected = [{"id": "L_A"}, {"id": "L_B"}]
    seed_map = {"L_A": 7, "L_B": 3}
    result = _result([_clip(backgroundId="L_A-1"), _clip(backgroundId="L_B-2")])

    rewritten, location_to_number = _normalize_background_ids(
        result, detected, seed_map=seed_map
    )

    clips = result["scenes"][0]["clips"]
    assert clips[0]["backgroundId"] == "7-1"
    assert clips[1]["backgroundId"] == "3-2"
    assert rewritten == 2
    assert location_to_number == {"L_A": 7, "L_B": 3}


def test_key_absent_from_seed_map_falls_back_to_local_numbering():
    seed_map = {"L_A": 5}
    result = _result([_clip(backgroundId="L_A-1"), _clip(backgroundId="L_NEW-2")])

    _rewritten, location_to_number = _normalize_background_ids(
        result, None, seed_map=seed_map
    )

    clips = result["scenes"][0]["clips"]
    assert clips[0]["backgroundId"] == "5-1"
    # L_NEW isn't in seed_map, so it claims the first free local number.
    assert clips[1]["backgroundId"] == "1-2"
    assert location_to_number["L_A"] == 5
    assert location_to_number["L_NEW"] == 1


def test_collect_background_location_keys_first_appearance_order():
    detected = [{"id": "L_B"}]
    result = _result(
        [
            _clip(backgroundId="L_A-1", backgroundIdA="L_C-2"),
            _clip(backgroundId="L_B-1"),
        ]
    )
    assert _collect_background_location_keys(result, detected) == ["L_B", "L_A", "L_C"]


def test_fix_background_id_conflicts_mints_new_key_not_slug_or_number():
    # #985: the split is a __NEW key. A job-local number would collide with a number
    # the registry already owns for a different room in another episode (#769 B1-b);
    # a slug (L_CAFE__SPLIT1) joined the same key in another project, a different room.
    result = _result(
        [
            _clip(backgroundId="L_CAFE-1", backgroundPrompt="A cozy cafe interior. Warm light."),
            _clip(backgroundId="L_CAFE-1", backgroundPrompt="A dark cave entrance. Cold wind."),
        ]
    )
    fixed = _fix_background_id_conflicts(result)
    assert fixed == 1
    clips = result["scenes"][0]["clips"]
    assert clips[0]["backgroundId"] == "L_CAFE-1"
    assert clips[1]["backgroundId"] == "__NEW_SPLIT1-1"
    # The key is collected so the handler can reserve a number for it.
    assert "__NEW_SPLIT1" in _collect_background_location_keys(result, None)


def test_fix_background_id_conflicts_keeps_angle_variants_in_sync():
    result = _result(
        [
            _clip(
                backgroundId="L_CAFE-1",
                backgroundIdA="L_CAFE-2",
                backgroundPrompt="A cozy cafe interior. Warm light.",
            ),
            _clip(
                backgroundId="L_CAFE-1",
                backgroundIdA="L_CAFE-2",
                backgroundPrompt="A dark cave entrance. Cold wind.",
            ),
        ]
    )
    _fix_background_id_conflicts(result)
    moved = result["scenes"][0]["clips"][1]
    assert moved["backgroundId"] == "__NEW_SPLIT1-1"
    assert moved["backgroundIdA"] == "__NEW_SPLIT1-2"


def test_no_series_job_leaves_existing_numeric_ids_alone():
    # Regression (#769): a job with no series gets an empty map from the registry
    # and must fall through to local numbering, which preserves numeric ids.
    # Seeding it with sequential numbers instead renumbered "2-6" -> "1-6" and
    # pointed clips at background sheets rendered for a different location.
    result = _result(
        [
            _clip(backgroundId="2-6"),
            _clip(backgroundId="1-3"),
        ]
    )
    rewritten, _ = _normalize_background_ids(result, None, seed_map={})
    assert rewritten == 0
    assert [c["backgroundId"] for c in result["scenes"][0]["clips"]] == ["2-6", "1-3"]


def test_numeric_conflict_split_mints_new_key_with_its_angle():
    result = _result(
        [
            _clip(backgroundId="3-2", backgroundPrompt="A cozy cafe interior. Warm light."),
            _clip(backgroundId="3-2", backgroundPrompt="A dark cave entrance. Cold wind."),
        ]
    )
    assert _fix_background_id_conflicts(result) == 1
    assert result["scenes"][0]["clips"][1]["backgroundId"] == "__NEW_SPLIT1-2"


def test_two_different_splits_get_two_keys():
    result = _result(
        [
            _clip(backgroundId="L_A-1", backgroundPrompt="A cozy cafe interior. Warm light."),
            _clip(backgroundId="L_A-1", backgroundPrompt="A dark cave entrance. Cold wind."),
            _clip(backgroundId="L_A-1", backgroundPrompt="A busy train station. Noise."),
        ]
    )
    assert _fix_background_id_conflicts(result) == 2
    ids = [c["backgroundId"] for c in result["scenes"][0]["clips"]]
    assert ids == ["L_A-1", "__NEW_SPLIT1-1", "__NEW_SPLIT2-1"]


def test_split_without_series_is_numbered_locally_above_existing_numbers():
    result = _result(
        [
            _clip(backgroundId="L_A-1", backgroundPrompt="A cozy cafe interior. Warm light."),
            _clip(backgroundId="L_A-1", backgroundPrompt="A dark cave entrance. Cold wind."),
            _clip(backgroundId="L_B-1", backgroundPrompt="A rooftop at night. Wind."),
        ]
    )
    _fix_background_id_conflicts(result)
    _normalize_background_ids(result, [{"id": "L_A"}, {"id": "L_B"}], seed_map={})
    ids = [c["backgroundId"] for c in result["scenes"][0]["clips"]]
    assert ids == ["1-1", "3-1", "2-1"]


@pytest.mark.asyncio
async def test_split_key_gets_a_reserved_number_and_never_a_slug(monkeypatch):
    registry = _FakeRegistry()
    monkeypatch.setattr(handler, "get_location_registry_service", lambda: registry)

    keys = ["L_A", "__NEW_SPLIT1", "__NEW_SPLIT2", "L_B"]
    seed = await handler._allocate_location_numbers("series-1", keys)

    assert seed == {"L_A": 1, "L_B": 2, "__NEW_SPLIT1": 3, "__NEW_SPLIT2": 4}
    assert "__NEW_SPLIT1" not in registry.slugs and "__NEW_SPLIT2" not in registry.slugs


@pytest.mark.asyncio
async def test_job_without_series_gets_no_reserved_numbers(monkeypatch):
    registry = _FakeRegistry()
    monkeypatch.setattr(handler, "get_location_registry_service", lambda: registry)

    seed = await handler._allocate_location_numbers(None, ["L_A", "__NEW_SPLIT1"])

    assert seed == {}


@pytest.mark.asyncio
async def test_no_split_means_no_reserve_call(monkeypatch):
    registry = _FakeRegistry()
    monkeypatch.setattr(handler, "get_location_registry_service", lambda: registry)

    seed = await handler._allocate_location_numbers("series-1", ["L_A", "L_B", "5"])

    assert seed == {"L_A": 1, "L_B": 2}
    assert registry.reserve_calls == 0


@pytest.mark.asyncio
async def test_non_split_numbering_is_the_registry_numbering_as_before(monkeypatch):
    registry = _FakeRegistry()
    monkeypatch.setattr(handler, "get_location_registry_service", lambda: registry)

    keys = ["L_B", "L_A"]
    assert await handler._allocate_location_numbers("series-1", keys) == await _FakeRegistry().allocate(
        "series-1", keys
    )
