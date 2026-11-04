# Spec: Set style anchors from the RC3 sheets step

- **Issue:** #1002 (part of epic #979; follows #1001; spin-off bug #1003)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-04

This is sandbox only, behind the RC3 kill-switch (`RC3_ENABLED` / `NEXT_PUBLIC_RC3_ENABLED`), and
frontend only. The submit route, the worker, Prop Designer and every prompt template stay as they
are.

---

## 1. Summary

In `rc3-sheets`, once a run is picked, the step shows Prop Designer's `StyleProfilePanel` at the
top. The PD uploads 2–4 style anchors and writes style rules there. They are saved to the
project's one `propDesigner/settings.styleProfile`, the same document Prop Designer reads and
writes. Nothing changes on the draw path: since #1001 every character and item draw goes through
the submit route, and that route already loads the profile and sends the anchors. On completion,
RC3 stores the prompt as it was submitted, not the worker's style-corrected rewrite (D6).

What the code showed:

1. **The panel is reusable as it stands.** `PropDesigner/StyleProfilePanel.tsx` takes
   `{ projectId, profile, onSave(anchors, styleRules) }`.
   - It uploads from disk (png, jpeg, webp) one file at a time through
     `/api/prop-design/style-anchors/upload`, up to 4 (`MAX_ANCHORS`).
   - It saves straight after an upload or a remove, and 500 ms after the last keystroke in the
     rules box.
   - It is collapsed by default, its copy is the existing `propdesigner_*` keys, and it is styled
     dark only (`bg-gray-900/60`, `text-gray-200`).
2. **The upload route** stores the file at `props/{projectId}/style-anchors/anchor_{ts}.{ext}` and
   returns a raw S3 URL. On sandbox, its bucket (`AWS_S3_BUCKET`) and the main helper's
   (`NEXT_PUBLIC_AWS_BUCKET_NAME`) are the same (checked 2026-11-04, without printing the values).
3. **The store.** `saveStyleProfile(projectId, { anchors, styleRules, styleKeyword })` merges a
   whole new `styleProfile` and bumps `version` (`services/firestore/propDesigner.ts:91`).
   - `getStyleProfile` is a one-time read.
   - Prop Designer reads the profile once on mount and re-reads it after each save
     (`PropDesigner/index.tsx:633,651`).
   - `styleProfile.styleKeyword` has no readers.
4. **The draw path is already wired.** The submit route calls `getStyleProfile(projectId)` on
   every submit. It sends `anchors` as `style_anchor_urls` and `styleRules` as `style_rules`, with
   `max_style_retries: 2` (`route.ts:100-102,182-185`). The worker labels the anchors `STYLE
   ANCHORS — … visual style ONLY` and logs `Adding N style anchor(s)` (`providers/image/gemini.py:190`).
4a. **Style rules do nothing without anchors.** `_stage_score` returns `pass` with reason
   `no_anchors` when the job has no anchors (`prop_design_sheet_generation.py:512`), so rules alone
   are never scored. They are not put into the prompt either.
5. **What scoring does once a project has anchors.**
   - Every draw is scored by `gemini-2.5-flash` against the anchors and rules, and passes at a
     score of 0.75 or more (`core/style_scorer.py`). The scorer fails open on error.
   - A failed score re-runs the **same job doc**. `_queue_style_retry` sets `status="pending"` and
     overwrites `prompt` with `original + "\n\nSTYLE CORRECTION: Previous attempt drifted — …"`. A
     second retry appends to that again. Each attempt's prompt and output are kept in
     `style_attempts[]`, and `style_attempts[0].prompt` is the prompt as submitted.
   - After 2 retries the job fails with `STYLE_DRIFT`.
   - Each attempt records its own credit (`_stage_generate`).
   - Failed attempts are not sent back as negatives (#1003).
6. **RC3 stores `job.prompt` on completion.** `useRc3Sheets.ts:551-554` writes
   `updatePropDesignSheetImage(…, job.prompt)` and `patchRow(row, { prompt: job.prompt })`. After a
   retry that is the corrected text.
   - On an unedited row it is hidden: the box shows `defaultPrompt(row)`, and the next draw
     rebuilds the default.
   - On an edited row (`promptBasis` set) it leaks. `promptToSend` sends `row.prompt` as stored,
     so the next draw carries the old `STYLE CORRECTION` paragraph, and the box shows it when the
     PD wrote English (`SheetEditArea.tsx:39`).
   - Prop Designer avoids this because it saves the prompt it submits at submit time, not the
     job's.
   - This corrects #1001 spec fact 6, which said a style retry is a new job.
7. **RC3's style text** is `stylePrompt()` in `useRc3Sheets.ts`: the project style
   (`getProjectStylePrompt`), else `run.brief.style`, else `''`. It depends on the picked run, and
   it isn't exported.

---

## 2. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| | *Accepted by Rafi 2026-11-04 as recommended.* | | |
| D1 | Placement | Inside the step's `up.run &&` block, as its first element, above `rc3_sheets_intro`. Collapsed by default, as the panel already is. Not shown before a run is picked. | Intent decision "top of the sheets step". D4 writes the run's style text, which needs a run (fact 7). The panel is project-level either way. |
| D2 | Component | Reuse `StyleProfilePanel` unchanged. No fork, no new props, no restyle. | Fact 1: it already does upload, remove, the max of 4, debounced rules and errors, with reviewed copy. Restyling it would also change Prop Designer. The dark-only card is a cosmetic mismatch on a light theme (§6). |
| D3 | Loading and saving | A new hook, `useRc3StyleProfile(projectId)`, does a one-time `getStyleProfile` on `projectId` change, with errors swallowed to `null` as in Prop Designer. Its `save(anchors, styleRules)` calls `saveStyleProfile(projectId, { anchors, styleRules, styleKeyword })` and then re-reads. No `onSnapshot` subscription. | Fact 3, same pattern as Prop Designer. Draws read the profile on the server at submit (fact 4), so the page's copy can never make a draw stale. Prop Designer and RC3 don't run side by side on an RC3 project, and a reload shows the other side's change. |
| D4 | `styleKeyword` written | The RC3 style text: `useRc3Sheets` exposes `styleText` (today's `stylePrompt()`), and the step passes it to `save`. | Intent decision Q1: the copy says what RC3 sends as `Style:`. |
| D5 | Draw path | Unchanged. No new field on submit, and no prompt change. Character prompts keep `Style: <text>` and items keep their template's slot, with or without anchors. | Fact 4, intent outcome 5. |
| D6 | Prompt stored on completion | Store `job.style_attempts?.[0]?.prompt ?? job.prompt`, the prompt as submitted, both on the prop doc and on the row. Done in a pure helper, `submittedPrompt(job)`, in `utils/sheetJobs.ts`. | Fact 6: once anchors exist, a retry happens on a normal draw, and an edited row would otherwise carry `STYLE CORRECTION` text into later draws. This matches Prop Designer, which stores what it submitted. It changes nothing for jobs that never retried. |
| D7 | Retries and cost | Keep the route's `max_style_retries: 2`; no RC3 override. While a retry runs, the row shows drawing (the job is back to `pending`). `STYLE_DRIFT` keeps #1001's message, and the row keeps its previous sheet. | Same as Prop Designer. Worst case per click is 3 draws, 3 credits and 3 flash scores (fact 5). The proof records how often a retry fires, and that number decides whether RC3 needs its own cap. |
| D8 | Anchor change | No stale signal, notice or auto-redraw (intent decision). | Intent. A redraw stamps `sheetDrawnAt`, and direction goes stale through the #1000 path. |
| D9 | Copy | No new translation keys; the panel's `propdesigner_*` copy is used as is. | Fact 1. The hint says "every prop generation", which is accurate here: RC3 sheets are prop docs. |

---

## 3. Requirements

- R1. With a run picked, `rc3-sheets` shows the style profile panel first. Without a run it
  doesn't (D1).
- R2. Uploading, removing and editing rules there writes `propDesigner/settings.styleProfile` with
  `version` bumped and `styleKeyword` set to the RC3 style text (D3, D4).
- R3. A profile set through Prop Designer shows in RC3 after a reload, and the other way round
  (D3).
- R4. With anchors set, every character and item draw logs `Adding N style anchor(s)`. With none,
  or after all are removed, draws behave as before #1002 (fact 4, D5).
- R5. After a style retry, the stored prompt (prop doc and row) is the prompt as submitted, with no
  `STYLE CORRECTION` text (D6).
- R6. Prompts, the submit route, the worker, Prop Designer and background rows are unchanged
  (D2, D5).

---

## 4. Data

No new fields and no migration.

- Read and written: `projects/{id}/propDesigner/settings.styleProfile` (`anchors`, `styleRules`,
  `styleKeyword`, `version`, `updatedAt`).
- New S3 objects: `props/{id}/style-anchors/*`. Removing an anchor leaves the object in place, as
  in Prop Designer.
- Read: `job_queue/*.style_attempts[0].prompt` (D6).

---

## 5. Design (frontend only)

- `Rc3Script/hooks/useRc3StyleProfile.ts` (new): `{ profile, save }` per D3. Unit-tested with the
  Firestore helpers mocked.
- `Rc3Script/hooks/useRc3Sheets.ts`:
  - expose `styleText` (D4);
  - completion writes `submittedPrompt(job)` instead of `job.prompt` (D6).
- `Rc3Script/utils/sheetJobs.ts`: `submittedPrompt(job)`, pure and unit-tested.
- `Rc3Script/steps/Rc3SheetsStep.tsx`: renders `StyleProfilePanel` first inside the run block
  (D1), wired to `useRc3StyleProfile` and `sheets.styleText`.

---

## 6. Risks and proof

| Risk | Handling |
|---|---|
| Retries triple cost and wait time on some clicks (D7) | Same as Prop Designer. The proof counts retries. A high rate gets a follow-up (an RC3 cap, or #1003 to make retries converge), not a change here. |
| Retries don't learn from failed attempts (#1003) | Known. #1003 is separate, and this spec doesn't depend on it. |
| Anchors that show characters leak identity into the sheets | The worker label forbids copying faces, hair and outfits. The proof draws one character whose look differs from the anchors' and checks it. |
| A dark panel on a light theme | Cosmetic, sandbox only. A shared restyle would be its own change, since it touches Prop Designer. |
| Rules written without anchors look as if they apply | Fact 4a: they don't. Out of scope. The hint asks for images. |
| The row's `prompt` holds `STYLE CORRECTION` text from a sandbox retry before this change | No RC3 project has anchors (intent), so no retry has run. Nothing to clean up. |

Unit tests:
- `submittedPrompt`: no attempts → `job.prompt`; one or two attempts → `style_attempts[0].prompt`;
  an empty `style_attempts` array → `job.prompt`.
- `useRc3StyleProfile`: loads on mount and on `projectId` change; a failed read gives `null`;
  `save` passes `styleKeyword` and re-reads.
- `useRc3Sheets.test.ts`: a completed job with `style_attempts` writes the first attempt's prompt
  to `updatePropDesignSheetImage` and the row.
- `Rc3Steps.test.tsx`: the panel renders with a run and doesn't without one.
- Gates: tsc, `npm run lint` exit code, vitest, `i18n:generate -- --check`.

Done (intent measurement), on one sandbox RC3 project:
- Set 2–4 anchors and rules in `rc3-sheets`. Firestore shows the profile with `version` bumped and
  `styleKeyword` equal to the run's style text.
- Draw one character and one item. Both worker logs show `Adding N style anchor(s)` and a
  `Style score` line, and the sheets follow the anchor style (PD eyeball).
- Record each draw's retry count (`style_attempts` length).
- Change the anchors through Prop Designer's data, reload RC3, and see the change. Remove all
  anchors, draw again, and see no `Adding … style anchor(s)` and no score.
- If any draw retried, the stored prompt has no `STYLE CORRECTION` text.

---

## 7. Open questions

None. The intent's two questions were decided 2026-11-04 (Q1: write the RC3 style text; Q2:
upload only). D1–D9 accepted by Rafi as recommended, 2026-11-04.
