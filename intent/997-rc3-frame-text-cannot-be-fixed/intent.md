# Intent: The PD can't fix an RC3 frame's text without rerunning the storyboard

- **Author:** Rafi Ramadhan
- **Issue:** #997 (child 3 of epic #994; child 1 is #995, child 2 is #996)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-03

## Problem
The storyboard step (`rc3-storyboard`) shows 05's frames read-only. A storyboard lives at
`projects/{id}/rc3Runs/{runId}/directions/{directionId}/storyboards/{storyboardId}` with
`storyboard.frames[]`, one per direction shot, each `shot_id`, `asset_ids`, `start_state`,
`visual_instruction` (`app/prompts/rc3/schemas/storyboard.schema.json`). The frame image is
drawn from `start_state` + blank line + `visual_instruction` (`frame_request`,
`app/core/rc3_storyboard.py:111`). A wrong start state can only be fixed by a new 05 call,
which costs money, can change every other frame, and throws away every frame approval.
#982 scoped editing out ("a text change means a 05 rerun",
`intent/982-rc3-shots-have-no-first-frame/intent.md:75`).

Since #996 a direction edit marks the storyboard stale, so today every shot fix also costs a
05 rerun plus a redraw of every frame.

A hand edit is unsafe today:
- `storyboardDigest` is computed only by the job (`storyboard_digest`,
  `app/core/rc3_storyboard.py:158`). A hand-edited frame keeps the old digest.
- Each frame approval pins `imageKey` and the **whole** `storyboardDigest`
  (`isRc3FrameApproved`, `rc3Runs.ts:366`; Python mirror `frame_approved`,
  `app/core/rc3_video.py:171`). Changing one frame's text, once the digest is recomputed,
  would clear the approval of every shot.
- The frame doc records the `prompt` the image was drawn from
  (`handlers/rc3_frame_generation.py:94`), but nothing compares it to the current frame text,
  so an image drawn from old text still counts as the shot's result.
- The video plan and clips pin `storyboardDigest` (`firestore.py:2459`,
  `rc3_video.py:228`), and 06 reads the whole storyboard (`rc3_video.py:163`).

## Proposed outcome
On sandbox, in an RC3 project, on the storyboard step:

1. The PD can edit a frame's `start_state` and `visual_instruction`.
2. `shot_id` and `asset_ids` stay locked. Frames can't be added, removed or reordered.
3. A save runs the same schema check and `check_frames` as model output, against the
   storyboard's direction. If it fails, the error shows on the frame and the PD can't approve.
4. The storyboard digest updates to the edited storyboard.
5. Only the edited shot's frame approval clears. The other shots' approvals still count.
6. The edited shot's existing image shows as drawn from older text and can't be approved
   until the PD redraws it. Redraw stays an explicit PD action.
7. A video plan or clip made from the old storyboard digest shows as stale and can't be used
   to submit new video work. Nothing reruns on its own.
8. The model's original frames stay readable, and the PD can reset a frame or the whole
   storyboard to them. Every edit is recorded with the shot ID, field, old and new value, who,
   when, and an optional reason. The storyboard is tagged as edited.
9. A stale storyboard (direction changed after it was made) can't be edited; the PD reruns it.
10. Storyboards and frame approvals made before this change open and approve as today.

## Affected users and systems
- Users: PD (primary), admin.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-storyboard` edits. `rc3-video` shows stale.
- Backend: `check_frames` / `storyboard_digest` are Python only
  (`app/core/rc3_storyboard.py`); frame approval rule is mirrored in TS and Python
  (`rc3Runs.ts:366`, `rc3_video.py:171`) and both must change together. Frame job
  (`create_rc3_frame_job`, `firestore.py:2266`) draws from the current frame text.
- Data: storyboard docs (`storyboard`, `storyboardDigest`, `checkErrors`, new edit record
  fields); frame docs (`approval`, recorded `prompt`). Plan and clip docs keep their pinned
  `storyboardDigest`.
- Prompts: none. Package templates and `contracts.py` stay as delivered.

## Constraints
- Sandbox only, behind `isRc3Enabled`. No new model cost: a save is a check, not a model or
  image call.
- Same mechanics as #995 / #996: reject a failing edit, optimistic lock on the digest, the
  backend never writes `approval`, append-only edit log, model original frozen on first edit.
- Approval stays pinned to what the PD was shown: a frame approval must stop counting when
  that frame's text or image changes, and must not stop counting when another frame changes.
- A stale plan or clip must not pass as current anywhere: not on the page, and not in the
  video-request or clip submit routes.
- Gemini image prompts stay short (CLAUDE.md gotcha); the edit doesn't add prompt text.
- New UI copy goes through `public/translations.csv` and typed `t()`.

## Out of scope
- Editing a frame's `asset_ids` (references). That goes through the direction edit (#996)
  and a 05 rerun.
- Adding, removing or reordering frames.
- Editing the image itself (inpaint, upload a replacement).
- Editing `imageSettings` (aspect, style prompt).
- Editing the video plan or clip prompts (child 4).

## Measurement
Done when, on sandbox, a PD:
1. on a storyboard with every frame approved, changes one frame's `start_state`;
2. sees the digest change, that shot's approval clear and the other shots stay approved;
3. sees the shot's old image marked as drawn from older text and can't approve it;
4. sees an invalid edit (e.g. empty `visual_instruction`) blocked with its check code;
5. redraws the shot, sees the new prompt match the edited text, and approves it;
6. sees the old video plan marked stale and can't request video from it;
7. still sees the original frame text and the edit record.

No baseline exists.

## Decisions (Rafi, 2026-11-03)
- **Approval blast radius.** A one-frame edit clears only that frame's approval. Today's
  whole-storyboard pin would clear all of them; the approval needs a narrower pin, and old
  approvals must keep loading.
- **Old image after an edit.** Can't be approved against the new text; the PD redraws first.
- **Frame assets.** Text only. `asset_ids` stay locked.

## Open questions
- none
