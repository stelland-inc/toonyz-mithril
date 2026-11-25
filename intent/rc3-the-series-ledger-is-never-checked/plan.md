# Plan: Series ledger and its contradiction check

Source: intent/rc3-the-series-ledger-is-never-checked/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/services/firestore.py | `list_series_ledger(project)`: every other project with the same `seriesId`, its ledger entries with `projectId`; [] without a series |
| app/core/rc3_ledger.py | `approved_facts` keeps `entryId` and `projectId`. `contradictions(facts, direction, graphs)` checks possession (first scene with the object, by normalized description) and condition (first appearance of the character); outfits are not checked |
| app/workers/handlers/rc3_script_generation.py | `previous_state.approvedFacts` from the series ledger, else the predecessor's |
| app/workers/handlers/rc3_direction_generation.py | `_ledger_conflicts` after the staging (carry-forward gate; fail-open []); stored as `ledgerConflicts` |
| tests/test_rc3_series_ledger.py (new) | both conflicts, once each; an agreeing episode; outfits ignored; retired facts not checked; fail-open |
| tests/test_rc3_series.py, test_rc3_ledger.py | fakes and expectations for the above |

**Frontend:** `Rc3Direction.ledgerConflicts?`; the staging panel lists them while the staging is current; one translation.

## Verification

- **Backend:** series ledger tests 3 passed; ledger, series, direction and staging tests 48 passed.
- **Frontend:** StagingPanel tests 8 passed; `tsc` and ESLint clean.
- **QA (in B):** approve a possession in ep.1, run ep.2's direction with the object in someone else's hands, and see the warning.
