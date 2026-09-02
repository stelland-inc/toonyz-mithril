"""Tests for build_direction_pattern_block (#811 issue 1/3 — advisory beat contract)
and its per-scene feed into _build_clip_spec_block (#811 issue 2/3).

The contract narrowed after #812 review: at the storyboard stage the beat sequence is a
*labelling* vocabulary, not an ordering lever. Stage 05 has already fixed each scene's
clips and their order, and translation mode forbids reordering/merging/splitting them, so
the block may only ask for `patternBeat` / `patternBeatIndex` tags.
"""

from app.workers.handlers.storyboard_generation import (
    DIRECTION_PATTERN_TAGGING_INSTRUCTION,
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
    assert "patternBeat" in block
    assert "patternBeatIndex" in block


def test_pattern_block_claims_no_ordering_lever() -> None:
    # The storyboard model cannot reorder — translation mode forbids it — so the block
    # must not ask it to. This is the #812 review's P1 fix; a regression here puts two
    # contradictory instructions back in one prompt.
    block = build_direction_pattern_block("S-04").lower()

    assert "regardless of source chronology" not in block
    assert "in order" not in block
    assert "distribute" not in block
    assert "do not reorder" in block


def test_tagging_instruction_forbids_restructuring() -> None:
    instruction = DIRECTION_PATTERN_TAGGING_INSTRUCTION.lower()

    assert "labelling only" in instruction
    for verb in ("reorder", "merge", "split", "rewrite"):
        assert verb in instruction


def test_beat_indices_are_zero_based() -> None:
    # `patternBeatIndex` is 0-based; the rendered list must agree or the model tags off by one.
    block = build_direction_pattern_block("S-04")

    assert "  0. consequence_shown_first" in block
    assert "  1. cause_context_revealed" in block


def test_tagging_instruction_rendered_once_for_many_patterned_scenes() -> None:
    scenes = [_scene(direction_pattern_id="S-04", clip_count=2) for _ in range(3)]

    block = _build_clip_spec_block(scenes)

    assert block.count("BEAT TAGGING") == 1
    assert block.count("Direction pattern: S-04") == 3


def test_tagging_instruction_absent_when_no_scene_has_a_pattern() -> None:
    block = _build_clip_spec_block([_scene(direction_pattern_id=None)])

    assert "BEAT TAGGING" not in block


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

    assert block.count('Direction pattern: S-04 "result_first_bookend"') == 1
    assert block.count('Direction pattern: S-06 "emotion_first_cause_assembled"') == 1
    # S-04's block must precede scene 2's header, i.e. it is scoped to scene 1.
    assert block.index("S-04") < block.index("Scene 2:") < block.index("S-06")


def test_pattern_block_is_indented_into_the_scene_body() -> None:
    # Flush-left, the vocabulary reads as a new top-level prompt section and the model
    # applies it prompt-wide instead of to this scene.
    scene = _scene(direction_pattern_id="S-04", clip_count=2)

    block = _build_clip_spec_block([scene])

    header = next(ln for ln in block.splitlines() if "Direction pattern:" in ln)
    assert header.startswith("  Direction pattern:")
    beat = next(ln for ln in block.splitlines() if "consequence_shown_first" in ln)
    assert beat.startswith("  ")


def test_clipless_scene_renders_no_pattern_block() -> None:
    scene = _scene(direction_pattern_id="S-04", clip_count=0)

    block = _build_clip_spec_block([scene])

    assert "DIRECTION GRAMMAR" not in block
