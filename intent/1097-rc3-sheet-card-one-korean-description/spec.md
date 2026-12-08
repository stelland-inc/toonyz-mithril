# Spec: the RC3 sheet card has one Korean description, and the prompt is built from its English

- **Issue:** #1097
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-12-08

RC3 lane only (stage 41, `Rc3SheetsStep`), behind the RC3 kill-switch (`RC3_ENABLED` /
`NEXT_PUBLIC_RC3_ENABLED`). Frontend only: no backend route, handler or package change.

---

## 1. Summary

1. **The card keeps one text field, the description, in Korean.** 그림 지시문, 한국어로 읽기 and the added-sentences
   box are removed from `SheetEditArea`.
2. **The prompt is built from an English copy of the description.** The copy is stored beside the Korean, written
   when the description is saved, and made at draw time for rows that have none or an outdated one.
3. **The identity and style sentences become Korean notices.**
4. **A character whose face is hidden gets a hidden-face sheet layout**, chosen by the saved face-hidden constraint.
5. **Rows with a hand-edited prompt keep it** until the PD presses rebuild.

## 2. Facts (from code, `sandbox` at `58586117b`, and the sandbox count of 2026-12-08)

1. **The description is saved as typed.** `saveDescriptionImpl` (`useRc3Sheets.ts:504`) writes `description` on the
   prop (`projects/{p}/propDesigner/settings/props/{id}`) or background (`…/bgSheet/settings/backgrounds/{id}`) doc.
   No translation.
2. **The default prompt puts the description in as it is.** `defaultPrompt` (`useRc3Sheets.ts:825`) calls
   `rc3PropSheetPrompt` (characters, items) or `buildBgImagePrompt` (places). Both insert `row.description`.
3. **Descriptions are Korean.** 163 of 177 sandbox rows; 490 of 490 glossary variant descriptions are Korean or
   mixed. So every unedited row sends Korean inside an English prompt today.
4. **Only the prompt box translates.** `savePromptImpl` (`useRc3Sheets.ts:577`) runs
   `useTranslateOnSave(value, 'image', projectId)` (`/api/prompt-translate`, glossary-masked) and stores
   `designSheetPrompt` (English), `designSheetPromptSourceKo` (Korean), `designSheetPromptBasis` (the description it
   was written against). A row with `promptBasis && prompt` draws its stored prompt (`promptToSend`, `:844`).
5. **Edited prompts are rare.** 2 of 177 sandbox rows. One is a description change made in the prompt box (최윤재).
   The other rewrites the layout for a hidden face (꿈속 남자아이), and its description was changed later without
   effect on the drawing.
6. **#1071 edit-redraw diffs descriptions.** `rc3NextDrawing` (`utils/nextDrawing.ts:116-122`) sends
   `before = currentDraw.description`, `after = row.description` for an unedited row. Both are Korean today.
7. **The sheet template has one layout.** `buildCharacterIdentitySheetPrompt` (`PropDesigner/types.ts:315`) always
   asks for face close-ups (row two) and mouth shapes (row three). It is a builder in a component module, not a
   `src/lib/ai/prompts/` template: it has no version and is not in the lockfile (`lockRegistry.ts`). Its wording is
   held by goldens (`step3Regression.test.ts`, S3-008).
8. **The face-hidden constraint is on the identity record.** `isFaceHidden(record)` (`src/lib/rc3/rc3Identity.ts:115`)
   reads `constraints[].kind === 'face_hidden'`. The page has the record through the identity list
   (`shownIdentity.records[row.id]`), and a draw through `nextDrawing(row, identityList)`.
9. **The from-record path is separate.** With `sheetFromRecord` on and an approved look, the prompt is
   `getCharacterSheetFromRecordPrompt` with server-composed English `lookText` (`rc4_sheet_from_record.py`, no face
   words for a hidden face). The PD's description and edit are not used. Same layout builder as fact 7.

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **Korean stays in `description`. The English copy goes in new fields beside it.** Props: `descriptionEn`, `descriptionEnBasis`. Backgrounds: the same two names. `descriptionEnBasis` is the exact `description` the copy was made from. | The PD sees and edits Korean (intent Q3). Every other reader of `description` (glossary fallback, look suggestion guard, the history) keeps working unchanged. The basis tells a current copy from an outdated one without a second timestamp. |
| D2 | **The prompt uses `descriptionEn` when it is current, else `description`.** Current means `descriptionEnBasis === description`. | An outdated copy must never be drawn: that is the "prompt wins" trap again. Falling back to `description` matches today's behaviour exactly. |
| D3 | **The copy is made on description save, and at draw time when it is missing or outdated.** Save: after the Korean write lands, translate and write the copy. Draw: before building the prompt, translate if needed and write the copy, then draw. English input (no Hangul) is its own copy, with no network call. | Save covers edited rows. Draw covers the 160-odd existing rows without a migration, and rows whose save-time translation failed. |
| D4 | **A failed translation doesn't block the draw.** The draw sends `description` as it is. The sheets page shows no Korean badge (4.2.3), and the next draw retries the translation. Safety-blocked text (NSFW projects) is silent, as in `useTranslateOnSave`. | Same warn-only rule as #1010 D5. Blocking would make one provider error stop the stage. |
| D5 | **The PD's description edit is never rewritten.** The translation writes only `descriptionEn*`. A description changed while a translation runs keeps the newer text; the late copy is written with its own basis and so is outdated on arrival (D2). | No lost typing. The basis rule handles the race without locks. |
| D6 | **Remove 그림 지시문, 한국어로 읽기 and the added-sentences box from `SheetEditArea` for every row kind**, including the read-only box of a from-record row. `Rc3ShowOriginalToggle` stays on the page only if another section still uses the reading; otherwise it goes too. | Intent item 2. |
| D7 | **Two Korean notices replace the added box.** Identity: `rc3_sheets_identity_notice` ("{name}와(과) 같은 인물로 그립니다"), shown when `next.anchor` is set, with the readable base name as today. Style: `rc3_sheets_style_notice` ("프로젝트 스타일을 적용합니다"), shown when the prompt the next draw sends contains the project style, whether the template carries it (every default character, item and place prompt does) or the draw appends it (#1071 `styleSentence`, an edited prompt that doesn't name it). First specified on `next.styleSentence` alone, which is null for every unedited row; found in the sandbox demo. `rc3_sheets_no_style_hint` stays. | Intent item 3. The notice says what the sentence does, not the sentence. |
| D8 | **A hand-edited row keeps drawing its stored prompt** (`promptToSend` unchanged). Its card shows `rc3_sheets_prompt_in_use` and the existing rebuild button. When the description changed since (`older`), the note says so (`rc3_sheets_prompt_in_use_older`). After rebuild, the row draws from the description like any other. `savePrompt` stays in the hook, unused by the card. | Intent item 4. Nothing is migrated, and nothing drawn changes until the PD chooses. |
| D9 | **The hidden-face layout is a branch of `buildCharacterIdentitySheetPrompt`, set by a new `faceHidden` argument.** Rows two and three become: "Row two, five head-and-shoulders views from different angles (front, three-quarter left, three-quarter right, slightly from below, slightly from above); in every one the face is lost in bright white backlight glare, only the outline of the hair readable. Row three is left out." The face clauses of the identity rule drop "face shape" and "eye color", and a line "This character's face is NEVER shown: draw no eyes, no nose, no mouth, no facial features in any panel." follows the lighting line. "No rim light" is kept off for this branch (the glare is a rim). Everything else is byte-identical. | This is the layout the PD wrote by hand (fact 5), made general. A branch keeps one builder for both paths (fact 9). |
| D10 | **`faceHidden` is passed from the identity record on both paths.** `rc3PropSheetPrompt` and `rc3RecordSheetPrompt` take it in their context; `defaultPrompt` reads `isFaceHidden(identityList?.records?.[row.id])` from the list the draw uses. No list: not hidden (as today). | One source of truth for the constraint, the one the PD saves in the identity panel. Fail-open like the rest of the identity path. |
| D11 | **No prompt version.** The builder is not a registry template (fact 7). The change is held by a new golden for the hidden-face branch, and the existing goldens prove the other branch is unchanged. If the team wants the builder in the registry, that is a separate issue. | Follows how the builder is governed today. Moving it is out of scope. |
| D12 | **#1071 edit-redraw diffs the English copies.** `before` is the current draw's `descriptionEn` when it has one, else its `description`. `after` is the description the prompt used (D2). The draw record (`currentDraw`, history entries) stores `descriptionEn` beside `description`. | The edit instruction goes to the image model, so it is English like the prompt. Old draw records have no copy and fall back, as D2. |
| D13 | **No switch.** | Two edited rows on sandbox, and the hidden-face case is covered by D9. Prod is counted before release (§6). |
| D14 | **A face-hidden variant is anchored on its base's neck-down crop, not its face.** When the row's record is face-hidden and it inherits from a base (`variantAnchorDetails`): the anchor image is the base's `torso` crop when usable, else its sheet, never the `face` crop; and the same-person sentence is "This is the same person as {name}{, age}. Keep the identity anchor's hair colour and build; take nothing of its face; change only what the age changes." `source` gains `'torso'`, and the card and the last-drawing notice name it; a sheet sent for a face-hidden row has its own wording. `withoutVariantSentence` finds both endings. | Today the draw sends the base's face crop and asks to keep its eye colour and face shape, which pulls the model towards a face the layout forbids. Found while verifying step 1. `torso` is the neck-down view keyframes already use for a hidden face (backend `rc3_identity.choose`); `body` is head to toe, so it shows the face. One difference from keyframes: with usable crops but no torso, keyframes send nothing, and a sheet draw sends the base's sheet, because the anchor clause tells it to take nothing of the face. |

## 4. Requirements

### 4.1 Data and translation (`services/firestore/rc3Sheets.ts`, `useRc3Sheets.ts`, `utils/sheets.ts`)

1. `Rc3SheetRow` gains `descriptionEn: string | null` and `descriptionEnBasis: string | null`, read from the prop or
   background doc. `buildRc3SheetRows` fills them; rows with no doc get null.
2. A helper `promptDescription(row)` returns `descriptionEn` when `descriptionEnBasis === row.description` and both are
   non-empty, else `row.description` (D2). `rc3PropSheetPrompt`, `buildBgImagePrompt`'s caller and `rc3NextDrawing`'s
   edit diff read the description only through it.
3. `ensureDescriptionEn(row)`: no-op when current (D2) or when `description` is empty. English input writes
   `descriptionEn = description` with no call. Korean input calls the translation (`'image'`) and writes both fields in
   one `updateProp` / background write. Errors are caught and returned; the row is not marked failed (D4).
4. `saveDescriptionImpl` calls `ensureDescriptionEn` after its write, without holding the description save open: the
   PD's save is done when the Korean lands (D5).
5. `submitSheetJob` awaits `ensureDescriptionEn(latestRow(row))` before `nextDrawing`, then builds from the row as it
   is after that write. A failure draws with `description` (D4).
6. Draw records written by the sheets step carry `descriptionEn` (the copy the prompt used, or null). `sheetHistory.ts`
   reads it; absent on old records.

### 4.2 Card (`components/SheetEditArea.tsx`, `steps/Rc3SheetsStep.tsx`)

1. The 그림 지시문 `Field`, the 한국어로 읽기 block and the added-sentences block are removed (D6). The prompt-unsaved
   banner (`rc3_sheets_prompt_unsaved`) goes with them.
2. The two notices of D7 render under the description, each with a `data-testid`
   (`sheet-identity-added-notice-{id}`, `sheet-style-notice-{id}`; `sheet-identity-notice-{id}` is the last-drawing
   notice's).
3. The Korean badge (`Rc3LanguageFlag`, "지시문에 한국어 포함 (n%)") is removed from the row header and the card. It measured a
   prompt the card no longer shows, and before a draw it flagged every row without a current English copy, although
   the draw translates first. The PD could not act on it. `sheetPromptCheck` and `rc3_language_flag_sheet_hint` go;
   the storyboard and video pages keep the badge.
4. An edited row (D8) shows the in-use note and the rebuild button. An unedited row shows neither.
5. A from-record row shows `rc3_sheets_prompt_from_record` as a note, without the box.
6. New strings go in `public/translations.csv` (ko and en), then `npm run i18n:generate`.

### 4.3 Template (`PropDesigner/types.ts`, `utils/sheetPrompt.ts`)

1. `buildCharacterIdentitySheetPrompt` takes `faceHidden?: boolean` and applies D9 when true. False or absent gives
   today's string, byte for byte.
2. `getCharacterDesignSheetPrompt` and `getCharacterSheetFromRecordPrompt` pass it through. Pipeline A callers
   (`PropListView`, `PropDesigner/index.tsx`) don't pass it.
3. `Rc3PropSheetPromptContext` gains `faceHidden`; `defaultPrompt` sets it per D10. Items and places ignore it.
4. With the face hidden, the identity-anchor clause asks for hair style, hair color and build, and nothing of the
   face (D9; found in step 1 verification).
5. `variantAnchorDetails` follows D14 for a face-hidden record. Rows that are not face-hidden are unchanged, sentence
   and picture.

## 5. Tests

- **Template goldens:** existing `step3Regression` goldens pass unchanged; a new golden for `faceHidden: true`, with and
  without `textFree` and `identityAnchor`.
- **Face-hidden variant:** the anchor is the base's torso crop, else its sheet, never its face crop; the sentence is
  D14's; `withoutVariantSentence` removes both sentences; a variant that is not face-hidden is unchanged.
- **`promptDescription`:** current copy used; outdated, missing or empty copy falls back.
- **`ensureDescriptionEn`:** English writes its own copy with no fetch; Korean writes the translation and the basis;
  a failed fetch writes nothing and returns the error; a description changed during the fetch leaves the late copy
  outdated.
- **Draw:** a row with no copy translates before submit and sends English; a failed translation still submits, with
  `description`; a hand-edited row sends its stored prompt; a face-hidden character sends the hidden-face layout, and
  the same row without the constraint does not.
- **Edit-redraw:** `before` and `after` are the English copies; an old draw record falls back to its `description`.
- **Card:** no 그림 지시문 textbox for any row kind; the identity and style notices show with the right name; an edited
  row shows the in-use note and rebuild; no Korean badge on the row or the card.
- **Existing tests** that look up `rc3_sheets_prompt` (`Rc3Steps.test.tsx`, `Rc3SheetsStep.*.test.tsx`) are updated to the
  new card. Tests of `savePrompt` in the hook stay.
- `npm run lint`, `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm test`.

## 6. Risks and proof

- **What reaches the image model changes for every unedited row** (Korean description → English). This is the fix,
  but it can change how sheets look. Proof: redraw 5 sandbox characters from different projects before and after, and
  have a PD compare. Also confirm with the Hangul share of sent prompts (from the draw records) that Korean drops to
  names and quoted text only.
- **Translation quality and glossary masking.** Names must survive. `/api/prompt-translate` already masks glossary
  names; the before/after check above includes a name-heavy description.
- **Hidden-face layout is unmeasured.** It is one PD's wording, generalised. Proof: draw 꿈속 남자아이 and one other
  face-hidden character 3 times each, and check that no face is drawn. If faces still appear, D9's wording changes
  before release.
- **Draw takes longer** for a row with no copy (one translation call). Once per description, then cached in the doc.
- **Prod has not been counted.** Run the sandbox count script against prod before the change reaches prod. If prod has
  many hand-edited prompts, revisit D13.

## 7. Open questions

- **O1: the Korean notice wording** (D7) — a PD reads it before release.
- **O2: places.** Answered: a place has no identity notice, and does show the style notice. The place prompt
  (`buildBgImagePrompt`) carries the style twice, with no added sentence.
- **O3: the builder in the registry** (D11). Worth its own issue; not needed here.
