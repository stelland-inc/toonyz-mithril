# Intent: An approved RC3 direction can't be turned into first frames the PD can approve

- **Author:** Rafi Ramadhan
- **Issue:** #982 (child 3 of epic #979)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-10-29

## Problem
Child 2 (#981) ends with an approved RC3 direction: ordered shots, each claiming beats, with
`asset_ids` the server linked to the project's character and background sheets. The next RC3
step can't run in Mithril:
- **Nothing runs RC3 05 (storyboard).** Its inputs are the script, the approved direction, the
  approved assets with real files, the brief and a verified `provider_profile`
  (`app/prompts/rc3/IMPLEMENTATION.md`, stage table). The brief's route is
  `single_shot_first_frame`: one start-frame request per `shot_id`, showing the shot's start
  state only, not later entrances or the finished action (`05_storyboard.txt`).
- **05 writes text, not images.** Its output (`storyboard.schema.json`) is
  `frames[{shot_id, asset_ids, start_state, visual_instruction}]`. Something still has to draw
  each frame. Today's frames (A) are drawn by `gemini-3-pro-image-preview` with sheet images as
  references (`image_generation.py`), keyed by scene/clip index, which RC3 shots don't have.
- **The package has no storyboard check.** `contracts.py` checks script, direction and the
  generation plan, but nothing ties 05's frames back to the direction's shots or the asset list.
- **No storyboard review.** RC3 README §5: at storyboard approval the PD checks face, costume,
  space, gaze, action continuity and direction purpose, and leaves a per-shot approval with a
  reference check. Child 4 (video, 06) needs approved first frames.

## Proposed outcome
From an approved RC3 direction, an admin can:
- run RC3 05 and see its `blocked` / `review` issues when it returns them, instead of frames;
- draw one first-frame image per shot from 05's text, with the shot's sheets as references;
- see, per shot: the frame image, start state, visual instruction, beats it covers and the
  sheets it used;
- redraw one shot's image without rerunning 05;
- have the PD approve each shot's frame, recording version and approver. The storyboard counts
  as approved when every shot is.

Checkable:
- The saved 05 output passes the package's `storyboard` schema, has exactly one frame per
  direction shot in the direction's order, and names only assets from the approved asset list.
- When the references a frame needs exceed the image model's limit, the result is `review`, not
  a silently shortened reference list.
- No time notes, captions or other text are drawn into images (brief `text_policy` is empty).
- Storyboard can only start from an approved direction; a new 05 run, or a redraw of a shot,
  starts that shot with no approval.
- Every 05 call's raw request and response is saved; each image's prompt and references are
  recorded.
- The A project's ImageGenerator frames behave exactly as before.

## Affected users and systems
- Users: admin runs it; PD reviews and approves per shot. Regular creators see nothing.
- Pipelines and project types: text-to-video (same type as children 1-2).
- Stages: reads child 2's approved direction and asset list, `prop-designer` (characters) and
  `bg-sheet` images; does not change them or `image-gen`.
- Backend: RC3 05 job (LLM), and image drawing with the same Gemini image provider A uses;
  existing image generation behavior for A unchanged.
- Data: storyboard output, frame images, per-shot approvals and call logs under the RC3 run
  data, apart from today's frame documents. Sheets are read, not written.
- Prompts: RC3 `05_storyboard` registered and locked (#979 exception), text as delivered.

## Constraints
- Everything from epic #979: branch `rc3-test`, additive only, admin only, RC3 text as
  delivered, typed `t()` for UI copy.
- Image model is A's (`gemini-3-pro-image-preview` with sheet references), so the A/B
  difference is the RC3 chain, not the image model.
- Frame aspect ratio matches the A project's, so the side-by-side compare is fair.
- `provider_profile` given to 05 in this child describes the image model (reference limit,
  aspect). The Seedance profile stays child 4's open question.
- 05 schema uses `anyOf`, `allOf` and `if`/`then`, same handling as children 1-2.
- Gemini image 400s on long image-to-image prompts (CLAUDE.md gotcha): image prompts stay short.

## Out of scope
- Video (06, child 4) and the generation plan; RC3 pairs plan approval with storyboard
  approval, but the plan belongs to child 4.
- Editing 05's text in the page; a text change means a 05 rerun.
- `scene_text` / approved overlay compositing (text policy is empty for this test).
- New sheets from RC3 (04); a missing sheet is made with today's tools on the B project.
- RC3 08 (media review); the PD reviews by eye.

## Measurement
Done when one sandbox run on child 2's approved direction produces a `ready` storyboard that
passes the schema and the shot/asset checks, one image per shot is drawn, and the PD records
per-shot approvals (with at least one redraw exercised). No baseline: 05 has never run on a real
LLM, so the first run's schema and check result is itself the first measurement; any
`blocked` / `review` result is recorded, not hidden. Image cost and time per shot are recorded
for the epic's cost cap.

## Open questions
- Which LLM runs 05: the run's model like 01-03 (child 2 D1)? (Rafi)
- A shot whose asset has no sheet image (child 2 lists it, not blocking): block that shot's
  frame, or draw without that reference? (PD)
- Where the A project's aspect ratio is read from, and the image model's real reference limit.
  To confirm in the code before the spec. (Rafi)
- ~~Image model~~ Answered 2026-10-29: same as A, Gemini image with sheet references.
- ~~Approval~~ Answered 2026-10-29: per shot, with single-shot redraw; all approved = storyboard
  approved.
- ~~Reference limit~~ Answered 2026-10-29: the image model's limit for this child.
- ~~Aspect ratio~~ Answered 2026-10-29: same as the A project.
