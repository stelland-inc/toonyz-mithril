# Plan: Characters and places drawn from the comic's panels

Source: [intent.md](intent.md), [spec-part-2.md](spec-part-2.md) (part 2, webtoons only)
Issue: #1209
Status: draft
Date: 2026-12-30

Four parts, committed directly on `sandbox`. No new switch: only webtoon projects change, and new ones are behind
`NEXT_PUBLIC_RC3_COMIC_ENABLED`. Novel and manga projects must send the same requests as before (P1); every step keeps
the tests that prove it.

## Before building

- **A. Part 1 on real episodes (a PD).** Part 2 depends on the panel cuts and on who is in each panel, both from the Comic
  step. Go on when: most panels are cut well and most name the right people (one webtoon project, two episodes).
- **B. The prompt text (the product owner).** Section 5 of the spec, and the two sentences in step 6. Needed before step 6.

Steps 1 to 4 do not depend on B.

## What the code showed

Facts that shape the steps, beside those in the spec:

- A beat's `source_refs` are paragraph numbers (`P0001`), so `P0001` is the first panel of the list.
- A character sheet's prompt is built in two ways, from the card and from an approved Step 3 look. Both end in
  `buildCharacterIdentitySheetPrompt`, so the rule is replaced there once.
- With "edit the current picture" on (#1071), a redraw after a new description **edits the old sheet**. After a change of
  panels that would keep the old, wrong person.
- The sheet worker and the place worker both **go on without a picture they cannot load**. P2 forbids that for panels.
- Every reference upload of a place goes to one fixed file name, so a second panel would overwrite the first.
- Cards are created with the glossary's description already saved. "Untouched" (E13) therefore means "equal to the
  glossary's", not "empty".
- The roster's description is asked for as "hair, clothing, distinguishing features". Its real detail is not checked yet.
- Copying a project already rewrites every stored address it finds. The new fields should need no code, only a test.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/Comic/comicText.ts`, `Comic/index.tsx` | `words` and `size` on each saved panel | E6, E7 |
| `src/components/Mithril/Comic/comicPanels.ts` (new) | pure: matching a character to the roster, candidates, ranking, automatic picks, style picks | E4–E7, E10, P4, P9 |
| `src/components/Mithril/services/firestore/comic.ts` | read a project's panel lists | P3 |
| `src/components/Mithril/services/firestore/types.ts`, `propDesigner.ts`, `bgSheet.ts` | `comicPanels`, `comicRosterId` | E4, E9 |
| `src/components/Mithril/Rc3Script/hooks/useComicPanels.ts` (new) | loads the lists for the open run; the picks of each card; cutting and saving them | E9, P2, P3 |
| `src/components/Mithril/ImageToVideo/ImageSplitter/useImageSplitter.ts` | `cropPanelFromSource` moves out to `cropPanel.ts`, unchanged, so the sheets page can use it | E9 |
| `src/components/Mithril/PropDesigner/types.ts` | `fromPanels` in `buildCharacterIdentitySheetPrompt` and its two callers | E3, E18 |
| `Rc3Script/utils/{sheets,sheetPrompt,nextDrawing}.ts`, `hooks/useRc3Sheets.ts` | the picks on a row; what is sent; a fresh draw when the pictures changed | E3, E8, E18, P5, P7, P8 |
| `src/app/api/prop-design/orchestrator/submit/route.ts`, `mithril-backend/app/models/job.py`, `services/firestore.py`, `workers/handlers/prop_design_sheet_generation.py` | `from_panels`: no style images, and stop when a picture cannot be loaded | E19, P2 |
| `src/app/api/bg/orchestrator/submit/route.ts`, `mithril-backend/app/api/routes/bg_jobs.py`, `workers/handlers/bg_generation.py`, `place_text.py`, `src/lib/ai/placeLines.ts` | `panel_urls`, `style_url`, and their text | E14, E19, P2, P10 |
| `src/components/Mithril/Rc3Script/components/ComicPanels.tsx` (new), `SheetEditArea.tsx`, `steps/Rc3SheetsStep.tsx` | section 6 of the spec | E16, E17 |
| `public/translations.csv`, generated files, `prompts.lock.json` | new text and changed prompts | P11 |
| tests next to each file | as below | all |

## Part 1: finding the panels (nothing visible)

1. **What the list is missing.** Save `words` (letters in the panel's lines) and `size` (box in pixels, when the page's
   size is known) on Use as story. Older lists keep working and are ranked by box alone.
   Done when: tests cover a new list, an old one, and a page without a size.
2. **Rules.** `comicPanels.ts`, all pure: name match without spaces (none or two gives no match), a character's panels
   through their beats, a place's through its scenes, "alone", the order, up to 3 picks, and the fallback of E5.
   Done when: tests cover a child and an adult of one name, a name matched twice, a character never alone, a place whose
   panels all show people, a missing page, and counts that differ (no panels at all, P3).
3. **Fields and storage.** `comicPanels` and `comicRosterId` on the documents. Upload each crop under its own name; a place
   uses the background upload with its own `angle` per panel, never `_reference`.
   Done when: tests cover two panels of one place giving two files, a copied project pointing at its own files, and a
   deleted page leaving the crops.
4. **Loading.** `useComicPanels` reads the lists once per run, only in a webtoon project. A failed read says so on the page;
   it never looks like "no panels".
   Done when: a novel or manga project makes no new read, and tests cover a failed one.

## Part 2: characters

5. **Pictures sent.** Base sheet, uploads, panels, 4 at most; the ones left out are shown as today. On the first draw, cut,
   store and save the picks, then submit. If one fails, stop with a message and draw nothing. When the pictures differ
   from those of the current sheet, draw fresh, never as an edit.
   Done when: tests cover the order and limit, a failed crop, a failed save, unchanged picks (no new upload), a removed
   pick, and a change of panels with "edit the current picture" on.
6. **Prompt (E18).** With panels, section 5's text replaces the "only from the description" rule and the identity-picture
   sentence. When a base sheet or uploads go too, it starts "The last {n} identity pictures are panels …", and a base
   sheet keeps its own same-person sentence. A hidden face leaves out "face". A person's edited prompt goes as written.
   Done when: with webtoon panels only, the prompt equals `out-characters/*/prompt_replaced.txt` of the trial, up to the
   picture labels; both ways of building it are covered; and `step3Regression.test.ts` and `hiddenFaceSheet.test.ts` pass
   unchanged.
7. **Worker.** `from_panels` on the job. The route sends no style images with it, and the worker fails the job when any
   identity picture cannot be loaded. Without the flag, nothing changes.
   Done when: backend tests cover both, and the existing sheet tests pass unchanged.
8. **Card.** "From the webtoon" with the picks, Change panels with all candidates and "Show all panels", the question "Who
   is this in the webtoon?", the notes of section 6, and E16's note. Draw all lists the cards without panels first. Load
   pictures lazily: an episode can have 300 panels.
   Done when: tests cover each state, choosing a match by hand, keeping it after a reload, and a panel with other people.
9. **Description (E13).** For a matched character whose description is empty or still the glossary's, use the roster's.
   Look at the roster's descriptions of 11화 first: "red jacket" is too little, "red jacket with two crossed white
   straps, dark red sash" is enough. If they are thin, change the extraction prompt (product owner), as a separate commit.
   Done when: tests cover an untouched, an edited and an unmatched character.

**Stop here and look (Stella or a PD), on sandbox:** draw 3 characters twice each. Expect some sheets to be wrong (spec,
section 8). Count them. If fewer than about 4 of 6 are right, improve the descriptions before going on.

## Part 3: places and style

10. **Place job.** `panel_urls` first, then the home picture; `style_url` only without panels (E19). They go with
    section 5's text, and the home sentence names the right picture. Only the project's own stored files are accepted (`may_use_key`). A panel that cannot be
    loaded fails the job. The text is built in `place_text.py` and `placeLines.ts`; the two must stay the same.
    Done when: `test_bg_rc3_jobs.py` passes unchanged, and tests cover panels with and without a home, another project's
    address refused, a failed download, and the check that keeps people out (P10).
11. **Place cards.** As step 8, without a match. The style image goes only with places that have no panels.
    Done when: tests cover a place with panels, with none, and with only panels that show people.
12. **Style (E10, E11).** On the first visit, with no style images and no style chosen, save up to 4 panels as the project's
    style images and use section 5's style text. With a style chosen, offer the button instead. Do it
    once: a person who removes the images does not get them back. A manga project gets only the note of E12.
    Done when: tests cover each case, two open tabs, and unchanged novel and manga projects.

## Part 4: the checks

13. **Checks.** `npm run i18n:generate`, `npm run i18n:check`, `npm run prompts:lock`, `npm run lint`, `npx tsc --noEmit`,
    `npm run test`, and the full backend suite, when the user says to run the suites.
    Done when: all pass, apart from failures that also fail on `sandbox`.
14. **Try it (a PD).** One webtoon episode through stage 41, then to its storyboard. Count: sheets accepted at the first
    draw, redraws per card, picks changed by hand, wrong matches, and time per card. Then open one novel and
    one manga project and check that their cards draw as before.
    Done when: the counts are in the intent, and a person decides on part 3.

Deploy the backend before the web app: the page sends fields an older backend would ignore, and it would then draw from
text without saying so.

To undo it: revert the commits. The new fields are then ignored, sheets already drawn stay, and saved style images can be
removed on the page.

## Risks

| Risk | Mitigation |
|------|------------|
| **Riskiest: character sheets that keep only the rough look.** "Replaced" was right in 2 of 3 trial sheets | The stop after step 9. Then fuller descriptions; then an automatic check against the panels, as its own plan |
| The Comic step names the wrong people, so the wrong panels are picked | Check A. The picks are visible before the draw and can be changed |
| A novel's prompt or request changes by accident | The new text is used only when panels are sent; the golden tests stay unchanged |
| `useRc3Sheets.ts` (1,600 lines) and `Rc3SheetsStep.tsx` (1,300) grow | Panel logic stays in `comicPanels.ts` and `useComicPanels.ts`; the two files only call them |
| Models other than Gemini follow the panels less closely; only Gemini was tried for characters | Say so to the PD. Seedream left comic marks on places in 3 of 6 |

## Left out

- Manga (E12): later, with its own wording and trial. It can reuse steps 1 to 5.
- An automatic check of a sheet against its panels, until the count after step 9 says it is needed.
- The storyboard's picture label for panels (the trial's fourth version): more change, no clear gain.
- Cutting one person out of a shared panel, and panels for items (spec, section 11).
