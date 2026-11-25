# Intent: RC3 clip defects reach the final cut unnoticed

- **Author:** mizan
- **Issue:** none yet (batch 2 of the production-workflow redesign; RC-9, V-18; L2 clip QA in the shot-planning doc)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Nothing looks at an RC3 clip's picture before the final cut. The only automatic check on a clip is the lip-sync loop, which listens to the audio.

Defects in the 2026-11-13 runs that ffmpeg alone can measure, at no provider cost:
- **Hard cuts inside clips.** 7 of 16 clips in the baseline; 2 of 25, plus one very fast pan, in the batch 1 run.
- **Clips that do not open on the approved frame.** Measured afterwards on the batch 1 clips with SSIM (first frame vs approved frame; see the plan for the setting), 6 of 25 scored below 0.5:
  - 5 of them opened on a different picture;
  - S03_SH020 restarted the door opening the previous shot had finished;
  - S03_SH100 began before the shoe was in the gap;
  - S01_SH060 opened much tighter;
  - S03_SH010 opened on the empty room;
  - S03_SH030 opened on another point of view;
  - the sixth, S03_SH120, is the same face framed wider.

  The earlier report counted only the 2 visible on a contact sheet.
- **Fades to black.** None in these runs, but a clip should never contain one.

The PD only finds these by watching every clip.

## Proposed outcome

Behind a default-off gate (`RC3_CLIP_CHECKS_ENABLED`), after a clip is shipped, three ffmpeg passes on the worker measure it:
- scene changes away from both ends (cuts);
- black segments;
- first-frame SSIM against the approved frame.

The clip records `clipChecks`:
- **Measurements:** `cuts`, `blackSegments`, `openingSimilarity`.
- **Flags:** `IN_CLIP_CUT`, `FADE_TO_BLACK`, `OPENING_NOT_FRAME`, the last when the similarity is below 0.5.

The clip card lists what was found, or "Checks passed (opening similarity …)".

The checks are warn-only: they never fail, redo or block a clip, and an error in a check leaves the clip unchecked.

## Out of scope

- **Checks with image or video understanding models** (identity, outfit, presence, expression; redesign batch 6).
- **Using the flags to redo a shot automatically, or to block the final cut.**
- **Last-frame continuity against the next shot** (needs the scene graph and `chain`, batches 3 and 5).
