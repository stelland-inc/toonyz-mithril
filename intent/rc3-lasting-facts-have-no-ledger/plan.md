# Plan: RC3 ledger proposals with PD approval

Source: intent/rc3-lasting-facts-have-no-ledger/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/core/rc3_ledger.py (new) | `proposals_from_graphs(direction, sceneGraphs, episode)` returns outfit, possession and condition entries in story order; the id is a hash of run, scene, shot, entity, attribute and value. `approved_facts(entries)` |
| app/services/firestore.py | `add_ledger_proposals` (create-only, so a decided entry is never touched); `list_ledger` |
| app/workers/handlers/rc3_cut_generation.py | `_keep_end_state` also proposes the entries when the graphs are current |
| app/workers/handlers/rc3_script_generation.py | `_previous_state` adds `approvedFacts` from the predecessor's ledger |
| tests/test_rc3_ledger.py (new) | the three entry kinds and nothing else; stable ids; failed scenes skipped; only approved facts carried; the cut proposes |
| tests/test_rc3_series.py | the fakes have a ledger; 01 receives the approved facts |

**Frontend**

| File | Change |
|------|--------|
| services/firestore/rc3Ledger.ts (new) | subscribe; `setRc3LedgerStatus` (status, `decidedBy`, `decidedAt`) |
| Rc3Script/components/LedgerPanel.tsx + test (new) | each entry with its scope and status; Approve or Retire for the PD |
| steps/Rc3FinalCutStep.tsx (+ test mock) | the panel under the final cut |
| public/translations.csv (+ generated) | `rc3_ledger_*` |

## Verification

- **Backend:** ledger tests 3 passed; series tests 7 passed.
- **Frontend:** ledger panel and final cut step tests 13 passed; `tsc` and ESLint clean.
- **QA (in B):** after ep.1's cut, approve one possession and run ep.2's script. The fact is in 01's `previous_state`, and the story pack keeps it.
