# Plan: the RC3 sheet card has one Korean description

Source: intent/1097-rc3-sheet-card-one-korean-description/intent.md, spec.md
Issue: #1097
Status: draft
Date: 2026-12-08

## Context

Stage 41's card shows the description, an English 그림 지시문 box, a Korean reading of it and the added sentences.
Descriptions are Korean on almost every row, and they go into the English prompt untranslated. This plan:

1. Stores an English copy of each description beside the Korean and builds the prompt from it (spec D1–D5, D12).
2. Adds a hidden-face layout to the character sheet builder, chosen by the saved face-hidden constraint (D9–D11).
3. Removes the prompt box, the reading and the added box from the card, and adds two Korean notices (D6–D8).

Frontend only. No backend, no prompt registry change, no switch. About 3–4 days of coding, then the proof in §6 of
the spec.

**Order matters.** Steps 1–3 change what is sent while the old card is still in place, so each can be checked on the
card as it is. Step 4 changes the card last.

## Files that change

| File | Change | Spec |
|------|--------|------|
| `src/components/Mithril/PropDesigner/types.ts` | `faceHidden` in `buildCharacterIdentitySheetPrompt` and the two wrappers | D9, 4.3 |
| `src/components/Mithril/Rc3Script/utils/sheetPrompt.ts` | `faceHidden` in `Rc3PropSheetPromptContext`; `rc3PropSheetPrompt` / `rc3RecordSheetPrompt` pass it; description via `promptDescription` | D2, D10 |
| `src/components/Mithril/Rc3Script/utils/sheets.ts` | `descriptionEn`, `descriptionEnBasis` on `Rc3SheetRow`; `promptDescription(row)` | D1, D2, 4.1.1–2 |
| `src/components/Mithril/Rc3Script/utils/sheetHistory.ts` | Read `descriptionEn` on draw records | D12, 4.1.6 |
| `src/components/Mithril/Rc3Script/utils/nextDrawing.ts` | Edit diff uses the English copies | D12 |
| `src/components/Mithril/services/firestore/rc3Sheets.ts` | Write `descriptionEn` on draw records; a `writeDescriptionEn` for props and backgrounds | D1, D12 |
| `src/components/Mithril/services/firestore/types.ts` | Doc fields on `PropDocument` and the background doc | D1 |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts` | `ensureDescriptionEn`; call it after description save and before a draw; `faceHidden` into `defaultPrompt` | D3–D5, D10 |
| `src/components/Mithril/Rc3Script/components/SheetEditArea.tsx` | Remove the prompt box, reading and added box; notices; in-use note | D6–D8, 4.2 |
| `src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx` | Drop the reading hook and `Rc3ShowOriginalToggle` (only `SheetEditArea` used them) | D6 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | `rc3_sheets_identity_notice`, `rc3_sheets_style_notice`, `rc3_sheets_prompt_in_use`, `rc3_sheets_prompt_in_use_older`; remove keys no longer used | D7, D8 |
| Tests (see each step) | New and updated | §5 |

## Order of work

Each step leaves the tree green. After every step: `npm run lint` and
`NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/components/Mithril/Rc3Script src/lib/rc3`
(the flag is needed on local Node 26).

### Step 1: hidden-face layout (D9–D11)

1. `buildCharacterIdentitySheetPrompt` takes `faceHidden?: boolean`. When true:
   - the identity clause and style clause drop "face shape" and "eye color";
   - "No rim light." is left out;
   - the face-never-shown line follows the lighting line;
   - row two becomes the five head-and-shoulders views with the face lost in glare; row three is left out;
     "Row four" becomes "Row three";
   - the closing "Keep … identical" line drops "eye color, facial features".
   When false or absent, the string is unchanged.
2. `getCharacterDesignSheetPrompt` and `getCharacterSheetFromRecordPrompt` take and pass it, as their last optional
   argument, so Pipeline A callers are untouched.
3. `Rc3PropSheetPromptContext.faceHidden`; `rc3PropSheetPrompt` and `rc3RecordSheetPrompt` pass it for characters.
4. `useRc3Sheets.defaultPrompt` takes the identity list the draw uses and sets
   `faceHidden: isFaceHidden(list?.records?.[row.id])`. `nextDrawing` already has the list; pass it into
   `defaultPrompt` there. The card's own call uses the page's shown list.

Tests: `step3Regression.test.ts` passes unchanged. New goldens for `faceHidden: true` × (`textFree`, `identityAnchor`)
in `step3Regression.test.ts`; `sheetFromRecord.test.ts` gets one for the record path. A `useRc3Sheets.test.ts` case: a
character with a `face_hidden` record sends the hidden-face prompt; without it, the default.

Done in step 1 verification: the identity-anchor clause asks for hair style, hair color and build when the face is
hidden (it asked for facial features), and the four hidden-face strings are pinned as inline goldens in
`utils/hiddenFaceSheet.test.ts`.

Commit: `feat(rc3): hidden-face layout for character sheets (#1097)`.

### Step 1b: a face-hidden variant (D14)

Done. Anchored on the `torso` crop, not `body`: `body` is head to toe and shows the face.

1. `variantAnchorDetails` (`src/lib/rc3/rc3Identity.ts`): for a face-hidden record, the image is
   `base.crops.crops.torso` when usable, else `base.sheetImageRef`; `source` is `'torso'` or `'sheet'`. The sentence
   ends with `KEEP_IDENTITY_FACE_HIDDEN`.
2. `withoutVariantSentence` loops while the prompt ends with either ending.
3. `Rc3VariantAnchorDetails.source` gains `'torso'`; the card's anchor caption, the keeps line and the last-drawing
   notice get keys for it, and a sheet sent for a face-hidden row its own caption
   (`translations.csv`, `npm run i18n:generate`). Check `SheetEditArea`, `IdentityPanel` and the identity notice for
   other switches on `source`.

Tests: `rc3Identity.test.ts` for the image, the sentence and `withoutVariantSentence`; `nextDrawing.test.ts` for a
face-hidden variant's anchor and prompt; the card shows the neck-down caption, and Draw sends the torso crop.

Commit: `feat(rc3): #1097 step 1b, a face-hidden variant is anchored on its base's neck-down crop (#1097)`.

### Step 2: the English copy (D1–D5)

1. Types: `descriptionEn?: string`, `descriptionEnBasis?: string` on the prop and background docs; `Rc3SheetRow`
   gains both as `string | null`, filled in `buildRc3SheetRows` and the background row builder.
2. `promptDescription(row)` in `utils/sheets.ts` (D2).
3. `writeDescriptionEn(projectId, row, { text, basis })` in `rc3Sheets.ts`: one `updateProp` or background write of
   both fields. Backgrounds go through the same per-row write queue as `writePlacePrompt`, so it can't land between
   a place prompt write's read and write.
4. `ensureDescriptionEn(row)` in the hook (spec 4.1.3). It reads the row through `latestRow`, so a description saved
   meanwhile is the one translated. It patches the row in memory after the write.
5. `saveDescriptionImpl`: after the write, `void ensureDescriptionEn(...)` tracked by `track`, so a draw pressed
   right after waits for it (the draw already waits for tracked saves).
6. `rc3PropSheetPrompt` and the background branch of `defaultPrompt` use `promptDescription(row)`.
7. `submitSheetJob`: `await ensureDescriptionEn(latestRow(row))` before `nextDrawing`, then build from
   `latestRow(row)`.

Tests: `sheets.test.ts` for `promptDescription` (current, outdated, missing, empty). `useRc3Sheets.test.ts`:
English description writes its own copy with no fetch; Korean writes the translation and basis; a failed fetch
draws with the Korean and writes nothing; a description saved during the fetch leaves the late copy outdated; a
draw of a row with no copy translates first and sends English.

Commit: `feat(rc3): sheet prompts use an English copy of the description (#1097)`.

### Step 3: edit-redraw and draw records (D12)

1. `markPropSheetDrawPending`, `applyPropSheetDraw`, `applyBackgroundSheetDraw` store `descriptionEn` (the copy the
   prompt used, from `promptDescription` when it is the copy, else null).
2. `sheetHistory.ts` reads it into `Rc3SheetDraw.descriptionEn`.
3. `rc3NextDrawing` edit diff: `before` = `current.descriptionEn ?? current.description`; `after` =
   `promptDescription(row)`. The edited-prompt branch is unchanged.

Tests: `nextDrawing.test.ts` for both sides English, and an old record without a copy.
`sheetHistory.test.ts` for the new field. `Rc3SheetsStep.editRedraw.test.tsx` updated for English before/after.

Commit: `feat(rc3): sheet edit-redraw compares the English descriptions (#1097)`.

### Step 4: the card (D6–D8)

1. `SheetEditArea`: remove the 그림 지시문 `Field`, the prompt draft state and `leavePromptBox`, the unsaved-prompt
   banner, the reading block and the added-sentences block. Remove `Rc3LanguageFlag` from the row header and the
   card, with `sheetPromptCheck` and `rc3_language_flag_sheet_hint` (spec 4.2.3; it was first kept, checking
   `next.prompt`, and flagged rows the draw would translate first).
2. Add the identity notice (readable base name, as `baseName` today) and the style notice, with their test IDs.
3. An edited row: `rc3_sheets_prompt_in_use` (or `_older` when `older`) and the rebuild button. A from-record row:
   `rc3_sheets_prompt_from_record` as a note.
4. `Rc3SheetsStep`: remove `usePromptReadingTranslation`, `showOriginal` and the toggle; stop passing `reading` and
   `showOriginal`.
5. Strings in `translations.csv` (ko, en). Remove keys only this card used (`rc3_sheets_prompt`,
   `rc3_sheets_prompt_hint`, `rc3_sheets_prompt_unsaved`, `rc3_sheets_identity_added`, …) after grepping that nothing
   else uses them. `npm run i18n:generate`.

Tests: update `Rc3Steps.test.tsx`, `SheetEditArea.fromRecord.test.tsx`, `SheetEditArea.identity.test.tsx`,
`Rc3SheetsStep.linking.test.tsx`, `Rc3SheetsStep.editRedraw.test.tsx` and the other `Rc3SheetsStep.*.test.tsx` that
find the prompt box by `rc3_sheets_prompt`. Tests that typed into the box to change what is sent now change the
description. New: no prompt textbox for any row kind; notices with the right name; edited row shows the note and
rebuild; unedited row doesn't.

Then the full guards: `npm run lint`, `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm test`.

Commit: `feat(rc3): the sheet card has one Korean description (#1097)`.

### Step 5: proof on sandbox (spec §6)

1. `npm run dev:sandbox`. Redraw 5 characters from different projects (one name-heavy) and compare with their
   current sheets; a PD reviews.
2. Draw 꿈속 남자아이 (`C_NEW_DREAM_BOY` in project `DoeFvu9won1zJjzoImHq`) and one other face-hidden character 3 times each; no face may appear.
   If one does, change the D9 wording and its golden, and draw again.
3. Count the Hangul share of the sent prompts on the new draw records: only names and quoted text should be Korean.
4. Run the count script (`sheetStats.mjs`, kept under `scripts/` if the team wants it) against prod when its config
   is available. Many hand-edited prompts there means revisiting D13.

## Not in this plan

- Moving the sheet builder into the prompt registry (spec O3).
- Prompt boxes on other RC3 pages.
- A PD review of the notice wording (spec O1) happens in step 5, not as code.
