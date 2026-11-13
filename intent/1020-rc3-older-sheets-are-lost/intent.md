# Intent: A redrawn RC3 sheet loses the earlier one

- **Author:** Rafi Ramadhan
- **Issue:** #1020 (sibling of #1019, RC3 test lane epic #979)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-12

## Problem
On the RC3 sheets step (stage 41), the PD redraws a character, item or background sheet to fix
it (#1000). If the redraw is worse, there is no way back: the step shows only the latest
sheet, and nothing keeps a record of the earlier one. The PD pays for more redraws hoping to
get the old result back. Every frame and clip after this step uses these sheets as references,
so a sheet that got worse spreads through the whole run.

How each kind is saved today:
- **Background.** The page uploads the image to a fixed S3 key,
  `.../backgrounds/{bgId}/{angle}.webp` (`services/s3/types.ts:186`), and overwrites
  `angles[].imageRef` and `prompt` on the background doc (`bgSheet.ts:280`,
  `useRc3Sheets.ts:493-508`). The earlier file itself is overwritten in S3; it cannot be
  recovered.
- **Character / item.** A Prop Designer job draws the sheet and uploads it to a timestamped
  key, `props/{project}/{prop}/design_sheet_<ts>.png` (`prop_design_sheet_generation.py:487`,
  `services/s3.py:610`). The page then writes the job's `image_url` and prompt into
  `designSheetImageRef` / `designSheetPrompt` on the prop doc (`useRc3Sheets.ts:553`). The
  prop doc keeps no list; the earlier file stays in S3, and the completed job doc still has
  its `image_url`.
- Character and item sheets share this path (`useRc3Sheets.ts:530-556` handles every row whose
  kind is not `background`), so each draw since #1001 (`98f72506`, 2026-11-04) has its own S3
  file and its own completed job. Draws before #1001 went through `uploadPropDesignSheetImage`
  to the fixed key `designsheet.webp` and overwrote it; those are gone. Nothing in `Rc3Script/`
  calls that upload any more. The comment at `useRc3Sheets.ts:554` ("the URL never changes on a
  redraw") dates from before #1001 and is out of date.

Frames already keep a `history` of earlier draws (#1019 adds the UI for it).

## Proposed outcome
On stage 41, for any sheet of any of its three kinds (character, item, background) drawn more
than once after this ships:
- The PD can see that sheet's earlier images (image, when drawn), newest first, next to the
  current one.
- The PD can make an earlier image the sheet's current one again with no new image call.
  Steps after it react exactly as they do to a redraw today: the direction sees the
  sheet changed (`sheetDrawnAt`, #1000 D8) and goes stale.
- A sheet drawn once shows no history control.

## Affected users and systems
- Users: PD.
- Pipelines and project types: RC3 test lane (#979) only.
- Stages: `rc3-sheets` (stage 41): all three sheet kinds (`Rc3SheetKind`, `sheets.ts:18`). Direction, storyboard and video only as consumers of the
  current sheet.
- Backend: possibly the Prop Designer job (if history is written there rather than by the
  page). For design.
- Data: prop docs (`designSheetImageRef`, `designSheetPrompt`, `sheetDrawnAt`) and background
  docs (`angles[]` medium angle, `referenceImageRef`). New history fields must be additive;
  docs without them must load everywhere.
- Prompts: none.

## Constraints
- **Pipeline A is out, but it shares the docs.** RC3 sheets are pipeline A's prop and
  background docs (`rc3_direction.py:96-161`). PropDesigner and BgSheetGenerator must keep
  working unchanged and ignore the new fields. A redraw made from those pages writes no
  history, so an image it replaces is lost the same way it is today.
- Background history needs its own S3 key per draw; with the fixed key there is nothing to go
  back to.
- Going back must move `sheetDrawnAt` the same way a redraw does, or the direction would keep
  treating sheets it was built from as current (#1000 D8).
- History keeps each image's own prompt, so going back restores the image and its prompt
  together. The direction compares `description`, not the prompt, so that does not affect
  staleness.
- No new image calls; no user-facing settings. Strings via `t()`.

## Out of scope
- Pipeline A pages (PropDesigner, BgSheetGenerator): no history UI, no history writes.
- Rebuilding history from before this ships (S3 listing or old jobs).
- RC3 frames (#1019), clip draws (already have history).
- Deleting old sheet files.

## Measurement
No baseline. Done when, in a sandbox run, a character sheet, an item sheet and a background
each redrawn twice show both earlier images, going back to one makes the direction stale, and the next
direction uses that image.

## Decisions (2026-11-12, Rafi)
- **D1. A new S3 URL per character/item draw.** Resolved from the code: true since #1001 (see
  Problem). Fixing the stale comment at `useRc3Sheets.ts:554` belongs in this change.
- **D2. No backfill.** History starts empty and fills from the first draw after this ships, for
  all three kinds, as with #1019, plus the one image that draw replaces (D6). Old Prop Designer jobs are not read: pipeline A's PropDesigner
  page runs the same job on the same prop docs, and some completed jobs never became the sheet
  (`shouldApplyCompletion`, `sheetJobs.ts:40`).
- **D3. Only generated draws make a history entry.** Reference uploads only append to
  `referenceImageRefs` (inputs for the next draw) and text edits change prompt/description, not
  the image (`useRc3Sheets.ts:340-380`). Stage 41 has no upload of a finished sheet; the unused
  `patchImage` (`:249`) is dead code.

- **D4. Each entry records image, prompt, drawn-at, the references used for that draw, and the
  description at draw time.** References let the PD tell why two draws look different; the
  description is what D5 compares. Going back does not change today's `referenceImageRefs`.
  An entry also keeps the #1000 prompt fields (`promptBasis`, `promptSourceKo`), so the PD's
  Korean text for that prompt comes back with it. References apply to character and item
  sheets only; backgrounds take no reference uploads (`useRc3Sheets.ts:340`).
- **D5. Going back restores the image and its prompt, never the description.** The direction
  pins `description` (#1000 D8) and the frame and clip prompts read it, so it stays the PD's
  latest text. When the entry's description differs from the current one, the PD sees a
  warning that the image was drawn from older text before and after restoring. The #1000
  prompt fields come back with the prompt (D4). For a background, going back also resets
  `referenceImageRef`, which a draw sets to the sheet image (`useRc3Sheets.ts:507`); otherwise
  the steps after it keep using the replaced image.
- **D6. The image a redraw replaces is kept, even if it predates this change.** When a redraw
  replaces an image that has no history entry, that image becomes an entry first, with its
  image, its prompt and the description at that moment; drawn-at and references stay empty.
  Applies to all three kinds. This is not a backfill (D2): only the image still on the doc is
  kept, and earlier draws stay lost. Without it, every sheet that exists today would lose its
  image on its next redraw.

## Open questions
None.
