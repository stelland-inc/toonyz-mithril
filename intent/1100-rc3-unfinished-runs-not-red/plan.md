# Plan: Unfinished RC3 script runs are not red, and stay quiet once a later run worked

Source: intent/1100-rc3-unfinished-runs-not-red/intent.md, spec.md
Issue: #1100
Status: draft
Date: 2026-12-09

## Context

On the Script step (stage 40), a run that didn't finish shows today as:
- a red dot (`failed`) or yellow dot (`blocked`) in the run list, for good, even after a later run of the same part
  worked;
- for a Stop, a red "Failed" with the text "cancelled";
- for a real failure, the raw error in a red box and in the toolbar, with no action.

The spec (D1–D14) routes every run's look through one pure helper, `runDisplay`:
- `failed` becomes yellow "Didn't finish" with a panel, "Write the script again", and the raw error under
  "Details";
- a Stop becomes grey "Stopped";
- an unfinished run with a newer `ready` run in its part is muted in the list;
- the red box and the red toolbar line go away on this page.

It also reads `error` in both shapes the backend writes: an object from the handler, a string from the reaper
(spec fact 12).

Frontend only. No backend, data, prompt or shared-tone change.

## Files that change (frontend only; backend none)

| File | Change | Req |
|------|--------|-----|
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 7 new keys, 1 changed text (spec §4) | R13 |
| `src/components/Mithril/services/firestore/types.ts` | `Rc3Run.error` also allows `string` (D14) | R1b |
| `src/components/Mithril/Rc3Script/utils/runDisplay.ts` (new) + `.test.ts` (new) | `runErrorText`, `runErrorStage`, `isStoppedRun`, `runDisplay(run, partRuns)` | R1–R5 |
| `src/components/Mithril/Rc3Script/components/FailedRunPanel.tsx` (new) | Failed and stopped panel | R9–R11 |
| `src/components/Mithril/Rc3Script/components/RunDetail.tsx` | Pill from `runDisplay`; `FailedRunPanel` beside `BlockedRunPanel` in both layouts; red box only when no panel applies; drop `STATUS_TONES` / `STATUS_KEYS`; new prop `partRuns` | R9–R12 |
| `src/components/Mithril/Rc3Script/index.tsx` | List dot and muting from `runDisplay`; drop `RUN_TONE`; drop `jobError` and its toolbar line; pass `partRuns` to both `RunDetail` mounts | R6–R8 |
| `RunDetail.test.tsx`, `RunDetail.workspace.test.tsx`, `index.test.tsx` | New cases and one updated case (§Proof) | R6–R12 |

`features/studio/Workspace.tsx`, `BlockedRunPanel.tsx`, `blockedRun.ts` and `ReviewPanel.tsx` are not changed
(R12, R14).

## Order of work

Each step leaves the tree green. After each step, run `npx tsc --noEmit` and the tests you touched. On local
Node 26, run vitest with `NODE_OPTIONS=--no-experimental-webstorage`.

1. **i18n** (R13). Add `rc3_script_status_stopped`, `rc3_failed_title`, `rc3_failed_body`, `rc3_failed_details`,
   `rc3_stopped_title`, `rc3_stopped_body` and `rc3_script_run_superseded_hint`. Change the KO and EN text of
   `rc3_script_status_failed`. Run `npm run i18n:generate`.
   Check first: `grep -rn "rc3_script_status_failed" src` finds only `RunDetail.tsx:47` and the generated file.
   Done when: both i18n checks pass.

2. **Error type** (R1b). Widen `Rc3Run.error` to `{ stage: string | null; message: string } | string | null`. Then
   run `npx tsc --noEmit` and fix every reader it lists:
   - `RunDetail.tsx:433-437` and `:596-600` (replaced in step 5; for now use `runErrorText` / `runErrorStage`
     from step 3, so do step 3 first or write the two readers inline);
   - any reader outside `Rc3Script/` (e.g. the upstream pickers) that tsc finds. List each in the PR.

   Done when: tsc is green with no `as` casts added.

3. **`runDisplay`, pure** (R1–R5). New `utils/runDisplay.ts`:
   - `runErrorText(run)`: the string, or `error.message`, or `""`. `runErrorStage(run)`: `error.stage` for the
     object shape, else `null`.
   - `STOPPED_MESSAGE = "cancelled"` with a comment citing `rc3_script_generation.py:386`.
     `isStoppedRun(run) = run.status === "failed" && runErrorText(run) === STOPPED_MESSAGE`.
   - `runDisplay(run, partRuns)` returns `{ kind, tone, labelKey, superseded }`, mapping as in spec §1.
     `superseded` is true when `kind` is `blocked`, `failed` or `stopped` and some run before
     `partRuns.indexOf(run)` (by `id`) has `status === "ready"`. A run not found in `partRuns` is never superseded.

   Input type: `Pick<Rc3Run, "id" | "status" | "error">` for the run, and the same for the list items.
   Done when: unit tests cover R1, R1b, R2, R3, the three sandbox histories of R4 (built newest first, from the
   intent's Evidence) and R5.

4. **`FailedRunPanel`** (R9–R11). New `components/FailedRunPanel.tsx`. Props:
   `{ stopped: boolean; errorText: string; errorStage: string | null; onRunAgain?: () => void; runAgainDisabled?: boolean }`.
   Root `data-testid="rc3-failed-panel"` with `data-kind="failed" | "stopped"`. Content:
   - Frame: failed uses `BlockedRunPanel`'s `status-draft` classes; stopped uses
     `border-line bg-surface-raised/40`. Icon: `FileX2` for failed, `CircleStop` for stopped (the Stop button's
     icon).
   - Title and body by kind (`rc3_failed_*` or `rc3_stopped_*`).
   - `CheckActionButtons` exactly as in `BlockedRunPanel`.
   - For failed only, and only when `errorText` is set: a closed `<details data-testid="rc3-failed-details">`
     with `<summary>` `rc3_failed_details`, then `errorStage` in mono when set, then `errorText` in
     `text-ink-muted`, `break-words`.

   Tokens and `cn` from `@/ui` only. No hex, no Korean literals.
   Done when: tsc and lint pass on the file.

5. **`RunDetail`** (R9–R12). Add the prop `partRuns: Rc3Run[]`; it is required, so tsc finds both mounts. Then:
   - Compute `const display = runDisplay(run, partRuns)` once. Both pills use `display.tone` and
     `t(display.labelKey)`. Delete `STATUS_TONES` and `STATUS_KEYS`.
   - `const failedPanel` is set when `display.kind` is `failed` or `stopped`. It is a `FailedRunPanel` with
     `stopped`, `runErrorText(run)`, `runErrorStage(run)`, `onRunAgain` and `runAgainDisabled`.
   - Workspace: render `failedPanel` where `blockedPanel` goes, in the same scroll body
     (`data-testid="script-blocked-scroll"` stays; it is now the "no script" body for both panels).
   - Stacked: render `failedPanel` where `blockedPanel` goes.
   - Red box (both layouts): render only when `run.error && !failedPanel`, and read the text through
     `runErrorText` / `runErrorStage`. This guards any future status (spec D10).

   Update the test at `RunDetail.test.tsx:348`: the failed run's `"schema broke"` is now found inside
   `rc3-failed-details`, not in a red box.
   Done when: `RunDetail.test.tsx` and `RunDetail.workspace.test.tsx` pass with the new cases (§Proof).

6. **Run list and toolbar** (R6–R8). In `index.tsx`:
   - Pass `partRuns={partRuns}` to both `RunDetail` mounts (`:633`, `:672`).
   - In `versionsPanel`, compute `const display = runDisplay(run, partRuns)` per row:
     - `StatusDot tone={display.tone}`, with `className="bg-transparent ring-1 ring-inset ring-ink-subtle"` when
       `display.superseded`;
     - the run tag `text-ink-subtle` when superseded and not active;
     - the button gets `data-superseded` and `title={t("rc3_script_run_superseded_hint")}` when superseded.

     Delete `RUN_TONE`.
   - Remove the `jobError` state, `setJobError(null)` in `handleRun`, and the toolbar line (`:367-371`).
     `handleJobUpdate` then does nothing, so remove it, the `onJobUpdate` argument (optional in
     `useRc3ScriptOrchestrator.ts:45`), and the `pendingCompletedUpdates` effect (`:252-257`). Keep
     `clearPendingUpdates` out of the destructure if unused. The hook still subscribes and serves `submitJob` /
     `cancelJob`.

   Check: `grep -n "onJobUpdate\|pendingCompletedUpdates" src/components/Mithril/Rc3Script/index.tsx` is empty
   afterwards.
   Done when: `index.test.tsx` passes, including "lists runs and shows the newest one first" unchanged (R7), and
   the new R6/R8 cases.

7. **Full checks and sandbox** (all). Run `npm run lint` (check the exit code, including
   `mithril/no-raw-hangul`), `npx tsc --noEmit`, `npm test` and both i18n checks. Then do the walk below.
   Done when: all pass and the walk matches spec §7.

## Sandbox walk

`npm run dev:sandbox`. No Firestore edits; every case is real data from the intent's scan.

1. `Ti6STiVF…`, part 0: eight rows. The newest (`fad54201`) and `8ceff005`, `a49a7b88` are green. The five blocked
   rows are muted with grey rings and still in time order. Hovering one shows the hint. Opening one shows #1093's
   panel and a yellow "No script written" pill.
2. `Giyz18b5…`, part 0: the stopped run `5b6782a9` is muted. Opened, it shows a grey "Stopped" pill, the stopped
   panel and no "cancelled" text anywhere. The toolbar has no red line.
3. `NSuTYl1g…`, part 1: the same for `44738cc7`.
4. `X4NtOFTy…`, part 0: the crash `7d42dfe9` is muted. Opened, it shows a yellow "Didn't finish" pill and the
   failed panel. `IndexError…` is visible only after opening "Details".
5. Any ready run: same as today.
6. Repeat step 2 or 4 on the tool page (stacked layout, an old-workflow project, if one has an unfinished run).
   Otherwise this is covered by tests only.
7. Live: start a run on a throwaway part and press Stop while it reads "understanding". Once 01 finishes, the run
   turns grey "Stopped", the toolbar stays clean, and the run is the newest, so it isn't muted. This is the only
   paid call in the walk (01 runs to the end, spec fact 2).

Check one case at a phone width as well.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 6, removing `jobError`.** | It was the only signal if a job failed and its run doc stayed `running`. | Every path that ends a script job also writes the run doc: handler `fail()` (`:72-75`), `call_stage` (`rc3_calls.py:502`), cancel (`:386`), the reaper and the worker refusal (`fail_stage_doc`, `reaper.py:169-170`). A job lost with no reaper write keeps the run `running` with or without the toolbar line, because the line comes from the same job doc the reaper updates. |
| Matching on the string `"cancelled"`. | If the handler's text changes, a Stop shows as yellow "Didn't finish". That is still not red, and still correct. | One constant with a comment pointing at the handler line. R1 tests the string. |
| Widening `Rc3Run.error` touches readers outside this step. | tsc errors in files this issue doesn't own. | Step 2 lists them. Each fix is a one-line `runErrorText` call, not a behaviour change. |
| `partRuns` as a new required prop of `RunDetail`. | Tests that render `RunDetail` alone must pass it. | Test helpers default it to `[run]`. Then nothing is superseded, and the old behaviour holds. |
| A muted row is overlooked when the PD wants an old attempt. | It's still listed, clickable and in order. | Intent decision 2. Nothing is hidden. |

## Rejected alternatives

- **A new shared `StatusTone` such as `stopped` or `muted`.** It changes a map used by four other sections (spec
  fact 9). `neutral` plus a `className` covers it.
- **Keeping the toolbar line but in grey.** It repeats the run's own panel, and it comes back on every reopen
  (spec fact 8).
- **Normalizing a string `error` in `toRc3Run`.** That's simpler for readers, but it hides the backend's
  inconsistency in the loader, where the next reader won't look. Widening the type makes the compiler show every
  reader. A backend fix to write the object shape in `fail_stage_doc` is a good follow-up.
- **Computing `superseded` from `createdAt`.** The list order already is `createdAt` (`sortRc3Runs`), and a second
  clock could disagree with what the PD sees.

## Proof

- R1–R5, R1b: `runDisplay.test.ts`.
- R6: an `index.test.tsx` case with runs `[ready, failed, blocked]`. No dot carries the failed-tone class. The two
  older rows have `data-superseded="true"`, and clicking one opens it.
- R7: the existing "lists runs and shows the newest one first" test, unchanged.
- R8: make the orchestrator mock's `pendingCompletedUpdates` configurable. With `[{ status: "cancelled" }]` and
  `[{ status: "failed", error: "x" }]`, no `rc3_script_job_failed` text is rendered.
- R9: `RunDetail.test.tsx` (stacked) and `RunDetail.workspace.test.tsx` (workspace). A failed run with object
  `error`: pill text and tone, panel title and body, `rc3-review-run-again`, `"schema broke"` inside a closed
  `rc3-failed-details`, and no `status-failed` class in the document area.
- R10: the same two files with a stopped run: neutral pill "Stopped", `data-kind="stopped"`, no
  `rc3-failed-details`, and `queryByText(/cancelled/)` is null.
- R11: a click calls `onRunAgain` once; `runAgainDisabled` disables the button; without `onRunAgain` there is no
  button.
- R12: existing suites pass, including #1093's blocked tests.
- R13: `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm run lint`.
- R14: `git diff --stat` shows no change to `src/features/studio/Workspace.tsx`.
- Sandbox walk above.
