"""Tests for the production grammar resolver."""

import pytest

from app.core.production_grammar import (
    LIGHTING_STYLE_FRAGMENTS,
    MOVEMENT_SPEED_FRAGMENTS,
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


def test_unknown_tag_in_known_dimension_returns_empty_string() -> None:
    assert resolve("movement_speed", "teleport") == ""
    assert resolve("lighting_style", "moonlight") == ""


def test_unknown_dimension_returns_empty_string() -> None:
    assert resolve("camera_focus", "walk_slow") == ""
    assert resolve("bogus_dimension", "run_fast") == ""


def test_none_tag_returns_empty_string() -> None:
    assert resolve("movement_speed", None) == ""
    assert resolve("lighting_style", None) == ""


def test_empty_string_tag_returns_empty_string() -> None:
    assert resolve("movement_speed", "") == ""
    assert resolve("lighting_style", "") == ""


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
