"""Unit tests for app.core.story_splitter.select_split_points.

Pure Python, no async, no network. Covers the Stage-2 deterministic selector
described in docs/story-splitter-event-balance-spec.md: event-balance primary,
intensity tiebreak, character-length guardrail as a filter, and the
fewest-violations fallback.
"""

import pytest

from app.core.story_splitter import (
    Candidate,
    SelectionResult,
    SplitSelectionError,
    select_split_points,
)


def _even_candidates(num_events: int, total_chars: int, intensity: int = 5):
    """One candidate per event, evenly spaced by character offset."""
    step = total_chars // (num_events + 1)
    return [
        Candidate(sentence=f"s{e}", intensity_score=intensity, event_id=e,
                  char_end=step * (e + 1))
        for e in range(num_events)
    ]


# ---------------------------------------------------------------------------
# Event balance (primary objective)
# ---------------------------------------------------------------------------

def test_even_events_split_evenly():
    cands = _even_candidates(12, 1300)
    r = select_split_points(cands, total_event_count=12, num_parts=4,
                            total_chars=1300)
    assert isinstance(r, SelectionResult)
    assert r.part_event_counts == [3, 3, 3, 3]
    assert not r.guardrail_violation
    assert len(r.boundaries) == 3
    # boundaries returned in source order
    assert [b.event_id for b in r.boundaries] == [2, 5, 8]


def test_events_equal_num_parts_gives_one_each():
    # events == parts -> the split is forced (each event its own part).
    # Boundaries land at events 0..2; positions chosen so every part is ~100
    # chars (guardrail-clean). Event 3 lives in the final part.
    cands = [
        Candidate("e0", 5, 0, 100),
        Candidate("e1", 5, 1, 200),
        Candidate("e2", 5, 2, 300),
        Candidate("e3", 5, 3, 350),
    ]
    r = select_split_points(cands, total_event_count=4, num_parts=4,
                            total_chars=400)
    assert r.part_event_counts == [1, 1, 1, 1]
    assert not r.guardrail_violation


def test_uneven_total_spreads_remainder():
    # 10 events into 3 parts -> counts as even as possible (4,3,3 in some order).
    cands = _even_candidates(10, 1100)
    r = select_split_points(cands, total_event_count=10, num_parts=3,
                            total_chars=1100)
    assert sorted(r.part_event_counts) == [3, 3, 4]
    assert sum(r.part_event_counts) == 10


# ---------------------------------------------------------------------------
# Intensity tiebreak (secondary)
# ---------------------------------------------------------------------------

def test_intensity_breaks_balance_ties():
    # 4 events, 2 parts -> only balanced cut is after event 1 (2|2).
    cands = [
        Candidate("a", 1, 0, 100),
        Candidate("b", 9, 1, 200),
        Candidate("c", 5, 2, 300),
    ]
    r = select_split_points(cands, total_event_count=4, num_parts=2,
                            total_chars=400)
    assert r.boundaries[0].event_id == 1
    assert r.part_event_counts == [2, 2]


def test_intensity_chosen_among_equal_balance():
    # 6 events, 2 parts. Balanced cut is after event 2 (3|3). Two candidates
    # sit in event 2; the higher-intensity one must be selected as boundary.
    cands = _even_candidates(6, 700)
    # add a stronger competing candidate in event 2
    cands.append(Candidate("strong", 10, 2, cands[2].char_end))
    r = select_split_points(cands, total_event_count=6, num_parts=2,
                            total_chars=700)
    assert r.part_event_counts == [3, 3]
    assert r.boundaries[0].event_id == 2
    assert r.boundaries[0].intensity_score == 10


# ---------------------------------------------------------------------------
# Guardrail filter + fallback
# ---------------------------------------------------------------------------

def test_guardrail_clean_split_not_flagged():
    cands = _even_candidates(8, 900)
    r = select_split_points(cands, total_event_count=8, num_parts=2,
                            total_chars=900)
    assert not r.guardrail_violation


def test_guardrail_violation_flagged_when_unavoidable():
    # First event is tiny in chars, second is huge -> any single boundary makes
    # one part fall outside [0.5*avg, 1.5*avg]. Fallback must flag it.
    cands = [
        Candidate("x", 5, 0, 50),
        Candidate("y", 5, 1, 980),
    ]
    r = select_split_points(cands, total_event_count=3, num_parts=2,
                            total_chars=1000)
    assert r.guardrail_violation is True
    assert len(r.boundaries) == 1
    assert sum(r.part_event_counts) == 3


def test_guardrail_prefers_size_legal_over_event_optimal():
    # Event-optimal cut (after event 2 -> 3|3 events) lands at a tiny char
    # offset, violating the guardrail; a size-legal cut exists at event 4.
    # With the guardrail as a hard filter, the size-legal split wins and is
    # NOT flagged.
    cands = [
        Candidate("e0", 5, 0, 30),
        Candidate("e1", 5, 1, 60),
        Candidate("e2", 5, 2, 90),    # event-balanced but far too small a part
        Candidate("e3", 5, 3, 400),
        Candidate("e4", 5, 4, 520),   # ~mid, guardrail-legal
        Candidate("e5", 5, 5, 800),
    ]
    r = select_split_points(cands, total_event_count=6, num_parts=2,
                            total_chars=1040)
    assert not r.guardrail_violation
    # part 0 char length must be within [0.5*520, 1.5*520] = [260, 780]
    assert 260 <= r.boundaries[0].char_end <= 780


# ---------------------------------------------------------------------------
# Candidate/event edge cases
# ---------------------------------------------------------------------------

def test_multiple_candidates_per_event_uses_best():
    # Two candidates in the boundary event; best (higher intensity) wins.
    cands = _even_candidates(6, 700)
    weak = Candidate("weak", 2, 2, cands[2].char_end + 5)
    strong = Candidate("strong", 8, 2, cands[2].char_end)
    r = select_split_points(cands + [weak, strong],
                            total_event_count=6, num_parts=2, total_chars=700)
    assert r.boundaries[0].sentence == "strong"


def test_degenerate_offsets_ignored():
    # char_end at 0 or >= total_chars cannot host a slice -> ignored. Only the
    # middle candidate is usable, so it must be chosen.
    cands = [
        Candidate("head", 9, 0, 0),          # degenerate (<=0)
        Candidate("mid", 5, 1, 250),
        Candidate("tail", 9, 2, 500),        # degenerate (>= total_chars)
    ]
    r = select_split_points(cands, total_event_count=4, num_parts=2,
                            total_chars=500)
    assert r.boundaries[0].sentence == "mid"


def test_last_event_cannot_be_a_boundary():
    # A candidate on the final event (event_count-1) leaves the last part empty
    # of events, so it must never be selected.
    cands = _even_candidates(5, 600)
    r = select_split_points(cands, total_event_count=5, num_parts=2,
                            total_chars=600)
    assert all(b.event_id <= 3 for b in r.boundaries)  # not event 4


# ---------------------------------------------------------------------------
# Degenerate num_parts / infeasible inputs
# ---------------------------------------------------------------------------

def test_single_part_returns_whole_story():
    r = select_split_points([], total_event_count=5, num_parts=1,
                            total_chars=500)
    assert r.boundaries == []
    assert r.part_event_counts == [5]
    assert not r.guardrail_violation


def test_num_parts_below_one_raises():
    with pytest.raises(SplitSelectionError):
        select_split_points([], total_event_count=5, num_parts=0,
                            total_chars=500)


def test_too_few_events_raises():
    with pytest.raises(SplitSelectionError):
        select_split_points(_even_candidates(2, 300),
                            total_event_count=2, num_parts=4, total_chars=300)


def test_too_few_usable_cut_points_raises():
    # 6 events but only one candidate that isn't on the last event -> cannot
    # place 3 boundaries for 4 parts.
    cands = [Candidate("only", 5, 1, 200)]
    with pytest.raises(SplitSelectionError):
        select_split_points(cands, total_event_count=6, num_parts=4,
                            total_chars=800)
