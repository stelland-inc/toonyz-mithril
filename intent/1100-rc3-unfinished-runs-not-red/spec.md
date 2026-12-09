# Spec: Unfinished RC3 script runs are not red, and stay quiet once a later run worked

- **Issue:** #1100 (follow-up to #1093)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-09

Frontend only, RC3 Script step (stage 40). No change to the backend, the prompts, the run or job docs, or the shared
`StatusTone` colours. Behind the existing RC3 switches (`RC3_ENABLED`, `NEXT_PUBLIC_RC3_ENABLED`).

---

## 1. Summary

A run's look comes from one new pure helper, `runDisplay(run, partRuns)`, used by the run list, the status pill and
the document area in both layouts:

| Run | Kind | Dot / pill | Document area |
|---|---|---|---|
| `running` | `running` | brand, as today | as today |
| `ready` | `ready` | green "Done", as today | as today |
| `blocked` | `blocked` | yellow "No script written" | #1093's panel, as today |
| `failed`, not stopped | `failed` | **yellow** "Didn't finish" | new `FailedRunPanel` |
| `failed`, `error.message === "cancelled"` | `stopped` | **grey** "Stopped" | new `FailedRunPanel`, stopped variant |
| `blocked`, `failed` or `stopped` with a newer `ready` run in its part | same kind, `superseded` | grey outline dot, muted row | unchanged for its kind |

The red error box under the pill and the red "Could not finish: …" in the toolbar go away for these runs. The raw
error is shown only under "Details". Which run opens is unchanged.

## 2. Facts (from code, 2026-12-09)

1. Stop sets `cancellation_requested` on the job only (`firestore.py:2202-2222`). The handler checks it once,
   after prompt 01 and before prompt 02 (`rc3_script_generation.py:383-389`). It then writes the run as
   `{status: "failed", error: {stage: null, message: "cancelled"}}` and the job as `CANCELLED`. That is the only
   place the run doc gets `"cancelled"`.
2. So a Stop pressed during 02 does nothing: the run ends `ready`. A Stop pressed while the job is queued or in 01
   still lets 01 run, and pays for it, before the run ends stopped. The "Stop" button stays visible while
   `status === "running"` (`index.tsx:372`).
3. Every other `failed` run has `error.message` set by `fail(code, message)` (`rc3_script_generation.py:72-75`) or
   by `call_stage` (`rc3_calls.py:502`, `stage` set): a provider error, a schema mismatch, or a crash
   (`internal_error`). None of them can be `"cancelled"`.
4. `failed` runs have no `views`. Cancel and every failure stop before views are rendered. #1093 fixtures build a
   blocked run with `views`; failed fixtures in `RunDetail.test.tsx:354` and `index.test.tsx:287` have none.
5. Run list (`versionsPanel`, `index.tsx:512-570`, used by both layouts at `:614` and `:653`): one button per run of
   the part, newest first (`sortRc3Runs`, `rc3Runs.ts:80-83`), with `StatusDot tone={RUN_TONE[run.status]}`
   (`:535`), the run tag, an "outdated" or "unknown source" badge, and a check when approved.
6. Status pill: `StatusPill tone={STATUS_TONES[run.status]}` with `STATUS_KEYS[run.status]`
   (`RunDetail.tsx:44-56`, used at `:413` workspace and `:586` stacked). Strings: `rc3_script_status_failed`
   "실패 / Failed", `rc3_script_status_blocked` "대본 없음 / No script written", `rc3_script_status_ready`
   "완료 / Done".
7. Red error box: `run.error` renders `rc3_script_error` ("오류 / Error"), the stage in mono, and `error.message`
   verbatim, in `status-failed` colours (`RunDetail.tsx:433-437` workspace, `:596-600` stacked). No action.
8. Toolbar: `handleJobUpdate` sets `jobError` to `update.error ?? update.status` for a `failed` or `cancelled`
   job (`index.tsx:240-244`). The toolbar shows it red as `rc3_script_job_failed` ("완료하지 못했습니다 / Could not
   finish") plus the text (`:367-371`). On reopening the page this also fires for the project's latest job if it
   ended that way (`useRc3ScriptOrchestrator.ts:91-110`). It is cleared only by `handleRun` (`:325`). After a
   Stop it reads "Could not finish: cancelled" or the job's error.
9. `StatusTone` is `'running' | 'ready' | 'blocked' | 'failed' | 'neutral'` (`features/studio/Workspace.tsx:116-124`).
   `neutral` is grey (`bg-ink-subtle` dot, `text-ink-muted` pill). `StatusDot` takes a `className`. Storyboard,
   video, direction and sheets use the same tones, so the shared map must not change.
10. `BlockedRunPanel` (`components/BlockedRunPanel.tsx`) renders the run-again action through `CheckActionButtons`
    with `runAgain` (`ReviewPanel.tsx:201-233`). `RunDetail` gets `onRunAgain` / `runAgainDisabled` in both layouts
    since #1093 D6 (`index.tsx:633-634`, `:672-673`).
11. Opening: `selectedRun` is the picked run, else `partRuns[0]`, the newest (`index.tsx:287`).
12. Two backend paths write a script run's `error` as a **plain string**, not `{stage, message}`: the reaper when a
    worker is lost (`LOST_MESSAGE`, `runtime/reaper.py:76`, `:169-170`) and a job refused at the worker
    (`rc3_job_access.py:108` through `fail_stage_doc`). `toRc3Run` passes it through unchanged
    (`rc3Runs.ts:51-76`), so the red box today renders "Error:" followed by nothing (`error.message` is
    `undefined`). None of these are on sandbox yet.
13. Sandbox (intent, Evidence): 3 failed runs, 2 of them stopped; 6 blocked; every one followed by a `ready` run of
    the same part.

## 3. Decisions

D1–D4 restate the intent's decisions; D5 onward are this spec's.

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | Detecting a stop | `isStoppedRun(run)`: `status === "failed" && runErrorText(run) === "cancelled"` (D14). A constant `STOPPED_MESSAGE = "cancelled"` next to it, with a comment citing `rc3_script_generation.py:386`. | Intent decision 1; facts 1, 3. |
| D2 | Older unfinished runs | Muted, not folded (intent decision 2). | |
| D3 | Tone of `failed` | `blocked` (yellow), the same as a blocked run (intent decision 3). | |
| D4 | Newest unfinished run | Full colour: yellow, or grey when stopped. Opening is unchanged (fact 11, intent decision 4). | |
| D5 | One helper | New `utils/runDisplay.ts`: `runDisplay(run, partRuns) → { kind, tone, labelKey, superseded }`. `kind`: `running`, `ready`, `blocked`, `failed`, `stopped`. `tone`: `running`, `ready`, `blocked`, `blocked`, `neutral`. `superseded` is true when `kind` is `blocked`, `failed` or `stopped` and `partRuns` has a `ready` run newer than this one (by the list order of fact 5). `RUN_TONE`, `STATUS_TONES` and `STATUS_KEYS` are replaced by it. | One rule for the list, the pill and the panel. Pure, so the sandbox cases can be tested without rendering. |
| D6 | "Newer" | A run is newer when it comes before this one in `partRuns` (sorted newest first, fact 5). Runs with no `createdAt` sort first (`POSITIVE_INFINITY`), so a run being created counts as newest. That is only possible while it is `running`, so it never supersedes. | Uses the order the PD sees. No second clock. |
| D7 | Muted row | The `StatusDot` gets `className` for a grey ring and no fill (`bg-transparent ring-1 ring-ink-subtle`), and the run tag `text-ink-subtle`. Badges and the approved check stay. The button keeps its place, `aria-pressed` and click. It gets `data-superseded="true"` and a `title` with `rc3_script_run_superseded_hint`. | Intent decision 2. Done with `className`, so the shared tone map is unchanged (fact 9). |
| D8 | Pill | `StatusPill tone={display.tone}` with `t(display.labelKey)`. A superseded run's pill keeps its kind's tone: the muting is for the list, and the run's own page says what it was. | The pill describes the opened run, not the history. |
| D9 | Failed panel | New `FailedRunPanel` beside `BlockedRunPanel`, rendered in the document area exactly where `blockedPanel` is, in both layouts, when `kind` is `failed` or `stopped`. Content in order: title, one sentence, the action row (`CheckActionButtons runAgain` with `onRunAgain` / `runAgainDisabled`), then for `failed` only a closed `<details>` "Details" with `error.stage` (mono, when set) and `error.message`. Colours: `failed` uses the `status-draft` frame of `BlockedRunPanel`. `stopped` uses a `border-line` frame with no colour. | Intent outcomes. A stopped run has nothing to explain, so it gets no details. |
| D10 | Red error box | Not rendered when `kind` is `failed` or `stopped`. Today a run always has one of the five kinds, so in practice the box is no longer rendered on this page. The code stays behind the condition for any status added later. | Fact 7. Each fact is shown once. |
| D11 | Toolbar error | `handleJobUpdate` stops setting `jobError`. The run's own panel says it (D9), and the run is selected on submit (`index.tsx:343`). The `jobError` state and its toolbar line are removed from this page. The key stays: other sections use it. | Fact 8: the red toolbar line repeats the run's state, and comes back on every reopen. A submit that is refused keeps its `submitError` line, which is about the button, not a run. |
| D12 | Stop wording | The stopped panel says plainly that what had been written so far was not kept. It does not promise that pressing Stop saves the cost of what was already called (fact 2). | Fact 2. |
| D14 | Error shape | `runErrorText(run)` in `runDisplay.ts` returns `error` when it is a string, otherwise `error.message`, or `""`. `runErrorStage(run)` returns `error.stage` only for the object shape. `isStoppedRun` and the Details use these. The `Rc3Run.error` type becomes `{ stage: string \| null; message: string } \| string \| null` so the compiler finds every reader. | Fact 12: today a reaped run shows an empty error. |
| D15 | Failed call label | In the model calls list (both layouts, `callsDisclosure`), a failed call's `rc3_script_call_failed` label is `text-status-draft`, not `text-status-failed`. | Found in verification: a schema-mismatch run still showed one red word. Same yellow as the run's "Didn't finish". |
| D13 | Stop during 02 | Out of scope (intent, decision 1). The Stop button keeps its label. A note goes in this spec's Out of scope and a follow-up issue is filed. | The intent asks the spec to say so plainly. |

## 4. New and changed strings

KO is a draft for the PD to check.

| Key | KO | EN |
|---|---|---|
| `rc3_script_status_failed` (changed) | 완료되지 않음 | Didn't finish |
| `rc3_script_status_stopped` | 중지됨 | Stopped |
| `rc3_failed_title` | 오류로 대본을 끝까지 쓰지 못했습니다 | The script couldn't be finished because of an error |
| `rc3_failed_body` | 저희 쪽 오류였고, 프로젝트에는 바뀐 것이 없습니다. 대본을 다시 쓰면 대개 해결됩니다. | The error was on our side, and nothing in your project changed. Writing the script again usually works. |
| `rc3_failed_details` | 자세히 | Details |
| `rc3_stopped_title` | 대본 작성을 중지했습니다 | You stopped this script |
| `rc3_stopped_body` | 중지하기 전까지 쓴 내용은 저장되지 않았습니다. 필요하면 대본을 다시 쓰세요. | What was written before you stopped wasn't kept. Write the script again when you're ready. |
| `rc3_script_run_superseded_hint` | 이후에 완료된 대본이 있습니다 | A later run of this part finished |

Reused: `rc3_review_run_again`, `rc3_review_run_again_hint`.
Kept: `rc3_script_error` and `rc3_script_job_failed` are still used by the direction, storyboard and video sections.

## 5. Requirements

Helper (`utils/runDisplay.test.ts`):
- R1. `isStoppedRun` is true only for `failed` with message `"cancelled"`. It is false for `failed` with any other
  message, with `error: null`, and for `blocked`, `ready` and `running`.
- R1b. `runErrorText` returns the string for a string `error`, the message for the object shape, and `""` for
  `null`. A run with a string `error` of `"cancelled"` counts as stopped. A reaped run (`LOST_MESSAGE`) is
  `failed` and shows its text under "Details".
- R2. `runDisplay` gives the kind, tone and label key of §1's table for each status.
- R3. `superseded`: false for the newest run. True for a `blocked`, `failed` or stopped run with a `ready` run
  before it in the list. False when only `blocked`, `failed` or `running` runs are before it. Always false for
  `ready` and `running`.
- R4. The sandbox histories (intent, Evidence) as fixtures, newest first:
  - `Ti6STiVF` part 0 (ready, blocked, blocked, blocked, ready, ready, blocked, blocked): all five blocked runs
    superseded, no ready run superseded;
  - `Giyz18b5` part 0: the stopped run is `stopped` and superseded;
  - `X4NtOFTy` part 0: the crash is `failed` and superseded.
- R5. A part whose newest run is `failed`: that run is not superseded and its tone is `blocked`.

Run list (`index.test.tsx`):
- R6. No run in the list renders a dot with the `failed` tone. A superseded row has `data-superseded="true"`, the
  hint as `title`, and stays clickable. Clicking it opens that run.
- R7. The existing "lists runs and shows the newest one first" test passes unchanged (its `failed` run is now a
  muted yellow row).
- R8. After a job update with status `failed` or `cancelled`, the toolbar shows no `rc3_script_job_failed` text.
  The same holds on reopening with such a latest job.

Run page (`RunDetail.test.tsx`, `RunDetail.workspace.test.tsx`):
- R9. A `failed` run (`stage: "rc3_adaptation_script"`, message `"schema broke"`), in both layouts: the pill reads
  "Didn't finish" in the `blocked` tone. The panel shows `rc3_failed_title`, `rc3_failed_body` and "Write the
  script again". `"schema broke"` and the stage are inside a closed `<details>`. No element uses `status-failed`
  colours. The existing test at `RunDetail.test.tsx:348` is updated to find the message inside "Details".
- R10. A stopped run, in both layouts: the pill reads "Stopped" in the `neutral` tone. The panel shows
  `rc3_stopped_title`, `rc3_stopped_body` and "Write the script again". There is no "Details" and the text
  "cancelled" is not shown anywhere.
- R11. "Write the script again" calls `onRunAgain` once per press, and is disabled exactly when
  `runAgainDisabled`. Without `onRunAgain` the panel shows no button but everything else.
- R12. `ready`, `running` and `blocked` runs look the same as before, except where a test asserts the shared
  `STATUS_TONES` map by name. #1093's panel tests pass unchanged.

General:
- R13. Every new or changed key has non-empty KO and EN. `npm run i18n:check`, `i18n:generate -- --check` and
  `npm run lint` pass, with no Korean literals in components.
- R14. `features/studio/Workspace.tsx` is unchanged.

## 6. Out of scope

As in the intent. Also:
- **Stop during prompt 02 has no effect** (fact 2): the run finishes `ready` and is billed. Stop during 01 still pays
  for 01. Making Stop act at once, or saying so on the button, is a separate issue (to be filed with this spec's PR).
- A real `cancelled` run status on the backend (intent decision 1).
- The colour of storyboard, video, direction and sheets states.
- The `outdated` and "unknown source" badges.

## 7. Measurement

On sandbox, after deploy, with no Firestore edits, open the Script step on:
- `Ti6STiVF` part 0: five muted rows, three green, nothing red;
- `Giyz18b5` part 0 and `NSuTYl1g` part 1: the stopped run is muted. Opened, it shows "Stopped", grey, and the
  stopped panel;
- `X4NtOFTy` part 0: the crash is muted. Opened, it shows "Didn't finish", yellow, the failed panel, and
  `IndexError` only under "Details".
