# Plan: approvals through the server, repair paths, incremental edits

Source: intent/rc3-approvals-skip-their-own-checks/intent.md
Issue: none yet
Status: draft (parts 1 and 2 implemented on `feat/rc3-batch3`)
Date: 2026-11-14

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_WORKFLOW_CONTRACT_ENABLED` | off (on in `rc3.v1`) | The strict approval rule, the re-checks, incremental edits and the two repairs. The routes exist in either mode. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_workflow.py` (new) | `REPAIRS`, `repairs_for`, `ApprovalRefusedError`, `approve_script`, `approve_direction`, `approval_is_clean`, `edit_check`, `repair_voiceover`, `repair_acting_scope`. |
| `mithril-backend/app/api/routes/rc3_approvals.py` (new), `app/api/rc3_gate.py` | `POST /rc3-approvals/script`, `/direction`, behind the RC3 kill-switch. |
| `mithril-backend/app/services/firestore.py` | `write_approval` (transactional), `run_ref`, `direction_ref`. Direction creation accepts overridden script errors. Storyboard creation refuses `direction_checks_failed`. The edit writers keep the remaining errors. |
| `mithril-backend/app/api/routes/rc3_script_jobs.py`, `rc3_direction_jobs.py` | Edits are refused only for added errors, and a direction with errors can be edited. |
| `mithril-backend/app/workers/handlers/rc3_script_generation.py`, `rc3_direction_generation.py` | The repairs, recorded on the run and the direction. |
| `src/app/api/rc3-approvals/{forward.ts, script/route.ts, direction/route.ts}` (new) | The proxies, with typed refusals. |
| `src/components/Mithril/services/firestore/rc3Runs.ts` | `markRc3ScriptApproved` and `markRc3DirectionApproved` call the server. `Rc3ApprovalError`. |
| `src/components/Mithril/Rc3Script/components/{ApproveAnyway.tsx (new), RunDetail.tsx, DirectionSection.tsx}`, `Rc3Script/index.tsx` | The server's reason, and the approve-with-reason flow. |
| Part 2 | `app/core/rc3_auto_start.refusal_detail` (always typed); `app/api/rc3_access.py` (owner or admin); `app/api/deps.py` (`X-User-Role`); `rc3_review` (digest; access); `rc3_approvals` (`GET /config`); `rc3_cut_jobs` accept (access); the three proxies pass the role; `src/app/api/rc3-config/route.ts`, `src/lib/rc3/useRc3Config.ts`; `ReviewContinue` reads the server switch and says why it is unavailable; `useRc3AutoStart` keeps the reason. |
| Tests | `tests/test_rc3_workflow_contract.py` (16, then 18 with access and config); `tests/test_rc3_review.py` (digest). Frontend: the writers, RunDetail's reason flow, and the DirectionSection mock. |

## Verification

- **Backend:** workflow 16 passed. Full suite 4,330 passed. The 5 failures are `test_probe_character_source_facts`: its client fixture is not in this environment. The 3 known environment tests stay deselected.
- **Frontend:** the RC3 and approval tests pass (841 + 218). `tsc` is clean.
- **No paid calls.**
