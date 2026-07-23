"""Tests for the production grammar resolver."""

import pytest

from app.core.production_grammar import (
    LIGHTING_STYLE_FRAGMENTS,
    LOCATION_FRAGMENTS,
    MOVEMENT_SPEED_FRAGMENTS,
    TIME_OF_DAY_FRAGMENTS,
    WEATHER_FRAGMENTS,
    resolve,
)


@pytest.mark.parametrize("tag", list(MOVEMENT_SPEED_FRAGMENTS.keys()))
def test_movement_speed_tags_resolve_to_non_empty_fragment(tag: str) -> None:
    result = resolve("movement_speed", tag)

    assert isinstance(result, str)
    assert result != ""


@pytest.mark.parametrize("tag", list(LIGHTING_STYLE_FRAGMENTS.keys()))
def test_lighting_style_tags_resolve_to_non_empty_fragment(tag: str) -> None:
    result = resolve("lighting_style", tag)

    assert isinstance(result, str)
    assert result != ""


@pytest.mark.parametrize("tag", list(LOCATION_FRAGMENTS.keys()))
def test_location_tags_resolve_to_non_empty_fragment(tag: str) -> None:
    result = resolve("location", tag)

    assert isinstance(result, str)
    assert result != ""


@pytest.mark.parametrize("tag", list(TIME_OF_DAY_FRAGMENTS.keys()))
def test_time_of_day_tags_resolve_to_non_empty_fragment(tag: str) -> None:
    result = resolve("time_of_day", tag)

    assert isinstance(result, str)
    assert result != ""


@pytest.mark.parametrize("tag", [tag for tag in WEATHER_FRAGMENTS.keys() if tag != "none"])
def test_weather_tags_resolve_to_non_empty_fragment(tag: str) -> None:
    result = resolve("weather", tag)

    assert isinstance(result, str)
    assert result != ""


def test_weather_none_tag_resolves_to_empty_string() -> None:
    assert resolve("weather", "none") == ""


def test_unknown_tag_in_known_dimension_returns_empty_string() -> None:
    assert resolve("movement_speed", "teleport") == ""
    assert resolve("lighting_style", "moonlight") == ""
    assert resolve("location", "underwater") == ""
    assert resolve("time_of_day", "midnight") == ""
    assert resolve("weather", "hail") == ""


def test_unknown_dimension_returns_empty_string() -> None:
    assert resolve("camera_focus", "walk_slow") == ""
    assert resolve("bogus_dimension", "run_fast") == ""


def test_none_tag_returns_empty_string() -> None:
    assert resolve("movement_speed", None) == ""
    assert resolve("lighting_style", None) == ""
    assert resolve("location", None) == ""
    assert resolve("time_of_day", None) == ""
    assert resolve("weather", None) == ""


def test_empty_string_tag_returns_empty_string() -> None:
    assert resolve("movement_speed", "") == ""
    assert resolve("lighting_style", "") == ""
    assert resolve("location", "") == ""
    assert resolve("time_of_day", "") == ""
    assert resolve("weather", "") == ""


def test_all_enum_values_are_present_in_lookup_tables() -> None:
    assert set(MOVEMENT_SPEED_FRAGMENTS.keys()) == {
        "walk_slow",
        "run_fast",
        "static",
        "erratic",
    }
    assert set(LIGHTING_STYLE_FRAGMENTS.keys()) == {
        "dramatic_backlight",
        "soft_ambient",
        "harsh_spotlight",
    }
    assert set(LOCATION_FRAGMENTS.keys()) == {
        "indoor",
        "outdoor",
        "vehicle",
        "mixed",
    }
    assert set(TIME_OF_DAY_FRAGMENTS.keys()) == {
        "dawn",
        "day",
        "dusk",
        "night",
    }
    assert set(WEATHER_FRAGMENTS.keys()) == {
        "clear",
        "rain",
        "snow",
        "fog",
        "storm",
        "none",
    }
