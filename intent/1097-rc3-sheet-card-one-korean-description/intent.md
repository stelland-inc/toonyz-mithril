# Intent: the RC3 sheet card asks the PD for the look twice, and the prompt half is in English

- **Author:** Rafi Ramadhan
- **Issue:** #1097. From PD feedback on stage 41 (RC3 sheets), 2026-12-08.
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-12-08

## Feedback

> 그림 프롬프트는 한국어로 출력되어야함. 수정을 할 때 영문칸에 한글로 작성이 가능하기 때문에, 출력을 한글로 하고
> 지금처럼 2개의 칸을 하나로 합쳐야 할 필요 있음

(The drawing prompt should be shown in Korean. Korean can already be typed into the English box, so the output
should be Korean, and the two boxes should be one.)

## Problem

Each card on the sheets step (`Rc3SheetsStep` → `SheetEditArea`) has these text areas:

| Area | What it holds | Editable |
|---|---|---|
| 설명 (description) | The character's, item's or place's look | yes, saved as typed |
| 그림 지시문 (drawing instructions) | The whole prompt the next draw sends: the fixed sheet template (layout, views, identity rules, printed-text choice, genre) with the description and style filled in (`rc3PropSheetPrompt`) | yes, Korean is translated to English on save (#1010 D6) |
| 한국어로 읽기 (Korean reading) | A Korean translation of 그림 지시문, shown when the UI is Korean and the prompt hasn't been edited in Korean (#1010 D8) | no |
| Added sentences | The identity-anchor and style sentences the draw appends (M0 CP1.2, #1071) | no |

What's wrong with that:

- **The PD sees English first.** An unedited prompt is English in the box, and the Korean is in a second box
  under it. The PD's own Korean replaces it only after they edit the prompt.
- **Almost all of the prompt isn't the PD's to decide.** The template is fixed wording. The only part that is
  about this character is the description, which already has its own box.
- **Two boxes edit the same look, and the prompt wins.** Once 그림 지시문 has been edited, it is what gets drawn.
  A later description edit has no effect on the drawing. The card only shows `rc3_sheets_prompt_older` and the
  PD has to press rebuild. A PD who fixes the look in the description after touching the prompt gets a drawing
  that ignores the fix.
- **The description isn't translated.** `saveDescriptionImpl` (`useRc3Sheets.ts`) saves the text as typed and
  `rc3PropSheetPrompt` puts it into the English template as it is. Only the prompt box translates. Descriptions
  are almost all Korean (see Findings), so an unedited row sends a Korean description inside an English prompt.

## Proposed outcome

One Korean field per card: the description. The prompt is built from it and never shown.

1. **The description is the field the PD edits.**
   - The box shows the description in Korean, and the PD types Korean.
   - The prompt gets an English translation of it (the #803 / #1010 D6 translation,
     `useTranslateOnSave(text, 'image', projectId)`), stored beside the Korean (Q3). Rows that have no translation
     yet get one before they are drawn (Q4).
   - A description that arrives in English (rare, see Findings) is shown with its Korean reading in the same box,
     not in a second one.
2. **그림 지시문 and 한국어로 읽기 are removed from the card.** This covers characters, items and places, and
   the read-only box of a sheet drawn from the approved record (C-12).
   - The prompt is built from the same template as now, with the English description in it. The template
     changes only for a hidden face (Q1).
   - Each draw already stores the prompt it sent, its Korean and its basis in the draw history
     (`utils/sheetHistory.ts`). That is where the team looks it up.
3. **The added sentences become short Korean notices.**
   - **Identity:** "{base name}와 같은 인물로 그립니다" instead of the English anchor sentence.
   - **Style:** whether the project style is applied. The existing no-style hint (#1071 D4) stays.
4. **Rows with a hand-edited prompt keep drawing as before.**
   - Their card says an edited prompt is in use and keeps the rebuild button. Rebuild returns the row to
     drawing from the description.
   - Nothing is migrated. The `prompt`, `promptSourceKo` and `promptBasis` fields stay.

## Constraints

- **The template doesn't change, except for Q1.** The only intended change to what is sent is the description
  part becoming English. The rest is byte-identical to today (S3-008 golden). A hidden-face variant, if Q1
  chooses it, is a new variant beside the current one.
- **#1071 edit-redraw keeps working.** A redraw after a description change still edits the current picture.
- **Text goes through `public/translations.csv`.** No Korean literals in `src/components/Mithril` (lint
  `mithril/no-raw-hangul`).

## Findings (sandbox, 2026-12-08)

Read-only count over every RC3 project on `toonyz-mithril-sandbox`: 45 projects, 19 with sheet rows, 177 rows
(125 characters and items, 52 places). Prod was not checked: `.env.production` has no values in the checkout used,
and production runs Pipeline A, so it is expected to hold few or no RC3 rows.

- **Descriptions are Korean.** 163 of 177 are Korean, 5 mixed, 8 English, 1 empty. All 490 glossary variant
  descriptions are Korean (3 mixed). The 8 English ones are place descriptions repeated across 3 projects
  (copies). So the card's description is already Korean for almost every row, and the gap is the other way
  round: **Korean descriptions go into the English template untranslated today**, for every row whose prompt
  wasn't edited.
- **2 rows have a hand-edited prompt** (2 projects). Both PDs edited the English box, adding Korean only in places.
  - **최윤재:** the change is to the description part only (added "검은 정장을 입고", black suit) and the
    style name, typed in Korean. The template is unchanged. Under this intent, that is a description edit.
  - **꿈속 남자아이:** the template itself was rewritten for a face that is never shown. The face close-up,
    mouth-shape and "No rim light" lines were replaced by head-and-shoulders views with the face lost in
    backlight glare. The description was changed afterwards (an English "Look:" sentence was added), and that
    change is not in what is drawn: this is the "prompt wins" trap above, on a real row.
- **The template has no hidden-face layout.** `buildCharacterIdentitySheetPrompt` always asks for face
  close-ups and mouth shapes. The face-hidden constraint (S3-004b, O-12) only removes face words from the
  description. So the one real template edit was a workaround for a missing template variant, and removing
  the box removes the only workaround.

## Open questions

- **Q1: the hidden-face sheet.** Before the box is removed, the template needs a face-hidden variant chosen by the
  saved constraint (a change to the sheet builder in `PropDesigner/types.ts`, held by goldens; the builder is not a versioned registry template). Or the box is kept, behind a switch that
  defaults off, for cases like this. The first is preferred: the PD shouldn't have to rewrite the layout.
- **Q2: a switch or not.** With Q1 handled by the template, the change is UI only, and there are 2 edited rows,
  so it can ship ungated.
- **Q3: what is saved for an edit in Korean.** The descriptions are Korean already, so: the Korean stays in
  `description` (what the PD sees and edits), and the English translation is stored beside it and used for the
  prompt. That reverses the prompt box's order (English canonical, Korean beside it); the spec confirms it.
- **Q4: existing rows.** Unedited rows have Korean descriptions with no English beside them. They need the
  translation on first draw (or on load), not only on save, or they keep sending Korean.
- **Q5: prod.** Run the same count on prod once its config is available, before the change reaches prod.

## Out of scope

- The wording of the sheet template, apart from the hidden-face variant in Q1.
- Prompt boxes on other RC3 pages (storyboard frames, clips).
- Showing past prompts in the draw history UI.
