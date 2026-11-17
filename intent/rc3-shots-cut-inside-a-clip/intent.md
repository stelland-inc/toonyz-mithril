# Intent: RC3 shots describe several framings, so clips cut inside and contacts land wrong

- **Author:** mizan
- **Issue:** none yet (batch 1 of the production-workflow redesign, phase R0; RC-3)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Every RC3 direction shot becomes one Seedance generation of 5, 8 or 10 seconds. Prompt 03 is never told this:
- it says not to force a cut count;
- it treats a shot as a "responsibility assignment" where J/L cuts are allowed;
- `check_direction` has no rule about framings.

So shots describe two framings or a montage, and Seedance renders them as hard cuts inside the clip. In the 2026-11-13
run:
- **Hard cuts inside clips:** ffmpeg scene detection found about 9 inside 7 of the 16 five-second clips.
- **A two-subject frame drawn wrong:** S04_SH01 asked for her hands pushing the door and his boot in the gap, in a frame
  "focused on the bottom of the door" (the hands are about a metre above the boot), with no contact point. The hands were
  drawn on the lower panel near the hinge.

Pipeline A already sends "one continuous shot" and "Avoid: cuts" to its video model (`core/direction_beats.py`); RC3
sends neither.

## Proposed outcome

Behind a default-off gate (`RC3_ONE_FRAMING_ENABLED`):

1. **Direction (03)** uses a template version that appends Mithril's one-framing block after the language block, in
   Korean like the place-ID block (the package files stay byte-identical). The block says:
   - one shot = one continuous 5–10 s generation;
   - one framing per shot, and split the shot instead of writing "then cut to", montages or cross-cutting;
   - split subjects that sit at very different heights or distances;
   - name the contact point and part for hand or body contact.
2. **The clip prompt** ends with "One continuous shot from a single camera: no cuts, no scene changes."
3. **A warn-only heuristic** lists shots whose `composition` or `camera_movement` still describes a cut or a second
   framing (`framingWarnings`). The Direction panel shows them so the PD can rerun or accept.

## Out of scope

- **A structured `ShotSpec` with a framing field and a real check** (redesign R2).
- **Detecting cuts in rendered clips** (redesign R1, L2 QA).
