# GPU Evaluator Acceptance Gate (#870)

Every evaluator in the AWS GPU eval lane (#877) — Path B judge gates and GPU
evaluators alike — ships **warn-only**. This doc sets the bar an evaluator's
false-positive rate must clear *before its verdicts are trusted enough to
drive a decision* (pulling a gate, escalating a job type, prioritizing a fix).
It is written now, before any real GPU evaluator has produced a single
verdict, on purpose: a threshold picked after seeing the number is not a
threshold, it's a rationalization.

## Why this exists

This exact failure has shipped twice already:

- The grid retry gate false-positived on **10 of 12** rerolls and was pulled.
- The anchor-ratio detector over-fired at **71%** on the BG depth probe and
  was never wired in.

Both were caught because someone measured FP rate after the fact. The goal
here is to stop building on top of an evaluator whose FP rate is bad *before*
it costs PD review time or gets asked to gate something.

## The threshold

**FP rate ≤ 15%, on a minimum of 30 reviewed (flagged + human-decided)
verdicts.**

- `false_positive_rate = released / reviewed` — see `app/core/judge_rollup.py`.
- `reviewed` below 30 is not a decision, it's noise — treat the FP rate as
  "not yet measured," not as "passing," until the sample clears the floor.
- 15% is the line between "occasionally wrong, worth a human glance" and
  "confidently wrong often enough to burn review time." It sits well under
  both prior failures (83%, 71%) and is not a compromise between them — those
  two numbers are what "clearly should not exist" looks like, not a range to
  aim inside of.

An evaluator that has not cleared this bar:

- Keeps writing verdicts to `eval_scores` (the sample keeps accumulating).
- Must not be cited as evidence for a product/process decision.
- Must not gain any blocking authority — moot today since Path B is
  architecturally warn-only end to end, but binding if that ever changes.

Clearing the bar does not grant blocking authority by itself; it only means
the evaluator's number is trustworthy enough to *use*. Blocking is a separate,
explicit decision.

## How to measure it

1. Enable the gate's `_enabled` flag (default OFF).
2. For calibration, run at `_sample_rate = 1.0` against the Golden Set, not
   the production sample rate. `should_sample` (`app/core/judge_sampling.py`)
   is deterministic per `job_id` — a 30% production sample of a small set is
   not a number you can act on.
3. Have PD work the flagged-verdict review queue
   (`subscribeToFlaggedJudgeVerdicts` / `write_human_review`).
4. Read `GET /monitoring/judge-report?gate=<name>` (`app/api/routes/
   monitoring.py`) — `false_positive_rate` and `reviewed` are both on each
   gate bucket. Wait for `reviewed >= 30` before reading the rate as final.

## Scope

Applies to every `judge_gate*` (#672-#677) and every `gpu_eval_{name}`
(#868) evaluator, present and future. A new evaluator's config flags land per
`app/config.py:192-249`'s existing pattern (`_enabled` / `_sample_rate`,
default OFF) — this doc is what decides when someone is allowed to act on
what it reports.
