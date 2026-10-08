"""Turning per-field VLM comparisons into one verdict for a clip (WP5).

`shot_intent.compare_to_intent` deliberately stops at comparisons: it says what the model
answered and whether that matched the clip's intent, and refuses to decide what that means.
This module makes that decision, in one place, so the threshold is greppable rather than
buried in a handler.

NEVER FAILS A CLIP, BY CONSTRUCTION
-----------------------------------
#870 gives no evaluator blocking authority until its false-positive rate is measured on
real hardware, and nothing here has been measured. So the strongest verdict this returns
is "needs_human_review". `fail` is not in the vocabulary — not as a disabled branch, not
behind a flag.
When the FP rate exists and someone decides this gate can block, that is a deliberate edit
here with a number attached, not a config flip that was always one boolean away.

"needs_human_review", not a private "warn", because that is the value the rest of the
harness keys on (#892): `judge_rollup._FLAGGED` and the QA Review Queue's
`FLAGGED_VERDICTS` both select `fail` / `needs_human_review`. A "warn" was neither, so every
disagreement was invisible to PD and #870's false-positive rate could never be computed.

WHAT COUNTS AS A DISAGREEMENT
-----------------------------
Three per-field outcomes are NOT disagreements, and conflating any of them with one would
inflate #870's denominator:

  * unlabelled — the clip's prose named no framing or no move. Absence of intent is not a
    failed check. These are counted and reported, never scored.
  * unparseable — the model did not answer with a legal value. That is a prompt or model
    problem, not a bad render, and merging it into the disagreement count would make a
    misbehaving model look like a broken pipeline.
  * near miss on `shot_type` — one rung on the framing ladder (a `medium` read as
    `medium_wide`). Shot size is a continuum quantised into 7 buckets; treating an
    adjacent-bucket answer as a violation would fire on almost every clip. It is recorded
    so the near-miss rate stays visible, because if near misses dominate, the ladder is
    the problem rather than the renders.

A clip with nothing scorable is `not_applicable`, never `pass`. Absence of signal must
never read as "checked and fine" — the same rule `_identity_evaluator` follows.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.shot_intent import FieldComparison

# One hard disagreement is enough to flag. Not a tuned number and not presented as one:
# with two or three scorable fields per clip there is no meaningful threshold to tune, and
# a "2 of 3 fields" rule would mostly encode how many fields happen to be labelled. When
# #870 measures the FP rate, THIS is the line to revisit — with data.
MIN_DISAGREEMENTS_TO_FLAG = 1


def _intent_text(c: FieldComparison) -> str:
    """The intent as a reader should see it: a two-stage span as "opening → closing"."""
    if c.expected_closing:
        return f"{c.expected} → {c.expected_closing}"
    return str(c.expected)


@dataclass
class IntentVerdict:
    verdict: str          # "needs_human_review" | "pass" | "not_applicable"
    reason: str
    scored: int
    disagreements: list[FieldComparison]
    near_misses: list[FieldComparison]
    unparseable: list[FieldComparison]
    unlabelled: list[str]

    def to_dict(self, model: str | None) -> dict:
        """The `verdict_doc` shape `gpu_eval_generation` mirrors into `eval_scores`."""
        return {
            "verdict": self.verdict,
            "reason": self.reason,
            "model": model,
            "details": {
                "scored_fields": self.scored,
                "disagreements": [
                    {
                        "field": c.field,
                        "expected": c.expected,
                        "expected_closing": c.expected_closing,
                        "predicted": c.predicted,
                        "raw": c.raw[:200],
                    }
                    for c in self.disagreements
                ],
                "near_misses": [
                    {
                        "field": c.field,
                        "expected": c.expected,
                        "expected_closing": c.expected_closing,
                        "predicted": c.predicted,
                    }
                    for c in self.near_misses
                ],
                "unparseable": [
                    {"field": c.field, "raw": c.raw[:200]} for c in self.unparseable
                ],
                "unlabelled_fields": self.unlabelled,
            },
        }


def build_verdict(comparisons: list[FieldComparison]) -> IntentVerdict:
    """Collapse per-field comparisons into one verdict. See the module docstring for why
    `fail` is absent and why near misses and unparseable answers are not disagreements."""
    unlabelled = [c.field for c in comparisons if c.unlabelled]
    unparseable = [c for c in comparisons if c.unparseable]
    scorable = [c for c in comparisons if not c.unlabelled and not c.unparseable]
    near_misses = [c for c in scorable if c.near_miss]
    disagreements = [c for c in scorable if not c.agreed and not c.near_miss]

    if not scorable:
        return IntentVerdict(
            verdict="not_applicable",
            reason=(
                f"nothing scorable: {len(unlabelled)} field(s) unlabelled, "
                f"{len(unparseable)} unparseable"
            ),
            scored=0,
            disagreements=[],
            near_misses=[],
            unparseable=unparseable,
            unlabelled=unlabelled,
        )

    if len(disagreements) >= MIN_DISAGREEMENTS_TO_FLAG:
        named = ", ".join(
            f"{c.field}: intent {_intent_text(c)}, render reads {c.predicted}"
            for c in disagreements
        )
        return IntentVerdict(
            verdict="needs_human_review",
            reason=f"{len(disagreements)} of {len(scorable)} scored field(s) disagree — {named}",
            scored=len(scorable),
            disagreements=disagreements,
            near_misses=near_misses,
            unparseable=unparseable,
            unlabelled=unlabelled,
        )

    near_note = f" ({len(near_misses)} near miss)" if near_misses else ""
    return IntentVerdict(
        verdict="pass",
        reason=f"render matches intent on {len(scorable)} scored field(s){near_note}",
        scored=len(scorable),
        disagreements=[],
        near_misses=near_misses,
        unparseable=unparseable,
        unlabelled=unlabelled,
    )
