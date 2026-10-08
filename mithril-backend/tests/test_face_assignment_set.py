"""Tests for #875/#871's face-assignment builder and scorer.

Neither script can run in CI: the builder needs Firestore, the scorer needs the detector
and three model downloads. What is pure and testable is the part that decides what the
number means — the single-character labelling rule, the name matching between stage 05 and
the character sheet, the 1-NN argmax, and the pre-registered verdict bar. Those are the
places a silent bug would produce a confident wrong answer, which is the failure #870
exists to prevent.
"""

from __future__ import annotations

import numpy as np

from scripts.build_face_continuity_set import (
    Attrition,
    _attach_references,
    match_reference,
    single_character,
)
from scripts.score_face_assignment import Face, assign, assignment_accuracy, verdict_for


# ---------------------------------------------------------------- labelling rule


def test_single_character_accepts_exactly_one_name():
    assert single_character({"charactersFeatured": ["Elena"]}) == "Elena"
    assert single_character({"charactersFeatured": ["  Elena  "]}) == "Elena"


def test_single_character_rejects_two_names():
    """Two on screen and deciding which face is which IS the problem under test, so the
    clip cannot label itself."""
    assert single_character({"charactersFeatured": ["Elena", "Marcus"]}) is None


def test_single_character_rejects_empty_missing_and_malformed():
    assert single_character({"charactersFeatured": []}) is None
    assert single_character({"charactersFeatured": ["", "  "]}) is None
    assert single_character({}) is None
    assert single_character({"charactersFeatured": "Elena"}) is None
    assert single_character(None) is None


# ------------------------------------------------------------- name reconciliation


def test_match_reference_exact_casefold():
    assert match_reference("ELENA", ["Elena", "Marcus"]) == "Elena"


def test_match_reference_handles_a_decorated_sheet_name():
    """The sheet stores the whole labelling blurb; stage 05 stores the bare token."""
    assert match_reference("ELISA", ["Elisa: the protagonist, 19", "William"]) == (
        "Elisa: the protagonist, 19"
    )


def test_match_reference_refuses_an_ambiguous_hit():
    """Two candidates containing the name is a guess, and a wrong reference silently
    relabels every sample of that character."""
    assert match_reference("Eli", ["Elisa", "Elias"]) is None


def test_match_reference_returns_none_when_nothing_matches():
    assert match_reference("Elena", ["Marcus", "Yuna"]) is None
    assert match_reference("", ["Marcus"]) is None


def test_attach_references_drops_unmatched_samples_and_counts_them():
    """A sample with no reference cannot be scored on assignment — there is nothing to
    match against — so it must be removed, not counted as a miss."""
    attrition = Attrition()
    samples = [{"character": "Elena"}, {"character": "Ghost"}]
    kept = _attach_references(samples, [{"name": "Elena"}, {"name": "Marcus"}], attrition)

    assert [s["reference_name"] for s in kept] == ["Elena"]
    assert attrition.counts["no character sheet for this name"] == 1


# ------------------------------------------------------------------ 1-NN argmax


def _similarity(rows: list[list[float]]) -> np.ndarray:
    return np.array(rows, dtype=float)


def test_assign_picks_the_highest_mean_not_the_highest_single_face():
    """Mean over a character's reference faces, not max: max rewards one lucky crop, and
    production has the whole sheet."""
    # row 0 = the sample. Marcus has one 0.95 spike; Elena is consistently 0.8.
    similarity = _similarity(
        [
            [1.0, 0.80, 0.80, 0.95, 0.10],
            [0.80, 1.0, 0.0, 0.0, 0.0],
            [0.80, 0.0, 1.0, 0.0, 0.0],
            [0.95, 0.0, 0.0, 1.0, 0.0],
            [0.10, 0.0, 0.0, 0.0, 1.0],
        ]
    )
    refs = {"Elena": [1, 2], "Marcus": [3, 4]}
    assert assign(0, similarity, refs) == "Elena"


def test_assign_returns_none_with_fewer_than_two_candidates():
    """One reference means every guess is right; scoring it would report accuracy the
    operation never earned."""
    similarity = _similarity([[1.0, 0.5], [0.5, 1.0]])
    assert assign(0, similarity, {"Elena": [1]}) is None
    assert assign(0, similarity, {}) is None


def test_assignment_accuracy_scores_within_a_project_only():
    """The production choice set is the sample's own project. A cross-project candidate is
    two art styles away — a trivial negative production never asks about."""
    faces = [
        Face("p1", "sample", "Elena", "p1/samples/a.png"),
        Face("p1", "reference", "Elena", "p1/refs/elena.png"),
        Face("p1", "reference", "Marcus", "p1/refs/marcus.png"),
        Face("p2", "reference", "Elena", "p2/refs/elena.png"),
    ]
    # The sample looks most like p2's Elena, but p2 is not a candidate; within p1 it
    # matches Marcus, so this must score as a miss rather than a hit.
    similarity = _similarity(
        [
            [1.0, 0.40, 0.55, 0.99],
            [0.40, 1.0, 0.0, 0.0],
            [0.55, 0.0, 1.0, 0.0],
            [0.99, 0.0, 0.0, 1.0],
        ]
    )
    result = assignment_accuracy(faces, similarity)

    assert result["total"] == 1
    assert result["hits"] == 0
    assert result["misses"][0] == {
        "expected": "Elena",
        "predicted": "Marcus",
        "source": "p1/samples/a.png",
    }


def test_assignment_accuracy_counts_a_correct_pick():
    faces = [
        Face("p1", "sample", "Elena", "p1/samples/a.png"),
        Face("p1", "reference", "Elena", "p1/refs/elena.png"),
        Face("p1", "reference", "Marcus", "p1/refs/marcus.png"),
    ]
    similarity = _similarity([[1.0, 0.9, 0.2], [0.9, 1.0, 0.0], [0.2, 0.0, 1.0]])
    result = assignment_accuracy(faces, similarity)

    assert (result["hits"], result["total"], result["accuracy"]) == (1, 1, 1.0)
    assert result["misses"] == []


def test_assignment_accuracy_is_none_when_nothing_is_scorable():
    faces = [
        Face("p1", "sample", "Elena", "a.png"),
        Face("p1", "reference", "Elena", "e.png"),
    ]
    result = assignment_accuracy(faces, _similarity([[1.0, 0.9, 0.0]] * 3)[:2, :2])
    assert result["total"] == 0 and result["accuracy"] is None


# --------------------------------------------------------------- pre-registered bar


def test_breakdown_splits_by_group_and_collapses_clip_variants():
    """One over-represented easy character must not carry the headline, and the A/B/C/D
    frames of one clip are one moment, not four independent samples."""
    faces = [
        # Easy character, three frames of ONE clip, all correct.
        *[Face("p1", "sample", "Arin", f"a{i}.png", "clip-1") for i in range(3)],
        # Hard character, one clip, wrong.
        Face("p1", "sample", "Leon", "b0.png", "clip-2"),
        Face("p1", "reference", "Arin", "r_arin.png"),
        Face("p1", "reference", "Leon", "r_leon.png"),
    ]
    # Columns 4 = Arin reference, 5 = Leon reference. The Leon sample prefers Arin.
    similarity = np.zeros((6, 6))
    for i in range(3):
        similarity[i, 4], similarity[i, 5] = 0.9, 0.1
    similarity[3, 4], similarity[3, 5] = 0.8, 0.2

    result = assignment_accuracy(faces, similarity)

    assert result["accuracy"] == 0.75  # pooled: 3 of 4 — flattered by the repeats
    assert result["per_group"]["p1/Arin"] == {"n": 3, "accuracy": 1.0}
    assert result["per_group"]["p1/Leon"] == {"n": 1, "accuracy": 0.0}
    assert result["weakest_group"][0] == "p1/Leon"
    # Two clips, one right one wrong — the honest number, half the pooled one.
    assert result["by_clip"] == {"n": 2, "accuracy": 0.5}


def test_verdict_bar_matches_what_was_written_down():
    """The thresholds are the decision. If this test is edited to fit a measurement, the
    bar was moved after seeing the number — the exact failure #870 forbids."""
    assert verdict_for(0.95)[0] == "SHIP"
    assert verdict_for(0.90)[0] == "SHIP"
    assert verdict_for(0.89)[0] == "RESTRICT"
    assert verdict_for(0.42)[0] == "RESTRICT"
    assert verdict_for(0.41)[0] == "DEAD"
    assert verdict_for(0.0)[0] == "DEAD"
