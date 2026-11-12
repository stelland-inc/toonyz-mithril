# Intent: The PD can't see or go back to an older RC3 first frame

- **Author:** Rafi Ramadhan
- **Issue:** #1019 (RC3 test lane, epic #979)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-12

## Problem
When the PD redraws a shot's first frame on the RC3 storyboard step, the earlier image is gone
from the screen. If the redraw is worse (new face drift, wrong costume, broken composition),
the only way forward is to redraw again and pay for another image, hoping it comes back as
good as before.

The earlier image is not actually lost:
- Every draw uploads to its own S3 key,
  `rc3/{project}/{run}/storyboard/{storyboard}/frames/{shot}/{job_id}.png`
  (`mithril-backend/app/workers/handlers/rc3_frame_generation.py:153`).
- Before writing the new image, the handler adds the previous `{imageKey, imageUrl, drawnAt}`
  to the frame doc's `history` (`rc3_frame_generation.py:168-184`, type `Rc3Frame.history` in
  `services/firestore/types.ts`).
- No RC3 component reads `frame.history`. The storyboard step (`StoryboardSection.tsx`,
  `StoryboardFrameEditor.tsx`) shows only the current `imageKey`.

The video step already solves this for clips. `DrawList` in `VideoSection.tsx:121` lists the
current and earlier draws with time and cost, newest first, and the PD picks which one the
final cut uses (#1017 D5). Frames have nothing like it.

## Proposed outcome
On the RC3 storyboard step, for any shot drawn more than once:
- The PD can open a list of that shot's earlier first frames (image, when drawn), next to the
  current one, newest first.
- The PD can make an earlier frame the shot's frame again without a new image call. After
  that, approval, the clip step's reference slot 1 (`rc3_clip_generation.py:384` reads
  `frame.imageKey`) and everything else downstream behave as if that image had just been drawn.
- A shot drawn once shows no history control.

## Affected users and systems
- Users: PD (frame review and approval).
- Pipelines and project types: RC3 test lane (#979) only.
- Stages: `rc3-storyboard` (frames). The video step only as a consumer of the chosen frame.
- Backend: `rc3_frame_generation` (history entries gain `prompt` and `costUsd`, D4), and a
  write path for going back (D2). Where that write lives is for design.
- Data: `.../storyboards/{storyboardId}/frames/{shotId}`: `imageKey`, `imageUrl`, `history`,
  `approval`. Frames drawn before history existed have `history: []` and must still load.
- Prompts: none.

## Constraints
- No new image calls. Going back costs nothing.
- Approval stays bound to an image. `approval.imageKey` must equal `frame.imageKey`
  (`isRc3FrameApproved`, `rc3Runs.ts:479`), so going back never carries over an approval
  given to a different image.
- #997 still holds. A frame drawn from text that has since changed can't be approved
  (`isRc3FrameImageCurrent`).
- History entries written so far hold only `imageKey`, `imageUrl`, `drawnAt`. The text they
  were drawn from is not recoverable: `frame.prompt` is overwritten when the next draw starts
  (`rc3_frame_generation.py:96-110`), the job doc carries only ids, and the storyboard text is
  edited in place. So those entries can never be checked against today's text.
- `frame.prompt` already holds the *next* draw's text while that draw is running, so by the
  time history is appended (`:168`) `previous.prompt` is no longer the old image's text. D4
  must capture the prompt that belongs to the image, not copy `previous.prompt` blindly.
- No user-facing knobs (ease of use). Strings go through `t()` and `translations.csv`.

## Out of scope
- History for item sheets (PropDesigner path). They keep no `history` array; that is a
  separate backend change.
- A-pipeline frame and BG images.
- Deleting old draws from S3 or trimming history.
- Changes to the clip draw list.

## Measurement
No baseline. Redraws per shot can be counted from `history` length across sandbox runs,
but nothing records why the PD redrew or whether an earlier draw was better. Done when, in a
sandbox run, a shot with 2+ draws shows them and going back to an earlier one leads to a
clip that uses that image as reference slot 1.

## Decisions (2026-11-12, Rafi)
- **D1. Changed text.** An earlier frame can be restored only when its stored `prompt` equals
  today's shot text, the same rule as the current frame (#997). Entries with no `prompt`
  (everything drawn before this ships) and entries from older text are view-only.
- **D2. Going back is a swap.** The chosen entry becomes the frame's `imageKey`, `imageUrl`,
  `prompt`, `drawnAt` (and `costUsd`); the current draw moves into `history`, so the PD can
  switch forward again. No separate "used draw" pick. The previous approval stops counting by
  itself (`approval.imageKey` no longer matches); the PD approves the restored image.
- **D3. Clips: no new work.** Each clip pins `frameImageKey`, and `isRc3ClipCurrent`
  (`rc3Runs.ts:907`) plus the video step's stale label (`VideoSection.tsx:244`) already
  require it to equal `frame.imageKey`. A swap marks the clip stale; switching back to the
  frame it was made from makes it current again once that frame is re-approved.
- **D4. New history entries record `prompt` and `costUsd`**, the prompt of the image itself
  (see Constraints). `costUsd` keeps each redraw's cost, as clip history already does
  (`rc3_video.py:416`), for the credits ledger (#1014).

## Open questions
None.

