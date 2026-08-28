"""Tests for build_direction_pattern_block (#811 issue 1/3 — advisory beat contract)
and its per-scene feed into _build_clip_spec_block (#811 issue 2/3)."""

from app.workers.handlers.storyboard_generation import (
    _build_clip_spec_block,
    build_direction_pattern_block,
)


def _clip(**overrides) -> dict:
    clip = {
        "action": "She opens the door.",
        "dialogue": "none",
        "shotType": "medium",
        "cameraMovement": "static",
        "estimatedDurationSeconds": 4,
    }
    clip.update(overrides)
    return clip


def _scene(*, direction_pattern_id: str | None, clip_count: int = 3) -> dict:
    return {
        "sceneTitle": "The Reveal",
        "sceneTier": "core",
        "directionPatternId": direction_pattern_id,
        "clips": [_clip() for _ in range(clip_count)],
    }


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


def test_clip_spec_block_renders_scene_beats_for_patterned_scene() -> None:
    # S-04 = consequence_shown_first / cause_context_revealed / key_information_confirmed /
    # opening_repeated_with_new_meaning — the acceptance example from the issue.
    scene = _scene(direction_pattern_id="S-04", clip_count=4)

    block = _build_clip_spec_block([scene])

    assert "consequence_shown_first" in block
    assert "cause_context_revealed" in block
    assert "key_information_confirmed" in block
    assert "opening_repeated_with_new_meaning" in block


def test_clip_spec_block_is_unchanged_for_scene_without_pattern() -> None:
    scene_with = _scene(direction_pattern_id=None)
    scene_without = dict(scene_with)
    del scene_without["directionPatternId"]

    block_with = _build_clip_spec_block([scene_with])
    block_without = _build_clip_spec_block([scene_without])

    assert block_with == block_without
    assert "DIRECTION GRAMMAR" not in block_with


def test_clip_spec_block_omits_pattern_block_for_unknown_pattern() -> None:
    scene = _scene(direction_pattern_id="bogus-pattern")

    block = _build_clip_spec_block([scene])

    assert "DIRECTION GRAMMAR" not in block
