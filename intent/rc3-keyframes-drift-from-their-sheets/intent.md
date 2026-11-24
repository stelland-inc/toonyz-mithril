# Intent: keyframes drift from their sheets

- **Author:** mizan
- **Issue:** none yet. This is the QA Q2 overhaul on 2026-11-14 (`docs/test-runs/2026-11-14-qa-q1-sabangsin-ep1-comparison.md`, local).
  - The PD found the keyframes visually unacceptable: "warna pintu berubah, karakter berubah, posisi ruangan berubah", and asked for a full overhaul ("coba lakukan rombak full").
  - The PD approved all six parts ("Yes, build all six").
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Even with the earlier Q2 fixes, and when drawn in order, the keyframes of 사방신 ep.1 drifted from their sheets:

- SH010, the first shot of S03, had no shot to follow. It drew Narin with brown hair and a tan jacket, Baek Eunho with black hair, and a different room. The drift carried on into SH012.
- An earlier SH009 dressed 은호 in a bathrobe.
- The flat's door changed colour and material from shot to shot.

Causes found in the frames' prompts and in the provider code:

1. **The model was never told what each reference is for.** With `IMAGE_REFERENCE_ROLES_ENABLED` off (as in the sandbox), each reference came only as "Reference image N — C_NARIN_PRESENT", under "draw every named character exactly as its reference image shows it". The sheet was not called the identity, the previous shot was not limited to place and light, and the labels were ids while the text said "Narin".
2. **Nothing in the text named the costume or the room.** The LOOK block had hair and eyes only, and part of it was in Korean ("은발에 가까운 회색 머리"). The background's door, windows and furniture were never described.
3. **A scene start had no previous shot,** even when the scene goes on in the same place seconds later (S02 → S03).
4. **The prompt was long and noisy:** about 2,000 characters, with ids in the storyboard text and the identity at the end.
5. **Checks only warned.** A hair mismatch was found and left in place.

## Proposed outcome

Gate `RC3_KEYFRAME_CONSISTENCY_ENABLED`, default off:

1. **Roles and names.**
   - References are named by role (`reference_roles_always`): a sheet is identity, a background is the setting, the previous shot is place, light, clothes and positions.
   - The previous-shot note (template `image_reference_roles` v3) now says faces and hair always come from the sheets.
   - A character sheet is labelled "Narin's character sheet".
2. **Cards.**
   - One structured vision call per character sheet or background image (template `rc3_sheet_card` v1) reads its fixed facts in English, booked on the ledger and cached by image in `projects/{p}/rc3SheetCards`.
   - Characters: hair, eyes, face, build, costume, accessories.
   - Places: door, windows, furniture, walls and floor, layout.
   - The LOOK block uses the card. It leaves out the costume when the scene changes that character's outfit from a source (Narin dressing for class).
   - A PLACE block prints the background card.
3. **Continuity across scenes.** The first shot of a scene follows the last shot of the scene before when both use the same background sheet.
4. **A cleaner prompt.** LOOK and PLACE come first, then the storyboard text with its ids removed ("Narin (C_NARIN_PRESENT)" becomes "Narin"). The stored frame text is unchanged.
5. **Hard checks that redraw.**
   - Hair and costume are asked from the card, and a visible door from the place card. These, and the extra-door question, are hard.
   - With `RC3_VISUAL_QA_REDRAW_KINDS=identity,place,crowd` a failing frame is redrawn once with the corrections.
   - A chained frame hands its chain to the redraw, so the next shot follows the redrawn frame.

## Out of scope

- **Cropping one clean figure from a multi-panel sheet.**
- **Showing or editing cards on the sheets page.**
- **Camera-direction-aware background views.**
- **Calibrating the new hard kinds** (design §11.3 asks for kappa ≥ 0.6 over 50 items before a kind acts). They act here for QA, by the PD's choice.
