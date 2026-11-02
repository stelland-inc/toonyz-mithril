"""#971 R2/R7: the PM doc's `grade()` (policy v0.1) and the `0.1-m1` reading of D."""

import pytest

from app.core.hard_scene import NO_LOCATION_PATH, POLICY_M1, POLICY_STRICT, grade


@pytest.mark.parametrize(
    "codes, level",
    [
        ([], 0),
        (["A1"], 1),
        (["E"], 1),
        (["F"], 1),
        (["A1", "A1"], 1),  # duplicates count once
        (["A2"], 2),
        (["B"], 2),
        (["C"], 2),
        (["A1", "E"], 2),
        (["E", "F"], 2),
        (["A1", "E", "F"], 2),
        (["A2", "A1"], 2),
        (["B", "F"], 2),
    ],
)
def test_m1_levels(codes, level):
    result = grade(codes, POLICY_M1)
    assert result.level == level
    assert result.codes == sorted(set(codes))
    assert result.d_checked is False


def test_m1_default_policy_and_no_location_path_needed():
    assert grade(["C"]).level == 2


def test_unknown_code_is_withheld_not_graded():
    assert grade(["A2", "D"], POLICY_M1).level is None
    assert grade(["X"], POLICY_M1).level is None


def test_strict_withholds_without_a_location_path():
    for path in (None, [], [""], ["  "]):
        result = grade(["A2"], POLICY_STRICT, path)
        assert result.level is None and result.reason == NO_LOCATION_PATH


def test_strict_adds_d_when_the_path_changes():
    changed = grade([], POLICY_STRICT, ["hall", "yard"])
    assert (changed.level, changed.codes, changed.d_checked) == (2, ["D"], True)
    same = grade([], POLICY_STRICT, ["hall", "hall"])
    assert (same.level, same.codes, same.d_checked) == (0, [], True)
    assert grade(["A1"], POLICY_STRICT, ["hall"]).level == 1


def test_unknown_policy_raises():
    with pytest.raises(ValueError):
        grade([], "9.9")
