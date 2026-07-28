"""Tests for the human-triggered QA regenerate eligibility logic (#696)."""

from app.core.qa_regenerate import (
    MAX_REGEN_ATTEMPTS,
    check_eligibility,
    estimate_regen_cost_usd,
)


# ---------------------------------------------------------------------------
# check_eligibility
# ---------------------------------------------------------------------------


def test_unsupported_gate_rejected():
    result = check_eligibility(
        gate="gate3_character_labeling_role",
        job_type="character_labeling",
        attempt_count=0,
        in_flight_job_status=None,
    )
    assert not result.eligible
    assert "not wired" in result.reason


def test_gate4_never_regenerable_placeholder_gate_still_supported():
    # Sanity: gate4 IS wired (unlike gate3/gate10), despite the issue's caveat
    # that it may not be safely regenerable — the caveat is handled by
    # persist_result=False at the call site, not by rejecting eligibility here.
    result = check_eligibility(
        gate="gate4_story_adaptation_break",
        job_type="story_adaptation",
        attempt_count=0,
        in_flight_job_status=None,
    )
    assert result.eligible
    assert result.attempt_number == 1


def test_job_type_mismatch_rejected():
    result = check_eligibility(
        gate="gate7_prop_style_identity",
        job_type="image",
        attempt_count=0,
        in_flight_job_status=None,
    )
    assert not result.eligible
    assert "expects a" in result.reason


def test_in_flight_regen_blocks_new_request():
    result = check_eligibility(
        gate="gate7_prop_style_identity",
        job_type="prop_design_sheet",
        attempt_count=0,
        in_flight_job_status="generating",
    )
    assert not result.eligible
    assert "in flight" in result.reason


def test_terminal_prior_status_does_not_block():
    for terminal in ("completed", "failed", "cancelled"):
        result = check_eligibility(
            gate="gate7_prop_style_identity",
            job_type="prop_design_sheet",
            attempt_count=0,
            in_flight_job_status=terminal,
        )
        assert result.eligible, terminal


def test_attempt_cap_enforced():
    result = check_eligibility(
        gate="gate7_prop_style_identity",
        job_type="prop_design_sheet",
        attempt_count=MAX_REGEN_ATTEMPTS,
        in_flight_job_status="completed",
    )
    assert not result.eligible
    assert "Attempt cap" in result.reason


def test_attempt_number_increments():
    result = check_eligibility(
        gate="gate7_prop_style_identity",
        job_type="prop_design_sheet",
        attempt_count=1,
        in_flight_job_status="completed",
    )
    assert result.eligible
    assert result.attempt_number == 2


# ---------------------------------------------------------------------------
# estimate_regen_cost_usd
# ---------------------------------------------------------------------------


def test_gate7_cost_is_exact_table_lookup():
    cost = estimate_regen_cost_usd(
        gate="gate7_prop_style_identity",
        provider_id="wavespeed_gpt_image_2",
        story_adaptation_model="gemini-2.5-pro",
    )
    assert cost == 0.06


def test_gate4_cost_is_positive_estimate():
    cost = estimate_regen_cost_usd(
        gate="gate4_story_adaptation_break",
        provider_id="gemini",
        story_adaptation_model="gemini-2.5-pro",
    )
    assert cost > 0


def test_unsupported_gate_cost_is_zero():
    cost = estimate_regen_cost_usd(
        gate="gate10_webnovel_trailer_camera",
        provider_id="sora",
        story_adaptation_model="gemini-2.5-pro",
    )
    assert cost == 0.0
