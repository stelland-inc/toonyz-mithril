# Spec: Let the PD read and edit an RC3 clip's prompt in the page

- **Issue:** #998 (child 4 of epic #994; children 1-3 are #995, #996, #997)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-03

Sandbox only, behind the RC3 kill-switch (`isRc3Enabled`). Additive: plans that are never
edited behave as today. Reuses the #995 / #996 / #997 mechanics (checked synchronous route,
optimistic lock, frozen model copy, append-only log), this time on the video plan doc.

---

## 1. Summary

On the video step, each shot row shows the prompt 06 wrote for it, before any clip is sent.
The PD can edit it. The page sends the change to a new synchronous backend route. The route:

1. applies the change to a copy of `generation`;
2. runs 06's reply check (`check_generation_response`) against the plan;
3. refuses the change if the check fails;
4. otherwise writes the new `generation`, bumps the plan's prompt revision, and adds an edit
   record.

The clip-current rule gains one condition: the clip was sent with the shot's current prompt.
So a done clip made from the old prompt shows stale until the PD redoes it, and other shots'
clips stay current. Nothing is downstream of video, so nothing else goes stale.

What the code showed:

1. **The prompt lives on the plan, and it's read when the clip starts.** The 06 reply is stored
   as `generation.jobs[]` (`job_id`, `shot_ids`, `provider_prompt`) on the plan doc. The
   video-request handler writes it (`rc3_video_request_generation.py:198`). The clip handler
   reads it when the job starts (`rc3_clip_generation.py:205-233`) and sends it as written
   (`clip_request`, `app/core/rc3_video.py:220`).
2. **The clip records what it sent.** The handler spreads `clip_request`'s output into the clip
   doc at `submitting` (`rc3_clip_generation.py:257-270`), so every clip since #983 has
   `providerPrompt`. This is the same "record what it was drawn from" field #997 used for frames
   (`frame.prompt`).
3. **The clip-current rule ignores the prompt.** `isRc3ClipCurrent` (`rc3Runs.ts:640`) and
   `clip_is_current` (`rc3_video.py:251`) compare the frame approval, `frameImageKey` and
   `storyboardDigest`. On the page they decide the stale label (`VideoSection.tsx:122`) and
   play-all (`:337`). In Python, `clip_is_current` has no caller outside its tests
   (`test_rc3_video_core.py:214`, `:302`); it's a mirror only.
4. **The page doesn't show the prompt until a clip exists.** `ShotRow` shows only
   `clip.providerPrompt` (`VideoSection.tsx:216`). `plan.generation` is read (`:359`) but only
   to show the Generate bar.
5. **The check is Python only and cheap.** `check_generation_response(response, plan)`
   (`contracts.py:186`): schema (`provider_prompt` `minLength: 1`, no extra keys), `ready`, and
   the job and shot IDs must match the plan in order. A prompt edit can only trip the
   `minLength` rule. No prompt length cap exists anywhere in the code (`providers/seedance.py`).
6. **The plan has no digest of its own.** It pins `storyboardDigest` and `directionDigest`
   (`firestore.py:2415`), but nothing hashes `generation`. The lock needs a new field (D4).
7. **"In flight" includes `queued`.** A chain queues later shots up front, and each one reads
   the prompt only when its turn starts (`firestore.py:2504-2523`). A Stop or the cost cap fails
   the queued shots (`rc3_clip_generation.py` docstring), so a `queued` clip means the chain is
   still running.
8. **Pieces from #997 to reuse:** `Rc3StoryboardEditError` / `apply_frame_edit` /
   `reset_frame` / `reset_storyboard` (`app/core/rc3_storyboard.py`),
   `Rc3RunService.apply_storyboard_edit` (`firestore.py:5387`), the
   `/rc3-storyboard-jobs/edit` route (`rc3_storyboard_jobs.py:108`), `useRc3StoryboardEdit`,
   `StoryboardFrameEditor`.

---

## 2. Decisions

The intent's decisions (#994 and this child) and the shared rules from #995 / #996 / #997 carry
over: a failing edit is rejected (422, nothing written); one shot per save; an optimistic lock
(409 `plan_changed`); the same access rule as approve (`requireRc3Session()`); whitespace-only
text is refused (422 `empty_text`). The decisions below are new.

| # | Decision | Why |
|---|---|---|
| D1 | **Only a ready, current plan can be edited.** The route refuses with 409 `plan_not_editable` unless `status == "ready"` and both `plan` and `generation` are set. A plan whose `storyboardDigest` isn't the storyboard's gets 409 `storyboard_changed`. A plan whose storyboard is stale gets the existing `direction_changed` / `script_changed` (`_refuse_stale_direction`, `_refuse_stale_storyboard`). | Intent decision: `review` plans need a rerun. A stale plan can't send clips anyway (`firestore.py:2470-2477`). |
| D2 | **A save names one shot and its prompt.** The request holds `shot_id` and `prompt`. The route finds the plan job whose `shot_ids[0] == shot_id`, and the `generation` job with that job's `job_id`. Reset sends `reset: "shot"` with a shot ID, or `reset: "all"`. There is no `fields` map, because the job has only one editable field. | Intent: job IDs, shot IDs, durations and references stay locked. They aren't in the request, so they can't be changed. |
| D3 | **New clip-current rule.** A clip counts as current when today's three conditions hold **and** `clip.providerPrompt == currentPrompt(plan, clip.shotId)`, where `currentPrompt` is the `provider_prompt` of the `generation` job for that shot. The same rule applies in TS and Python. Both gain a `plan` argument. | Intent decision: a clip made from an older prompt is stale. Another shot's edit doesn't change this shot's prompt, so its clip stays current. On unedited plans the recorded prompt always equals the plan's, so old clips keep counting. Editing back to the exact original prompt makes the clip current again, which is right: same clip, same prompt. |
| D4 | **Lock on a revision counter.** The plan gets `promptRevision: number`, read as `0` when missing. Every accepted edit or reset adds 1, inside the transaction. The request sends `base_revision`. A mismatch gets 409 `plan_changed`. | The plan has no digest (finding 6), and the page can't recompute the backend's canonical `contracts.digest` without a TS port. A counter works on old docs with no migration. |
| D5 | **The model copy is `modelGeneration`.** On the first accepted edit, the current `generation` is copied to `modelGeneration` and never written again. Reset restores from it. | Mirrors `modelScript` / `modelDirection` / `modelStoryboard`. |
| D6 | **No edit while the plan has a clip in flight.** If any clip of the plan is `queued`, `submitting` or `generating`, the route returns 409 `plan_busy`. | Intent decision, plus finding 7: a queued shot will read the prompt later, so an edit mid-chain would split the chain between old and new prompts. |
| D7 | **The clip handler gets no new fail-closed guard.** A clip whose prompt was edited after it started isn't discarded. It lands with the prompt it actually sent recorded, and D3 shows it as stale. | The clip is honest: it records what went to Seedance. Throwing away a paid clip would waste money with no gain in correctness. D6 already blocks the normal path; this covers only the race (§7). |
| D8 | **Generate and Redo are unchanged.** Generate still starts from the first shot that isn't `done`, and the chain queues only shots with no clip or a failed one (`firestore.py:2522`). A done clip that went stale is redone with Redo. | Intent: a redo stays an explicit PD action. It also means Generate never resends a stale shot without being asked, so no surprise cost. |
| D9 | **Edited plans are tagged.** `edited: true` on the first accepted edit, which is the "RC3 + PD edits" marker for the #979 A/B (#994 decision). | Same as the other children. |

---

## 3. Data

`projects/{p}/rc3Runs/{r}/directions/{d}/storyboards/{s}/videoPlans/{planId}` gets new optional
fields. Old plans don't have them and load as today.

| Field | Type | Written |
|---|---|---|
| `generation` | as today | replaced by every accepted edit |
| `promptRevision` | number | +1 on every accepted edit (D4); missing means 0 |
| `modelGeneration` | 06 payload, same shape | once, on the first accepted edit (D5) |
| `edited` | `true` | on the first accepted edit |
| `edits` | `Rc3PromptEdit[]` | appended on every accepted edit (`ArrayUnion`) |

```ts
interface Rc3PromptEdit {
  kind: 'edit' | 'reset_shot' | 'reset_all';
  shotId: string;            // reset_all writes one record per shot it changed
  jobId: string;
  before: string;
  after: string;
  reason: string | null;
  baseRevision: number;
  newRevision: number;
  by: { id: string; name: string };
  at: Timestamp;
}
```

There is one record per changed shot. A save that changes nothing gets 422 `nothing_to_change`.

Clip docs don't change shape; `providerPrompt` is already there (finding 2). Clips with no
`providerPrompt` (none expected; every clip since #983 sets it at `submitting`) fail closed as
not current.

**Size.** A plan doc holds the plan, the brief, prompts and call metadata. `modelGeneration`
roughly doubles the prompt text, which is a few KB per shot, far below 1 MiB. `edits` uses the
same 500 cap as #996 / #997 (409 `edit_limit`). No measurement step is needed.

---

## 4. Backend

**Route** (in `app/api/routes/rc3_video_request_jobs.py`, beside submit / status / cancel):
`POST /api/v1/rc3-video-request-jobs/edit`

```
request:  { project_id, run_id, direction_id, storyboard_id, plan_id, base_revision,
            shot_id?, prompt?, reason?, reset?: "shot" | "all", editor: { id, name } }
200:      { prompt_revision, edits_appended }
404:      plan_not_found | shot_not_found
409:      plan_changed | plan_not_editable | storyboard_changed | direction_changed
          | script_changed | plan_busy | edit_limit
422:      { code: "check_failed", errors: [...] } | empty_text | nothing_to_change
          | no_model_generation
```

**Pure core** (`app/core/rc3_video.py`, no I/O):
- `Rc3PromptEditError(code)`.
- `apply_prompt_edit(generation, plan, shot_id, prompt) -> (new_generation, records)`: copies
  `generation`, enforces D2 and `empty_text`, and returns one record.
- `reset_prompt(generation, model_generation, plan, shot_id)` and
  `reset_prompts(generation, model_generation)`.
- `current_prompt(plan_doc, shot_id) -> str | None`.
- `clip_is_current(clip, frame, storyboard_doc, plan_doc)` per D3.

**Service** (`Rc3RunService.apply_prompt_edit(...)`): the same transaction shape as
`apply_storyboard_edit`. It re-reads the plan and checks D1 and the D4 lock. It sets
`modelGeneration` only if missing, writes `generation`, `promptRevision` and `edited`, and
appends to `edits`. It never touches clip docs.

**Route flow:**
1. Read the run, direction, storyboard and plan. Refuse on D1 and the lock.
2. List the plan's clips. Refuse with D6 if any is in flight.
3. Apply the change in core.
4. `contracts.check_generation_response(contracts.wrap(new_generation), plan_doc["plan"])`.
   Refuse with `check_failed`.
5. Write through the service transaction.

No Taskiq job, credits, model or Seedance call, and no S3.

**Handlers:** unchanged (D7). The clip handler already reads the prompt from the plan at start.

---

## 5. Frontend

- **Proxy:** `src/app/api/rc3-video-request/orchestrator/edit/route.ts`, the same shape as the
  #997 storyboard edit proxy.
- **Types and helpers** (`types.ts`, `rc3Runs.ts`):
  - `Rc3VideoPlan` gains `promptRevision?`, `modelGeneration?`, `edited?` and `edits?`. The
    converter defaults them (`promptRevision` to 0).
  - `rc3CurrentPrompt(plan, shotId)`. `isRc3ClipCurrent(clip, frame, storyboard, plan)` per D3.
    Update every caller (`VideoSection.tsx:122`, `:337`).
- **Hook:** `useRc3PromptEdit`, next to `useRc3StoryboardEdit`: save, reset, error codes, and a
  reload on 409.
- **Prompt editor** (`ClipPromptEditor`, inside `ShotRow`):
  - Every row shows the plan's prompt for the shot (`rc3CurrentPrompt`), even before a clip
    exists. Today's `clip.providerPrompt` block becomes "Sent with", shown only when it differs
    from the current prompt.
  - The Edit toggle is shown only when D1 holds on the page and no clip is in flight. It opens a
    textarea, an optional reason, and Save / Cancel. Length, references and shot ID stay
    read-only.
  - A 422 shows its codes on the row. A 409 reloads and shows a notice.
  - A shot whose prompt differs from `modelGeneration` shows an "edited" badge, an "original"
    disclosure and "Reset prompt". "Reset all prompts" sits below the shot list, behind a
    confirm step.
  - The edit log appears below the shots, newest first.
- **Clip state:** a done clip that fails only the prompt condition shows "Made from an older
  prompt — redo". Redo stays available, and play-all skips the clip (D3).
- **Copy:** new `rc3_video_prompt_*` keys go in `public/translations.csv` (ko + en), then run
  `npm run i18n:generate`. Use typed `t()` only.

---

## 6. Tests

**Backend (pytest):**
- Core:
  - an edit changes only that shot's `provider_prompt`, and job IDs and order stay as they were;
  - whitespace gets `empty_text`, an unknown shot gets `shot_not_found`, and an unchanged prompt
    gets `nothing_to_change`;
  - `reset_prompt` and `reset_prompts` restore `modelGeneration`, and a reset without it gets
    `no_model_generation`;
  - `clip_is_current`: an unedited plan keeps old clips current; editing shot A makes A's clip
    stale and keeps B's; editing A back to its original makes A current again; a clip with no
    `providerPrompt` is not current; today's frame and storyboard cases still hold.
- Route:
  - an accepted edit writes `generation`, `promptRevision + 1`, `edited` and the record, and
    leaves clip docs untouched. `modelGeneration` is set once;
  - returns 409 on a stale `base_revision`, a `review` / `blocked` / `failed` / `running` plan,
    a plan pinned to an old storyboard digest, a stale storyboard, and a plan with a `queued`,
    `submitting` or `generating` clip;
  - returns 422 `check_failed` when `check_generation_response` fails (forced through a
    malformed generation fixture).
- Clip creator: after an edit, a Redo builds `clip_request` with the edited prompt (fake
  Firestore through the handler's read path).
- Regression: existing RC3 tests pass unchanged on unedited plans. Update the
  `clip_is_current` tests to the new signature.

**Frontend (Vitest):**
- `rc3CurrentPrompt` and `isRc3ClipCurrent` per the backend cases above, plus converter
  defaults.
- Editor: a save sends `baseRevision`, `shotId` and `prompt`; 422 codes show on the row; a 409
  reloads; the edited badge, the original disclosure and both resets work; the editor is hidden
  on a non-ready, stale or busy plan.
- `ShotRow`: shows the prompt before any clip exists; "Sent with" shows only when it differs;
  shows the "older prompt" label; play-all skips stale clips.
- Proxy: returns 404 with the kill-switch off and 401 with no session, and forwards the body and
  the editor.

**Gates:** `npx tsc --noEmit`, `npm run lint` (check the exit code), `npm run test`,
`npm run i18n:generate -- --check`, backend `pytest`.

**Sandbox check:** the intent's Measurement steps 1-6 on one `ready` plan with at least two
shots. Step 3 / 4 sends a Seedance clip, which is a paid call, so confirm before running it.

---

## 7. Risks

| Risk | Mitigation |
|---|---|
| A race: the PD edits just as a clip job starts (edit reads no in-flight clip, then the creator queues one) | D7: the job sends whatever prompt it reads and records it, so the clip is either current or shown stale, never wrongly current. At worst one clip is wasted. |
| The clip-current rule change makes a clip that counted before stop counting | It only adds a condition that every unedited plan meets (finding 2). It's tested on old-shape clips and plans. |
| TS and Python rules drift | Both sides compare the same stored strings, with no builder to port. Shared test cases cover both suites. |
| The PD writes a prompt that Seedance rejects (too long, moderation) | No length cap is known in the code (finding 5), so none is invented. Seedance's error fails the clip, which shows the provider error as today. Revisit if it happens. |
| An edit makes a liked clip stale | That is intended (intent decision). The label says why, and Reset prompt brings the clip back as current. |

---

## 8. Out of scope

As in the intent: durations, references, the job list, the cost cap; accepting a `review` plan;
storyboard or frame edits (#997); the 06 template; auto-redo; prod.
