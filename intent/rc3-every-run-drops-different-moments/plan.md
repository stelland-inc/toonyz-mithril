# Plan: the fidelity contract

Source: intent/rc3-every-run-drops-different-moments/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_FIDELITY_CONTRACT_ENABLED` | off (on in `rc3.v2`) | The contract is read, given to 02 and checked; the verbatim record is written. |
| `RC3_QUALITY_PROFILE=rc3.v2` | — | `rc3.v1` plus the Phase 1 switches. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_fidelity.py` (new) | `quoted_spans`, `candidates`, `clean_contract`, `verbatim_record`, `check`, `editorial_inputs`. |
| `mithril-backend/app/workers/handlers/rc3_script_generation.py` | Reads the contract, gives it to 02, adds its codes and refs, and writes `fidelity`. |
| `mithril-backend/app/api/routes/rc3_script_jobs.py` | An edit is checked against the same contract. |
| `mithril-backend/app/api/routes/rc3_fidelity.py` (new), `app/api/rc3_gate.py` | `GET`/`PUT /rc3-fidelity`. |
| `mithril-backend/app/services/firestore.py` | `get_fidelity_contract`, `set_fidelity_contract` (`projects/{p}/rc3Fidelity/part-{n}`, versioned). |
| `mithril-backend/app/core/rc3_workflow.py` | The four codes' repair paths. |
| `mithril-backend/app/core/rc3_profiles.py`, `app/config.py` | `rc3.v2`, the setting. |
| `mithril-backend/app/api/routes/rc3_approvals.py`, `src/lib/rc3/useRc3Config.ts` | `fidelityContract` in the server config. |
| `src/app/api/rc3-fidelity/route.ts` (new) | The proxy. |
| `src/components/Mithril/Rc3Script/components/FidelityContractPanel.tsx` (new), `RunDetail.tsx` | The panel. |
| `public/translations.csv` | 13 texts. |
| Tests | `tests/test_rc3_fidelity.py` (10), `FidelityContractPanel.test.tsx` (2), the profile test. |

## Verification

- **Backend:** fidelity 10 passed. Profile, script, workflow and approval tests: 185 passed.
- **Frontend:** RC3 tests 757 passed, panel 2 passed. `tsc` is clean.
- **Pending (paid, by the PD):** STY-T01, three reruns of 01+02 on ep.1 with a contract (about $1.50).
