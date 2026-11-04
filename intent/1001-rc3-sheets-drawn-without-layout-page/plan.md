# Plan: Draw RC3 character and item sheets through the Prop Designer job

Source: intent/1001-rc3-sheets-drawn-without-layout-page/intent.md, spec.md
Issue: #1001
Status: accepted
Date: 2026-11-04

## Context

RC3 stage `rc3-sheets` draws character and item sheets through the legacy synchronous route
`/api/generate_prop_sheet/generate-image`. That route sends no layout page and no style anchors,
and it labels the PD's references "strict visual continuity". Prop Designer submits a
`prop_design_sheet` job instead, and its worker adds the page (characters), the style anchors
(when the project has any) and its own reference labels. The spec (accepted 2026-11-04) moves RC3
onto that job path. The change is frontend only, inside `Rc3Script/`, plus i18n copy.
Backgrounds, Prop Designer, the submit route, the worker and all prompt templates are untouched.

## Files that change

Frontend only. No backend, contract or prompt change.

| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/Rc3Script/utils/sheetJobs.ts` (new) | pure `latestJobByProp`, `shouldApplyCompletion`, `rc3GenreLabel`, `sheetJobState` | R5, R6, R7 |
| `src/components/Mithril/Rc3Script/utils/sheetJobs.test.ts` (new) | unit tests for the above | R5–R7 |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts` | genre + item-style fix in `defaultPrompt`; `drawCharacter` → job submit; new job subscription with guards; row state from the job | R1, R4–R8 |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.test.ts` | character/item draw tests rewritten for the job path; new subscription tests | R1, R4–R8 |
| `src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx` | style-drift message; Draw disabled while a job runs | R6 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | `rc3_sheets_style_drift` (ko, en) | R6 |

Reused as they are: `subscribeToProjectPropDesignJobs` (`services/firestore/jobQueue.ts:863`),
`/api/prop-design/orchestrator/submit`, `updatePropDesignSheetImage` / `updateProp`
(`services/firestore/propDesigner.ts`), `getCharacterDesignSheetPrompt(…, identityAnchor)`
(`PropDesigner/types.ts:382`), `WORK_GENRES` (`config/workGenres.ts`), `translate`
(`lib/i18n/index.ts:15`), `pipelineSettings` from `useMithril()`. The guard shape is copied from
`useRc3FrameOrchestrator.ts:52-125`.

## Order of work

Each step leaves the tree green: `npx tsc --noEmit` + `npx vitest run src/components/Mithril/Rc3Script`.

1. **Pure helpers** in `utils/sheetJobs.ts` (R5, R6, R7).
   - `latestJobByProp(jobs, propIds)`: the newest job by `created_at` per `prop_id`, restricted
     to the RC3 row `docId`s, so a style-retry job supersedes its parent.
   - `shouldApplyCompletion(job, prop)`: true only when `status === 'completed'`, `image_url` is
     set, the prop exists, and `Date.parse(job.completed_at)` is greater than
     `prop.sheetDrawnAt ?? -1`.
   - `sheetJobState(job)` maps the job onto `Rc3SheetState`:
     - `pending`…`uploading` → `generating`;
     - `failed` → `failed` with `error_message`, flagged when `error_code === 'style_drift'`;
     - `completed` / `cancelled` → `idle`.
   - `rc3GenreLabel(genreHint)` → `translate(labelKey, 'en')`, or `'Modern'`.
   - Done when: `sheetJobs.test.ts` covers newer/older/equal `completed_at`, a missing prop,
     non-RC3 ids, a retry pair, every status, and a known/unknown/unset genre.
2. **Default prompt** (R7, R8).
   - `defaultPrompt` passes `rc3GenreLabel(pipelineSettings.genreHint)` instead of `DEFAULT_GENRE`.
   - For characters with `referenceImageRefs.length > 0` it passes `identityAnchor: true` (spec
     D2), so the box shows the anchor sentence.
   - For items it stops appending `" Style: " + style`.
   - Edited prompts are untouched (`promptToSend` is unchanged).
   - Done when: the existing "sends exactly defaultPrompt(row)" test plus new cases (genre label,
     item `Style:` once, character with refs has the anchor clause, edited prompt unchanged)
     pass.
3. **Submit path** (R1, R4).
   - Replace `drawCharacter` with `submitSheetJob(row)`, which POSTs
     `/api/prop-design/orchestrator/submit` with these fields:
     - `projectId`, `propId: docId`, `propName: row.label`;
     - `category` `character` | `object`, `prompt: promptToSend(row).prompt`;
     - `aspectRatio: '16:9'`, `apiKey: customApiKey`;
     - characters: `identityAnchorImages: referenceImageRefs`;
     - items: `referenceUrls: referenceImageRefs`;
     - no `genre` or `styleKeyword`.
   - On a non-OK response the row fails with the route's `error`. On OK the row stays
     `generating`, and the hook no longer uploads or writes the image itself.
   - `referenceData` / the `/api/image-proxy` fetch is removed from the character path.
   - Done when: the tests assert the body for a character with refs, an item with refs, and a
     row with none, and no call goes to `/api/generate_prop_sheet/generate-image`.
4. **Job subscription** (R5, R6). This is the riskiest step.
   - While `enabled && projectId`, subscribe with `subscribeToProjectPropDesignJobs(projectId)`.
     Hold `initialSnapshotRef`, `processedJobIdsRef`, `pendingUpdates` + `clearPendingUpdates`,
     all reset on `projectId` change.
   - On every snapshot, `latestJobByProp` over the current row `docId`s gives one job per prop.
     - Non-terminal: the row state becomes `generating`. This covers the reload case.
     - Terminal: queued in `pendingUpdates`.
   - An effect applies the queue only once rows have loaded (`!loading`), fixing the initial
     snapshot race. For each completed job where `shouldApplyCompletion` is true:
     1. `updatePropDesignSheetImage(projectId, docId, image_url, job.prompt)`
     2. `updateProp(…, { sheetDrawnAt: Date.parse(completed_at) })`
     3. `patchRow`
     4. add the job id to `processedJobIdsRef`
   - A failed job sets the failed state; a cancelled job sets idle.
   - Done when the hook tests show:
     - a completion is applied once;
     - a replay of an applied job on mount writes nothing;
     - a job in flight on mount shows as drawing;
     - a completion that arrives before rows load is applied after they load;
     - a failure shows its message;
     - a completion for a deleted prop writes nothing.
5. **UI + copy** (R6).
   - Draw is disabled while the row's job is running (as today, via `generating`).
   - Add `rc3_sheets_style_drift` to `public/translations.csv` (Korean first), then run
     `npm run i18n:generate`. The step shows that message for style-drift failures.
   - Done when: `Rc3Steps.test.tsx` passes, `npm run i18n:generate -- --check` is clean, and
     `npm run lint` exits 0.
6. **Sandbox verification** (R2, R3, R9). Use a sandbox RC3 project and paid Gemini draws: 4
   character/item draws, about the cost of today's draws. Check:
   - Character draw: the worker log has `Adding layout page` and no `STRICT VISUAL CONTINUITY`.
   - Character with 1 reference: the log has `Adding 1 identity anchor(s)`.
   - Item with 1 reference: the log has `Adding 1 prop reference(s)`.
   - Reload mid-draw: the sheet still lands. A direction made before the draw goes stale once,
     and a second reload changes nothing.
   - No anchors in the project: the log shows no style score (`no_anchors`).
   - The default prompt shows the project's genre label.
   - Done when all six checks are recorded in the commit message or on the issue.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Step 4: a replayed completion re-stamps `sheetDrawnAt`** | It would make every direction stale on every page load, which blocks the whole RC3 pipeline. | The stamp is the job's `completed_at`, and it's applied only when newer than the stored stamp, so it's idempotent. Tests cover the replay and remount cases. |
| A style-retry job has a new id that isn't tracked | The sheet would never land after a retry. | Step 4 takes the latest job per prop on every snapshot instead of tracking submitted ids. |
| Completion arrives while the PD is on another stage | The sheet lands only on the next visit to `rc3-sheets`. Direction reads the prop doc, so a draw finished elsewhere looks undrawn. | Accepted: the same "apply on return" behaviour as every orchestrator hook. The row shows drawing on return, then lands. Noted for the PD. |
| Worker flipped back to WaveSpeed (`_stage_generate` forces Gemini) | The page and labels vanish silently. | Out of scope. The step 6 log check catches it on the next sandbox run. |
| Losing "No vfx" on character sheets (spec D9) | Dust or VFX may come back. | Confirmed as accepted. The step 6 visual check records it. |
| Prop Designer open on the same project applies the same completion | A double write. | The same image and prompt get written, and the RC3 stamp is idempotent. RC3 projects have no Prop Designer stage. |

## Rejected alternatives

- **Reuse `usePropImageOrchestrator`.** It has no guards (the ghost-prop bug at
  `PropListView.tsx:494`) and its callback writes Prop Designer state.
- **New backend writer onto `propDesigner/settings/props`.** It would fix completion for every
  caller, but it's a backend change to the shared Prop Designer job, outside the spec's
  frontend-only scope. Candidate follow-up.
- **Stamp `sheetDrawnAt = Date.now()` on completion.** A replay isn't idempotent, so directions
  go stale spuriously.
- **Send character references as plain `referenceUrls`.** The worker labels them "pose guide, do
  not copy face", which defeats #1000 (spec D2).

## Proof

- R1 (no legacy route): `useRc3Sheets.test.ts` submit-body tests; also, grepping
  `generate_prop_sheet` under `Rc3Script/` finds nothing.
- R2 (layout page): step 6 worker log.
- R3 (anchors when present): step 6 log (`no_anchors`). The present-anchor case isn't reachable on
  sandbox (no RC3 project has anchors) and is covered by the unchanged submit route.
- R4 (reference buckets): submit-body tests; step 6 logs.
- R5 (lands once, no re-stamp): `sheetJobs.test.ts` `shouldApplyCompletion`; hook replay test; step 6
  reload check.
- R6 (survives reload, failures shown): hook in-flight-on-mount and failure tests;
  `Rc3Steps.test.tsx`.
- R7 (genre, item style once): `sheetJobs.test.ts` `rc3GenreLabel`; `defaultPrompt` tests.
- R8 (edited prompt unchanged): hook edited-prompt test.
- R9 (nothing else changes): `git diff --stat` touches only `Rc3Script/`, `translations.csv` and
  the generated module; background draw tests pass unchanged.
- Gates: `npx tsc --noEmit`, `npm run lint` exit code 0, `npx vitest run`,
  `npm run i18n:generate -- --check`.
- No baseline for sheet quality; none is required (intent Measurement).

## Out of scope

- Background sheets; Prop Designer; the submit route and worker; prompt templates.
- Setting style anchors in RC3 (#1002). #1002 Q4 needs a revisit (Prop Designer does send style
  text).
- A backend writer that lands sheets on the live prop doc (rejected alternative, possible
  follow-up).
- Head-crop output (`headlessSheetImageRef`) in RC3.
