# Plan: Set style anchors from the RC3 sheets step

Source: intent/1002-rc3-no-style-anchors/intent.md, spec.md
Issue: #1002
Status: accepted
Date: 2026-11-04

## Context

RC3 projects have no Prop Designer stage, so the PD can't set a project's style anchors. Since
#1001, `rc3-sheets` character and item draws go through `/api/prop-design/orchestrator/submit`,
which already loads `propDesigner/settings.styleProfile` and sends the anchors. The missing pieces
are a place to set them and one latent bug.

The bug: once a project has anchors, a style retry rewrites the **same** job's `prompt` with
`STYLE CORRECTION` text. RC3 then stores that text on completion, so an edited row would carry it
into later draws. The spec accepted D1–D9 on 2026-11-04. This change is frontend only, sandbox
only, and behind the existing RC3 kill-switch. There is no new gate, because the spec adds no new
behavior to the draw path.

## Files that change

Frontend only. No backend changes.

| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/Rc3Script/utils/sheetJobs.ts` | add the pure `submittedPrompt(job)`: `job.style_attempts?.[0]?.prompt ?? job.prompt` | R5 |
| `src/components/Mithril/Rc3Script/utils/sheetJobs.test.ts` | `submittedPrompt` cases | R5 |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts` | the completion branch (~L551-554) writes `submittedPrompt(job)`; expose `styleText: string` (today's `stylePrompt()`) on `UseRc3Sheets` | R5, R2 |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.test.ts` | a completed job with `style_attempts` stores the first attempt's prompt; `styleText` returns the project style, then the brief | R5, R2 |
| `src/components/Mithril/Rc3Script/hooks/useRc3StyleProfile.ts` (new) | `{ profile, save(anchors, styleRules, styleKeyword) }`: one-time `getStyleProfile` on `projectId` change, with a cancel flag against late reads and errors mapped to `null`; `save` = `saveStyleProfile`, then a re-read | R2, R3 |
| `src/components/Mithril/Rc3Script/hooks/useRc3StyleProfile.test.ts` (new) | load, reload on project change, a late read ignored, a failed read gives `null`, `save` args and the re-read | R2, R3 |
| `src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx` | render `StyleProfilePanel` (unchanged, from `../../PropDesigner/StyleProfilePanel`) first inside the `up.run &&` block; `onSave={(a, r) => style.save(a, r, sheets.styleText)}` | R1 |
| `src/components/Mithril/Rc3Script/steps/Rc3Steps.test.tsx` | mock `useRc3StyleProfile`; add `styleText` to the `useRc3Sheets` mock; the panel shows with a run and not without one | R1 |

Reused as is: `StyleProfilePanel.tsx`, `getStyleProfile` / `saveStyleProfile`
(`services/firestore/propDesigner.ts:91,107`), `/api/prop-design/style-anchors/upload`, and the
`propdesigner_*` translation keys. No new copy and no i18n regeneration.

## Order of work

Bottom-up. Each step leaves the tree green: run `npx tsc --noEmit` and the touched vitest files.

1. **`submittedPrompt` helper** (R5). Done when: `sheetJobs.test.ts` covers no attempts →
   `job.prompt`, `[]` → `job.prompt`, and one or two attempts → `style_attempts[0].prompt`; vitest
   and tsc pass.
2. **`useRc3Sheets`: stored prompt and `styleText`** (R5, R2). Swap `job.prompt` for
   `submittedPrompt(job)` in both `updatePropDesignSheetImage` and `patchRow`. Add `styleText` to
   the interface and the return object. Done when: a new test emits a completed job whose
   `prompt` is `"orig\n\nSTYLE CORRECTION: …"` and whose `style_attempts[0].prompt` is `"orig"`,
   and sees `"orig"` stored and on the row; a `styleText` test passes; the existing #1001
   subscription tests are still green.
3. **`useRc3StyleProfile` hook** (R2, R3). Done when: its test file passes (load, project
   switch, late read discarded, error → `null`, `save` → `saveStyleProfile(pid, { anchors,
   styleRules, styleKeyword })`, then a re-read updates `profile`).
4. **Mount the panel in `Rc3SheetsStep`** (R1). Done when: `Rc3Steps.test.tsx` shows the panel
   header (`t('propdesigner_style_profile')`) with a run and doesn't show it on the "nothing
   approved" screen; the rest of the suite is green.
5. **Gates** (all). Done when: `npx tsc --noEmit` passes, the `npm run lint` exit code is 0
   (reported by exit code, not grep), `npm run test` passes, `npm run i18n:generate -- --check`
   passes, and `git diff --stat` shows nothing under `src/app/api/`, `mithril-backend/`,
   `src/lib/ai/prompts/` or `PropDesigner/` (R6).
6. **Sandbox check** (R2–R5), run by Rafi after the push. This costs real draw credits, so it
   needs Rafi's go-ahead. Done when the spec §6 "Done" list holds: the profile doc shows `version`
   bumped and `styleKeyword` equal to the run's style text, both logs show
   `Adding N style anchor(s)` and `Style score`, the retry count is recorded, a reload shows the
   cross-page change, removing all anchors means no anchors in the log, and no stored prompt
   contains `STYLE CORRECTION`.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 2 touches the #1001 completion path** | It is live on sandbox. A wrong prompt or a lost write would break every RC3 draw. | It is a one-expression swap behind a pure helper. The existing #1001 subscription tests must stay green, and a new test pins the retry case. |
| A late `getStyleProfile` from the previous project overwrites the current one | It would show the wrong project's anchors, and the next save would write them into this project. | A cancel flag in the effect; a test switches the project mid-read. |
| `styleText` follows the picked run's brief | A save made under run A, then run B with a different brief, writes a different copy. | Accepted (spec D4): the field has no readers. |
| Retries cost up to 3× per click (spec D7) | Credits on sandbox. | Same as Prop Designer. The step 6 retry count decides any follow-up. |
| A dark panel on a light theme | Cosmetic. | Accepted (D2). A restyle would touch Prop Designer. |
| The `Rc3Steps.test.tsx` mock drifts from the hook interface | tsc doesn't check `vi.mock` factories. | Add `styleText` to the mock explicitly in step 4. |

## Rejected alternatives

- **A live `onSnapshot` on the profile:** the draws read it on the server, and both pages never
  run together. It would add a listener for nothing (spec D3).
- **Forking or restyling `StyleProfilePanel`:** it would duplicate upload/debounce logic or
  change Prop Designer (D2).
- **Stripping `STYLE CORRECTION` by regex instead of reading `style_attempts[0]`:** that couples
  RC3 to the worker's wording. `style_attempts[0].prompt` is the recorded original.
- **Letting the step compute `styleKeyword` itself:** it would duplicate `stylePrompt()`.
  Exposing `styleText` keeps one source.
- **A feature gate:** there is no new draw behavior, and RC3 is already behind its kill-switch.

## Proof

- R1: `steps/Rc3Steps.test.tsx`: the panel shows with a run and not without one.
- R2: `hooks/useRc3StyleProfile.test.ts` (`save` args incl. `styleKeyword`, re-read) +
  `hooks/useRc3Sheets.test.ts` (`styleText`); sandbox: Firestore `styleProfile.version` and
  `styleKeyword`.
- R3: `useRc3StyleProfile.test.ts` (reload on project change); sandbox: set the profile through
  Prop Designer's data, reload RC3, and see it.
- R4: sandbox worker logs `Adding N style anchor(s)` for one character and one item; none after
  all anchors are removed. There is no unit test because the draw path is unchanged (#1001 tests
  cover the submit body).
- R5: `utils/sheetJobs.test.ts` + `hooks/useRc3Sheets.test.ts` retry case; sandbox: no stored
  prompt with `STYLE CORRECTION`.
- R6: `git diff --stat` in step 5.
- Gates: tsc, lint exit code, vitest, `i18n:generate -- --check`.
- Baseline: none. No RC3 project has anchors (intent). The retry count from step 6 is the first
  number recorded.

## Out of scope

From the intent: frames, backgrounds, setting anchors at project creation or in the script step,
stale signals or auto-redraw on an anchor change, dropping the style text, picking anchors from
drawn sheets or frames, and the negative-reference bug (#1003). The plan also defers a restyle of
`StyleProfilePanel` for light themes and any RC3-specific retry cap.
