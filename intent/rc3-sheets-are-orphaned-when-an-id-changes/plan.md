# Plan: Sheet aliases for renamed RC3 IDs

Source: intent/rc3-sheets-are-orphaned-when-an-id-changes/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/core/rc3_direction.py | `_keys(doc, field)`: the own ID, then `rc3Aliases`, no blanks or repeats. `build_assets` lists each character and reached item under every key, and groups backgrounds by every key. A background with only aliases is linked, not `unlinked`. |
| tests/test_rc3_sheet_aliases.py (new) | the aliases of characters, items (reached only) and backgrounds; unchanged without aliases |

**Frontend**

| File | Change |
|------|--------|
| services/firestore/types.ts | `rc3Aliases?` on `PropDocument` and `BackgroundDocument` |
| Rc3Script/utils/sheets.ts + test | `keysOf`; rows match by any key; rows with no doc get `orphans`: drawn same-kind sheets whose keys no current ID uses |
| Rc3Script/hooks/useRc3Sheets.ts | `linkOrphan(row, docId)`: `arrayUnion(row.id)` into the doc's `rc3Aliases`, then refresh |
| Rc3Script/steps/Rc3SheetsStep.tsx | the "Use an existing sheet" select on a row with no sheet and with candidates |
| public/translations.csv (+ generated) | `rc3_sheets_use_existing`, `rc3_sheets_use_existing_none` |

## Verification

- **Backend:** alias tests 2 passed; direction tests unchanged.
- **Frontend:** sheets and step tests 61 passed; `tsc` and ESLint clean; translations valid.
- **QA (free, on the page):** in the batch 1 project, link the dream background to the current ID and run direction. Its asset source is the existing sheet.
