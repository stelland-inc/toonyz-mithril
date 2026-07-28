"""Human-triggered regeneration for QA review gates (#696).

Orthogonal to `qa_reroll.py`: that module is automatic, per-unit, wired
*inside* a job's own handler and gated behind deterministic `REROLL_RULES`.
This module is post-hoc — a human reviewer, looking at an already-completed
job a judge flagged, asks for the whole flagged job to be regenerated.

Judge verdicts never reach this path. Only a human decision recorded via
`/qa-review/submit` does. Design rule (#696): a human decision may trigger
regeneration; a judge verdict may not, ever, under any sampling or confidence
threshold — judges stay warn-only (#684's spine).

Only two gates are wired:
  - gate7_prop_style_identity: unit = one prop sheet, a self-contained job.
    Regenerating resubmits it as a normal production job; the PropDesigner
    stage already treats "latest completed job for this prop_id" as current,
    so this behaves like a manual re-run a user could already trigger.
  - gate4_story_adaptation_break: unit = the whole adaptation. Regenerating
    ALWAYS submits with persist_result=False. The production
    storyAdaptation/data doc that downstream storyboard/image stages already
    consumed is never silently overwritten here — nothing in this repo
    propagates staleness to what already consumed the old clips (#566 is
    unbuilt). A human must promote the new result manually, outside this
    endpoint.

Gate 3 (character labeling) and Gate 10 (webnovel trailer camera) are not
wired: their regen unit is a single entity/clip inside a larger job, not the
job itself, so "regenerate" would mean picking that unit apart from the rest.
Unscoped follow-up.
"""

from dataclasses import dataclass

MAX_REGEN_ATTEMPTS = 2

# Job statuses that mean "still running" — mirrors JobStatus but kept as
# plain strings so this module stays free of model imports.
_IN_FLIGHT_STATUSES = frozenset(
    {"pending", "submitted", "polling", "preparing", "generating", "uploading"}
)

SUPPORTED_REGEN_GATES = frozenset(
    {"gate7_prop_style_identity", "gate4_story_adaptation_break"}
)

GATE_JOB_TYPE = {
    "gate7_prop_style_identity": "prop_design_sheet",
    "gate4_story_adaptation_break": "story_adaptation",
}


@dataclass
class RegenEligibility:
    eligible: bool
    reason: str | None
    attempt_number: int


def check_eligibility(
    *,
    gate: str,
    job_type: str,
    attempt_count: int,
    in_flight_job_status: str | None,
) -> RegenEligibility:
    """Pure eligibility check — no I/O.

    `in_flight_job_status` is the current status of the last regeneration job
    recorded for this (job, gate) pair, or None if there is none / it already
    reached a terminal status. `attempt_number` on a positive result is the
    attempt this regeneration would be (1-indexed).
    """
    if gate not in SUPPORTED_REGEN_GATES:
        return RegenEligibility(False, f"Regenerate is not wired for gate {gate!r} yet", attempt_count)
    expected_job_type = GATE_JOB_TYPE[gate]
    if job_type != expected_job_type:
        return RegenEligibility(
            False,
            f"Gate {gate!r} expects a {expected_job_type!r} job, got {job_type!r}",
            attempt_count,
        )
    if in_flight_job_status in _IN_FLIGHT_STATUSES:
        return RegenEligibility(False, "A regeneration for this job/gate is already in flight", attempt_count)
    if attempt_count >= MAX_REGEN_ATTEMPTS:
        return RegenEligibility(
            False, f"Attempt cap ({MAX_REGEN_ATTEMPTS}) reached for this job/gate", attempt_count
        )
    return RegenEligibility(True, None, attempt_count + 1)


def estimate_regen_cost_usd(*, gate: str, provider_id: str, story_adaptation_model: str) -> float:
    """Rough pre-click cost estimate — no I/O, no S3 fetch of the source text.

    Gate 7 is exact (flat per-image cost table lookup). Gate 4 is a coarse
    estimate: the source text lives in S3, not on the job doc, and fetching it
    just to size a preview call isn't worth the round trip — this uses fixed
    token-count floors calibrated to a typical adaptation call instead of the
    real input/output size.
    """
    from app.services.credits import get_credit_cost, get_text_cost

    if gate == "gate7_prop_style_identity":
        return get_credit_cost("prop_design_sheet", provider_id)
    if gate == "gate4_story_adaptation_break":
        # Floors picked from typical story-adaptation calls: a few thousand
        # input tokens of source text, a few thousand output tokens of
        # scene/clip JSON.
        return get_text_cost(story_adaptation_model, input_tokens=3000, output_tokens=4000)
    return 0.0
