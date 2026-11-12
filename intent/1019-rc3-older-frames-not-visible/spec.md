# Spec: Show an RC3 shot's earlier first frames and let the PD go back to one

- **Issue:** #1019 (RC3 test lane, epic #979; sibling #1020)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-12

Sandbox only, behind the RC3 kill-switch (`isRc3Enabled`). Additive: a frame drawn once, and
every frame doc written before this ships, loads and behaves as today. No new image calls, no
prompt change, no new job type.

---

## 1. Summary

The storyboard step's frame card gets a collapsed "earlier images" list, modelled on the video
step's `DrawList` (`VideoSection.tsx:121`). Each entry shows the image and when it was drawn.
An entry drawn from the shot's current text has a **Use this image** button; others are
view-only with a reason. **Use this image** calls a new synchronous backend route that swaps the
entry with the current image in one Firestore transaction. Nothing else changes: approval, the
clip step and staleness already key on `frame.imageKey` and `frame.prompt`.

The frame handler is changed so each image carries the text it was drawn from
(`imagePrompt`), and history entries keep it and the image's cost.

What the code showed:

1. **History is written, never read.** `rc3_frame_generation.py:168-184` appends
   `{imageKey, imageUrl, drawnAt}` when a new `imageKey` lands. `Rc3Frame.history`
   (`types.ts:3232`) has no reader in `Rc3Script/`.
2. **`frame.prompt` is not the current image's text while a draw runs.** The drawing-start
   write (`rc3_frame_generation.py:96-110`) sets `prompt` to the *new* text; the final write
   (`:178-189`) does not touch it. So at history-append time `previous.prompt` is the new
   draw's text, and after a failed draw `prompt` belongs to an image that was never made while
   `imageKey` is still the old one. `prompt` matches the image only while `status == "done"`.
3. **Approval and "current" already key on the right fields.** `isRc3FrameApproved`
   (`rc3Runs.ts:479`) needs `approval.imageKey == imageKey` and `isRc3FrameImageCurrent`
   (`:466`), which needs `status == "done"` and `prompt == rc3FramePrompt(storyboard frame)`.
   Python mirrors: `frame_image_current` / `frame_approved` (`rc3_video.py:193`, `:205`).
4. **Clips already go stale on a frame change.** Clips pin `frameImageKey`
   (`rc3_clip_generation.py:384`); `isRc3ClipCurrent` (`rc3Runs.ts:907`) and the video step's
   stale label (`VideoSection.tsx:244`) compare it with `frame.imageKey`; Python
   `clip_is_current` (`rc3_video.py:280`) the same.
5. **Draw refusals to reuse.** `create_rc3_frame_job` (`firestore.py:2366`) refuses a stale
   direction, stale sheets, a stale or not-ready storyboard, an unknown shot, and a frame
   that is `drawing`. It does not refuse `queued`.
6. **Synchronous-route precedent.** `/rc3-storyboard-jobs/edit` (`rc3_storyboard_jobs.py:111`)
   with `_EDIT_STATUS` codes and the `rc3-storyboard/orchestrator/edit` proxy (#997).
7. **Cost is already booked.** The frame handler books the image cost on the credits ledger
   the moment the call returns (#1014, handler docstring). History `costUsd` is for display,
   not the ledger.

---

## 2. Decisions

Intent decisions D1–D4 carry over. These are new.

| # | Decision | Why |
|---|---|---|
| S1 | **New field `imagePrompt` on the frame doc: the text the current image was drawn from.** The final write of a draw sets `imagePrompt = request_parts["prompt"]`. | §1.2: `prompt` can't serve both "text being drawn" and "text of this image". A separate field keeps every existing reader of `prompt` unchanged. |
| S2 | **The drawing-start write snapshots the old image's text first.** Before overwriting `prompt`, the handler sets `imagePrompt` if it is missing: `previous.imagePrompt`, else `previous.prompt` when `previous.status == "done"` and `previous.imageKey` is set, else `null`. | A frame drawn before this ships has no `imagePrompt`, but while `done` its `prompt` is exactly its image's text (§1.2). Capturing it on the next redraw means the image in place at ship time becomes restorable, not view-only. A failed or never-done frame gives `null`, which is safe. **Where it runs (sandbox proof, 2026-11-12):** the submit route sets the frame `queued` before the worker reads it, so the handler never sees `done`; the first snapshot therefore also runs in `create_rc3_frame_job`, while the frame is still `done`. The handler keeps its own, for the failed-draw case. |
| S3 | **History entries gain `prompt` and `costUsd`.** On append: `prompt = previous.imagePrompt` (after S2) and `costUsd = previous.costUsd`. Entries written before this ship have neither. | Intent D4. `prompt` is what the restore rule checks. |
| S4 | **Restorable = `entry.prompt == rc3FramePrompt(current storyboard frame)`.** An entry without `prompt`, or from other text, is view-only and says why. Same comparison as `isRc3FrameImageCurrent`. | Intent D1. One rule for "current", "approvable" and "restorable". |
| S5 | **Restore is a swap in one transaction, on a new route `POST /rc3-frame-jobs/restore`.** It sets `imageKey`, `imageUrl`, `drawnAt`, `costUsd`, `prompt` and `imagePrompt` from the entry, sets `status = "done"` and `error = null`, removes the entry from `history`, and appends the outgoing current image as a history entry (S3 shape). `approval`, `references`, `stylePrompt`, `aspectRatio`, `jobId` and `latencyMs` are not touched. | Intent D2. The backend owns these fields (`upsert_frame` refuses `approval`); a transaction keeps a concurrent submit from interleaving. Leaving `references`/`stylePrompt` is fine: nothing downstream reads them from the frame for approval or clips. |
| S6 | **The route refuses the same way a draw does, plus three checks.** Reuses `create_rc3_frame_job`'s refusals (stale direction, sheets, storyboard; storyboard not ready; unknown shot). Adds: 409 `frame_busy` if `status` is `queued` or `drawing`; 409 `frame_changed` if `imageKey` is not the request's `base_image_key`; 422 `entry_not_found` if no history entry has `image_key`; 422 `entry_older_text` if S4 fails. | Restoring onto a stale storyboard would give an image nobody can approve. `frame_busy` covers the queued gap §1.5 leaves; the transaction retries on a concurrent submit and sees `queued`. `base_image_key` is the optimistic lock (as `base_digest` in #997). |
| S7 | **A restored frame needs a fresh approval, except when its image was the one approved.** No approval write. If `approval.imageKey` equals the restored key, `isRc3FrameApproved` passes again by itself. | Intent D2 and the existing rule. Matches #997 D3 ("same image, same text"). |
| S8 | **List order is `drawnAt` newest first; the current image is listed first and labelled.** Entries without `imageUrl` are left out. | Swaps reorder the array; `drawnAt` doesn't move. Same layout as `DrawList`. |
| S9 | **Cost per entry is shown when known.** No sum across history on the frame card. | The video step sums clip history because it caps spend (#983); frame spend is on the ledger (§1.7). |

---

## 3. Requirements

- R1. A frame card whose frame has at least one history entry with an `imageUrl` shows a
  collapsed "earlier images (n)" control. A frame with none shows nothing new.
- R2. Opened, it lists the current image (labelled current) and each entry, newest first, each
  with image, drawn time and cost when known (S8, S9).
- R3. An entry passing S4 shows **Use this image**. Others show a short reason: "drawn before
  history kept its text" (no `prompt`) or "drawn from older text" (mismatch). No button.
- R4. **Use this image** is disabled while the frame is `queued` or `drawing`, or the card is
  stale, and while a restore is saving. On success the card shows the restored image without
  a reload (Firestore `onSnapshot`); on failure it shows a localized error, by code.
- R5. After a restore: Approve appears (unless S7 already counts it approved); a clip drawn from
  the previous image shows as stale on the video step; a new clip uses the restored image as
  reference slot 1.
- R6. A redraw after a restore puts the restored image into history with its `prompt`, so it
  can be restored again.
- R7. Frame docs from before this ships load unchanged; their history entries render
  view-only (R3).

---

## 4. Data

Frame doc `projects/{p}/rc3Runs/{r}/directions/{d}/storyboards/{s}/frames/{shot}`:

| Field | Change |
|---|---|
| `imagePrompt` | **new**, `string \| null`. Text the current image was drawn from (S1, S2). |
| `history[]` | entries gain optional `prompt: string \| null` and `costUsd: number \| null` (S3). |
| others | unchanged; restore writes `imageKey`, `imageUrl`, `drawnAt`, `costUsd`, `prompt`, `imagePrompt`, `status`, `error`, `history` only. |

TS: `Rc3Frame.imagePrompt?: string | null`; history entry type gets optional `prompt` and
`costUsd`. `toRc3Frame` defaults `imagePrompt: null`. No migration.

---

## 5. Design

### 5.1 Backend

- `app/workers/handlers/rc3_frame_generation.py`: S2 in the drawing-start write (read the
  frame first; it already reads it at `:168`, so move or repeat the read); S1 and S3 in the
  final write. Pure helpers (`image_prompt_snapshot(previous)`, `history_entry(previous)`) go
  in `app/core/rc3_storyboard.py` per the handler refactor pattern.
- `app/core/rc3_storyboard.py`: `restore_frame(frame, image_key, current_prompt) -> fields`
  pure function: finds the entry, applies S4, returns the S5 field set or raises an error with
  the S6 code.
- `app/models/job.py`: `Rc3FrameRestoreRequest` (`project_id`, `run_id`, `direction_id`,
  `storyboard_id`, `shot_id`, `image_key`, `base_image_key`) and `Rc3FrameRestoreResponse`
  (`image_key`).
- `app/services/firestore.py`: `Rc3RunService.restore_frame(...)` runs the read-check-write
  in a Firestore transaction. The draw refusals of `create_rc3_frame_job` are pulled into a
  shared `_refuse_frame_change(...)` so both use the same code; behaviour of submit unchanged.
- `app/api/routes/rc3_frame_jobs.py`: `POST /restore`, codes mapped like `_EDIT_STATUS`
  (`detail = {code, message}`). Same auth as submit. No job, no credits, no S3.

### 5.2 Frontend

- `src/app/api/rc3-frame/orchestrator/restore/route.ts`: thin proxy, same shape as
  `rc3-storyboard/orchestrator/edit`.
- `services/firestore/types.ts`, `rc3Runs.ts`: S4 field types; `toRc3Frame` default;
  `rc3FrameDraws(frame)` (current + entries with `imageUrl`, newest first) and
  `isRc3FrameEntryRestorable(entry, storyboard, shotId)` (S4), next to
  `isRc3FrameImageCurrent`.
- `Rc3Script/hooks/useRc3FrameRestore.ts`: calls the proxy, exposes `saving` and an error
  code. No Firestore write; the card updates from the existing frame subscription.
- `Rc3Script/components/StoryboardFrameHistory.tsx`: the list (R1–R4), used in `FrameCard`
  (`StoryboardSection.tsx:128`) under the image.
- `public/translations.csv` (KO first) + `npm run i18n:generate`: list title with `{n}`,
  current label, **Use this image**, the two view-only reasons, and one message per S6 code.

---

## 6. Tests

Backend (`mithril-backend/tests/`):
- `rc3_storyboard` helpers: S2 snapshot for `done` / `failed` / `queued` / already-set
  `imagePrompt` / no image; history entry shape; `restore_frame` swap result, `entry_not_found`,
  `entry_older_text`, entry without `prompt`.
- Handler: redraw of a pre-ship frame (no `imagePrompt`, `done`) puts its `prompt` into the
  history entry; redraw after a failed draw gives `prompt: null`; final write sets
  `imagePrompt`.
- Route: each S6 code; success leaves `approval` untouched; transaction refuses when the doc
  turned `queued` between read and write.
- Python/TS parity: one fixture for S4 run by both sides (as the #997 `frame_prompt` fixture).

Frontend (Vitest):
- `rc3Runs`: `rc3FrameDraws` order and filtering; `isRc3FrameEntryRestorable` cases;
  `toRc3Frame` default.
- `StoryboardFrameHistory`: hidden with no entries; R2 labels; button vs reason per entry;
  disabled while busy/stale/saving; error text per code.
- `useRc3FrameRestore`: request body, error code mapping.
- Proxy route test, added to `rc3-frame/orchestrator/routes.test.ts`.
- After a restore, an approval whose `imageKey` matches counts (S7); a clip with the old
  `frameImageKey` is not current (existing `isRc3ClipCurrent` test gains this case).

`npm run lint` (exit code), `npm run test`, `npm run i18n:generate -- --check`, backend `pytest`.

---

## 7. Risks and proof

| Risk | Mitigation / proof |
|---|---|
| Restore races a new draw and one image falls out of history. | Transaction + `frame_busy` on `queued`/`drawing` (S6); route test for the queued-between-read-and-write case. Worst case without it was already covered by the handler re-reading `previous` at `:168`. |
| S2 records the wrong text for the image in place at ship time. | Only taken from `prompt` when `status == "done"` (§1.2); unit cases for each status. |
| Restored image's `references` / `stylePrompt` on the doc describe the outgoing draw. | Nothing reads them for approval or clips; they are display-only on the card. Noted in §8; a later change can keep them per entry. |
| History grows without bound. | Same as clips today; a shot is redrawn a handful of times. Out of scope. |
| Proof | Sandbox run: draw a shot 3 times (one before this ships, two after), restore the first, approve, draw its clip; the clip's `frameImageKey` is the restored key and the earlier clip shows stale. |

---

## 8. Out of scope

As in the intent: stage 41 sheets (#1020), A-pipeline images, S3 cleanup, history trimming,
clip draw list changes. Also: keeping `references` / `stylePrompt` per history entry, restoring
text together with an image, and any change to the approval rule.

## 9. Open questions

None.
