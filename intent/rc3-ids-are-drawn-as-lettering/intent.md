# Intent: IDs are drawn as lettering

- **Author:** mizan
- **Issue:** none yet. This is roadmap task P0.5 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local). It covers VIS-01, VIS-03 and VIS-05, and root causes RC-13 and RC-14.
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14
- **Approval:** the PD approved Phase 0 ("Mulai Phase 0").

## Problem

1. **IDs reach the image model as text.**
   - RC3 sheet props are named by their ID, and a reference label falls back to the asset ID.
   - The storyboard text carries "(C_NARIN_PRESENT)" and "(L_…)".
   - IDs are stripped only in consistency mode, and only for characters of a current scene graph.

   Gemini draws text it sees next to an image. On 2026-11-13, S02_SH02 printed "REFERENCE IMAGE 1 / NARIN'S CLP SMARTPHONE / ITEM:I_NARIN_CELLPHONE / CHAR:C_NARIN_PRESENT / BG:L_NARIN_STUDIO_APARTMENT". This is the client's "meaningless text".
2. **The background person guard exists twice,** in Python and TS, kept in step by a comment. The list-negation fix landed only in TS. The Python copy (Pipeline A backgrounds) still rejects the template's own "no characters or people" and misses plurals ("two children run"). This was blocker 4.

## Proposed outcome

1. **One exit point for RC3 provider text** (`app/core/provider_text.py`), ungated, run last on every keyframe prompt, reference label and clip prompt.
   - An ID becomes the entity's name. Names come from the StoryPack's `display_name`, then the "Name (ID)" pairs of the text itself, then the scene graph's cast.
   - An unnamed ID in a sentence becomes a kind word ("the place", "a character", "an item"). An unnamed ID in brackets is removed.
   - A label holding an ID becomes "Narin's character sheet", "Narin's phone (item)", "<place> (background)", or a kind word. It is never the ID.
   - The stored storyboard text is unchanged. Only what is sent changes.
2. **One rule file for both person guards** (`app/core/person_exclusion_rules.json`): keywords with plurals, the list negation, and benign idioms ("a body of water", "square-foot", "man-made"). Python reads it, and the TS guard imports it. A shared golden list runs in pytest and vitest.

Lettering instructions (`RC3_NO_LETTERING_ENABLED`) are part of the `rc3.v1` profile.

## Out of scope

- **A `displayName` field on RC3 props,** and labels on the sheets page (UX-13, roadmap P2.2).
- **The `screen_text` allow-list for intended in-scene text** (VIS-05, comes with the ShotSpec in P1.2).
- **Pipeline A prompts** (roadmap P3.3).
