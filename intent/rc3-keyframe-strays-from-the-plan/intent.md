# Intent: keyframes stray from the source, the framing and the background

- **Author:** mizan
- **Issue:** none yet. Found in the QA Q2 review of all 12 keyframes of 사방신 ep.1 after the PD's redraws (`docs/test-runs/2026-11-14-qa-q1-sabangsin-ep1-comparison.md`, local). The PD asked to check the backgrounds, the door types and the flow, and approved fixing all three causes ("Yes, fix all three").
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14

## Problem

1. **Narin drawn on the floor.**
   - In the source she opens the door, takes one step, hits the visitor's chest and stays standing. He then hugs her.
   - Staging has no "bump into" verb, so it wrote the collision as `fall`, with the detail "Collides face-first into his chest". The code makes every `fall` posture "fallen".
   - SH007 and SH009 showed her sitting on the floor.
2. **A close-up drawn as a two-shot.**
   - SH011 is an extreme close-up of the visitor's eye through the almost-closed door crack.
   - STAGING still listed Narin in the foreground, and the image showed both of them, with the door open.
3. **The door changes and multiplies.**
   - The flat's door was grey with glass, wood with glass, solid, or white with a digital lock, depending on the shot.
   - SH012 drew a second door next to Narin while the background's door stood at the back.
   - Nothing in the prompt told the image model to keep the background's doors and furniture.

## Proposed outcome

- **Ungated: a `fall` is a fall only when its text says so.**
  - The detail must describe falling: fall, trip, stumble, collapse, slip, the floor or ground, 넘어, 쓰러, 주저앉, and so on.
  - With no detail, it counts as a fall, as before.
  - Any other `fall` keeps the posture and reads "X bumps into Y, staying on their feet".
- **Under `RC3_KEYFRAME_FIXES_ENABLED`:**
  - **Close-ups:** in a close-up (camera `ECU` or `CU`) facing a character, the keyframe shows only that character. The others are "Not in frame", they get no PERFORMANCE line, and the check asks that they are not visible.
  - **The place rule:** a keyframe with a background reference ends with: "Draw the place exactly as in the background reference: the same doors, windows and furniture in the same colours and materials. Add no door, window or furniture the reference does not show; a part of the place it does not show uses the same materials and style."

## Out of scope

- **A "bump" verb in the staging schema.** The schema sits near Gemini's size limit (intent `rc3-staging-schema-too-large`).
- **Posture lines that contradict the storyboard** (SH005: lying against sitting; SH012: facing against leaning).
- **Room views from other angles.** The PD adds these on the sheets page (intent `rc3-one-background-for-every-zone`).
