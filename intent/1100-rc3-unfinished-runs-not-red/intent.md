# Intent: Unfinished RC3 script runs stay red or yellow in the run list after a retry works

- **Author:** Rafi Isakh
- **Issue:** #1100 (follow-up to #1093)
- **Type:** bug (UX)
- **Status:** draft
- **Date:** 2026-12-09

## Problem

On the RC3 Script step (stage 40, `rc3-script`), the PD can't retry a run. Every "Write script" (toolbar) and
"Write the script again" (#1093's panel, #1091's cards) calls `handleRun` (`Rc3Script/index.tsx:322`), which
submits a new job and adds a new run to the list. Runs are never removed.

So the history of a part keeps every attempt. An attempt that didn't finish keeps its colour for good:

| Run status | List dot / pill | Text | Source |
|---|---|---|---|
| `ready` | green | "Ready" | |
| `blocked` | yellow (`status-draft`) | "No script written" (#1093) | model refused |
| `failed` | **red** (`status-failed`) | "실패 / Failed" | provider error after retries, schema mismatch, worker crash, **or the PD pressed Stop** |

(`RUN_TONE`, `index.tsx:54`; `STATUS_TONES` / `STATUS_KEYS`, `RunDetail.tsx:44-56`; tones in
`features/studio/Workspace.tsx:119-122`.)

What the PD sees:
1. **The red stays after the problem is gone.** A retry that worked shows as a green dot, but the red or yellow dot
   from the attempt before it stays in the same list. The part looks broken when it isn't.
2. **Stop shows as a failure.** When the PD presses "Stop" (`rc3_script_cancel`), the handler saves the run as
   `failed` with `error.message: "cancelled"` (`rc3_script_generation.py:384-389`). The page then shows a red
   "Failed" pill and a red box reading "cancelled", even though the PD chose to stop it.
3. **Red puts the blame in the wrong place.** A real `failed` run is caused by our side or the provider's. The PD
   didn't do anything wrong and has nothing to fix, but red says they have a problem.
4. **The red box shows the raw error.** `run.error.message` appears verbatim (`RunDetail.tsx:433-437`, `:596-600`),
   e.g. `IndexError: list index out of range …`, with no plain sentence and no action. #1093 gave `blocked` runs a
   panel and "Write the script again"; `failed` runs still have neither.
5. **A reload can open on red.** With no run selected the page opens `partRuns[0]`, the newest run
   (`index.tsx:287`), even when an older green run exists for that part. (Not seen in sandbox data yet: no part's
   newest run is unfinished today.)

## Evidence (sandbox, read-only scan of all 130 `rc3Runs`, 2026-12-09)

| Status | Runs |
|---|---|
| ready | 121 |
| blocked | 6 |
| failed | 3 |

- Every one of the 9 unfinished runs was followed by a `ready` run of the same project and part. None of them is
  still unresolved. Their colours are leftover noise in the list.
- 2 of the 3 `failed` runs are **the PD pressing Stop** (`error.message: "cancelled"`):
  `Giyz18b5` part 0 (12-03, `5b6782a9`, ready at the same minute) and `NSuTYl1g` part 1 (11-19, `44738cc7`, ready one
  minute later).
- The third is a worker crash (`X4NtOFTy` part 0, 11-06, `7d42dfe9`, `IndexError`, marked failed by hand). It was
  fixed in the handler since then: crashes now end the run as `failed` / `internal_error`
  (`rc3_script_generation.py:76-84`).
- No `failed` run comes from a provider error or a schema mismatch. Temporary provider errors are already
  retried inside the call (`providers/llm/gemini.py:254`, the Anthropic SDK, `openai.py:129`). So the backend
  retry floated in the conversation before this doc would have saved no run here; the problem is the page.
- Worst list: `Ti6STiVF` part 0 (12-04) reads blocked, blocked, ready, ready, blocked, blocked, blocked, ready.
  That's five yellow dots among three green ones, all from one session.

## Proposed outcome

The run list and the run page show what the PD should care about now. An attempt that didn't finish doesn't look
like a problem once a later attempt worked, and a Stop doesn't look like a failure. No script run is shown in red.

| Run | Dot / pill |
|---|---|
| `ready` | green, as today |
| `failed` or `blocked`, newest in its part | yellow, with a panel and "Write the script again" |
| stopped by the PD | grey "Stopped" |
| any unfinished run with a newer `ready` run in its part | grey outline, muted text |

- **Stopped is not failed.** A run the PD stopped shows a grey "Stopped" dot and pill, no red box, and
  "Write the script again" (decision 1).
- **Failed looks like blocked.** For the PD both mean "no script came out, write it again", so a `failed` run is
  yellow, like `blocked` (decision 3). It gets the same kind of panel #1093 gave `blocked` runs: one plain sentence
  ("This run stopped because of an error on our side. Nothing in your project changed."), "Write the script
  again", and the raw error behind a "Details" toggle for support. The panel text, not the colour, tells the two
  apart.
- **History stays quiet.** Within a part, an unfinished run (`failed`, `blocked`, stopped) with a newer `ready` run
  is muted: same row, same place in the list, grey outline dot and muted text. It can still be opened
  (decision 2).
- **The newest run keeps its colour.** When a part's newest run is unfinished, it is the current state and keeps
  full strength: yellow, or grey when stopped (decision 4).
- **Opening the page is unchanged.** With no run selected, it still opens the part's newest run
  (`index.tsx:287`). If that run is `ready`, a script opens. If it is unfinished, it is the current state and opens
  in yellow or grey, never red (decision 4).

Outcomes:
- No script run is shown in red, and no run the PD stopped reads "Failed".
- In a part whose newest run is `ready`, every older unfinished run is muted.
- Every `failed` run offers at least one action that works, and shows no raw exception text outside "Details".
- Measurable: on sandbox, with no Firestore edits:
  - `Giyz18b5` part 0 and `NSuTYl1g` part 1 show their stopped runs as grey and muted;
  - `Ti6STiVF` part 0 shows its five blocked runs muted, in their original order;
  - `X4NtOFTy` part 0's crash is muted in the list, and when opened shows the plain sentence and the action, with
    the `IndexError` only under "Details".

## Affected users and systems

- Users: PD.
- Pipelines and project types: RC3 only, behind `RC3_ENABLED` / `NEXT_PUBLIC_RC3_ENABLED`.
- Stages: Script (40), workspace and stacked layouts.
- Frontend: `Rc3Script/index.tsx` (run list tone, muting),
  `Rc3Script/components/RunDetail.tsx` (pill, failed panel), probably a sibling of `BlockedRunPanel`, and
  `public/translations.csv`.
- Backend: none. "Stopped" is read from the existing doc (`status: "failed"`, `error.message: "cancelled"`),
  decision 1.
- Data: none. Old runs load and show the new treatment.
- Prompts: none.

## Constraints

- No run is deleted or hidden for good. Every attempt stays reachable: the run docs record cost and calls.
- "Write the script again" uses `handleRun` / `canRun` as #1091 and #1093 do: same paid run, same disabled state.
- `StatusTone` is shared (`features/studio/Workspace.tsx`). If a tone is added or changed, it must not change other
  stages' colours.
- New text goes through `t()` and `public/translations.csv`, with KO and EN, and no Korean literals in components.
- #1093's blocked panel and #1091's cards keep their behaviour. Only the colour and the muting around them change.

## Out of scope

- Retrying inside the job (schema mismatch, cut-short replies). The sandbox shows no such failures. Revisit if
  production data shows them.
- Retrying from the step that stopped (reuse 01's `storyPack` when 02 fails). That's a cost saving, not this
  problem.
- Deleting or archiving runs from the list.
- Other RC3 sections with their own red states (storyboard frames, clips, music).

## Decisions

Settled with the PD on 2026-12-09; the spec builds on these.

1. **"Stopped" is read on the frontend.** A helper `isStoppedRun(run)` returns true for `status: "failed"` with
   `error.message === "cancelled"`; a test pins the string. The handler writes it in one place
   (`rc3_script_generation.py:386`), and both stopped sandbox runs carry it, so old runs show right with no data
   change. A real `cancelled` run status would touch `Rc3RunStatus` on both sides and the tests, and old runs would
   still need this reading. Add one later if other stages need "stopped"; the helper stays as the fallback.
   The spec should check one gap: the handler checks for a cancel only between prompt 01 and prompt 02 (`:381`). A
   Stop pressed during 02 may still end `ready`. That's not a colour problem, but the spec should say so plainly.
2. **Mute, don't fold.** An older unfinished run keeps its row and place, with a grey outline dot and muted text.
   The PD remembers the order things happened ("the second try worked"), and folding hides it. Folding also needs a
   toggle, an open/closed state and a count string. Lists are short (at most 14 runs per part on sandbox).
3. **`failed` is yellow, like `blocked`.** For the PD both mean the same thing and lead to the same action. Grey is
   left for what the PD chose (Stop) and for older runs a later run replaced. Red is kept for what the PD must fix,
   such as check errors before approval.
4. **The newest run keeps full colour.** If a part's newest run is unfinished, it is the current state: yellow,
   or grey when stopped. The page keeps opening the newest run, so an older script never hides an attempt that
   hasn't finished. Problem 5 is fixed by the colour, not by changing which run opens.
