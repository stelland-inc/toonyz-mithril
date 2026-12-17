# Plan: Art style moves to Sheets; the Script step shows the genre

source: intent/1156-rc3-script-step-asks-for-art-style/intent.md, spec.md
Issue: #1156
Status: draft
Date: 2026-12-17

## Context

The RC3 Script step (40) asks for 화풍, but the value is really used as prompt text for sheets (41) and storyboard
frames (43). Each of those looks at a different older setting first, so they can draw in different styles.

The spec (D1–D13) adds one project setting, `pipelineSettings.rc3ArtStyle`, edited on Sheets. Sheets and new
storyboards read it first. When it is empty, every older source applies as today. The Script step loses the field
and shows the Story setup genre, read-only.

The product owner requested this change. The Korean wording still needs a PD check; that does not block the work.

## Branch

A new branch, not `1147-rc3-must-have-points`. Of the files below, #1147 changes only `public/translations.csv`
(and so its generated file), so expect a conflict only there. After resolving one, run `npm run i18n:generate` and
check that no rows were lost: `i18n:check` does not notice dropped rows.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/core/rc3_storyboard.py` | `resolve_image_settings(..., art_style=None)`: a non-empty `art_style` wins, with source `project` | R10, R11 |
| `mithril-backend/app/services/firestore.py` | RC3 run service: `get_rc3_art_style(project_id)`; `create_rc3_storyboard_job` passes it on | R10 |
| `mithril-backend/tests/test_rc3_storyboard_core.py`, `test_rc3_storyboard_route.py` | New cases; `_FakeRuns` learns `get_rc3_art_style` | R10–R12 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 7 new keys (spec §4), `rc3_sheets_no_style_hint` reworded, `rc3_script_style` removed | R14 |
| `src/components/Mithril/services/firestore/types.ts` | `PipelineSettings.rc3ArtStyle?: string`; `stylePromptSource` gains `'project'` | R7, R10 |
| `src/components/Mithril/Rc3Script/components/StoryboardSection.tsx` | `STYLE_SOURCE_KEYS.project` | R10 |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts` | `stylePrompt()` reads `rc3ArtStyle` first | R7, R9, R13 |
| `src/components/Mithril/Rc3Script/steps/useRc3Step.ts` | Returns `artStyle` and `saveArtStyle(text)` | R6–R9 |
| `src/components/Mithril/Rc3Script/components/ArtStyleField.tsx` (new) + test (new) | The input, hint, [적용] and error | R6, R8, R9 |
| `src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx` | Renders `ArtStyleField` above `StyleProfilePanel` | R6, R7 |
| `src/components/Mithril/Rc3Script/utils/brief.ts` + test | `buildBrief` option `artStyle` | R4 |
| `src/components/Mithril/Rc3Script/index.tsx` + test | Removes the 화풍 field, adds the genre row, passes `artStyle` | R1–R5 |

`StyleProfilePanel` (shared with pipeline A), the prompt files and the brief's fields are not changed.

## Order of work

Each step leaves the tree green. Frontend: run `npx tsc --noEmit` and the touched tests, using Homebrew's Node and
`NODE_OPTIONS=--no-experimental-webstorage`. Backend: run the touched tests from the main checkout's `.venv`. Do not
run the full frontend and backend suites at the same time.

1. **Backend: the storyboard reads the new setting** (R10–R12).
   - Add the keyword `art_style: str | None = None` to `resolve_image_settings`. When it has text after trimming,
     return it with `stylePromptSource: "project"`. Otherwise the code path is the same as now.
   - Add `get_rc3_art_style(project_id) -> str` beside `get_image_gen_settings`. It reads `rc3ArtStyle` from
     `projects/{id}/settings/pipeline` and returns `""` for a missing document, a missing field or a non-string.
   - Let a failed read raise, as the Image Generator read beside it does. Do not copy `get_work_genre`, which logs and
     falls back: here that would pay for a whole storyboard in the wrong style.
   - Pass the value in `create_rc3_storyboard_job`. Auto-started storyboards use the same function.

   Done when: the existing assertions in both test files pass unchanged, the new cases pass, and so do
   `test_rc3_auto_start_stages.py` and `test_rc3_state_review_approval.py`, which also create storyboard jobs.

2. **Text and types** (R14). Add the 7 keys and reword `rc3_sheets_no_style_hint`. Keep `rc3_script_style` until step 5
   removes its last use. Add the two type changes and the `STYLE_SOURCE_KEYS` entry. Run `npm run i18n:generate`.
   Done when: both i18n checks and tsc pass.

3. **Sheets read the new setting** (R7, R9, R13). In `stylePrompt()`, return the trimmed
   `pipelineSettingsRef.current?.rc3ArtStyle` when it has text. The rest of the function stays as it is. Every sheet
   use (default prompts, #1071 edit draws, `styleText`) already goes through it.
   Done when: new `useRc3Sheets` cases pass for set, spaces only, and set with a project `styleId`; the existing tests
   and the golden prompts pass unchanged.

4. **The field on Sheets** (R6–R9).
   - `useRc3Step` returns `artStyle` (`pipelineSettings?.rc3ArtStyle ?? ''`) and `saveArtStyle(text)`, which trims and
     calls `setPipelineSettings({ rc3ArtStyle })`. Most Sheets tests fake `useRc3Step`, so this keeps their setup small.
   - `ArtStyleField` takes `saved`, `effective` (`sheets.styleText`) and `onSave`. Its input shows the PD's typed text,
     else `effective`.
   - [적용] is enabled when the trimmed input differs from `saved` and no save is running. With nothing saved, that
     includes the prefilled text (spec D7) and excludes an empty input.
   - On success, drop the typed text so the input follows `effective` again. On failure, keep it and show
     `rc3_sheets_art_style_failed`.
   - Give it `key={projectId}`, so typed text never carries over to another project.

   Done when: the `ArtStyleField` tests pass and the existing Sheets tests are green. A test that looks for "the only
   textbox" may need a more exact query.

5. **The Script step** (R1–R5).
   - `buildBrief(form, { genre, artStyle })`: `style` is the trimmed `artStyle`, else today's value.
   - Remove the 화풍 `Field`. Keep `form.style`, `formFromRunBrief` and `savedBriefOf` as they are: they still fill the
     brief and keep styles saved earlier.
   - In its place, show the genre row: label from `WORK_GENRES` through `toWorkGenreId(pipelineSettings?.genreHint)`,
     or `rc3_script_genre_none`. The button calls `setCurrentStage` with the id of stage key `id-converter`
     (`getStageIdByKey`).
   - Show neither the label nor "none" until `pipelineSettingsLoaded`, so "none" does not flash on load.
   - Remove `rc3_script_style` and run `npm run i18n:generate`.

   Existing tests to change in `index.test.tsx`: those that find or edit the style by its input.
   - The two [적용] tests edit the length instead; the saved `rc3Brief` still contains the default style.
   - The saved-settings, RC3-29 and N1 tests check the style in the submitted brief instead of on the page.

   Done when: the changed tests, the new ones and `brief.test.ts` pass.

6. **Full checks and sandbox walk** (all). Run `npm run lint`, `npx tsc --noEmit`, `npm test` and both i18n checks, then
   the backend suite, with `ruff check` on the changed files only. Compare any backend failure with the base branch
   before calling it new. Then do the walk below.

Ship as one PR. Deploy the backend before the frontend (spec §6). Reverting is safe in either order: the older code
ignores `rc3ArtStyle`.

## Sandbox walk

Use a project made for this test, not one a PD is using. The walk pays for one script run, two sheet draws and two
storyboards with their frames, so use a short story part.

1. **Script step.** No 화풍 field; the genre shows. The button opens Story setup; change the genre there and come back:
   the new genre shows. Write and approve a script.
2. **Sheets.** The field shows `2D 한국 웹툰풍`. Reload, and check in Firestore that `rc3ArtStyle` was not written.
3. Enter a clearly different style, press [적용] and draw one character and one background. Both follow it, without a
   new script run.
4. **Storyboard.** Make one. Its image settings show the same text with the source "프로젝트 설정", and the frames match
   the sheets.
5. Change the style again. The existing storyboard keeps its style, also when one of its frames is redrawn. A new
   storyboard uses the new one.
6. **An existing project with `rc3ArtStyle` not set.** Without drawing, compare one sheet's default prompt before and
   after the change: they are the same.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: steps 1 and 3 drift apart.** The order is written once in Python and once in TypeScript. | Sheets and frames would differ again, which is the bug being fixed. | Both put one trimmed value first and leave the rest alone. The same cases are tested on both sides: set, spaces only, set over older sources. Walk step 4 checks the result. |
| Clearing the field may seem to do nothing. | Script runs written while it was set carry the same text in `brief.style`, which is the next fallback. | Expected (spec D8). To change the style, the PD types a new one. |
| A new storyboard after a style change redraws and pays for every frame. | Cost. | Expected (spec §6). The hint says when a change applies. |
| The PD draws a sheet with typed but not applied text. | The sheet uses the old style. | [적용] stays enabled while the text is not saved, and the hint explains what the field does. If PDs trip over this, add a note by Draw. |

## Rejected alternatives

- **Keep 화풍 on the Script step and add a hint.** The smallest change, but a new style would still need a paid script
  run, and sheets and frames could still differ.
- **Make genre editable on the Script step.** A second place to set it, and it would need a copy of Story setup's lock
  rule (spec D11).
- **Save the style as the PD types, like 화풍 규칙.** A draw could start with half-typed text.
- **Send the style in the storyboard request.** Auto-started storyboards have no page to send it, and the server would
  have to trust the page (spec D3).
- **Copy the older styles into `rc3ArtStyle` with a migration.** Sheets and frames may disagree today, so a script
  cannot know which one the PD wants.

## Proof

- R1–R3, R5: `index.test.tsx`: no style input; genre label, none and "Fantasy"; the button opens stage 1; a changed
  `genreHint` shows; [적용] keeps the saved style.
- R4: `brief.test.ts` (`artStyle` set, spaces only, missing) and the submitted brief in `index.test.tsx`.
- R6, R8: `ArtStyleField` tests: prefilled, no save on open, prefilled text can be applied, a failed save keeps the text.
- R7, R9, R13: `useRc3Sheets.test.ts` and the existing golden prompt tests.
- R10, R11: `test_rc3_storyboard_core.py` and `test_rc3_storyboard_route.py`, including a read that fails: no job and no
  storyboard document is created.
- R12: no code path writes `imageSettings` after creation; walk step 5.
- R14: both i18n checks and `npm run lint`.
