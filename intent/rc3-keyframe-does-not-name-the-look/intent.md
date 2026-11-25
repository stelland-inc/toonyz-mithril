# Intent: a keyframe never says who has which hair

- **Author:** mizan
- **Issue:** none yet. Found in QA step Q2 on 2026-11-14, in the review of the redrawn keyframes (`docs/test-runs/2026-11-14-qa-q1-sabangsin-ep1-comparison.md`, local). The PD asked "cowo nya rambut putih apa item?" and approved the fix ("Yes, fix those first").
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Each character's sheet goes to the image model as a picture, but no line of the keyframe text names the character's hair, eyes or face.

- **Where the look lives:** the sheet's own description already carries it, and the direction keeps it (`assets[].description`).
  - 은호: "은발에 가까운 회색 머리, 흑주 같은 새까만 눈동자"
  - 나린: "Long straight black hair, dark brown eyes"
  - The dream boy: "얼굴이 보이지 않음"
- **What still happened in Q2:**
  - SH010 drew 은호 with black hair.
  - SH012 drew 나린 with short brown hair.
  - The dream boy's face was shown, against the source.
- **The vision check** asks nothing about hair, so both frames passed.

## Proposed outcome

Under `RC3_SHEET_LOOK_ENABLED` (the sheet sets the look):

1. **A LOOK block in the keyframe prompt.** For each character in frame at the start, it prints the identity phrases of their sheet's description: hair, eyes, face and marks. It does not print clothes, because a scene may change them (pyjamas in bed).
   - A character whose hair a sourced `change_hair` event changed is left to STAGING, which prints the new hair.
2. **A hair question in the keyframe vision check.** For each character in frame whose sheet the check can see: "Is X's hair the same colour and style as on X's sheet (the sheet: …)?"

## Out of scope

- **The costume.** In SH009 and SH010, 은호's coat was simplified into a plain robe. The sheet carries the costume, and printing clothes would fight scene changes.
- **Clips.** The clip starts from the keyframe image.
- **The hallway and entrance.** That needs a background per zone, a separate decision.
