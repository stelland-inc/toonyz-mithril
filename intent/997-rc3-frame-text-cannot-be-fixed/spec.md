# Spec: Let the PD edit an RC3 frame's text in the page

- **Issue:** #997 (child 3 of epic #994; children 1-2 are #995, #996)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-03

Sandbox only, behind the RC3 kill-switch (`isRc3Enabled`). Additive: storyboards that are never
edited behave as today. Reuses the #995 / #996 mechanics (checked synchronous route, optimistic
lock, frozen model copy, append-only log) on the storyboard doc.

---

## 1. Summary

On the storyboard step, the PD edits one frame's `start_state` and/or `visual_instruction`. The
page sends the change to a new synchronous backend route. The route:

1. applies the change to a copy of `storyboard`;
2. runs the schema check and `check_frames` against the storyboard's direction;
3. refuses the change if either fails;
4. otherwise writes the new storyboard, `storyboardDigest`, and an edit record.

Frame approval changes from "pinned to the whole storyboard digest" to "pinned to the image, and
the image was drawn from the frame's current text". So only the edited shot loses its approval,
and it can't be approved again until it is redrawn. The video plan and clips pin the storyboard
digest, so they go stale on any edit.

What the code showed:

1. **Frame approval pins the whole storyboard.** `isRc3FrameApproved` (`rc3Runs.ts:366`) and
   its Python mirror `frame_approved` (`app/core/rc3_video.py:171`) need
   `approval.storyboardDigest == storyboard.storyboardDigest` and
   `approval.imageKey == frame.imageKey`. Recomputing the digest after a one-frame edit would
   clear every frame. Callers: `StoryboardSection.tsx:129`, `isRc3StoryboardApproved`
   (`rc3Runs.ts:378`), the clip-current rule (`rc3Runs.ts:612`), and in Python
   `storyboard_approved` and `clip_is_current` (`rc3_video.py:185`, `:228`).
2. **The frame doc already records what its image was drawn from.** The frame handler writes
   `prompt` (`handlers/rc3_frame_generation.py:94`) from `frame_request`, which is exactly
   `f"{start_state}\n\n{visual_instruction}"` (`app/core/rc3_storyboard.py:111`). It is written
   at drawing start, read from the storyboard at job start (`:69`), and every frame since #982
   has it. Style prompt, aspect and references don't change in this child (§8).
3. **The check is Python only and cheap.** `check_frames(storyboard, direction, limit)`
   (`rc3_storyboard.py:85`) needs the direction (on the direction doc) and the reference limit
   (`storyboard.providerProfile.reference_limit`, stored by the creator, `firestore.py:2246`).
   None of its codes can be tripped by a text edit (coverage/order, `asset_ids` and limit are
   locked); the schema's `minLength: 1` is the only text rule.
4. **Plan and clips pin the storyboard digest.** The plan pins `storyboardDigest`
   (`firestore.py:2402`); the clip creator refuses a plan whose digest isn't the storyboard's
   (`firestore.py:2459`); `clip_is_current` compares it (`rc3_video.py:234`). 06 reads the whole
   storyboard (`rc3_video.py:163`).
5. **In-flight 06 and clip jobs don't re-check the storyboard.** The video-request and clip
   handlers check `storyboard_approved` at start (`rc3_video_request_generation.py:86`,
   `rc3_clip_generation.py:190`) and re-check only the script and direction digests before the
   final write (`:164`, `:299`).
6. **#996 pieces to reuse:** `Rc3DirectionEditError` / `apply_shot_edit` / `reset_shot` /
   `reset_all` (`rc3_direction.py:204-351`), `Rc3RunService.apply_direction_edit`
   (`firestore.py:5178`), the `/rc3-direction-jobs/edit` route and its busy check
   (`rc3_direction_jobs.py:107`, `:132`), `useRc3DirectionEdit`, `DirectionShotEditor`.

---

## 2. Decisions

Intent decisions (#994 and this child) and #995 / #996's shared rules carry over: reject a
failing edit (422, nothing written); one frame per save; optimistic lock on the digest (409
`storyboard_changed`); the backend never writes `approval`; same access rule as approve
(`requireRc3Session()`); whitespace-only text refused (422 `empty_text`). These are new.

| # | Decision | Why |
|---|---|---|
| D1 | **Editable only when ready, clean and current.** The route refuses with 409 `storyboard_not_editable` unless `status == "ready"`, `storyboard` is set and `checkErrors == []`. A storyboard whose direction is stale against the script refuses with 409 `script_changed`; one whose `directionDigest` isn't the direction's refuses with 409 `direction_changed` (`storyboard_is_current`, #996 D7). | Same as #996 D1. A stale storyboard is checked against a direction it wasn't made from; that's a rerun. |
| D2 | **A save names one shot and one or both text fields.** `fields` may hold `start_state` and `visual_instruction`. `shot_id`, `asset_ids` or any other key gets 422 `unknown_field`. Reset sends `reset: "shot"` with a shot ID, or `reset: "all"`. | Intent: text only. Matches the frame card the PD sees. |
| D3 | **New frame approval rule.** A frame counts as approved when `status == "done"`, `approval.imageKey == imageKey`, and `frame.prompt == framePrompt(current storyboard frame)` where `framePrompt = start_state + "\n\n" + visual_instruction`. `approval.storyboardDigest` is still written, for the record, but no longer compared. Same rule in TS and Python, with a parity test on the prompt builder. | Pins the approval to what the PD saw: that image, drawn from that text. Another frame's edit changes neither, so its approval stays (intent decision). An edit makes `prompt` differ, so the old image can't be approved (intent decision). Old approvals keep counting: on an unedited storyboard the prompt always matches. Editing back to the exact original text restores the approval, which is correct: same image, same text. |
| D4 | **"Drawn from older text" is the same comparison.** `isRc3FrameImageCurrent(frame, storyboard)`: `status == "done"` and `prompt` matches. The page shows the badge and hides Approve when it is false on a done frame; Redraw stays. | One rule for the badge and the approval. |
| D5 | **Model copy is `modelStoryboard`.** On the first accepted edit, the current `storyboard` is copied to `modelStoryboard`, never written again. Reset restores from it. | Mirrors `modelScript` / `modelDirection`. |
| D6 | **Editing a drawing frame is allowed.** No refusal while a frame job is queued or drawing. | The job read the old text at start and records it as `prompt`, so the finished image shows as drawn from older text (D4). Nothing breaks; the PD redraws. Refusing would block a typo fix behind a 30s image call. |
| D7 | **Editing is refused while a video plan on this storyboard is running.** 409 `storyboard_busy`. | Same as #996 D10: one 06 call, which D8 would waste. |
| D8 | **In-flight 06 and clip jobs fail closed.** The video-request and clip handlers re-check the storyboard digest they pinned (plan's `storyboardDigest`) just before their final write, next to the existing script/direction checks. On a mismatch they fail with `storyboard_changed` and write no output. | Same as #995 D7 / #996 D9. Without it a plan built on the old storyboard would land `ready` (the page would still show it stale, but fail closed is the rule). |
| D9 | **Plan and clip staleness stay as today.** No change to the plan's or clip's digest pin: any frame edit makes every plan and clip on the storyboard stale. | 06 reads every frame (finding 4), so the plan is the old storyboard's plan. Accepted cost; video is per-run, after all frames are approved. |
| D10 | **Frame creator unchanged.** It already requires ready + clean + current (`firestore.py:2266`), and the handler draws from whatever text is current at job start. | Redraw from edited text is exactly "draw from the current storyboard". |

---

## 3. Data

`projects/{p}/rc3Runs/{r}/directions/{d}/storyboards/{s}` gets new optional fields. Old
storyboards don't have them and load as today.

| Field | Type | Written |
|---|---|---|
| `storyboard` | as today | replaced by every accepted edit |
| `storyboardDigest` | string | recomputed by every accepted edit |
| `checkErrors` | `string[]` | `[]` (D1 guarantees it was already `[]`) |
| `modelStoryboard` | 05 payload, same shape | once, on the first accepted edit (D5) |
| `edited` | `true` | on the first accepted edit |
| `edits` | `Rc3StoryboardEdit[]` | appended on every accepted edit (`ArrayUnion`) |

```ts
type Rc3FrameTextField = 'start_state' | 'visual_instruction';

interface Rc3StoryboardEdit {
  kind: 'edit' | 'reset_shot' | 'reset_all';
  shotId: string | null;              // null for reset_all
  field: Rc3FrameTextField | null;    // null for resets
  before: string | null;
  after: string | null;
  reason: string | null;
  baseDigest: string;
  newDigest: string;
  by: { id: string; name: string };
  at: Timestamp;
}
```

One record per changed field; an unchanged save gets 422 `nothing_to_change`.

Frame docs, plan docs and clip docs don't change shape. Frame `approval` keeps its fields (D3).

**Size.** A storyboard doc holds only frame text, issues, calls and settings; with
`modelStoryboard` it roughly doubles and stays far below 1 MiB. Same `edits` cap (500) as #996,
409 `edit_limit`. No measurement step needed.

---

## 4. Backend

**Route** (in `app/api/routes/rc3_storyboard_jobs.py`): `POST /api/v1/rc3-storyboard-jobs/edit`

```
request:  { project_id, run_id, direction_id, storyboard_id, base_digest,
            shot_id?, fields?: { start_state?, visual_instruction? },
            reason?, reset?: "shot" | "all", editor: { id, name } }
200:      { storyboard_digest, edits_appended }
404:      storyboard_not_found | shot_not_found
409:      storyboard_changed | storyboard_not_editable | script_changed
          | direction_changed | storyboard_busy | edit_limit
422:      { code: "check_failed", errors: [...] } | empty_text | unknown_field
          | nothing_to_change | no_model_storyboard
```

`fields` is a plain `dict` and the core raises `unknown_field`, as #996 shipped.

**Pure core** (`app/core/rc3_storyboard.py`, no I/O):
- `Rc3StoryboardEditError(code)`.
- `apply_frame_edit(storyboard, shot_id, fields) -> (new_storyboard, records)`: copies,
  enforces D2 and `empty_text`, returns one record per changed field.
- `reset_frame(storyboard, model_storyboard, shot_id)` and
  `reset_storyboard(storyboard, model_storyboard)`.
- `frame_prompt(frame) -> str`, and `frame_request` uses it (no behavior change).

**Approval rule** (`app/core/rc3_video.py`): `frame_approved(frame, storyboard_doc)` per D3,
looking up the storyboard frame by `frame["shotId"]`; `frame_image_current` per D4.
`storyboard_approved` and `clip_is_current` keep calling it.

**Service** (`Rc3RunService.apply_storyboard_edit(...)`): the same transaction shape as
`apply_direction_edit`. It re-reads the run, direction and storyboard, checks D1 and the lock,
sets `modelStoryboard` only if missing, writes `storyboard` / `storyboardDigest` /
`checkErrors` / `edited`, and appends `edits`. Never touches `approval` or any frame doc.

**Route flow:**
1. Read the run, direction and storyboard. Refuse D1 and the lock.
2. Refuse D7 if any video plan under the storyboard is `running`.
3. Apply the change in core.
4. `validate("storyboard", wrap(new))`, then `check_frames(new, direction.direction,
   providerProfile.reference_limit)`. Refuse with `check_failed`.
5. `storyboard_digest(new)`; write through the service transaction.

No Taskiq job, credits, model or image call; no S3.

**In-flight guard (D8):** `storyboard_changed_since(runs, project_id, run_id, direction_id,
storyboard_id, pinned_digest)` in `rc3_calls.py`, called by the video-request handler (pinned =
`plan.storyboardDigest`) and the clip handler (pinned = `plan.storyboardDigest`). Fails
`storyboard_changed` with `STORYBOARD_CHANGED_MESSAGE`.

---

## 5. Frontend

- **Proxy:** `src/app/api/rc3-storyboard/orchestrator/edit/route.ts`, same shape as the #996
  direction edit proxy.
- **Types and helpers** (`types.ts`, `rc3Runs.ts`):
  - `Rc3Storyboard` gains `modelStoryboard?`, `edited?`, `edits?`; the converter defaults them.
  - `rc3FramePrompt(frame)`; `isRc3FrameImageCurrent(frame, storyboard)` (D4);
    `isRc3FrameApproved` per D3.
- **Hook:** `useRc3StoryboardEdit` beside `useRc3DirectionEdit`: save, reset, error codes,
  409 reload.
- **Frame editor** (`StoryboardFrameEditor`, inside `StoryboardSection`'s frame card):
  - Shown only when D1 holds on the page and no video plan is running.
  - "Edit" toggle per frame: two textareas (`start_state`, `visual_instruction`), optional
    reason, Save / Cancel. `shot_id` and the frame's sheets stay read-only.
  - A 422 shows its codes on the frame; a 409 reloads and notices.
  - A frame whose text differs from `modelStoryboard` shows an "edited" badge, an "original"
    disclosure and "Reset frame". "Reset whole storyboard" at the bottom, with a confirm step.
  - The edit log below the frames, newest first.
- **Frame card state:** when the frame is done but `isRc3FrameImageCurrent` is false, show
  "Drawn from older text — redraw", hide Approve, keep Redraw. When `approval` exists but
  `isRc3FrameApproved` is false, show "Approved an earlier version".
- **Video step:** unchanged code path. `useRc3Upstream` already passes only approved
  storyboards and `VideoSection` already shows a plan whose digest isn't the storyboard's as
  stale; the spec adds tests for an edited storyboard, not new UI.
- **Copy:** new `rc3_storyboard_edit_*` keys in `public/translations.csv` (ko + en), then
  `npm run i18n:generate`. Typed `t()` only.

---

## 6. Tests

**Backend (pytest):**
- Core:
  - each field changes only that field on that frame; both at once;
  - whitespace text gets `empty_text`; `shot_id`, `asset_ids` or another key gets
    `unknown_field`; an unknown shot gets `shot_not_found`; unchanged gets `nothing_to_change`;
  - `reset_frame` / `reset_storyboard` restore `modelStoryboard`; reset without it gets
    `no_model_storyboard`;
  - `frame_prompt` equals the prompt `frame_request` builds (no change to frame requests).
- Approval rule:
  - an unedited storyboard's approved frames stay approved (old docs);
  - editing frame A clears A and keeps B;
  - editing A back to its original text restores A;
  - a done frame whose `prompt` is stale is not approved; after a redraw with a new
    `imageKey` and matching `prompt`, an old approval still doesn't count (imageKey);
  - `storyboard_approved` and `clip_is_current` follow.
- Route:
  - an accepted edit writes `storyboard`, the new digest, `checkErrors: []`, `edited` and the
    records; `approval` and frame docs untouched; `modelStoryboard` set once;
  - 409 on a stale `base_digest`, a `review`/`failed` storyboard, one with `checkErrors`, a
    stale storyboard (`script_changed`, `direction_changed`), and a running plan.
- Guards: the video-request and clip handlers fail `storyboard_changed` when the digest moves
  mid-job (fake Firestore); the clip creator still refuses a plan pinned to the old digest.
- Regression: existing RC3 tests pass unchanged on unedited storyboards.

**Frontend (Vitest):**
- `rc3FramePrompt` matches a fixture shared with the Python test; `isRc3FrameApproved` and
  `isRc3FrameImageCurrent` per the backend cases above; converter defaults.
- Editor: save sends `baseDigest` and only changed fields; 422 codes on the frame; 409 reloads;
  edited badge, original disclosure and resets; hidden on a non-ready, failing, stale or busy
  storyboard.
- Frame card: "drawn from older text" hides Approve and keeps Redraw; "approved an earlier
  version".
- `VideoSection` / `useRc3Upstream`: after an edit, the plan shows stale and the storyboard
  isn't passed until every frame is approved again.
- Proxy: kill-switch off 404, no session 401, body and editor forwarded.

**Gates:** `npx tsc --noEmit`, `npm run lint` (exit code), `npm run test`,
`npm run i18n:generate -- --check`, backend `pytest`.

**Sandbox check:** the intent's Measurement steps 1-7 on one storyboard with every frame
approved and a video plan.

---

## 7. Risks

| Risk | Mitigation |
|---|---|
| Approval rule change lets an approval count that didn't before | It only drops the storyboard-digest compare. Frame docs live under one storyboard, and that digest never moved before this child, so every approval that counted still counts and none newly counts on unedited storyboards. Tested on old-shape docs. |
| TS and Python prompt builders drift, so a frame looks stale on one side only | One shared fixture in both test suites; the builder is one line on each side. |
| An edit wipes a whole video plan the PD paid for | D7 blocks an edit while a plan runs. After that it's D9's accepted cost; the stale label says why. |
| A frame job drawing during the edit | D6: the image lands as "drawn from older text"; one image call lost. |

---

## 8. Out of scope

As in the intent: frame `asset_ids`, adding / removing / reordering frames, editing the image,
`imageSettings` (style prompt, aspect), rebasing a stale storyboard, child 4 (clip prompts),
prod.
