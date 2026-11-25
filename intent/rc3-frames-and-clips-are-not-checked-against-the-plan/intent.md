# Intent: RC3 keyframes and clips are never checked against the plan

- **Author:** mizan
- **Issue:** none yet (batch 6 of the production-workflow redesign; design `docs/audit/MITHRIL_SCENE_STATE_AND_PERFORMANCE.md` §11)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

**The scene graph says what each shot must show, but nothing looks at what was drawn.** Since batch 3, the plan records for every shot:
- who is in frame and on which side;
- what they wear and hold;
- whether a door is open;
- how each character performs (batch 4).

**The free checks from batch 2 measure only signal-level faults:** cuts, fades, and how close a clip opens on its frame. A third person in the background, a missing character, a cardigan instead of sleepwear, a laugh that reads as genuine instead of sinister: the PD finds each of these only by watching every frame and clip.

Batch 1 had the faults that matter most:
- **Extra people** in keyframes.
- **Lettering in keyframes**: sound effects and captions. The lettering then carried into clips (design V-04; seen again in the batch 2 probe).

## Proposed outcome

Behind a default-off gate (`RC3_VISUAL_QA_ENABLED`, on top of the scene graph gate):

1. **Code writes the questions.**
   - **Per keyframe**, from the state at the start of the shot, as yes/no questions:
     - the number of people;
     - each character in frame, and their screen side;
     - outfit, held props, door states;
     - each character who is present but not in frame;
     - the starting expression, in the lexicon's cue words;
     - lettering in the image.
   - **Per clip**, from the change across the shot:
     - who is still there and who has left by the end;
     - outfit, held props, posture and door states at the end;
     - the ending expression;
     - nobody else appearing;
     - no cut, no lettering.
2. **A vision model answers.** It gets the image or clip and the character sheets labelled with the plan's names, but not the expected answers. The model is Gemini Flash (`RC3_VISUAL_QA_MODEL`). It may answer "unsure" when the thing asked about is not visible.
3. **Code judges.** Each mismatch gives:
   - what was expected;
   - what the model says it saw;
   - one targeted correction (design §11.2).

   Mismatches are `hard` (people count, a planned character missing, lettering) or `soft`.
4. **Warn-only.**
   - The result is stored on the frame or clip (`visualQa`) and shown on its card.
   - Nothing redraws, regenerates or stops a chain.
   - The call is recorded like every other RC3 call, and its cost is booked.
5. **Calibration.** A script exports every answer for a run with an empty PD column, and scores the PD's labels: Cohen's κ per check kind. A kind becomes a candidate for blocking or auto-redraw only after 50 labelled items with κ ≥ 0.6.

## Out of scope

- **Auto-redraw on hard failures, and stopping a chain on a failed clip.** Both wait for calibration.
- **OCR, CCIP identity scoring, TransNetV2 dissolves** (design §11.3 tools). The model's lettering question and the batch 2 ffmpeg checks stand in for now.
- **Episode-level checks (L3):** colour drift and transitions as planned.
