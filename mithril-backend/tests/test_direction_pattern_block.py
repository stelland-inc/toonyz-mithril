"""Tests for build_direction_pattern_block (#811 issue 1/3 — advisory beat contract)."""

from app.workers.handlers.storyboard_generation import build_direction_pattern_block


def test_no_pattern_id_returns_empty_string() -> None:
    assert build_direction_pattern_block(None) == ""


def test_unknown_pattern_id_returns_empty_string() -> None:
    assert build_direction_pattern_block("bogus-pattern") == ""


def test_pattern_block_is_advisory_not_one_to_one() -> None:
    # S-06 carries 6 beats; the point is the block never demands one clip per beat.
    block = build_direction_pattern_block("S-06")

    assert block != ""
    assert "each clip corresponds to one beat" not in block.lower()
    assert "hard constraint" not in block.lower()
    assert "must follow" not in block.lower()
    assert "distribute" in block.lower()
    assert "patternBeat" in block
    assert "patternBeatIndex" in block
