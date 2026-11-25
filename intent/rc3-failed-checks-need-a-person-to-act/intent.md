# Intent: A failed RC3 plan check needs a person to act on it

- **Author:** mizan
- **Issue:** none yet (batch 15; design `MITHRIL_SCENE_STATE_AND_PERFORMANCE.md` §11.1 L1/L2 policy; follows batch 6)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Batch 6's vision checks are warn-only. A keyframe with an extra person or lettering stays as it is until the PD notices and redraws it. A clip that fails stays in a Generate chain, and the next shots keep rendering, including continuous shots chained from its last frame. The design's policy was:
- redraw a keyframe once on a hard failure;
- stop a chain on a failed clip.

It waited for calibration.

## Proposed outcome

1. **Calibrated kinds.** `RC3_VISUAL_QA_REDRAW_KINDS` lists the check kinds allowed to act, for example `crowd,text`. Ops sets it only after the calibration script reports κ ≥ 0.6 over 50 labelled items for that kind. It is empty by default, so nothing acts.
2. **Keyframes.** A hard failure of a listed kind redraws the frame once. The redraw is told the corrections ("CORRECTION (the previous draw failed the plan check; fix exactly this): …"). The frame records `redrawnFor`, and the card says it was redrawn and why. A redraw that fails again is left for the PD; any other draw resets the count.
3. **Clips.** In a Generate chain, a hard failure of a listed kind:
   - keeps the clip;
   - marks it `redoSuggested` with the corrections;
   - stops the chain (`VISUAL_QA_STOPPED` on the queued shots).

   The clip card says to redo the shot, then Generate to go on. A Redo never stops anything.

## Out of scope

- Redrawing on soft findings, and automatic clip regeneration (paid, and a new take may fail the same way).
