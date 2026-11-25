# Intent: two authors write one keyframe

- **Author:** mizan
- **Issue:** none yet. This is roadmap task P1.2 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local). It covers VIS-09, VIS-10, VIS-18 and VIS-20 (P0), VIS-11, VIS-17 and STY-04, and blocker 7.
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-15
- **Approval:** the PD asked to start Phase 1 ("Mulai Phase 1"). Behind `RC3_SHOT_SPEC_ENABLED`, in `rc3.v2`.

## Problem

Staging (03b) and the storyboard (05) each describe a shot, and neither sees the other. Both reach the image model as "keep exactly". A frame's references are picked from 05's words by proximity. As a result:

- **Listeners got no sheet** (blocker 7) and were drawn as strangers. Their sheet row did not exist either, because only actors got rows.
- **Items leaked into unrelated shots:** the phone in the dream.
- **Staging contradicted the framing:** QA Q2's SH005 (lying against sitting) and SH011/SH012 (a close-up drawn as a medium shot).
- **A drifted or failed frame anchored the next shot,** and carried its drift forward.

## Proposed outcome

1. **A ShotSpec per shot, built by code from the current scene graph** (`app/core/rc3_shot_spec.py`):
   - **Framing:** staging's structured camera (size, angle, move, toward).
   - **Visible cast:** the first frame's cast with side, depth, posture and zone, plus the camera's subject in a point-of-view shot.
   - **Props:** held by a visible character, or lying in a zone on screen.
   - **Place:** the zone on screen.
2. **Before a keyframe is drawn, the storyboard's references are reconciled with the spec:**
   - a visible character with no drawn sheet blocks the draw with `VISIBLE_WITHOUT_SHEET`, before anything is paid;
   - a visible character's sheet is added (listeners);
   - a character or item that staging puts off screen is dropped. Anything staging does not know is kept.
3. **A code-written FRAMING line leads the prompt** and says who is in frame and that nobody else is. The spec and the reference changes are recorded on the frame.
4. **A previous frame anchors the next shot only when the PD approved it or it did not fail a hard check.**
5. **With the ShotSpec on, every story-pack character gets a sheet row,** so the sheet a block asks for can be drawn.

## Out of scope

- **Rebuilding the whole keyframe prompt from the spec** (the under-1,500-character prompt). Staging, LOOK and PLACE stay as they are, after FRAMING.
- **Compiling the vision checks from the spec.**
- **Recording posture conflicts between staging and the storyboard** for the PD.
- **A ShotSpec panel on the storyboard page.**
- **First-frame mode for lip-synced clips** (VIS-21). Whether Seedance keeps reference audio in first-frame mode is unverified.
- **In-clip cut detection** (`scdet`, DUR-06).
- **Re-pinning a direction's sheets** when a listener's sheet is drawn after the direction was made. Today that makes the direction stale.
