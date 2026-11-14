# Intent: a character is one busy image

- **Author:** mizan
- **Issue:** none yet. This is roadmap task P1.3 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local; RC-03).
- **Type:** feature (gated: `RC3_IDENTITY_ASSETS_ENABLED`, on in `rc3.v2`)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

On the 2026-11-13 and 2026-11-14 runs, the whole character sheet was the identity reference of every keyframe and clip. That sheet is a 25-figure page with printed panel labels and a "DO NOT CHANGE" list.

- **VIS-04:** the sheet's printed words and its many figures leaked into frames.
- **VIS-08 / SER-04:** the child and adult of one character were unrelated draws (brown pigtails, then long black hair).
- **VIS-12:** the sheet's costume was pinned everywhere: a cardigan in bed.
- **VIS-14:** a boy whose face the source hides was drawn in full, and the identity check pushed towards a full face.
- **VIS-06:** the project style profile reached only the sheets, so keyframes drifted in style.

## Proposed outcome

1. **Crops, not sheets.** One cheap vision call per sheet image returns the boxes of the neutral face, one head-to-toe standing figure, and the neck-down front view. Code cuts them onto grey, and they are cached by the image they were cut from.
   - **Keyframes** get the face and body crops.
   - **Clips** get one head-to-toe crop per character, within Seedance's reference limit.
   - **No usable crops** (none cut, the PD rejected them, or bad boxes): the sheet is sent as before, and the frame records `legacyReference`.
2. **No printed text on new sheets.** The character sheet prompt drops the panel labels and the "DO NOT CHANGE" list.
3. **Source constraints outrank sheets.** A "face never shown" constraint means no face crop is sent; only the neck-down view goes, or no image at all. The prompt leads with a SOURCE CONSTRAINTS block, the ShotSpec marks `faceHidden`, and the check asks that the face stays hidden.
4. **Outfits.**
   - The ShotSpec carries each character's `outfit`: the sheet's, or a sourced event's.
   - A source-changed outfit with no drawn image of its own sends the face crop only, so the costume comes from the text.
   - A sourced outfit change is also a W4 lasting state, so it can get an outfit sheet: drawn by edit, approved by the PD, and then its own crops.
5. **Variants inherit.**
   - The PD links a character to the one it is a variant of, with an age note.
   - The variant's sheet is drawn on the base character's face crop, with a sentence that keeps hair and eye colour.
   - A warn-only check compares the hair and eye colours the crop call read.
6. **One style.** The project style profile's first anchor goes to every keyframe as a style anchor. When the storyboard gives no style text, its keyword and rules are used.

## Deviations from the audit design

- **Crops are used unless the PD rejects them.** Approval is not required before use. The crop is a cut of an image the PD already chose, and the code rejects boxes of the wrong shape. Requiring approval would add a step per character before any keyframe.
- **Fix-by-edit for identity findings is not built.** It waits for the calibrated checks of P2.3. Until the identity kinds reach κ ≥ 0.6, a finding is not trusted enough to edit a frame by itself.
- **Outfit sheets need W4.** They need `RC3_STATE_REFS_ENABLED` and `RC3_WORLD_STATE_ENABLED` (plus the frontend flag), which `rc3.v2` does not set. Without them, the face-only fallback carries the outfit.
- **Variant links are per project.** The series registry (P2.5) replaces them.

## Out of scope

- A sheet approval step for the sheet itself.
- Re-reading sheet cards from crops.
- Backgrounds and plates (P1.4).
