# Intent: The PD can't fix an RC3 sheet's text or draw it from a reference image

- **Author:** Rafi Ramadhan
- **Issue:** #1000 (child 7 of #979, beside #999; #994 left `rc3-sheets` out of scope)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-03

## Problem
In the RC3 sheets step (`rc3-sheets`) the PD can only create entries and press Draw / Redraw
(`src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx`). PropDesigner, the sheet tool in
pipeline A, also lets the PD edit the sheet prompt, edit the description, and upload reference
images so a sheet is drawn image-to-image. RC3 has none of these:

- **Description is fixed.** A row's text is the glossary variant description, else the story
  pack `facts` (`Rc3Script/utils/sheets.ts:160`). Nothing is editable in the page. This text
  matters twice: it goes into the sheet prompt, and `build_assets` puts the prop
  `description` into the direction assets (`mithril-backend/app/core/rc3_direction.py`).
- **Prompt is hidden.** A character or item draw builds the prompt from the description, genre
  `'Modern'` and the project style (`Rc3Script/hooks/useRc3Sheets.ts:181-185`). A background
  draw builds it with `buildBgImagePrompt(style, description)` (`useRc3Sheets.ts:210`). The PD
  never sees either prompt and can't change it.
- **Text-only draws.** The draw sends no reference images, even though
  `/api/generate_prop_sheet/generate-image` already accepts `referenceImages` and prop docs
  already have `referenceImageRefs`. A PD who has the official character art can't use it,
  so a bad sheet means redrawing and hoping.
- **Sheet changes are invisible downstream.** Direction snapshots the sheets when it is
  submitted, but its staleness check pins only the script digest
  (`services/firestore/rc3Runs.ts:186`). A redraw after direction ran doesn't mark direction
  stale.

## Proposed outcome
On sandbox, in an RC3 project, in the sheets step:

1. For **every row** (character, item, background), the PD can edit the **description**. The
   edit is saved on the prop / background doc only, never written back to the glossary. The
   row shows the doc's text first, with the glossary text readable next to it as the original.
   The edited text is what the next draw uses and, for characters and items, what direction
   reads as the asset description.
2. For **every row**, the PD can see and edit the **prompt** before drawing. Korean input is
   handled the way PropDesigner handles it (#803). The default prompt stays what it is today.
   A prompt the PD never edited follows description edits on its own. An edited prompt is
   never overwritten by a description edit: the row says the prompt is older than the
   description and offers "rebuild from description".
3. For **character and item** rows only, the PD can **upload reference images from their
   computer**. A draw with references is image-to-image; a draw without them works as it
   does today.
4. When a background prompt is rejected for mentioning a person: an unedited default prompt
   keeps today's strip-and-retry. An edited prompt fails, the sentences that triggered it are
   shown, and "remove and draw" sends the stripped text with the PD seeing exactly what was
   sent.
5. Edits and references persist on the entry and survive a reload.
6. If a sheet's **image or description** changes after direction was made from it, direction
   (and what is built on it) shows as **stale**, following the #994 / D9 pattern. A prompt or
   reference edit alone doesn't (direction never reads them); it shows up once the PD redraws,
   because the image changes. Nothing reruns on its own. Directions made before this change
   carry no sheet pin and read as current (fail open, like `direction_is_current`).

## Affected users and systems
- Users: PD (primary), admin.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-sheets`; `rc3-direction` and later stages for staleness only.
- Backend: `build_assets` in `app/core/rc3_direction.py` (reads the prop `description`);
  direction currency check, if sheets join the digest.
- Data: `projects/{id}/props` docs (`description`, `designSheetPrompt`,
  `designSheetPromptSourceKo`, `referenceImageRefs`), background docs (`description`, the
  per-angle prompt `updateBackgroundAngleImage` already stores), `projects/{id}/rc3Runs/...`. Existing
  props, runs and directions must still load. A direction made before this change must not
  show as stale just because it has no sheet pin.
- Prompts: none expected. The character and object sheet prompt builders
  (`PropDesigner/types.ts`) are reused as-is.

## Constraints
- Sandbox only, like #991 / #994.
- Props are shared with PropDesigner, and background docs with BgSheetGenerator: an edit made in
  RC3 must look right in those tools and the other way round. Don't fork the data shape.
- The background route has a person-exclusion guard that returns 400 when a prompt mentions a
  person. Today the draw silently strips those sentences and retries once
  (`useRc3Sheets.ts:213-219`). A PD-edited prompt must not be silently changed without the PD
  seeing what was sent.
- The entry `name` (glossary ID) stays fixed. `build_assets` matches character sheets by
  name.
- No new model cost from an edit. Drawing stays an explicit PD action.
- New UI copy goes through `public/translations.csv` and typed `t()`.

## Out of scope
- Reference images for background rows (the background route is ModelsLab text2img and takes
  no references).
- Picking an existing sheet as a reference. Upload only for now.
- Renaming entries or changing their ID.
- Batch draw, the backend job queue, series master linking, genre picker (other gaps found in
  the stage 41 vs PropDesigner comparison, 2026-11-03).
- Prod rollout.

## Measurement
No baseline needed: the features don't exist in RC3 today (0 of 3). Done when, on sandbox, a PD
edits one background's prompt and draws it (the request carries the edited prompt), then edits
one character's description and prompt, uploads one reference image, draws, and:
- the sheet comes back from the image-to-image path (the request carries the reference),
- direction's assets show the edited description on the next direction run,
- an existing direction shows as stale after the redraw,
- the same prop opens in PropDesigner with the edited prompt and the reference attached.

## Open questions
None open. Decided 2026-11-03 (Rafi):
- Description edits stay on the doc, not the glossary: the glossary feeds the RC3 story pack,
  pipeline A and series IDs (#984/#986), so a write-back would change other runs. A later
  glossary change does not override an edit.
- An edited prompt survives a description edit (the #803 lesson: rebuilds threw away the
  director's Korean edits).
- Edited background prompt + person 400: fail and show, with an explicit "remove and draw".
- Staleness: new directions only, old ones fail open. Old snapshots do store image and
  description, but a separate check for a few sandbox runs isn't worth it; the PD can rerun.
- Staleness watches image and description only, not prompt or references.
- Filed as #1000, child 7 of #979.
