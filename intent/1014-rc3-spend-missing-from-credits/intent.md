# Intent: RC3 spend is missing from the credits ledger

- **Author:** Rafi Ramadhan
- **Issue:** #1014
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-09

## Problem
RC3 became the main text-to-video pipeline on 2026-11-06, but none of its paid calls reach
the credits ledger (`credit_transactions`, `user_credits`, `credit_stats/global_stats`).
Every other pipeline books each paid call through `CreditsService.record_credit`; the RC3
handlers do not call it at all.

This was a deliberate test-lane decision that no longer holds:

- #980 D5: "No credit charge (admin test). Token usage and model are recorded per call."
- #982 D10 / #983 D11: frames and clips record `costUsd` on their own docs "for the epic's
  cost record", not as a charge.
- Handler docstrings (`rc3_script_generation.py`, `rc3_direction_generation.py`,
  `rc3_storyboard_generation.py`, `rc3_video_request_generation.py`, `rc3_frame_generation.py`,
  `rc3_clip_generation.py`, `rc3_lipsync.py`) all still say "internal admin test lane".

How it shows up: the Credits / Cost by Stage views, per-user totals, per-project usage and
provider breakdown show $0 for RC3 work. The heaviest cost, Seedance clip renders and
regenerations, is invisible there. The numbers exist only scattered across RC3 Firestore
docs (`usage` on LLM call records, `costUsd` on frame docs and on each clip `renders[]` entry).

Lip-sync speech is missed too: `rc3_lipsync.v3_line` / `v2_line` take an `on_tts` callback
for freshly synthesized audio, but `rc3_clip_generation.py` never passes one, so ElevenLabs
cost on RC3 dialogue clips is never booked (pipeline A books it via
`dialogue_mux.record_tts_credit`).

Observed: run an RC3 project from script to clip, and `credit_transactions` gains no rows
for it. Expected: one row per paid provider call, as for every other stage.

## Proposed outcome
- Every paid provider call RC3 makes (LLM script/direction/storyboard/video-request calls,
  Gemini frame images, Seedance clip renders including regenerations, lip-sync TTS) writes a
  `credit_transactions` row with the right user, project, job and provider, and its cost
  shows up in the user, project, provider and stage totals.
- Cost by Stage lists one row per RC3 job type (`rc3_script`, `rc3_direction`,
  `rc3_storyboard`, `rc3_frame`, `rc3_video_request`, `rc3_clip`), not merged into existing
  ones and not grouped. No dashboard change needed.
- A clip render with no Seedance token usage is booked at the duration estimate
  (`get_video_cost`) and its transaction is flagged `estimated: true`.
- Lip-sync speech freshly synthesized for an RC3 clip is booked as `elevenlabs`, same cost
  rule as pipeline A; cache hits book nothing.
- For a sample RC3 run, the ledger total for that project equals the sum of the `costUsd` /
  usage-derived costs already on the RC3 docs, within rounding.
- The RC3 clip cost cap (`BUDGET_REACHED`, `COST_UNKNOWN`) behaves exactly as it does today.

## Affected users and systems
- Users: admin (cost dashboards); PD and creator indirectly (their per-user totals).
- Pipelines and project types: text-to-video, RC3 stepper (sandbox `text-to-video`; check
  NSFW variant if RC3 is reachable there).
- Stages: RC3 stages 40–44 (script, direction, storyboard/frame, video request, clip); stage
  41 item sheets once #999 lands.
- Backend: job types `rc3_script`, `rc3_direction`, `rc3_storyboard`, `rc3_frame`,
  `rc3_video_request`, `rc3_clip`; handlers `rc3_*_generation.py`, `rc3_calls.py`,
  `rc3_lipsync.py`; `services/credits.py`.
- Data: `credit_transactions`, `user_credits`, `credit_stats`. RC3 docs already carry the
  cost inputs; no RC3 doc shape needs to change.
- Prompts: none.

## Constraints
- A failed ledger write must never fail or retry the RC3 job (same `try/except` + warning
  pattern other handlers use). A paid render must not be re-run because booking failed.
- No double counting: a render or call is booked once, including across retries,
  regenerations and chain re-entry.
- The ledger is record-only today (it increments `total_used_usd`; no balance is checked or
  deducted). This change does not add billing.
- Clip cost cap keeps reading the clip docs it reads today.
- Specs #980/#982/#983 decisions D5/D10/D11 are superseded by this one; their docs need a note.

## Out of scope
- Backfilling ledger rows for RC3 runs made before deploy. Counting starts at deploy; past
  spend stays readable on the RC3 docs.
- Speech-to-text (`transcribe_words`) cost: there is no price in `credits.py` yet.
- Charging, credit balances or blocking users on spend.
- Changing any price table or the Seedance token formula.
- Pipeline A stages; they already book.

## Measurement
Baseline: zero RC3 rows in `credit_transactions` today (confirm with a query on sandbox
before starting). After: one sandbox RC3 run end to end; compare ledger rows and totals for
that project against the cost fields on its RC3 docs; check Cost by Stage shows RC3 rows.

## Open questions
None. Answered 2026-11-09 by Rafi Ramadhan: no backfill (start at deploy); one Cost by
Stage row per RC3 job type; `COST_UNKNOWN` renders booked as a flagged estimate; lip-sync
TTS booked, STT left out until it has a price.
