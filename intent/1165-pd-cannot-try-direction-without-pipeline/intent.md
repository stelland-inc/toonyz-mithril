# Intent: PD cannot try a direction without running the whole RC3 pipeline

- **Author:** Rafi Ramadhan
- **Issue:** #1165
- **Type:** feature
- **Status:** draft
- **Date:** 2026-12-18

## Problem

A PD who wants to see how the video model reads a piece of direction (a camera move, a
performance, a cut) has no quick way to try it. The only place that makes a clip with sound is
the RC3 video step (`rc3-video`, `Rc3VideoStep`), and it requires a chain of approvals first:

- The PD must pick an approved script run, an approved direction, and an approved storyboard
  before any clip can be made (`Rc3VideoStep.tsx`, three `Rc3UpstreamPicker`s).
- The clip job takes only IDs (`Rc3ClipJobSubmitRequest`: `run_id`, `direction_id`,
  `storyboard_id`, `plan_id`, `shot_id`), not images or prompt text, and refuses when anything
  upstream changed (`storyboard_not_approved`, `frame_text_changed`, `direction_changed`, ...).
- The clip prompt editor (#998, `ClipPromptEditor.tsx`) edits one shot's text, but only on a
  ready, current plan, and keeps its references and length read-only.

So trying "these two images, this sentence of direction" means building a project to that point
or editing a real one. No existing page fits: `/mithril/video` is the novel quickstart chat,
`/mithril/video-edit` is the inpaint/timeline PoC, `/mithril/3d-bg-test` is 3D backgrounds, and
the admin tabs have no such tool.

## Proposed outcome

A PD can open a page on its own, outside any project, and:

1. Drop a start frame and optionally reference images, write a prompt, pick a duration and
   aspect ratio, and submit.
2. Get back a clip with sound made by the video model (sound comes from the model itself; any
   line a character speaks is written in the prompt).
3. See their earlier tries on the same page, updating live as each one finishes.

Checkable: a signed-in PD with images and a prompt gets a playable clip with sound, without
creating or opening a project. A second PD does not see the first PD's tries; an admin sees all.

## Affected users and systems

- Users: PD (primary), admin (sees everyone's tries).
- Pipelines and project types: none. The page stands apart from every pipeline.
- Stages: none changed. `rc3-video` is the reference for what the PD is trying to predict.
- Backend: the general video job (`/jobs/submit`, `JobSubmitRequest`, handler
  `video_generation.py`) is the originator's suggested path. Today it renders silent
  (`video_generation.py:414`: `job.generate_audio or False`, and the request has no sound field)
  and has no spend check.
- Data: `job_queue` documents. All tries share one fixed project id, `direction-test`; each job
  already records `user_id`.
- Prompts: none. The PD's text is sent as typed.

## Constraints

- Page name and route: `direction-test`, at `/mithril/direction-test` (originator's choice).
- Same video model as the RC3 video step (Seedance 2.0 Fast, `dreamina-seedance-2-0-fast-260128`),
  so the try is worth something as a preview.
- Spend: every try counts against the account balance and limit (#1053), the same as RC3 jobs.
  `/jobs/submit` has no `enforce_spend` today. Sound does not change the Seedance price.
- Reached by direct URL only: no side-navigation entry, no link from the RC3 video step.
- Privacy: a PD sees only their own tries; admins see all, the same rule as projects
  (`require_project_access`: owner or admin). Because every try shares one project id, this has to
  hold on the data read itself, not only on screen. The browser reads `job_queue` by
  `project_id` today (`subscribeToProjectJobs`), which on its own would return everyone's tries.
- No knobs beyond those listed in the outcome: sound is always on, no settings for it.
- Existing callers of the general video job must behave exactly as before.

## Out of scope

- Separate dialogue-line or reference-audio inputs (decided: sound comes from the model alone).
- Wording the prompt the way the RC3 video step does on the server. The page sends the PD's text
  as typed, so a try predicts how the model reads that text, not the exact RC3 output.
- Saving a try into a project, or turning it into a shot.
- Sharing tries between PDs.
- Other video providers.
- Navigation entries or links to the page from elsewhere in the app.
- Changing the Firestore security rules.

## Measurement

No baseline: today a PD cannot do this at all. Done when a PD makes a clip with sound from
uploaded images and a prompt with no project, the spend shows on their balance, and a second
account cannot see or read it. Usage (tries per PD per week) is worth watching after release but
is not a gate.

## Open questions

None open. Answered by the originator 2026-12-18:

1. Whether the Firestore security rules (not in this repo) already stop a user reading another
   user's `job_queue` documents: unknown, set aside for now. The privacy constraint above still
   applies to what the page reads; the rules themselves are not part of this change.
2. Price: a Seedance clip with sound costs the same as a silent one, so the spend check uses the
   existing Seedance price.
3. Placement: direct URL only for now; no link in the side navigation.
4. No link from the RC3 video step.
