# Intent: The PD can't fix an RC3 shot without rerunning the direction

- **Author:** Rafi Ramadhan
- **Issue:** #996 (child 2 of epic #994; child 1 is #995)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-02

## Problem
The direction step (`rc3-direction`) shows the 03 shots read-only. A direction lives at
`projects/{id}/rc3Runs/{runId}/directions/{directionId}` with `direction.shots[]`, and each
shot has `shot_id`, `scene_id`, `primary_beat_ids`, `purpose`, `entry_state`, `exit_state`,
`camera_movement`, `focus`, `composition`, `acting[]` (`actor_ref`, `beat_id`,
`instruction`), `audio_intent` and `asset_ids` (`app/prompts/rc3/schemas/direction.schema.json`).
A wrong camera move or a bad acting note can only be fixed by a new 03 call, which costs
money and can change every other shot. #981 scoped editing out
(`intent/981-rc3-script-has-no-direction-or-assets/intent.md:73`).

Since #995 a script edit marks the direction stale, so today every script fix also costs a
03 rerun (accepted until this child lands, #995 intent decision "Cost before child 2").

A hand edit is unsafe today:
- `directionDigest` is computed only by the job (`handlers/rc3_direction_generation.py:123`).
  A hand-edited `direction` keeps the old digest, so the old approval still counts
  (`isRc3DirectionApproved`, `rc3Runs.ts:187`).
- Downstream reads the live `direction_doc["direction"]`: storyboard
  (`app/core/rc3_storyboard.py:49`, `handlers/rc3_storyboard_generation.py:135`) and video
  (`app/core/rc3_video.py:126`, `handlers/rc3_video_request_generation.py:102`).
- Storyboards and video plans pin `directionDigest`. Only the video-request creator compares
  it (`firestore.py:2351`). The frame creator doesn't (`create_rc3_frame_job`,
  `firestore.py:2243`), the page never shows a storyboard as stale against its direction, and
  in-flight storyboard / frame / video-request jobs don't re-check it. Today that's harmless
  because the digest never changes after the job; an edit makes it matter.
- `asset_ids` aren't model output: `link_asset_ids` rebuilds them from the sheet snapshot
  and drops the model's ids (`app/core/rc3_direction.py:120`). `check_direction` refuses any
  id outside the direction's `assets` snapshot (`UNKNOWN_ASSET`, `contracts.py:62`).

## Proposed outcome
On sandbox, in an RC3 project, on the direction step:

1. The PD can edit a shot's text fields: `purpose`, `entry_state`, `exit_state`,
   `camera_movement`, `focus`, `composition`, `audio_intent`, and each `acting` entry's
   `instruction`.
2. The PD can change a shot's `asset_ids` through a picker over the direction's `assets`
   snapshot. Free-text ids aren't possible.
3. `shot_id`, `scene_id`, `primary_beat_ids`, and each `acting` entry's `actor_ref` and
   `beat_id` stay locked. Shots can't be added, removed or reordered.
4. A save runs the same schema check and `run_check_direction` as model output, against the
   run's current script. If it fails, the error shows on the shot and the PD can't approve.
5. The direction digest updates to the edited direction. Editing an approved direction
   clears the approval; the PD approves the edited version.
6. A storyboard, frame, video plan or clip made from the old direction digest shows as stale
   and can't be used to submit new frame or video work. Nothing reruns on its own.
7. The model's original shots stay readable, and the PD can reset a shot or the whole
   direction to them. Every edit is recorded with the shot ID, field, old and new value, who,
   when, and an optional reason. The direction is tagged as edited.
8. A stale direction (script changed after it was made) can't be edited; the PD reruns it.
9. Directions made before this change open and approve as today.

## Affected users and systems
- Users: PD (primary), admin.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-direction` edits. `rc3-storyboard` and `rc3-video` show stale.
- Backend: `check_direction` / `digest` are Python only (`app/core/rc3_direction.py`,
  `app/prompts/rc3/contracts.py`). Today the frontend writes only a direction's `approval`.
- Data: direction docs (`direction`, `directionDigest`, `checkErrors`, new edit record
  fields). Storyboard and video plan docs keep their pinned `directionDigest`.
- Prompts: none. Package templates and `contracts.py` stay as delivered.

## Constraints
- Sandbox only, behind `isRc3Enabled`. No new model cost: a save is a check, not a model call.
- Same mechanics as #995: reject a failing edit, optimistic lock on the digest, the backend
  never writes `approval`, append-only edit log, model original frozen on first edit.
- Approval stays pinned to a digest. A stale storyboard or plan must not pass as current
  anywhere: not on the page, and not in the frame, video-request or clip submit routes.
- Shot length comes from `shot_lengths(script, direction)` (`app/core/rc3_video.py:53`) and
  reads beats only; a field edit must not change it.
- New UI copy goes through `public/translations.csv` and typed `t()`.

## Out of scope
- Adding, removing, splitting, merging or reordering shots, or moving beats between shots.
  That still means a 03 rerun.
- Adding or removing `acting` entries, or changing their actor or beat.
- Editing the `assets` snapshot itself, or relinking it to newer sheets.
- Rebasing a stale direction onto an edited script.
- Editing storyboard or video (children 3-4).

## Measurement
Done when, on sandbox, a PD:
1. changes one shot's `camera_movement` and one `acting` instruction on an approved direction;
2. swaps one asset in a shot through the picker;
3. sees the digest change and the approval clear;
4. sees an invalid edit blocked with its check code;
5. re-approves;
6. sees the old storyboard marked stale and can't draw a frame or request video from it;
7. still sees the original shot and the edit record.

No baseline exists.

## Decisions (Rafi, 2026-11-02)
- **`acting` scope.** Only each entry's `instruction` is editable. `actor_ref` and `beat_id`
  stay locked, and entries can't be added or removed.
- **Asset picker vs. the auto-link.** The PD's pick is a plain override of the shot's
  `asset_ids`. The picker marks which ids `link_asset_ids` chose, so the PD can see what the
  auto-link picked next to what they changed.

## Open questions
- none
