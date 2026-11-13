# Plan: Hold an auto-started RC3 direction until a sheet exists

Source: intent/rc3-direction-starts-before-sheets/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch2`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

Backend (`mithril-backend/`)

| File | Change |
|------|--------|
| app/core/rc3_direction.py | `any_sheet_drawn(script, assets)`: a script character or place has a sheet in the snapshot |
| app/services/firestore.py | `create_rc3_direction_job`: an auto-start with no sheet drawn is refused `sheets_missing` before the lock; manual runs unchanged |
| tests/test_rc3_direction_core.py | `any_sheet_drawn` cases |
| tests/test_rc3_direction_route.py | auto-start refused with no sheets, no lock, nothing created; a manual run with no sheets still creates the direction |

Frontend

| File | Change |
|------|--------|
| Rc3Script/components/RunDetail.tsx + test | `sheets_missing` shows a status line ("direction did not start because no sheet is drawn yet …") instead of the red failure line |
| public/translations.csv (+ generated) | `rc3_auto_start_waits_for_sheets` |

## Verification

- Backend: direction core, route, handler and auto-start tests (166 passed).
- Frontend: RunDetail tests (29 passed); `tsc` and ESLint clean; translations valid.
