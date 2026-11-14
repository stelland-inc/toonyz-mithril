# Intent: the STAGING text overrides the sheets

- **Author:** mizan
- **Issue:** none yet. This was found by QA step Q2 on 2026-11-14 (`docs/test-runs/2026-11-14-qa-q1-sabangsin-ep1-comparison.md`, local). The user approved the fix ("Yes, fix it first").
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14

## Problem

In the Q2 keyframes of 사방신 ep.1, faces and outfits drifted away from the character sheets. Baek Eunho was drawn with black hair, in a black turtleneck and a grey coat, instead of the sheet's silver hair and hanbok-style coat. Narin's hair changed in 2–3 frames.

- **The cause, from each frame's `sentPrompt`:** staging writes an outfit for every character at the start of a scene, with no source ("a stylish black turtleneck, black trousers, and a long grey coat"). The STAGING block printed it as "keep exactly", and the image model followed the words over the sheet. The storyboard text itself never describes Eunho's clothes.
- **The vision check made it worse.** It asked "Is Baek Eunho wearing a stylish black turtleneck…?", so a frame drawn to the sheet failed, and "Does Narin visibly show this condition: normal?" gave 9 false warnings.
- **Three text bugs in the same block:**
  - a move with no destination was printed "Baek Eunho moves to .";
  - a move to a door was printed with the door's id;
  - a gaze at a door was printed as its id ("looking at o_door"). An id in an image prompt can be drawn as lettering.

## Proposed outcome

1. **The sheet sets the look** (gate `RC3_SHEET_LOOK_ENABLED`, default off).
   - STAGING prints an outfit only after a `change_outfit` event that has a source paragraph. Staging's entry outfits are left out.
   - A neutral condition ("normal", "none", "정상", …) is printed for neither characters nor props.
   - The keyframe and clip vision checks follow the same rule: no question about an outfit the source did not give, and none about a neutral condition.
2. **The text bugs are fixed for everyone** (no gate). A move with no place reads "X moves.". A door is named by its description, in moves and in gazes. A gaze at an id that nothing names is left out rather than printed.

A look the source does give stays in the picture: the storyboard text carries it. For example, SH001's storyboard text says the girl is "in a messy dress", from the source's 원피스가 엉망진창.

## Out of scope

- **Fidelity of the dream boy's face.** The source never shows it, but the keyframe shows it clearly. This is a separate Q2 finding.
- **Shot framing against STAGING.** SH011 is an extreme close-up of an eye through a door crack, while STAGING places two people in the middle ground and the foreground.
- **Entity ids in the storyboard text** ("Narin (C_NARIN_PRESENT)"). No lettering was drawn from them in Q2.
- **Staging's own outfit field.** It stays in the schema and the graph; the gate only changes what is printed and asked.
