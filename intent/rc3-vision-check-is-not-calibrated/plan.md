# Plan: vision check calibration

Source: intent/rc3-vision-check-is-not-calibrated/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_QA_CALIBRATION_ENABLED` | off (on in `rc3.v3`) | Everything in the intent. |
| `RC3_VISUAL_QA_ESCALATION_MODEL` | `gemini-2.5-pro` | The second opinion on hard findings. Empty, or the check's own model, turns escalation off. |

## Data

| Where | What |
|---|---|
| `rc3Calibration/visualQa` | `{kinds: {kind: {n, kappa, ready}}, minItems, kappaReady, source, labelledAt}`. |
| Frame or clip `visualQa` | `promptId`; findings may have `unsure` or `overruledBy`; `escalation: {model, asked, confirmed, answers, error, callKey, costUsd}`. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_visual_qa.py` | `keyframe_checklist(structured)`, `payload(structured)`, `reply_schema(structured)`, `judge(structured)`, `garment_families`, `level_of`, `acting_kinds`. |
| `app/prompts/rc3_visual_qa.py`, `registry.py`, `prompts.lock.json` | `rc3_visual_qa_structured` v1. |
| `app/workers/handlers/rc3_visual_qa_check.py` | Structured call, `_escalate`, `acting_kinds()` (calibration cached 300 s). |
| `app/workers/handlers/rc3_frame_generation.py`, `rc3_clip_generation.py` | `structured=`, `acting_kinds()`. |
| `app/services/firestore.py` | `get_qa_calibration`, `set_qa_calibration`. |
| `scripts/rc3_visual_qa_calibrate.py` | `image` column, `export --append`, `score --save`. |
| `app/config.py`, `rc3_profiles.py` | The settings and `rc3.v3`. |

## Verification

- **Backend:**
  - `tests/test_rc3_qa_calibration.py`: 12 tests.
  - The visual QA, auto-redraw, redraw-following, frame, clip, keyframe, place, identity, lockfile and profile suites: 284 passed.
- **Pending:**
  - The PD labels about 50 frames per hard kind. Then run `score --save`, and turn on a kind only where κ ≥ 0.6 (VIS-T30..T31).
  - Paid: the escalation's cost per hard finding, and 0 wrong-direction corrections on the labelled set.
