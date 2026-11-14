# Plan: honest style score and redraw chains

Source: intent/rc3-redraws-carry-stale-corrections/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_QA_CALIBRATION_ENABLED` | off (on in `rc3.v3`) | Everything in the intent. It also covers Prop Designer sheets, which share the scorer. |

## Data

| Where | What |
|---|---|
| Job `style_score` | null when not measured; `style_reason` says why. |
| Job `rc3_qa_correction`, `rc3_auto_redraw_of` | On an automatic frame redraw. |
| Frame `qaCorrection` | No longer written by the check. A draw without corrections clears it. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/style_scorer.py` | `StyleScore.score: float \| None`, `not_measured`, `honest`, `anchor_images`. |
| `app/workers/handlers/prop_design_sheet_generation.py` | `_stage_score` with the style profile anchor; `GENERATION_PROVIDER` for stage 2 and the negatives. |
| `app/models/job.py` | `rc3_qa_correction`, `rc3_auto_redraw_of`. |
| `app/services/firestore.py` | `create_rc3_frame_job(auto_redraw)`, `_claim_frame` (transaction), `frame_holder`, `frame_is_held`. |
| `app/workers/handlers/rc3_frame_generation.py` | Corrections from the job; `_auto_redraw` by origin. |
| `src/components/Mithril/PropDesigner/types.ts`, `services/firestore/jobQueue.ts` | The score may be null. |

## Verification

- **Backend:**
  - `tests/test_rc3_redraw_chain.py`: 5 tests.
  - The frame, auto-redraw, redraw-following, sequential, storyboard route, visual QA and sheet judge suites: 166 passed.
- **Frontend:** `tsc` is clean.
- **Pending:**
  - Free: a double submit against the sandbox's Firestore, which should create one job (PERF-T23..T24).
  - Paid: a sheet job without anchors, which should store a varying score (VIS-T11).
