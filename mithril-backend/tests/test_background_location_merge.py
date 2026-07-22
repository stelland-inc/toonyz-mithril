"""Tests for _merge_duplicate_background_locations in the storyboard handler.

The storyboard LLM sometimes gives one physical space (byte-identical
backgroundPrompt) two or more different location numbers across clips, bumping
the main backgroundId on a narrative/tonal shift while the backgroundPrompt text
and the A/B/C/D angle variants stay on the original location. Neither
_normalize_background_ids (renumbers 1:1) nor _fix_background_id_conflicts (only
splits same-id/different-prompt) reconciles this. The merge pass collapses each
identical-prompt group onto one canonical location by majority vote across all
id fields.

The fixture mirrors a real failure (project vxNoYJLyMjnJDmU6p6iQ, part 1): a
dragon-lair prompt drew main ids 6/7/8/10 across 11 clips while every variant
stayed on 6, alongside a genuinely separate balcony location (9). Both prompts
share the boilerplate prefix "2d anime background no characters. Western Fantasy
setting." — proving the merge keys on the full prompt, not the first sentence.
"""

from app.workers.handlers.storyboard_generation import (
    _merge_duplicate_background_locations,
)

LAIR = (
    "2d anime background no characters. Western Fantasy setting. Deep within a "
    "vast, glittering dragon's lair. The cave is filled with immense gold hoards "
    "and naturally glowing crystals that cast long, deep shadows."
)
BALCONY = (
    "2d anime background no characters. Western Fantasy setting. A magnificent "
    "balcony of an imperial castle overlooking a sprawling capital city at "
    "sunrise. The architecture is grand and ornate, with marble railings."
)


def _clip(bg, prompt, a, b, c, d):
    return {
        "backgroundId": bg,
        "backgroundPrompt": prompt,
        "backgroundIdA": a,
        "backgroundIdB": b,
        "backgroundIdC": c,
        "backgroundIdD": d,
    }


def _result(clips):
    return {"scenes": [{"sceneTitle": "s", "clips": clips}]}


def _mains(result):
    return [c["backgroundId"] for c in result["scenes"][0]["clips"]]


def test_first_sentence_collision_does_not_over_merge():
    # Both prompts share the same first sentence ("2d anime background no
    # characters"); keying on that would wrongly merge lair into balcony.
    lair = _clip("6-1", LAIR, "6-1", "6-1", "6-1", "6-1")
    balcony = _clip("9-1", BALCONY, "9-1", "9-1", "9-1", "9-1")
    result = _result([lair, balcony])

    assert _merge_duplicate_background_locations(result) == 0
    assert _mains(result) == ["6-1", "9-1"]


def test_drifted_main_merges_to_variant_majority():
    # Exact real-data shape: lair main drifts to 7/8/10, variants stay 6.
    clips = [
        _clip("6-3", LAIR, "6-3", "6-1", "6-1", "6-2"),
        _clip("6-4", LAIR, "6-4", "6-2", "6-1", "6-6"),
        _clip("6-1", LAIR, "6-7", "6-1", "6-1", "6-6"),
        _clip("6-5", LAIR, "6-9", "6-7", "6-1", "6-2"),
        _clip("7-1", LAIR, "6-4", "6-1", "6-1", "6-4"),   # drift
        _clip("8-1", LAIR, "6-3", "6-2", "6-1", "6-2"),   # drift
        _clip("9-7", BALCONY, "9-1", "9-1", "9-1", "9-9"),  # real separate loc
        _clip("7-2", LAIR, "6-4", "6-1", "6-1", "6-9"),   # drift (user's clip)
        _clip("6-7", LAIR, "6-3", "6-1", "6-1", "6-9"),
        _clip("8-2", LAIR, "6-3", "6-1", "6-1", "6-3"),   # drift
        _clip("6-8", LAIR, "6-9", "6-8", "6-1", "6-6"),
        _clip("10-1", LAIR, "6-3", "6-1", "6-1", "6-2"),  # drift
    ]
    result = _result(clips)

    rewritten = _merge_duplicate_background_locations(result)

    mains = _mains(result)
    # Every lair clip's main is now location 6; angle digit preserved.
    assert mains == [
        "6-3", "6-4", "6-1", "6-5",
        "6-1",   # was 7-1
        "6-1",   # was 8-1
        "9-7",   # balcony untouched
        "6-2",   # was 7-2
        "6-7",
        "6-2",   # was 8-2
        "6-8",
        "6-1",   # was 10-1
    ]
    # Only the 5 drifted mains were rewritten.
    assert rewritten == 5
    # Every variant across every lair clip stays on location 6.
    for clip in result["scenes"][0]["clips"]:
        if clip["backgroundPrompt"] == LAIR:
            for f in ("backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD"):
                assert clip[f].split("-")[0] == "6"


def test_variant_drift_also_corrected_by_majority():
    # If the variants drift instead of the main, majority still wins.
    clips = [
        _clip("6-1", LAIR, "6-1", "6-1", "6-1", "6-1"),
        _clip("6-2", LAIR, "6-2", "6-1", "6-1", "6-1"),
        _clip("6-3", LAIR, "7-3", "7-1", "6-1", "6-1"),  # two variants drift to 7
    ]
    result = _result(clips)

    rewritten = _merge_duplicate_background_locations(result)

    third = result["scenes"][0]["clips"][2]
    assert third["backgroundIdA"] == "6-3"
    assert third["backgroundIdB"] == "6-1"
    assert rewritten == 2


def test_idempotent_and_noop_when_consistent():
    clips = [
        _clip("6-1", LAIR, "6-1", "6-1", "6-1", "6-1"),
        _clip("9-1", BALCONY, "9-1", "9-1", "9-1", "9-1"),
    ]
    result = _result(clips)
    assert _merge_duplicate_background_locations(result) == 0
    # Second run stays a no-op.
    assert _merge_duplicate_background_locations(result) == 0


def test_tie_breaks_to_smallest_numeric_location():
    # Equal field counts for two locations on one identical prompt (5 fields on
    # loc 8, 5 on loc 6) -> smaller numeric location wins the tie.
    clips = [
        _clip("8-1", LAIR, "8-2", "8-3", "8-4", "8-5"),
        _clip("6-1", LAIR, "6-2", "6-3", "6-4", "6-5"),
    ]
    result = _result(clips)
    _merge_duplicate_background_locations(result)
    mains = _mains(result)
    assert mains == ["6-1", "6-1"]
    # The formerly-8 clip's angles are preserved, only the location swapped.
    first = result["scenes"][0]["clips"][0]
    assert first["backgroundIdA"] == "6-2"
    assert first["backgroundIdD"] == "6-5"
