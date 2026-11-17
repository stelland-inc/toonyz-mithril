# Plan: A sheet drawn after Direction ran makes that direction stale

Source: intent/1024-rc3-new-sheet-does-not-make-direction-stale/intent.md, spec.md
Issue: #1024
Status: accepted
Date: 2026-11-16

Sandbox only, behind the RC3 kill-switch. No prompt change, no new job type, no new field, no
new refusal code, no new gate. Project types: `text-to-video-rc3`, `webnovel-trailer-rc3`;
stages `rc3-sheets`, `rc3-direction`, `rc3-storyboard`.

## Files that change

Backend

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/scripts/audit_rc3_missing_sheets.py` (new) | Read-only baseline, modelled on `audit_rc3_approval_gaps.py`. Lists `missing` entries that now have a sheet, plus storyboards and frames built on those directions. | baseline |
| `mithril-backend/app/core/rc3_direction.py` | Add `sheet_exists`, which `build_assets` also calls. Add `sheets_appeared`. `direction_sheets_current` returns `[]` only when `pin is None`, then pinned changes followed by appeared sheets, no duplicates. | R1, R4, R6, R7 |
| `mithril-backend/app/services/firestore.py:328` | `changed_sheets` returns early, with no reads, when `sheetPin` is `None`, or when it is `{}` and every `missing` list is empty or absent. | R2, R6 |
| `mithril-backend/tests/fixtures/rc3_sheet_pin_cases.json` | New shared cases (spec §6). | R8 |
| `mithril-backend/tests/test_rc3_direction_core.py` | Run the fixture; `sheets_appeared` cases; parity test. | R1, R5, R7, R8 |
| `mithril-backend/tests/test_rc3_{direction,storyboard,video}_route.py` | Refusal cases: `sheets_changed` names the ref; direction edit refused. | R2 |

Frontend

| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/services/firestore/rc3Runs.ts` | Appeared-sheet pass in `rc3DirectionSheetChanges` (fixed order characters, items, locations; strings trimmed like `_text`); widen the direction `Pick<>` in `rc3DirectionSheetChanges` and `isRc3DirectionSheetsCurrent` to add `'missing'`; widen the prop/background `Pick<>` and `Rc3SheetDocsLike` to `category`, `name`, `designSheetImageRef`, `matchedLocationId`, `angles[].imageRef`. | R1, R4, R6, R8 |
| `src/components/Mithril/Rc3Script/utils/direction.ts` | `sheetChangeLabel(id, assetSources)` helper: prefix removed when there is no source. | R1 |
| `src/components/Mithril/Rc3Script/components/DirectionSection.tsx:324` | Badge uses the helper. | R1 |
| `services/firestore/__tests__/rc3Runs.test.ts`, `Rc3Script/utils/{direction,storyboard,video}.test.ts`, `components/DirectionSection.test.tsx`, `hooks/useRc3Upstream.test.ts` | Tests. | R1–R3, R8 |

Untouched: route modules, `translations.csv`.

## Order of work

1. Baseline script, run on sandbox (baseline). Done when it prints per-run counts of flagged
   directions with their storyboards and frames; numbers saved under Proof. Also answers spec §9
   (any direction flagged only by an extra background angle?).
2. Backend core: extract `sheet_exists` from `build_assets`, no behaviour change (R7). Done
   when existing `test_rc3_direction_core.py` is green and `build_assets` output is unchanged.
   Own commit (riskiest step).
3. Backend core: `sheets_appeared`, the `pin is None` rule, new fixture cases including the
   whitespace cases and `{}` pin with empty `missing` (R1, R4, R5, R6). Done when the fixture and
   new unit cases pass.
4. Backend parity test (R7). Done when, for each doc set, `sheets_appeared` of the old direction
   equals the entries in `missing_before` but not in `missing_after` (as asset ids), including a
   set where the new sheet is for an entity the script never uses and both sides stay empty.
5. `changed_sheets` early-return fix (`None`, or `{}` with empty `missing`: no reads) and route
   tests (R2, R6). Done when direction, storyboard and plan submits and the direction edit are
   refused with `sheets_changed`, a `{}`-pin direction with empty `missing` makes no list reads,
   and `pytest` is green.
6. Frontend `rc3DirectionSheetChanges` on the same fixture (R1, R6, R8). Done when
   `rc3Runs.test.ts` passes and `npx tsc --noEmit` is clean.
7. Frontend gates and label: helper, `DirectionSection` badge, `direction`, `storyboard`,
   `video`, `useRc3Upstream` tests (R2, R3). Done when `npm run test` is green and `npm run lint`
   exits 0.
8. Sandbox proof by Rafi (all R). Run Direction with one character sheet missing; draw it; see
   the badge, the blocked Generate button and the `sheets_changed` refusal; run Direction again
   and see it current with the character in the frames. Repeat for a place and an item.

Deploy: backend first (an old frontend with a new backend gets a refusal without a badge; the
reverse gets a badge without a refusal). Sandbox only.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 2, extracting `sheet_exists`.** | `build_assets` is a shared hot path for every direction. | Pure move, existing tests guard it, own commit. |
| Check and `build_assets` drift. | A new direction would be stale at once, forever. | Shared helper (S3) and the step 4 parity test. |
| Existing storyboards flip to stale after deploy. | Surprise for the PD. | That is the bug; step 1 counts them first. |
| Widened TS `Pick<>` breaks callers. | Type errors in gates. | `tsc` after step 6; `useRc3SheetDocs` already returns full docs. |
| Extra reads for `sheetPin: {}` directions. | Cost. | None when `missing` is empty too (early return); otherwise the same three list reads a pinned direction already costs. |
| Re-running Direction drops the PD's shot edits (#996) and costs a model call. | The fix tells the PD to re-run although prompt 03 never sees the sheets. | Accepted cost, same as a redrawn pinned sheet (#1000 D9). Relink rejected below. |

## Rejected alternatives

- Store a `missingResolved` flag on the direction when a sheet is drawn: adds a write path and a
  migration, and does not undo itself when the sheet is deleted.
- Compute `missing` live: fixes the label, not the draw; references come from the snapshot.
- A new refusal code: the existing `sheets_changed` already blocks every downstream gate.
- A no-model "relink sheets" action that rebuilds `assets`, `assetSources`, `sheetPin`,
  `missing` and `asset_ids` on the same direction: prompt 03 never sees the sheets, so this would
  keep the PD's edits and skip the model call, but it is a new write path on an existing
  direction and would treat a missing-sheet change differently from a redrawn pinned sheet
  (#1000 D9). Candidate for its own issue.

## Proof

- R1: fixture cases in pytest and `rc3Runs.test.ts`; badge in `DirectionSection.test.tsx`.
- R2: three route tests and the direction edit test.
- R3: `storyboard.test.ts`, `video.test.ts`, `useRc3Upstream.test.ts`.
- R4, R5, R6: fixture cases for no `sheetPin`, entity not in `missing`, `sheetPin: {}`.
- R7: parity test (step 4).
- R8: both sides read one fixture.
- Gates: `npm run lint` (exit code), `npm run test`, `pytest`.
- Baseline: step 1 numbers, no threshold; compared before and after to see the same directions flagged.

### Baseline (step 1, sandbox, 2026-11-16, before any code change)

`python scripts/audit_rc3_missing_sheets.py --env-file sandbox/.env`: 31 runs, 19 directions
(no `sheetPin` 5, `sheetPin: {}` 4). 7 directions have a `missing` entry that now has a sheet:

| Pin | Flagged | Storyboards | Frames | Becomes stale after fix? |
|---|---|---|---|---|
| `{}` | 4 | 1 | 0 | yes (S5) |
| pinned | 1 | 3 | 22 | yes |
| absent | 2 | 2 | 0 | no (R4, stays current) |

So after deploy 5 directions flip to stale, carrying 4 storyboards and 22 frames (all on one
direction, run `c49d029e`, project `mJAIrIoSgLEMrrXw3yvl`). Spec §9: one background with more
than one drawn angle on a flagged project (`JxeExj1HOGNXoYYUm8S1/APlgbZeYePh5PDqaO0vp`); the
script cannot tell whether an extra angle alone flags a direction, so check it by hand before
widening the pin.

## Out of scope

As in the intent and spec §8: computing `missing` live, auto-starting a direction after a sheet
change (#1023 D3), per-shot staleness (#1022 Phase 2), extra background angle and prompt or
reference edits (not pinned by design, #1000), a stronger warning on frames drawn without a
sheet.
