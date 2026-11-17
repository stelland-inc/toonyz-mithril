# Plan: Start RC3's next text stage when the PD approves

Source: intent/1023-rc3-next-text-stage-waits-for-a-click/intent.md, spec.md
Issue: #1023 (child 1 of #1022)
Status: accepted
Date: 2026-11-13

## Context

Approving an RC3 script, direction or last frame only records the approval; the PD then clicks
generate on the next step, once per text stage. Spec #1023 makes each approval also start the
next text job (direction, storyboard, video plan), at most once per upstream version, with the
approve button saying what it will start. Frames and clips stay manual. Sandbox only, behind the
RC3 kill switch, no new gate (S10).

## Files that change

Backend (`mithril-backend/`)
| File | Change | Req |
|------|--------|-----|
| scripts/audit_rc3_approval_gaps.py (new) | read-only baseline: approval → next stage `createdAt`, approvals never followed | Measurement |
| app/models/job.py | `Rc3AutoStart{trigger}`; optional `auto` on the 3 submit requests | R1-R3 |
| app/core/rc3_auto_start.py (new) | pure: `lock_key`, `auto_start_record`, `latest_frame_approval`, `blocking_doc` | R4, R5 |
| app/services/firestore.py | `claim_auto_start` / `finish_auto_start`, new `list_directions`; auto branch in `create_rc3_{direction,storyboard,video_request}_job`; `lastBudgetUsd` write on every plan submit; codes `already_started`, `already_exists` | R1-R5 |
| app/api/routes/rc3_{direction,storyboard,video_request}_jobs.py | map the two codes to 409, `jobId` in detail | R4 |
| tests/test_rc3_auto_start_core.py (new); test_rc3_{direction,storyboard,video}_route.py | S3/S4/S5/S6 cases | R1-R5, R10 |

Frontend (`src/`)
| File | Change | Req |
|------|--------|-----|
| components/Mithril/services/firestore/types.ts, rc3Runs.ts | `Rc3Run.lastBudgetUsd`, `Rc3AutoStart`, `autoStart` on direction/storyboard/plan; `toRc3*` default `null` | R5, R10 |
| app/api/rc3-{direction,storyboard,video-request}/orchestrator/submit/route.ts | forward `auto` | R1-R3 |
| components/Mithril/Rc3Script/utils/autoStart.ts (new) | `rc3ApproveLabel`, `completesRc3Storyboard`, `isSilentAutoStartRefusal` | R3, R6, R7 |
| components/Mithril/Rc3Script/hooks/useRc3AutoStart.ts (new) | `start(stage, ids, cap?)`, `error` | R1-R3, R7 |
| components/Mithril/Rc3Script/index.tsx, components/RunDetail.tsx | start direction after script approve; S9 label | R1, R6 |
| components/Mithril/Rc3Script/components/DirectionSection.tsx | start storyboard after direction approve; S9 label; R5 label | R2, R5, R6 |
| components/Mithril/Rc3Script/components/StoryboardSection.tsx, VideoSection.tsx | start plan on completing frame; S9 label; R5 labels | R3, R5, R6 |
| public/translations.csv + src/lib/i18n/translations.generated.ts | 3 S9 labels, R5 label, S8 line | R5-R7 |
| matching `*.test.ts(x)` beside each file, `routes.test.ts` per proxy folder | | all |

## Order of work

Backend first: an older backend ignores the unknown `auto` field and would take an auto-start
as a manual submit with no duplicate guard.

1. Baseline: write and run `scripts/audit_rc3_approval_gaps.py --env-file sandbox/.env`
   (Measurement). Done when: output pasted into the #1023 issue.
2. Contract: `Rc3AutoStart` + optional `auto` in `job.py`; plan submit writes `run.lastBudgetUsd`
   (S6) (R3). Done when: `pytest tests/test_rc3_video_route.py` green incl. a new
   `lastBudgetUsd` case; manual submits unchanged.
3. Pure core `app/core/rc3_auto_start.py` + `tests/test_rc3_auto_start_core.py` (R4, R5). Done
   when: pytest green.
4. Service helpers (`claim_auto_start` via `create()`, `finish_auto_start`, `list_directions`) and
   the auto branch in `create_rc3_direction_job`; route maps codes (R1, R4, R5). Order inside the
   function: existing refusals → claim lock → S4 check → create job + doc with `autoStart` → lock
   `jobId`. Done when: `test_rc3_direction_route.py` covers manual unchanged, auto writes lock +
   `autoStart`, second auto → 409 `already_started`, running/ready doc → `already_exists` +
   lock `skipped`, failed doc does not block, refusal before lock leaves no lock.
5. Same branch in `create_rc3_storyboard_job` and `create_rc3_video_request_job` (plan
   `autoStart` from `latest_frame_approval`) (R2, R3, R4, R5). Done when: the same case list green
   in `test_rc3_storyboard_route.py` and `test_rc3_video_route.py`; full `pytest` green.
6. Frontend types + mappers (R5, R10). Done when: `npx tsc --noEmit` clean; `rc3Runs` tests
   cover `null` defaults for old docs.
7. Proxies forward `auto` (R1-R3). Done when: the three `routes.test.ts` assert `auto` in the
   backend body and its absence when not sent.
8. `utils/autoStart.ts` + tests (R3, R6, R7). Done when: label per stage, completing vs not,
   cap present vs absent, silent codes; vitest green.
9. Strings in `translations.csv` (KO first) + `npm run i18n:generate` (R5-R7). Done when:
   `npm run i18n:check` and `npm run i18n:generate -- --check` pass.
10. `useRc3AutoStart` + tests (R1-R3, R7). Done when: body per stage, error state on a refusal,
    no error on silent codes.
11. Script approve wiring + label (`index.tsx`, `RunDetail.tsx`) (R1, R6, R7). Done when:
    `index.test.tsx` / `RunDetail.test.tsx`: approve calls start once with the run id; refusal
    line shown, approval kept.
12. Direction approve wiring + label + R5 label (`DirectionSection.tsx`) (R2, R5, R6, R7). Done
    when: `DirectionSection.test.tsx` covers the same plus the "Started when … approved" label.
13. Frame approve wiring (`StoryboardSection.tsx`): start the plan only when this approval
    completes the storyboard and `run.lastBudgetUsd` is set; compute completion from the local
    frames plus the just-approved frame, not from the next snapshot. R5 labels in storyboard and
    plan headers (R3, R5, R6, R8, R9). Done when: `StoryboardSection.test.tsx` /
    `VideoSection.test.tsx`: completing frame starts plan with the shown cap; other frames and
    no-cap runs start nothing; no clip or frame submit is ever called.
14. Sandbox verification by Rafi (all R). Done when: the Proof run below passes.

Each step: `npm run lint` (exit code), `npm run test`, `npx tsc --noEmit` for frontend steps,
`pytest` for backend steps.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: steps 4-5, lock ordering inside `create_rc3_*_job`.** | Lock claimed before a refusal = auto-start lost for that version; lock claimed after the job = duplicates possible. | Fixed order in step 4; a test per edge (refusal leaves no lock, second request after success → 409). |
| Test fakes may not model Firestore `create()` raising on an existing doc. | The S3 guard would pass tests but not the real store. | Step 4 checks the existing fake first; extend it to raise `AlreadyExists` if missing. Sandbox two-tab check in step 14. |
| Completion check reads stale local frames. | Plan never starts, or starts early. | Step 13 computes from local frames plus the approved frame id; backend `storyboard_not_approved` still refuses an early start. |
| Frontend deployed before backend. | Auto-starts unguarded. | Deploy order above; backend steps 2-5 land first. |
| Lock without job after a crash (S11). | That version never auto-starts. | Accepted in spec; manual start works. |

## Rejected alternatives

- Backend approve endpoint: atomic, but moves approval ownership to the backend (`update_run`
  refuses approvals today). Bigger change than this child needs.
- Firestore listener / Cloud Function: new infrastructure the stack does not have.
- Deterministic job ids per upstream version: the job id is the doc id, so manual reruns of the
  same version would collide.
- Guarding manual submits too: blocks a PD who wants another take on the same version.
- A feature gate: sandbox-only lane already behind the kill switch (S10).

## Proof

- R1: `test_rc3_direction_route.py`, `index.test.tsx`/`RunDetail.test.tsx`; sandbox: approve
  script, direction appears selected and running.
- R2: `test_rc3_storyboard_route.py`, `DirectionSection.test.tsx`; sandbox.
- R3: `test_rc3_video_route.py` (`lastBudgetUsd`, auto), `StoryboardSection.test.tsx`; sandbox on
  a run with an earlier plan, cap on the button equals plan `budgetUsd`.
- R4: route tests for `already_started` / `already_exists`; sandbox two-tab approve, one job.
- R5: `rc3_auto_start` core tests, section tests for the label.
- R6: `autoStart.test.ts`, section tests.
- R7: `useRc3AutoStart.test.ts`, section tests.
- R8, R9: `StoryboardSection.test.tsx` asserts no frame/clip submit; sandbox: redraw a sheet, edit
  script, nothing starts.
- R10: mapper tests with old docs; existing manual-submit tests unchanged and green.
- Baseline (step 1) vs after: approval → next stage start drops from the baseline to a few
  seconds on the three auto stages.
- Lint, test, tsc, i18n check, pytest on every step.

## Out of scope

As in intent and spec: per-shot staleness, auto frames and clips, partial rewrites, staleness
rules, retrying failed auto-starts, backfilling `lastBudgetUsd`, moving approvals to the backend.
