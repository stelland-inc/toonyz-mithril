# Intent: redraws carry stale corrections, and a skipped style score reads as perfect

- **Author:** mizan
- **Issue:** none yet. Roadmap task P2.3 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local), tasks 5 and 6.
- **Type:** fix (gated: `RC3_QA_CALIBRATION_ENABLED`, on in `rc3.v3`)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

- **VIS-07: a skipped style score reads as perfect.**
  - A sheet with no style anchors, no API key, or a failed scoring call was stored as a 1.00 pass. The PD saw a measurement that never happened.
  - Failed attempts were never sent back as negative references. The negatives read the job's own provider (WaveSpeed by default), while stage 2 forces Gemini (#1003).
- **PERF-13: the redraw chain has two bugs.**
  - The correction lived on the frame. When an automatic redraw failed, the correction stayed there. The PD's next manual redraw was then sent with that stale CORRECTION block and got no automatic redraw of its own.
  - Creating a frame job refused only a frame being drawn, and the check and the create were separate steps. A double click could pay for two draws of one shot.

## Proposed outcome

1. **An honest style score.**
   - A score that was not measured is stored as null, with its reason. It still passes, so it never triggers a style retry.
   - A sheet without anchors is scored against the project's style profile reference.
   - Negative references follow the provider that really draws.
2. **Corrections ride on the job.**
   - The check's automatic redraw is a job that carries its corrections (`rc3_qa_correction`) and the job it redraws (`rc3_auto_redraw_of`).
   - Any other draw sends no correction and clears the frame's old one.
   - Each draw the PD asks for gets at most one automatic redraw. The job's origin decides this, not a counter on the frame.
3. **One live job per frame.**
   - Creating a frame job checks and claims the frame in one Firestore transaction.
   - A frame that is queued or drawing for a job that is still live refuses the new job.
   - A frame held by a job that is missing or finished is free.

## Deviations

- **Plates and frames are not style-scored.** The audit also proposes sampling them, which is not done here.
- **The frontend shows a null score as "—".** The QA review already does this. Prop Designer only stores the score.

## Out of scope

- The vision check itself: `intent/rc3-vision-check-is-not-calibrated`.
