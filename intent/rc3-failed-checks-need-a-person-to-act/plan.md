# Plan: Act on calibrated RC3 plan-check kinds

Source: intent/rc3-failed-checks-need-a-person-to-act/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/core/rc3_visual_qa.py | `redraw_kinds`, `blocking_findings` (hard and listed), `correction_block` |
| app/workers/handlers/rc3_frame_generation.py | A draw reads `qaCorrection` and appends the block. A draw without one resets `autoRedraws`. `done` clears `qaCorrection` and records `redrawnFor`. `_auto_redraw` after the check writes the corrections, sets `autoRedraws=1` and queues a frame job (not chained); it does not run when `autoRedraws >= 1`. |
| app/workers/handlers/rc3_clip_generation.py | `redoSuggested` on the `done` write (only in a chain); `qa_stop` in the result; the chain fails the queued shots with `VISUAL_QA_STOPPED` and starts nothing |
| app/config.py | `rc3_visual_qa_redraw_kinds` |
| tests/test_rc3_auto_redraw.py (new) | which findings act; a frame redrawn once with the correction, not twice; an unlisted kind does nothing; a clip chain stopped with a suggestion, and not stopped with no kinds |

**Frontend:** `redrawnFor?` on frames and `redoSuggested?` on clips, with lines on the frame and clip cards, and two translations.

## Cost

At most one extra image ($0.039) and one Flash check per failed keyframe. A stopped chain spends less.

## Verification

- **Backend:** auto-redraw tests 4 passed.
- **Frontend:** VideoSection and StoryboardSection tests 112 passed; `tsc` and ESLint clean.
- **QA (after A5):** set the kinds that pass calibration and rerun A2. Frames with an extra person are redrawn once.
