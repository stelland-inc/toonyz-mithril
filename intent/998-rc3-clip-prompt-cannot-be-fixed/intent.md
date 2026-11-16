# Intent: The PD can't fix an RC3 clip prompt without rerunning the video plan

- **Author:** Rafi Ramadhan
- **Issue:** #998 (child 4 of epic #994; children 1-3 are #995, #996, #997)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-03

## Problem
The video step (`rc3-video`) sends each shot's prompt to Seedance exactly as 06 wrote it. A
video plan lives at `.../storyboards/{storyboardId}/videoPlans/{planId}` and stores 06's reply
as `generation.jobs[]`, one per plan job: `job_id`, `shot_ids`, `provider_prompt`
(`app/prompts/rc3/schemas/generation.schema.json`, `Rc3VideoGenerationJob` in `types.ts:3210`).
The clip handler reads `provider_prompt` from the plan when the clip's turn starts
(`handlers/rc3_clip_generation.py:233`) and `clip_request` sends it "as written"
(`app/core/rc3_video.py:229`).

- The page doesn't show a shot's prompt until a clip has been sent
  (`VideoSection.tsx:216` reads `clip.providerPrompt`). The PD can't read it before paying for
  the clip.
- A wrong prompt can only be fixed by a new 06 call. That costs money, can change every other
  shot's prompt, and makes every done clip the PD liked a different plan's clip.
- A hand edit of the plan doc is unsafe: nothing checks the edited prompt (06's reply check,
  `check_generation_response`, `contracts.py:186`, runs only in the job), and a done clip made
  from the old prompt still counts as current. `clip_is_current` / `isRc3ClipCurrent`
  (`rc3_video.py:251`, `rc3Runs.ts:640`) compare the frame and `storyboardDigest`, not the
  prompt, though the clip doc records the `providerPrompt` it was sent with.

## Proposed outcome
On sandbox, in an RC3 project, on the video step, for a `ready` plan that is current on its
storyboard:

1. The PD can read each shot's prompt before any clip is sent, and edit it.
2. `job_id`, `shot_ids`, durations and references stay locked. Jobs can't be added, removed
   or reordered.
3. A save runs the same checks as 06's reply (schema, job match). If it fails, the error
   shows on the shot and the PD can't send it.
4. The next clip sent for that shot (Generate or Redo) goes out with the edited prompt.
5. A done clip made from an older prompt shows as stale and doesn't count (play-all, done
   count) until the PD redoes it. Redo stays an explicit PD action. Other shots' clips stay
   current.
6. An edit is refused while any clip of the plan is in flight. The PD stops the chain, edits,
   then generates again.
7. The model's original prompts stay readable, and the PD can reset a shot or the whole plan
   to them. Every edit is recorded with the job ID, old and new prompt, who, when, and an
   optional reason. The plan is tagged as edited.
8. A `review`, `blocked`, `failed` or stale plan can't be edited; the PD reruns it.
9. Plans and clips made before this change open, play and redo as today.

## Affected users and systems
- Users: PD (primary), admin.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-video` only. It is the last RC3 stage, so nothing downstream goes stale.
- Backend: `check_generation_response` (`contracts.py:186`) is Python only; the clip-current
  rule is mirrored in TS and Python (`rc3Runs.ts:640`, `rc3_video.py:251`) and both must change
  together. The clip handler reads the prompt from the plan doc at start.
- Data: video plan docs (`generation`, new edit record fields); clip docs keep their recorded
  `providerPrompt`. The page never writes the plan today (`types.ts:3219`).
- Prompts: none. Package templates and `contracts.py` stay as delivered.

## Constraints
- Sandbox only, behind `isRc3Enabled`. No new model or Seedance cost: a save is a check, not a
  call. Sending a clip stays an explicit PD action under the existing cost cap.
- Same mechanics as #995 / #996 / #997: reject a failing edit, optimistic lock, append-only
  edit log, model original frozen on first edit.
- A clip must not count as current unless it was sent with the shot's current prompt: not on
  the page, and not where the backend decides what is done.
- No edit while a clip is in flight, so a chained clip can't go out half old, half new.
- New UI copy goes through `public/translations.csv` and typed `t()`.

## Out of scope
- Editing durations, references, the job list or the cost cap.
- Accepting a `review` plan over the model's issues.
- Editing the frame image or the storyboard (child 3, #997).
- Changing how 06 writes prompts (package template).
- Auto-redoing clips after an edit.

## Measurement
Done when, on sandbox, a PD:
1. on a `ready` plan, reads one shot's prompt before any clip is sent and changes it;
2. sees an invalid edit (empty prompt) blocked with its check code;
3. generates, and the shot's clip doc records the edited prompt;
4. edits a shot that already has a done clip, sees that clip marked stale and the other
   shots' clips stay current, then redoes it;
5. can't edit while a clip is generating;
6. still sees the original prompt and the edit record.

No baseline exists.

## Decisions (Rafi, 2026-11-03)
- **Old clip after an edit.** Stale: a clip counts only while its recorded prompt matches the
  shot's current prompt. Mirrors #997's frame rule.
- **Review plans.** Only `ready` plans can be edited. A `review` plan still needs a rerun.
- **Running chain.** Edits are refused while any clip of the plan is in flight.

## Open questions
- none
