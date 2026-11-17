# Spec: Start RC3's next text stage when the PD approves

- **Issue:** #1023 (child 1 of #1022; RC3 test lane, epic #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-13

Sandbox only, behind the RC3 kill-switch (`isRc3Enabled` / `rc3_enabled`). Additive: runs,
directions, storyboards and plans written before this ships load and behave as today. No prompt
change, no new job type, no new model call beyond the ones the PD would start by hand.

---

## 1. Summary

Three approvals now also start the next text job: script approval starts direction (03),
direction approval starts storyboard (05), and the approval of a storyboard's last frame starts
the video plan (06) with the run's last cap. The page starts the job right after the approval
write succeeds, through the existing submit proxies, with a new `auto` field. The backend
accepts at most one auto-start per upstream version, records which approval started the job on
the new doc, and refuses a duplicate with `already_started`. Manual "Run" / "Generate" buttons
are unchanged. The approve buttons say what they will also start.

What the code showed:

1. **Approvals are frontend writes; submits already accept an approved upstream.**
   `markRc3ScriptApproved` (`Rc3Script/index.tsx:162`), `markRc3DirectionApproved`
   (`DirectionSection.tsx:541`) and `markRc3FrameApproved` (`StoryboardSection.tsx:443`) write
   Firestore directly. `create_rc3_direction_job` (`firestore.py:2196`) needs an approved
   script, `create_rc3_storyboard_job` (`:2333`) an approved direction, and
   `create_rc3_video_request_job` (`:2466`) every frame approved plus `budget_usd > 0`. The
   backend never writes approvals (`Rc3RunService.update_run`).
2. **The next stage's hook is often not mounted where the approval happens.** In the stepper
   each step hosts one section (`nested=false`, #991 D5), so the direction orchestrator does not
   exist on the script step. Each hook re-tracks the latest in-flight job on its initial snapshot
   (`useRc3DirectionOrchestrator.ts:75`), and lists sort newest first (`sortRc3Directions`), so a
   job started elsewhere shows up selected when the PD opens that step.
3. **No duplicate guard exists.** Any number of directions can be made on one script digest.
   Sandbox run `a91c0049` has 3 directions, 5 storyboards and 8 plans.
4. **The cap is typed every time.** `VideoSection.tsx` starts `capText` as `""`; the plan doc
   stores `budgetUsd`; the run stores no cap.
5. **Mid-run upstream changes.** The direction handler writes its result and goes stale. The
   storyboard and plan handlers check `script_changed_since` / `direction_changed_since` and fail
   without saving (`rc3_storyboard_generation.py:130`, `rc3_video_request_generation.py:170`).
   Unchanged by this spec (intent outcome 7).
6. **Proxies map fields one by one** (`src/app/api/rc3-direction/orchestrator/submit/route.ts:34`),
   so a new request field must be added to each proxy.

---

## 2. Decisions

Intent D1–D3 carry over. These are new.

| # | Decision | Why |
|---|---|---|
| S1 | **The page triggers, the backend guards.** After the approval write resolves, the approving component calls the next submit proxy with `auto`. No backend approve endpoint, no listener. | Intent's suggested split. Smallest change; approvals stay frontend writes. |
| S2 | **New optional request field `auto: {trigger}` on the three submit requests.** `trigger` is `script_approval`, `direction_approval` or `storyboard_approval`. Absent = manual submit, behaving exactly as today. | One route per stage; the refusals already in `create_rc3_*_job` apply to auto-starts unchanged. |
| S3 | **One auto-start per upstream version, enforced by a lock doc.** After all existing refusals pass, the backend `create()`s `projects/{p}/rc3Runs/{r}/autoStarts/{key}`, `key = sha256(stage, upstream id, upstream digest)`: direction → (run id, `scriptDigest`), storyboard → (direction id, `directionDigest`), plan → (storyboard id, `storyboardDigest`). If it already exists: 409 `already_started` with the existing `jobId`. | `create()` fails atomically on an existing doc, so two tabs or a double click cannot both pass. Keyed on the digest, so a new version gets a new key. |
| S4 | **An existing job for the same version also blocks.** If a doc of that stage with the same upstream digest is `running` or `ready`, the lock is written `skipped` and the request returns 409 `already_exists` with that doc's id. A `failed` doc does not block. | Intent outcome 5. A failed doc is the case the PD would retry. |
| S5 | **The new doc records what started it:** `autoStart: {trigger, approvedBy, approvedAt}`, copied from the upstream approval (for a plan, the frame approval with the latest `approvedAt`). Manual docs have no `autoStart`. | Intent outcome 8. Copied server-side, so it cannot be spoofed by the request. |
| S6 | **The run keeps its last cap.** Every plan submit, manual or auto, writes `lastBudgetUsd` on the run doc. The last-frame label and the auto submit both read `run.lastBudgetUsd`; the page sends that value as `budget_usd`. A run without it does not auto-start a plan; the button reads plain "Approve". | Intent D1. The PD sees exactly the value that is sent (intent D2). Runs from before this ship start with no value; the PD types the cap once. |
| S7 | **The plan auto-starts only on the approval that completes the storyboard.** The page starts it when, after this approval, `isRc3StoryboardApproved(storyboard, frames)` holds. Re-approving one frame of an already complete storyboard does not start a plan. | Matches the backend refusal `storyboard_not_approved`; S3 still guards duplicates. |
| S8 | **A refused auto-start never undoes the approval.** `already_started` / `already_exists` are silent. Any other refusal or network error shows one line under the approve button: the stage, the code, and "start it from the {step} step". No retry. | Intent outcome 6. The approval is already saved and correct. |
| S9 | **Approve labels say what will start**, computed by one pure helper: "Approve and start direction", "Approve and make storyboard", and on the frame that would complete the storyboard with a known cap, "Approve and build plan (${cap} cap)". Otherwise the label is unchanged. | Intent D2, no extra click or dialog. |
| S10 | **No new feature gate.** The change is RC3-only and already behind the kill switch. | A second switch on a sandbox-only lane adds a state nobody tests. |
| S11 | **A crash between the lock and the job leaves the lock without a job.** That auto-start is then never retried; the PD starts the stage by hand. | Rare; accepting it keeps the lock a single `create()`. |

---

## 3. Requirements

- R1. Approving a script that passes its checks starts one direction job. Opening the direction
  step shows it selected and running.
- R2. Approving a direction starts one storyboard job on that direction.
- R3. Approving the frame that completes a storyboard starts one plan job with
  `budgetUsd = run.lastBudgetUsd`, when the run has one (S6, S7).
- R4. A second approval, a second tab, or a manual submit already running or done for the same
  upstream version never adds a second auto-started job (S3, S4).
- R5. Each auto-started doc shows a small label "Started when {name} approved" in its detail
  header. Manual docs show nothing new.
- R6. The approve buttons show the S9 labels. Frames other than the completing one, and runs
  without a cap, show the current label.
- R7. A refused auto-start shows the S8 line; the approval stays.
- R8. A sheet change, a script edit, a direction edit or a frame redraw starts nothing.
- R9. Frames and clips are never started by this change.
- R10. Docs from before this ships load unchanged; manual Run and Generate behave as today.

---

## 4. Data

| Doc | Field | Change |
|---|---|---|
| run `rc3Runs/{r}` | `lastBudgetUsd` | **new**, `number \| null`. Written on every plan submit (S6). |
| direction, storyboard, plan | `autoStart` | **new**, `{trigger, approvedBy: {id, name}, approvedAt} \| null`. Set only on auto-started docs (S5). |
| `rc3Runs/{r}/autoStarts/{key}` | — | **new collection**: `{stage, trigger, upstreamId, upstreamDigest, jobId \| null, status: "started" \| "skipped", createdBy, createdAt}`. Backend-only. |

TS: `Rc3Run.lastBudgetUsd?: number | null`; `autoStart?: Rc3AutoStart | null` on `Rc3Direction`,
`Rc3Storyboard`, `Rc3VideoPlan`; the `toRc3*` mappers default both to `null`. No migration.

---

## 5. Design

### 5.1 Backend

- `app/models/job.py`: `Rc3AutoStart(BaseModel)` with `trigger: Literal[...]`; optional
  `auto: Rc3AutoStart | None = None` on `Rc3DirectionJobSubmitRequest`,
  `Rc3StoryboardJobSubmitRequest`, `Rc3VideoRequestJobSubmitRequest`.
- `app/core/rc3_auto_start.py` (pure): `lock_key(stage, upstream_id, digest)`,
  `auto_start_record(trigger, approval)`, `latest_frame_approval(frames)`, and
  `blocking_doc(docs, digest_field, digest)` for S4.
- `app/services/firestore.py`: `Rc3RunService.claim_auto_start(...)` (the `create()` of S3, raising
  on an existing doc) and `finish_auto_start(key, job_id | None, status)`; listing the stage's
  docs for S4. In each `create_rc3_*_job`: after the existing refusals and only when
  `request.auto` is set, claim the lock, check S4, then write `autoStart` on the new doc and the
  `jobId` on the lock. `create_rc3_video_request_job` writes `lastBudgetUsd` on the run for every
  submit. New refusal codes `already_started`, `already_exists` on the existing `Rc3*Refused`
  exceptions; their `detail` carries the existing `jobId`.
- `app/api/routes/rc3_{direction,storyboard,video_request}_jobs.py`: map the two new codes to 409.

### 5.2 Frontend

- `src/app/api/rc3-{direction,storyboard,video-request}/orchestrator/submit/route.ts`: forward
  `auto` as `auto: { trigger }`.
- `services/firestore/types.ts`, `rc3Runs.ts`: S4 data types and mapper defaults.
- `Rc3Script/utils/autoStart.ts` (pure): `rc3ApproveLabel(...)` (S9),
  `completesRc3Storyboard(storyboard, frames, frameId)` (S7), `isSilentAutoStartRefusal(code)`.
- `Rc3Script/hooks/useRc3AutoStart.ts`: `start(stage, ids, cap?)` calling the proxy with `auto`;
  exposes `error` (code + stage) for S8. It does not track the job; the next step's hook adopts
  it on mount (§1.2) and the doc lists show its status.
- Wiring: `index.tsx` `handleApprove`, `DirectionSection.tsx` `handleApprove`,
  `StoryboardSection.tsx` `handleApprove` call `start` after the approval write resolves. Labels
  (S9) in `RunDetail.tsx:198`, `DirectionSection.tsx:428`, `StoryboardSection.tsx:319`. The R5
  label in the direction, storyboard and plan detail headers.
- `public/translations.csv` (KO first) + `npm run i18n:generate`: three S9 labels (the plan one
  with `{cap}`), the R5 label with `{name}`, and the S8 line with `{stage}`, `{code}`, `{step}`.

---

## 6. Tests

Backend (`mithril-backend/tests/`):
- `rc3_auto_start`: lock key stable and distinct per stage/version; `latest_frame_approval`;
  `blocking_doc` for running / ready / failed / other digest.
- Each `create_rc3_*_job`: manual request unchanged (no lock, no `autoStart`); auto request writes
  lock + `autoStart`; second auto request → `already_started`; existing running/ready doc →
  `already_exists` and lock `skipped`; failed doc does not block; existing refusals still win
  before the lock is claimed.
- `create_rc3_video_request_job` writes `lastBudgetUsd` on manual and auto submits.
- Routes: the two codes map to 409 with `jobId` in `detail`.

Frontend (Vitest):
- `autoStart.ts`: label per stage, completing frame vs not, cap present vs absent; silent codes.
- `useRc3AutoStart`: request body per stage; S8 error state; silent codes leave no error.
- Section tests: approve then start called once with the right ids; refusal line shown and
  approval kept; non-completing frame starts nothing; R5 label rendered from `autoStart`.
- Proxy route tests forward `auto` (existing `routes.test.ts` files).

`npm run lint` (exit code), `npm run test`, `npm run i18n:generate -- --check`, backend `pytest`.

---

## 7. Risks and proof

| Risk | Mitigation / proof |
|---|---|
| Two tabs approve at once and both start a job. | S3 `create()`; backend test with two sequential auto requests; sandbox check with two tabs. |
| A PD who wanted to edit right after approving now pays for a job that goes stale. | Text jobs only, about $0.20 per change (intent). The label says what will start (S9). |
| The cap reused from the run no longer fits a longer storyboard. | The cap is shown on the button before approval (S9); the clip step still stops at `BUDGET_REACHED`. |
| A job started from the script step goes unnoticed. | Lists sort newest first and hooks adopt in-flight jobs (§1.2); R5 label. |
| Lock without job after a crash (S11). | Accepted; manual start still works. |
| Baseline | Read-only `scripts/audit_rc3_approval_gaps.py`: per sandbox run, time from each `approval.approvedAt` to the next stage doc's `createdAt`, and approvals never followed by a next stage. Run before the code lands. |
| Proof | Sandbox: approve a script, watch direction start; approve it, watch storyboard start; draw and approve all frames on a run with an earlier plan, watch the plan start with the shown cap; approve twice from two tabs and confirm one job each; edit the script mid-storyboard and confirm it stops with `script_changed`. |

---

## 8. Out of scope

As in the intent: per-shot staleness and carry-over, auto frames and clips, partial rewrites,
changes to what makes a stage stale. Also: retrying a failed auto-start, backfilling
`lastBudgetUsd` from older plans, and moving approvals to the backend.

## 9. Open questions

None.
