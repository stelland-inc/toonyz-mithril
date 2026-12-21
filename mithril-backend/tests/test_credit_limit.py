"""#1053 plan step 2: pure balance + spend check."""

import pytest

from app.core.credit_limit import (
    FRAME_USD,
    JOB_ESTIMATE_USD,
    check,
    clip_estimate_usd,
    estimate_usd,
    remaining_usd,
)
from app.services.credits import SEEDANCE_ESTIMATE_PER_SECOND, get_tts_cost


def test_no_grant_has_no_balance():
    assert remaining_usd(None) is None
    assert remaining_usd({"total_used_usd": 12.0}) is None


def test_fresh_start_baseline_excludes_old_spend():
    doc = {"granted_usd": 10.0, "total_used_usd": 50.0, "baseline_used_usd": 45.0}
    assert remaining_usd(doc) == pytest.approx(5.0)


def test_missing_baseline_counts_as_zero():
    assert remaining_usd({"granted_usd": 10.0, "total_used_usd": 3.0}) == pytest.approx(7.0)


def test_negative_grant_lowers_balance():
    assert remaining_usd({"granted_usd": -2.0, "total_used_usd": 0.0}) == pytest.approx(-2.0)


def test_no_grant_refused_with_no_credits():
    d = check({"total_used_usd": 1.0}, False, 0.1)
    assert (d.allowed, d.code, d.balance_usd) == (False, "no_credits", None)


def test_low_balance_refused():
    d = check({"granted_usd": 0.05}, False, 0.1)
    assert (d.allowed, d.code) == (False, "balance_too_low")
    assert d.balance_usd == pytest.approx(0.05)
    assert d.estimate_usd == 0.1


def test_exact_remaining_passes():
    # 0.1 + 0.2 float noise must not refuse an exact fit
    doc = {"granted_usd": 0.3, "total_used_usd": 0.1, "baseline_used_usd": 0.0}
    assert check(doc, False, 0.2).allowed


def test_one_micro_over_refused():
    assert not check({"granted_usd": 0.2}, False, 0.200002).allowed


def test_admin_passes_at_zero_and_with_no_grant():
    assert check({"granted_usd": 0.0}, True, 5.0).allowed
    assert check(None, True, 5.0).allowed
    assert check({"granted_usd": -3.0}, True, 5.0).balance_usd == pytest.approx(-3.0)


def test_estimates():
    assert estimate_usd("rc3_frame") == FRAME_USD
    assert estimate_usd("rc3_frame", {"count": 3}) == pytest.approx(3 * FRAME_USD)
    assert estimate_usd("rc3_script") == JOB_ESTIMATE_USD["rc3_script"]
    # 2026-12-17: its text alone (it added one frame per shot while a ready storyboard drew them itself)
    assert estimate_usd("rc3_storyboard", {"shot_count": 10}) == JOB_ESTIMATE_USD["rc3_storyboard"] == 0.09
    assert estimate_usd("rc3_clip", {"duration_sec": 5}) == pytest.approx(
        5 * SEEDANCE_ESTIMATE_PER_SECOND
    )
    assert estimate_usd("rc3_clip", {"duration_sec": 5, "dialogue_chars": 100}) == pytest.approx(
        5 * SEEDANCE_ESTIMATE_PER_SECOND + get_tts_cost(100)
    )
    assert estimate_usd("direction_test", {"duration_sec": 8}) == pytest.approx(8 * SEEDANCE_ESTIMATE_PER_SECOND)
    assert estimate_usd("direction_test") == 0.0
    assert estimate_usd("rc3_cut") == 0.0
    assert clip_estimate_usd(-1) == 0.0


def test_frame_estimate_covers_the_frame_model_price():
    from app.core.credit_limit import FRAME_MODEL
    from app.services.credits import IMAGE_MODEL_PRICING

    assert FRAME_USD >= IMAGE_MODEL_PRICING[FRAME_MODEL][2]
    assert FRAME_USD >= 0.1687  # measured p90 of real-priced frame draws (#1053)


def test_unfinished_jobs_are_held_against_the_balance():
    """#1053 step 16: two clips submitted a minute apart must not both fit $0.86."""
    doc = {"granted_usd": 0.86}
    first = check(doc, False, 0.60984)
    assert first.allowed and first.committed_usd == 0.0
    second = check(doc, False, 0.60984, committed=0.60984)
    assert not second.allowed and second.code == "balance_too_low"
    assert second.balance_usd == pytest.approx(0.86) and second.committed_usd == pytest.approx(0.60984)
    # Exact fit with something held still passes.
    assert check({"granted_usd": 1.0}, False, 0.4, committed=0.6).allowed
    # Admins and a negative "committed" change nothing.
    assert check({}, True, 5.0, committed=9.0).allowed
    assert check({"granted_usd": 0.2}, False, 0.17, committed=-1.0).allowed
