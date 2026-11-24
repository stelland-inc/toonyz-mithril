# Intent: redraws run out of order

- **Author:** mizan
- **Issue:** none yet. Found in QA step Q2 on 2026-11-14 (`docs/test-runs/2026-11-14-qa-q1-sabangsin-ep1-comparison.md`, local). The PD approved it ("Yes, build both").
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

A keyframe follows the frame of the shot before it in its scene: the "previous shot" reference that keeps the room, light and clothes the same (batch 3). It does that only when the frame before it is done when it is drawn.

- **What happened in Q2:** the PD redrew SH006 through SH012 by clicking Redraw on each shot in turn, before the one before had finished. Twice, every frame from SH007 on was drawn with no previous shot (`previousShot: null`).
- **The effect:** the room, its door and the furniture changed from shot to shot.
- **What the backend already had:** it can chain a scene (`chain`), but a chain only draws shots that are not yet drawn, and the page never asked for one.

## Proposed outcome

- **A second button on each frame card:** "Redraw from here to SHxxx, in order". It is shown when the shot has later shots in its scene.
  - It redraws this shot, then each later shot of the scene in turn, already drawn or not.
  - Each shot starts when the one before it ends, so each is drawn from the new frame before it.
- **The request field:** `redraw_following` on the frame submit, kept on the job as `rc3_chain_redraw`. `_start_next_frame` then redraws a next frame that is done; it still skips one that is being drawn.
- **No new setting.** The chain runs only with `RC3_SEQUENTIAL_KEYFRAMES_ENABLED`, as before.

## Out of scope

- **Redrawing a whole storyboard** across scenes.
- **Stopping a running chain from the page.** Each frame's job can still be cancelled.
