# Intent: The Sheets step does not say what to do first, and every sheet needs its own click

- **Author:** Rafi Isakh
- **Issue:** #1158
- **Type:** improvement
- **Status:** accepted (2026-12-17)
- **Date:** 2026-12-17

## Problem

User feedback on the RC3 Sheets step (stage 41, `rc3-sheets`, "Characters & Places"):

1. **Nothing says to click "Prepare sheets".** Arriving from the Script step (stage 40), every entry reads "Not
   prepared yet" and its Draw button is disabled. The only way on is a small button in the top-right toolbar. The
   intro text is about Direction and never mentions it.
2. **The count is slow to read.** It says "0 of 9 drawn" ("9개 중 0개 완성").
3. **Drawing takes one click per sheet.** A script with 9 characters, places and props needs 9 entries opened and 9
   clicks on Draw.

## Proposed outcome

- While entries still need preparing, a box at the top of the page says so and holds the Prepare sheets button.
- The count reads "0/9 drawn" ("0/9 완성").
- Once prepared, "Draw all remaining (n)" draws every character, place and prop that has no picture yet, after one
  confirmation.
- Sheets that already have a picture are never redrawn by it.
- Drawing sheets one by one works exactly as today.

## Affected users and systems

- Users: PD.
- Pipelines and project types: every project type whose stage list includes `rc3-sheets`.
- Stages: Sheets (41) only.
- Frontend: `steps/Rc3SheetsStep.tsx`, one new hook and one new util, `public/translations.csv`.
- Backend, data, prompts: none.

## Constraints

- Each picture is a paid generation: nothing is drawn without the PD's confirmation.
- A batch draw sends exactly what that entry's own Draw button would send.
- A character linked to another version of the same person is drawn after that version, so its identity reference exists.
- New UI text goes through `t()` and `public/translations.csv` (ko + en).

## Out of scope

- Preparing entries automatically when the step opens: opening a page would then write to the project.
- Redrawing finished sheets in bulk.
- A server-side batch that continues after the page is closed.
- Cancelling a drawing that has already started.
- Showing a price in the confirmation.

## Measurement

No metric. Check on sandbox with a new script: the box appears, Prepare sheets removes it, and one confirmation draws
every remaining sheet. Finished sheets keep their pictures.

## Decisions (2026-12-17)

- **D1.** Draw all covers only entries without a picture.
- **D2.** Props are included with characters and places.
- **D3.** Individual Draw stays.
- **D4.** The count keeps one word: "0/9 drawn" ("0/9 완성"). It counts drawn sheets, not prepared ones.
- **D5.** Draw all leaves out an entry whose sheet can be reused from the series, and the confirmation says so.
- **D6.** The Korean wording in spec §4 is accepted.

## Open questions

None.
