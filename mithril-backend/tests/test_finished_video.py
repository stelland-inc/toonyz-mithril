"""#1186: cut rules for a storyboard made from a finished video."""
import pytest

from app.core.finished_video import check_cuts, pick_cuts


def test_too_many_keeps_the_strongest_in_time_order():
    assert pick_cuts([(2.0, 30), (4.0, 90), (6.0, 10), (8.0, 50)], 3, 10.0) == ([4.0, 8.0], [])


def test_exact_count():
    assert pick_cuts([(3.0, 40), (7.0, 60)], 3, 10.0) == ([3.0, 7.0], [])


def test_too_few_halves_the_longest_piece_and_marks_it():
    assert pick_cuts([(2.0, 40)], 3, 10.0) == ([2.0, 6.0], [6.0])


def test_none_detected():
    assert pick_cuts([], 4, 8.0) == ([2.0, 4.0, 6.0], [2.0, 4.0, 6.0])


def test_one_shot_has_no_cuts():
    assert pick_cuts([(2.0, 40)], 1, 10.0) == ([], [])


def test_skips_cuts_close_to_a_stronger_one_or_an_end():
    scored = [(0.2, 99), (9.8, 98), (5.0, 80), (5.3, 70), (7.0, 20)]
    assert pick_cuts(scored, 3, 10.0) == ([5.0, 7.0], [])


@pytest.mark.parametrize("shots", [3, 7])
def test_exactly_minimum_length_spaces_evenly(shots):
    cuts, guessed = pick_cuts([], shots, shots * 0.5)
    assert cuts == guessed == [i * 0.5 for i in range(1, shots)]
    check_cuts(cuts, shots, shots * 0.5)


def test_unhalvable_replaces_the_detected_cuts_too():
    cuts, guessed = pick_cuts([(0.9, 50)], 3, 1.8)
    assert cuts == guessed == pytest.approx([0.6, 1.2])


def test_skips_cuts_outside_the_video():
    assert pick_cuts([(11.0, 99), (-0.6, 98), (4.0, 10)], 2, 10.0) == ([4.0], [])


@pytest.mark.parametrize("shots", [0, -1])
def test_no_shots_fails(shots):
    with pytest.raises(ValueError, match="at least one shot"):
        pick_cuts([(2.0, 40)], shots, 10.0)


def test_too_short_fails():
    with pytest.raises(ValueError, match="too short"):
        pick_cuts([], 4, 1.9)


@pytest.mark.parametrize(
    "cuts",
    [
        [3.0],  # too few
        [3.0, 5.0, 7.0],  # too many
        [7.0, 3.0],  # out of order
        [3.0, 3.4],  # piece under 0.5 s
        [0.4, 5.0],
        [5.0, 9.6],
        [5.0, 12.0],  # past the end
        [5.0, float("nan")],
    ],
)
def test_check_cuts_refuses(cuts):
    with pytest.raises(ValueError):
        check_cuts(cuts, 3, 10.0)


def test_check_cuts_accepts():
    check_cuts([0.5, 9.5], 3, 10.0)
    check_cuts([], 1, 0.5)
