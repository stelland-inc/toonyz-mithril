# Plan: Keep an RC3 sheet's earlier images and let the PD go back to one

Source: intent/1020-rc3-older-sheets-are-lost/intent.md (306c181d), spec.md (2b4503a6)
Issue: #1020
Status: done (sandbox-verified by Rafi 2026-11-16)
Date: 2026-11-13

## Context
On RC3 stage 41, a sheet redraw replaces the earlier image with no record, and backgrounds
overwrite the same S3 key, so the PD pays for more redraws to get a lost sheet back. The spec
keeps a per-sheet record (`sheetDraw`) and an earlier list (`sheetHistory`) on the prop and
background docs, written by the page in Firestore transactions, gives backgrounds a new S3 key
per RC3 draw, and adds a restore that swaps an entry back and moves `sheetDrawnAt` so the
direction goes stale. **Frontend only, no backend change, no feature gate**: additive, RC3-only
behind the kill-switch, like #1019. Pipeline A (PropDesigner, BgSheetGenerator) stays
byte-identical: no new reads, writes, or S3 keys.

## Files that change

Frontend only. No backend file changes.

| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/services/firestore/types.ts` | `Rc3SheetDraw`; optional `sheetDraw`, `sheetHistory` on `PropDocument` (`:1241`) + `BackgroundDocument` (`:1188`); `sheetDrawPending` on `PropDocument` | R7 |
| `src/components/Mithril/Rc3Script/utils/sheetHistory.ts` (new) | pure: `outgoingDraw` (S2), `historyList` (S9), `restoreStamp` (S6), `restorePatch` (S5, codes S7), `drawFromPending` (S3) | R2, R4–R6, R8 |
| `src/components/Mithril/Rc3Script/utils/sheetHistory.test.ts` (new) | every rule above | R2, R4–R6, R8 |
| `src/components/Mithril/services/firestore/rc3Sheets.ts` (new) | `markPropSheetDrawPending`, `applyPropSheetDraw`, `applyBackgroundSheetDraw`, `restorePropSheet`, `restoreBackgroundSheet` (`runTransaction`), `Rc3SheetRestoreError` | R3, R5, R6, R8 |
| `src/components/Mithril/services/firestore/__tests__/rc3Sheets.test.ts` (new) | mocked `firebase/firestore`, as `characterMasters.series.test.ts` | R3, R5, R8 |
| `src/components/Mithril/services/s3/types.ts` | `getBackgroundDrawImageKey(projectId, bgId, angle, drawId)` beside `getBackgroundImageKey` (`:186`); `UploadImageRequest.drawId?` (`:32`) | R7 |
| `src/components/Mithril/services/s3/images.ts` | `uploadBackgroundImage(..., mimeType, drawId?)` (`:125`) | R7 |
| `src/app/api/mithril/s3/image/route.ts` | `background` case (`:113`): per-draw key when `drawId` present (validated like `referenceId`), else fixed key | R7 |
| `src/app/api/mithril/s3/image/route.test.ts` | with/without `drawId` (existing case at `:40` stays) | R7 |
| `src/components/Mithril/Rc3Script/utils/sheets.ts` | `Rc3SheetRow.currentDraw`, `.history`; filled in `buildRc3SheetRows` | R1, R7 |
| `src/components/Mithril/Rc3Script/utils/sheets.test.ts` | old docs → `null` / `[]`; mismatch → `currentDraw: null` | R7 |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts` | pending write after submit; completion → `applyPropSheetDraw`; BG draw → `drawId` + `applyBackgroundSheetDraw`; new `restore`, `restoring`, `restoreError`; replace stale comment `:554` | R3–R6, R8 |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.test.ts` | mock `rc3Sheets`; cases in Proof | R3–R6, R8 |
| `src/components/Mithril/Rc3Script/components/SheetHistory.tsx` (new) | collapsed list, layout like `StoryboardFrameHistory.tsx` | R1–R3 |
| `src/components/Mithril/Rc3Script/components/SheetHistory.test.tsx` (new) | render cases | R1–R3 |
| `src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx` | `SheetHistory` under the image (left column, `:107`); S10 current-image warning | R1, R2 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | KO-first keys (Step 7) | R1–R3 |
| `src/components/Mithril/services/firestore/__tests__/rc3Runs.test.ts` | restored stamp → `isRc3DirectionSheetsCurrent` false | R4 |

Untouched on purpose: `propDesigner.ts`, `bgSheet.ts`, all backend, the Prop Designer job,
PropDesigner/BgSheetGenerator pages, prompts.

## Order of work
Bottom-up; `npx tsc --noEmit` and the touched test files after every step. Each step is one
commit, and the tree stays green between them. Steps 1–5 change no behavior.

1. **Types** (R7). Add `Rc3SheetDraw` and the optional doc fields. Done when: `tsc` clean;
   no runtime change.
2. **Pure helpers** `sheetHistory.ts` + tests (R2, R4–R6, R8). Covers S2 (matching, mismatched,
   D6 snapshot, nothing to keep), S3 fallback, S6 three-way `max`, S9 order (null last, no
   `imageRef` left out), and S5/S7 patch with codes, for both kinds (BG patch carries
   `referenceImageRef` and the medium angle fields; prop patch carries `pushedToAssets`,
   `identitySheetSource`). Done when: `npx vitest run src/components/Mithril/Rc3Script/utils/sheetHistory.test.ts` passes.
3. **Transactions** `rc3Sheets.ts` + tests (R3, R5, R8). The BG writers rebuild only the medium
   angle (copy the merge logic of `updateBackgroundAngleImage`, `bgSheet.ts:268-322`) and
   `set(..., {merge: true})`. `applyPropSheetDraw` re-checks `shouldApplyCompletion`
   (`sheetJobs.ts:40`) on the fresh doc and is a no-op when it fails. Done when: the test proves
   one entry per draw, a replay is a no-op, a restore keeps the array length, other angles are
   untouched, and both refusal codes throw `Rc3SheetRestoreError`.
4. **Per-draw S3 key** (R7). Key helper, `drawId` on the request and `uploadBackgroundImage`,
   route branch. Done when: `route.test.ts` passes both cases, and `git grep uploadBackgroundImage`
   shows no A caller passing `drawId`.
5. **Rows** (R1, R7). `currentDraw` (only when `sheetDraw.imageRef` matches the row image: prop
   `designSheetImageRef`, BG medium angle `imageRef`) and `history = historyList(doc)`. Done when:
   `sheets.test.ts` passes, including a fixture doc with none of the new fields.
6. **Hook** (R3–R6, R8). (a) `submitSheetJob` reads `jobId` and calls `markPropSheetDrawPending`
   with the description and references at submit; a failure there is only logged. (b) The
   completion effect calls `applyPropSheetDraw(job, row)` in place of the two writes at
   `:553-555`; replace the stale comment. (c) `drawBackground` passes `nanoid(10)` as `drawId`
   and calls `applyBackgroundSheetDraw` in place of `:494-507`; `sheetDraw.description` is the
   row description after `pendingRef`. (d) `restore(row, entry)`: refuse while generating or
   saving, await `pendingRef`, stamp from `restoreStamp` with the newest job from `jobs`
   (`latestJobByProp`), call the writer, `patchRow`; on a refusal set `restoreError` and
   `refresh()`. Done when: `useRc3Sheets.test.ts` passes the Proof cases and existing cases are
   unchanged.
7. **i18n** (R1–R3). KO then EN: `rc3_sheets_history_title` (`{n}`), `rc3_sheets_history_use`,
   `rc3_sheets_history_before_kept`, `rc3_sheets_history_older_text` (entry),
   `rc3_sheets_history_current_older_text` (current image), `rc3_sheets_restore_error_sheet_changed`,
   `rc3_sheets_restore_error_entry_not_found`, `rc3_sheets_restore_error_generic`. Done when:
   `npm run i18n:check` and `npm run i18n:generate -- --check` pass.
8. **UI** (R1–R3). `SheetHistory` (`<details>`, hidden when `row.history` is empty, entries with
   image, drawn time or D6 label, S10 warning, **Use this sheet** disabled per S7, error by code
   through a `Record<string, TranslationKey>` map) and wiring in `Rc3SheetsStep`. Done when:
   `SheetHistory.test.tsx` passes, and `npm run lint` exits 0 (no raw Hangul).
9. **Staleness case** (R4). Add the restored-stamp case to `rc3Runs.test.ts`. Done when it passes.
10. **Sandbox proof** (R1–R8). Run the intent's Measurement (see Proof). Done when every check
    holds; record the result in the issue.

## Risks
| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: Step 6(b), the completion path.** It replaces the live write that lands every RC3 character/item sheet. | A bug here breaks every draw, not just history. | Pure rules are tested first (2, 3); the transaction keeps `shouldApplyCompletion`; the existing `useRc3Sheets.test.ts` completion cases must stay green; sandbox step 10 draws all three kinds before any restore. |
| BG writer drifts from `updateBackgroundAngleImage`'s merge rules. | Other angles or `matchedLocationId` could be lost on an RC3 draw. | Copy the rules, test "other angles untouched"; RC3 docs only have `medium`, and the sandbox step checks a doc with an A angle too, if one exists. |
| Clock skew on the restore stamp (spec §7). | A later job could be silently dropped. | Restore refused while generating; the `max` includes the newest `completed_at`. Accepted. |
| `sheetDrawPending` write races a very fast job. | The entry's description falls back to the value at completion. | Spec S3 fallback; the test covers both paths. |
| Firestore rules reject the new fields. | Writes fail in the sandbox. | The page already writes these docs with `updateDoc`/`set`; the fields are additive. Checked first in step 10. |
| Doc size. | 1 MiB limit. | Entries are a few hundred bytes; a sheet is redrawn a handful of times. No exposure. |

## Rejected alternatives
- **Write history in the backend Prop Designer handler.** That would also write history for
  pipeline A draws (the intent rules this out), it can't see the BG path (synchronous on the
  page), and the handler doesn't know the description at submit.
- **Store history on the medium angle entry.** A's `updateBackgroundAngleImage` rebuilds the
  entry and would drop it (spec §1.6).
- **Extend `propDesigner.ts` / `bgSheet.ts` writers.** Those are shared A hot paths; a new
  `rc3Sheets.ts` keeps them byte-identical.
- **Snapshot at replace time only (no `sheetDraw`).** The doc's prompt can be a later edit
  (spec §1.2).
- **Restore the entry's old stamp so a direction built from it turns current again.** The
  replaced job would land again on the next reload (spec §1.5).
- **Disable the description box while drawing, instead of `sheetDrawPending`.** It changes PD
  behavior on a stage the spec doesn't otherwise touch.

## Proof
- R1: `SheetHistory.test.tsx` (hidden with no entries; count in the title); `sheets.test.ts`.
- R2: `sheetHistory.test.ts` (`historyList` order, null-last); `SheetHistory.test.tsx` (labels,
  S10 warnings on the entry and on the current image).
- R3: `SheetHistory.test.tsx` (disabled states, error text per code); `useRc3Sheets.test.ts`
  (restore patches the row, refusal → `refresh`).
- R4: `rc3Runs.test.ts` (restored stamp → direction not current); `sheetHistory.test.ts`
  (`restoreStamp` beats the newest job).
- R5: `rc3Sheets.test.ts` (restore then draw: the restored image is in history with its own
  `drawnAt`).
- R6: `sheetHistory.test.ts` + `rc3Sheets.test.ts` (D6 snapshot on a doc with an image and no
  `sheetDraw`).
- R7: `sheets.test.ts` (old docs); `route.test.ts` (fixed key without `drawId`); no diff in
  `propDesigner.ts`, `bgSheet.ts` or `mithril-backend/`.
- R8: `rc3Sheets.test.ts` + `useRc3Sheets.test.ts` (a replayed completion appends nothing).
- Repo: `npm run lint` (exit code), `npm run test`, `npx tsc --noEmit`,
  `npm run i18n:generate -- --check`.
- **Sandbox (step 10, no baseline; intent Measurement):** on an RC3 run with sheets drawn before
  the deploy, redraw one character, one item and one background twice each. Each list shows two
  entries (one with the D6 label). Background S3 has three files under `backgrounds/{bgId}/`.
  Restore one of each, and the direction step shows sheets changed. Run the direction: its
  `assetSources.imageRef` equals the restored URL. Reload the page: the restores hold. One
  sandbox image call per redraw (6 in all); no prod data.

## Out of scope
From the intent: pipeline A pages and writers, backfill, RC3 frames (#1019), clip draws,
deleting old files. Deferred by the spec: the first-angle vs medium mismatch in
`_first_angle_image`, cost per entry (#1014), and a live subscription for sheet rows.
