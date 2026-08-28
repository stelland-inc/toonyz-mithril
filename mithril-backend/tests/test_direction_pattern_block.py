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


def test_each_scene_gets_its_own_pattern_block() -> None:
    # Per-scene, not once per prompt: two scenes with different patterns render two
    # blocks, each carrying only its own beats.
    scene_a = _scene(direction_pattern_id="S-04", clip_count=2)
    scene_b = dict(_scene(direction_pattern_id="S-06", clip_count=2), sceneTitle="Second")

    block = _build_clip_spec_block([scene_a, scene_b])

    assert block.count("DIRECTION GRAMMAR") == 2
    assert block.count('Pattern: S-04 "result_first_bookend"') == 1
    assert block.count('Pattern: S-06 "emotion_first_cause_assembled"') == 1
    # S-04's block must precede scene 2's header, i.e. it is scoped to scene 1.
    assert block.index("S-04") < block.index("Scene 2:") < block.index("S-06")


def test_pattern_block_is_indented_into_the_scene_body() -> None:
    # Flush-left, the header parses as a new top-level prompt section and the model
    # applies it prompt-wide instead of to this scene.
    scene = _scene(direction_pattern_id="S-04", clip_count=2)

    block = _build_clip_spec_block([scene])

    header = next(ln for ln in block.splitlines() if "DIRECTION GRAMMAR" in ln)
    assert header.startswith("  **[")
    beat = next(ln for ln in block.splitlines() if "consequence_shown_first" in ln)
    assert beat.startswith("  ")


def test_clipless_scene_renders_no_pattern_block() -> None:
    scene = _scene(direction_pattern_id="S-04", clip_count=0)

    block = _build_clip_spec_block([scene])

    assert "DIRECTION GRAMMAR" not in block
