# Intent: RC3's next text stage waits for a click after approval

- **Author:** Rafi Ramadhan
- **Issue:** #1023 (child 1 of #1022)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-13

## Problem

In an RC3 project, approving a stage only records the approval. The next stage does not start:

- Approving the script (`markRc3ScriptApproved`) does not start direction (03), although the direction
  submit only needs an approved script (`create_rc3_direction_job`).
- Approving the direction (`markRc3DirectionApproved`) does not start storyboard (05), although the
  storyboard submit only needs an approved direction (`rc3_storyboard_jobs.py:64`).
- Approving the last frame (`markRc3FrameApproved`) does not start the video plan (06). The plan also
  needs a cost cap, and the cap box starts empty (`VideoSection.tsx`, `capText`), so the PD types it
  again every time.

So the PD approves, opens the next step, clicks generate and waits, once per text stage. After an
upstream change, that is three manual hops before frame or clip work can begin. #994 D6 chose
"nothing reruns on its own". #1022 revisits that, with the PD's approval as the gate.

These stages are cheap. Measured per call on RC3 docs (#1022): direction ~$0.08, storyboard ~$0.05,
video plan ~$0.06. Rework already happens: sandbox run `a91c0049` made 3 directions, 5 storyboards
and 8 plans for one script.

## Proposed outcome

On sandbox, in an RC3 project (`text-to-video-rc3`, `webnovel-trailer-rc3`):

1. Approving the script starts one direction job on that script version.
2. Approving the direction starts one storyboard job on that direction version.
3. Approving the storyboard's last frame starts one video plan job, with the most recent cost cap the
   PD set on this run. If the run has no earlier plan, nothing starts and the PD enters the first cap
   by hand, as today.
4. Each auto-start happens at most once per upstream version. Re-approving, a double click or a
   second open tab never starts a second job for the same version.
5. If a job for that version already exists (running or done), nothing new starts.
6. If an auto-started job fails, nothing further starts. The error shows on that stage as it does
   today, with no automatic retry.
7. A job still running when its upstream changes ends as it does today, and is not cancelled. A
   direction finishes and shows as stale. A storyboard or plan stops with `script_changed` or
   `direction_changed` and saves nothing (`rc3_storyboard_generation.py:130`).
8. Before approving, the PD can see what the approval will also start, on the approve control
   itself, with no extra click or dialog. For the last frame this includes the cap that will be
   reused (for example "Approve and build plan ($15 cap)"). After the start, the new job shows
   that it was started by that approval.
9. A sheet change (`rc3-sheets`) still does not start anything. The direction shows as stale, as
   today, and the PD can start a new direction from where that staleness is shown.
10. Frames (`rc3-storyboard`) and clips (`rc3-video`) are never auto-started by this change.
11. Runs, directions, storyboards and plans made before this change open and behave as today.

## Affected users and systems

- Users: PD. Admin indirectly (more jobs per approval in the credit views).
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-script`, `rc3-direction`, `rc3-storyboard`, `rc3-video` (start points); `rc3-sheets`
  (unchanged trigger, stale message only).
- Backend: `rc3_direction`, `rc3_storyboard`, `rc3_video_request` jobs and their submit routes. The
  existing refusals (`script_changed`, `sheets_changed`, `direction_not_approved`,
  `storyboard_not_approved`, `budget_unset`) still apply.
- Data: run, direction, storyboard and plan docs under `projects/{p}/rc3Runs/{r}`; approval fields
  on each. Old docs must load unchanged.
- Prompts: none.

## Constraints

- Approval is the only trigger. Nothing starts from an edit or a sheet change.
- Only text stages. Extra spend is at most one direction, storyboard and plan call per approval
  (about $0.20).
- The clip cost cap (`BUDGET_REACHED`) and the credits ledger (#1014) behave as today.
- RC3 routes stay behind the `rc3_enabled` kill switch (#991). Any new gate defaults OFF.
- No per-PD or per-project toggle for auto-start. Technical behavior is a backend default, not a
  user setting.

## Out of scope

- Per-shot staleness and carrying unchanged shots over (#1022 Phase 2).
- Auto-redrawing frames or re-rendering clips (#1022 Phase 3).
- Partial rewrites in direction or storyboard (#1022 Phase 2).
- Changing what makes a stage stale.

## Measurement

Baseline (not taken yet, first step): on sandbox RC3 runs, the time from each approval
(`approval.approvedAt`) to the `createdAt` of the next stage's doc, and how often an approval was
never followed by a next stage.

Done when, on sandbox:
- Each of the three approvals starts its next job within a few seconds, with no extra click.
- Approving twice, or from two tabs, leaves exactly one job per upstream version.
- A forced failure in direction stops the chain with the error shown.
- RC3 credit totals per approval rise by no more than the cost of the auto-started text jobs.

## Decisions

Answered 2026-11-13 by Rafi Ramadhan.

- **D1 Cap scope:** the plan reuses the most recent cap set on the same run, not the project. Runs
  in one project can differ in length, so a project-wide cap could stop a long run with
  `BUDGET_REACHED` or barely protect a short one. A run's first plan is still entered by hand.
- **D2 Notice:** the PD is told before, on the approve control (outcome 8), not after only and not
  through a confirmation dialog. The reused cap is visible before it is spent.
- **D3 Sheet changes:** a sheet change never auto-starts a direction (outcome 9). The PD often
  redraws several sheets in a row.

## Open questions

- None for the product owner.
- For `spec.md`, originator suggests: the page starts the next job once the approval is saved,
  reusing the existing orchestrator hooks, and the backend submit refuses a second job for the same
  upstream version and returns the existing one. The gap this leaves (tab closed between approval and
  submit) is accepted: the PD sees no job and starts it by hand, as today. A backend approve
  endpoint was considered and not preferred: the backend never writes approvals today
  (`Rc3RunService.update_run`).
