# Plan: Let the PD edit RC3 sheet text and draw character/item sheets from reference images

Source: intent/1000-rc3-sheet-cannot-be-fixed-or-referenced/intent.md, spec.md
Issue: #1000
Status: accepted
Date: 2026-11-03

## Context
The RC3 sheets step (`rc3-sheets`, `Rc3SheetsStep.tsx` + `useRc3Sheets.ts`) can only create
entries and draw. The PD can't fix a sheet's description or prompt, and can't draw from the
official art. Spec #1000 (accepted, D1–D12) adds description and prompt editing for every row,
uploaded reference images for character and item rows, and a sheet pin so that a changed sheet
marks direction stale. Sandbox only, behind the RC3 kill-switch. No prompt text changes.

Project types: `text-to-video-rc3`, `webnovel-trailer-rc3` (both use `RC3_STAGES`). No NSFW
RC3 variant exists. No new feature gate: the work sits behind the existing RC3 kill-switch, like
#995–#999.

## Files that change

Backend
| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/core/rc3_direction.py` | `build_assets` also returns `sheetPin` (D8). New pure `direction_sheets_current(direction, props, backgrounds) -> list[str]` (D9). | R8, R9 |
| `mithril-backend/app/services/firestore.py` | `create_rc3_direction_job` writes `sheetPin`. New `_refuse_stale_sheets(...)` raised beside each `_refuse_stale_direction` call (`:2272` storyboard, `:2331` frame, `:2408` video request, `:2490` clip) and the edit transactions (`:5271`, `:5471`). Reason `sheets_changed`. | R8, R10 |
| `mithril-backend/app/api/routes/rc3_{direction,storyboard,video_request}_jobs.py` (and any other route whose 409 map lists `script_changed`) | Add `sheets_changed` → 409. The edit routes (`rc3_direction_jobs.py:129`, `rc3_storyboard_jobs.py:141`, `rc3_video_request_jobs.py:145`) also run the sheet check. | R10 |
| `mithril-backend/tests/test_rc3_direction_core.py` | `sheetPin` + `direction_sheets_current` cases on the shared fixture | R8, R9 |
| `mithril-backend/tests/test_rc3_{storyboard,video,direction}_route.py`, handler tests | `sheets_changed` refusals; pin written at direction submit | R8, R10 |
| `mithril-backend/tests/fixtures/rc3_sheet_pin_cases.json` (new) | Shared parity cases read by pytest and vitest | R8, R9 |

Frontend
| File | Change | Req |
|------|--------|-----|
| `src/app/api/mithril/s3/image/route.ts` | `CacheControl: no-cache` for `prop` and `background` (D12). Optional `referenceId` → per-reference key (D6). | R5, D12 |
| `src/components/Mithril/services/s3/types.ts`, `images.ts` | `getPropReferenceImageKey(projectId, propId, referenceId?)`. `uploadPropReferenceImage(..., mimeType, referenceId?)`. | R5 |
| `src/lib/ai/personExclusion.ts` (+ `__tests__/personExclusion.test.ts`) | `personAssocSentences(text): string[]`, same split as `stripPersonAssoc` | R7 |
| `src/components/Mithril/services/firestore/types.ts` | `PropDocument`/`UpdatePropInput`: `designSheetPromptBasis?`, `sheetDrawnAt?`. `BackgroundAngleImage`: `promptBasis?`, `sheetDrawnAt?`. `Rc3Direction.sheetPin?`. `UploadImageRequest.referenceId?`. | R9 |
| `src/components/Mithril/services/firestore/rc3Runs.ts` | `rc3DirectionSheetChanges(direction, props, backgrounds): string[]`, mirroring D9 | R8, R9 |
| `src/components/Mithril/services/firestore/propDesigner.ts`, `bgSheet.ts` | `subscribeToProps`, `subscribeToBackgrounds` (onSnapshot, read only) | R10 |
| `src/components/Mithril/Rc3Script/hooks/useRc3SheetDocs.ts` (new) | Subscribes to props + backgrounds for the project; returns `{props, backgrounds, loaded}` | R10 |
| `Rc3Script/utils/{direction,storyboard,video}.ts`, `hooks/useRc3Upstream.ts` | The gates take optional `sheetDocs`. When given, they also require `rc3DirectionSheetChanges(...)` to be empty; when absent, they behave as today. | R10 |
| `Rc3Script/components/DirectionSection.tsx` | "Sheets changed since this direction: <labels>" banner beside the script-stale one. Shows the `sheets_changed` error text. | R8, R10 |
| `Rc3Script/utils/sheets.ts` | Row gains `glossaryDescription`, `prompt`, `promptSourceKo`, `promptBasis`, `referenceImageRefs`, `sheetDrawnAt`. `description` follows D1. | R1 |
| `Rc3Script/hooks/useRc3Sheets.ts` | `defaultPrompt(row)` extracted. `saveDescription`, `savePrompt` (via `useTranslateOnSave`), `rebuildPrompt`, `addReferences` (cap 4), `removeReference`. `draw` per D5/D7/D11, references through `/api/image-proxy`. | R2–R5, R7, R8 |
| `Rc3Script/steps/Rc3SheetsStep.tsx` | Per-row expandable edit area: description (+ original), prompt (+ older note + Rebuild), reference strip (character/item), person-guard message (background) | R1–R7 |
| `public/translations.csv` → `src/lib/i18n/translations.generated.ts` | New `rc3_sheets_*` keys, ko + en | all UI |
| Tests: `Rc3Script/utils/sheets.test.ts`, `hooks/useRc3Sheets.test.ts`, `hooks/useRc3Upstream.test.ts`, `components/DirectionSection.test.tsx`, `steps/Rc3Steps.test.tsx`, `services/firestore/rc3Runs` test (new or existing), image-route test (new) | per step below | |

## Order of work
Bottom-up. Each step is committable and leaves the tree green: `npx tsc --noEmit`, vitest for the
touched files, pytest for the touched backend modules.

1. **S3 upload route: `no-cache` + per-reference key** (D12, R5). `referenceId` optional; absent =
   today's key. Done when: route test asserts `CacheControl: "no-cache"` for `prop` and
   `background` (and `imagegen`, unchanged), and the key is `reference-<id>.<ext>` with an id,
   `reference.webp` without one.
2. **`personAssocSentences`** (R7). Done when: `personExclusion.test.ts` covers hit, negated
   ("no people"), benign, and multi-sentence cases.
3. **Shared types** (R9). Optional fields only. Done when: tsc is green and no existing test
   changes.
4. **Backend pure: `sheetPin` + `direction_sheets_current`** (R8, R9). Add the shared JSON fixture.
   Compare trimmed descriptions; `drawnAt` `null` ≠ a number; doc missing = changed; no pin =
   `[]`. Done when: `pytest tests/test_rc3_direction_core.py` passes, including every fixture
   case and the existing `build_assets` cases unchanged.
5. **Backend wiring** (R8, R10). The direction submit writes `sheetPin`. `_refuse_stale_sheets`
   goes at the four `_refuse_stale_direction` sites and the two edit transactions. The three edit
   routes and every route 409 map get `sheets_changed`. Each check reads `list_character_props`
   + `list_object_props` + `list_backgrounds` once. Done when: route and handler tests show (a)
   the pin is written, (b) a sheet-stale direction is refused with 409 `sheets_changed` at each
   site, (c) a direction without a pin passes.
6. **Frontend pure mirror** (R8, R9). `rc3DirectionSheetChanges` in `rc3Runs.ts`, tested on the
   same JSON fixture (imported from the backend path, as the existing parity tests do). Done when:
   vitest passes every fixture case.
7. **Live sheet docs** (R10). `subscribeToProps` / `subscribeToBackgrounds` + `useRc3SheetDocs`.
   Done when: the hook test shows an update after a mocked snapshot, and unsubscribe on unmount
   / project change.
8. **Gates + banner** (R8, R10). Optional `sheetDocs` on the gate helpers and in
   `useRc3Upstream`'s direction filter. `DirectionSection` banner. Hold the gates open while
   `sheetDocs` aren't loaded, so a direction never flickers as stale. Done when:
   `useRc3Upstream.test.ts` hides a sheet-stale approved direction,
   `DirectionSection.test.tsx` shows the banner with labels, and existing tests pass unchanged.
9. **Row data** (R1). `sheets.ts` per D1 plus the new row fields. Done when: `sheets.test.ts`
   covers doc text wins, original shown only when different, no doc → glossary.
10. **Hook: extract `defaultPrompt`, no behavior change** (R3). Done when: existing
    `useRc3Sheets.test.ts` passes untouched, and a new test asserts the draw prompt equals
    `defaultPrompt(row)`.
11. **Hook: description + prompt editing** (R2, R3, R4). `saveDescription` → `updateProp` /
    `updateBackground`. `savePrompt` → translate, then `updatePropDesignSheetPrompt` + basis, or
    `updateBackgroundAnglePrompts` (`medium`) + basis. `rebuildPrompt` clears the basis and the
    Korean source. Done when: hook tests cover each write, Korean mocked through
    `useTranslateOnSave`, and the description-edit-keeps-edited-prompt case.
12. **Hook: references** (R5). `addReferences` uploads each file with a `nanoid` `referenceId`,
    appends to `referenceImageRefs`, and rejects past 4. `removeReference` drops the URL. Done
    when: hook tests cover add, cap, remove, and the background row refused.
13. **Hook: draw** (R3, R5, R7, R8). Uses the stored prompt when `promptBasis` is set, else the
    default. References resolved through `/api/image-proxy` as data URLs. Writes `sheetDrawnAt`
    (prop doc / `medium` angle). Background: the edited prompt is pre-checked
    (`findPersonAssoc`) and not sent on a hit; the error state carries
    `personAssocSentences`. The unedited prompt keeps strip-and-retry. `removeAndDraw(row)`
    saves the stripped text as the edited prompt, then draws. Done when: hook tests assert the
    request bodies (prompt, `referenceImages`) and the stamp write, and that a person hit
    makes no fetch.
14. **UI + i18n** (R1–R7). Edit area in `Rc3SheetsStep.tsx`. Copy goes in `translations.csv`
    first, then `npm run i18n:generate`. Done when: `Rc3Steps.test.tsx` renders all three row
    kinds (references only on character/item), `npm run lint` exits 0 (`mithril/no-raw-hangul`),
    and `npm run i18n:generate -- --check` passes.
15. **Sandbox verify** (all). Deploy the backend first (an additive pin; refusals fail open
    without one), then the frontend. Run the spec §6 Done list on `mJAIrIoSgLEMrrXw3yvl`. Record
    the result in this plan. Done when: every Done item is checked, or failures are written up.

## Risks
| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: steps 5 + 8, the stale gates.** Six backend sites and five frontend gates now depend on sheet docs. | A false "stale" blocks the PD from every downstream step; a missed one lets an old sheet through. | One pure function per side, held to the same JSON fixture. Fail open on no pin and while docs load. Trimmed compare. Each site is tested. |
| Description compare differs between the sides (whitespace, `_asset` fallback) | False stale | The pin stores the raw doc text, not `_asset`'s `description or entity_ref`. Both sides trim. Fixture case for whitespace. |
| A redraw in PropDesigner/BgSheetGenerator doesn't stamp | A missed stale | Accepted (spec risk 1); follow-up. |
| `no-cache` on a shared route changes every tool's prop/background uploads | More CloudFront revalidations | 304s are cheap. `imagegen` already does this. Objects already in S3 are untouched. |
| Image-proxy round trip for references at draw time | Latency, body size | Cap of 4. Measure one 4-reference draw in step 15; downsize before upload if the body is over ~8 MB. |
| Extra Firestore reads in the six backend checks | Cost and latency per submit | Three list queries per submit, the same as the direction submit already makes. |
| A prompt edit is saved but the next draw reads a stale value | The wrong prompt is sent | The draw awaits any pending `savePrompt` (the PropDesigner `pendingPromptCommitsRef` pattern). Hook test covers it. |

## Rejected alternatives
- **Compare image URLs for staleness:** fixed S3 keys (spec fact 7) mean the URL never changes.
- **Firestore `updateTime` as the stamp:** any field write (`pushedToAssets`, a prompt edit) bumps
  it, which would make prompt edits stale, against D8.
- **Hash the image bytes:** an S3 fetch per sheet per check.
- **Switch RC3 draws to the prop-design orchestrator (async, takes URLs):** that's the job-queue
  gap, out of scope for #1000.
- **Reuse PropListView's `PromptField`:** it isn't exported and is tied to PropDesigner state and
  the #804 reading layer. A small RC3 box on `useTranslateOnSave` is simpler.
- **Change `isRc3DirectionCurrent`'s signature:** it has many callers and tests. Optional
  `sheetDocs` on the gates keeps the old behavior when absent.
- **Translate descriptions:** D2. Direction reads them verbatim.

## Proof
- R1: `sheets.test.ts` (step 9).
- R2: `useRc3Sheets.test.ts` description save; sandbox: the next direction's `assets[].description`.
- R3: `useRc3Sheets.test.ts` prompt/rebuild/draw-body cases (steps 10–13).
- R4: `useRc3Sheets.test.ts` Korean path (translation mocked); sandbox: reload shows Korean.
- R5: image-route test (key), `useRc3Sheets.test.ts` (cap, body); sandbox: refs survive reload,
  PropDesigner shows them.
- R6: `Rc3Steps.test.tsx` (no reference strip on background rows).
- R7: `personExclusion.test.ts`, `useRc3Sheets.test.ts` (no fetch on a hit).
- R8: `test_rc3_direction_core.py` + `rc3Runs` vitest on the shared fixture; sandbox: a redraw
  makes the direction stale.
- R9: fixture "no pin" case on both sides; existing tests unchanged.
- R10: backend route/handler tests (409 `sheets_changed` at each site),
  `useRc3Upstream.test.ts`, `DirectionSection.test.tsx`; sandbox: storyboard submit refused.
- R11: `git diff --stat` touches no `app/prompts/`, prompt lockfiles, or PropDesigner /
  BgSheetGenerator components.
- D12: sandbox `aws s3api head-object` on a redrawn sheet shows `CacheControl: no-cache`.
- Gates every step: `npx tsc --noEmit`; final: `npm run lint` (exit code), `npm run test`,
  `pytest`, `npm run i18n:generate -- --check`.
- No baseline needed (0 of 3 features today, intent Measurement).

## Out of scope
From the intent: background reference images, picking an existing sheet as a reference,
renaming, batch draw, backend job queue, series master, genre picker, prod.
Deferred by the plan: stamping redraws made in PropDesigner/BgSheetGenerator; a "refresh this
direction's sheets" action without a rerun; rewriting `Cache-Control` on objects already in S3.
