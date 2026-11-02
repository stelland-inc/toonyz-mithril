# Intent: Scene images miss character sheets and drift from their scene description

- **Author:** Rafi Ramadhan
- **Issue:** #967
- **Type:** bug
- **Status:** draft
- **Date:** 2026-10-20

## Problem

User report: "Check that the character sheet is actually used as a reference in scene images.
Scene images also don't match their scene descriptions."

Two symptoms, not yet measured:

1. **Character sheet not used.** Users can't tell whether a frame got its character's
   PropDesigner sheet as a reference, and the result often doesn't look like the sheet.
2. **Scene mismatch.** The generated image doesn't show what the frame's storyboard image prompt
   says (the reporter confirmed "scene description" means the image prompt). The reporter's test
   project has been deleted, so there is no sample job.

What the code does today (sourced, not measured):

- A frame's references are picked by searching the prompt text for sheet IDs/names
  (`matchSheetsForPrompt`, `src/components/Mithril/shared/sheetMatching.ts:57`). A prompt that
  names a character in plain text ("Elisa") instead of the `C_` token gets no sheet. Stage 35
  sometimes writes plain names (#954).
- Reference labels are made readable (`Character: 설용호`, `shared/referenceLabels.ts:4`), but the
  prompt uses the raw token (`C_설용호_ADULT_BEFORE_REGRESSION`), so the model has to link the two
  on its own.
- Up to 4 earlier generated frames of the same character are attached
  (`collectSuccessfulCharacterFrameRefs`, `services/firestore/characterPromptAssembly.ts:277`).
  They are labelled generically and sent under "draw every named character exactly as its
  reference image shows it" (`mithril-backend/app/providers/image/gemini.py:234`). They can carry
  pose, framing and background from a different scene.
- Background + sheets + master references (up to 4) + earlier frames (up to 4) + `refFrame` can go
  over 10 images, and over 10 fails the job (`mithril-backend/app/providers/image/base.py:91`).
- The frame card does not show which references were attached.
- The image prompt reaches the model first, followed by up to ~10 images. With that many images
  the prompt carries less weight.

## Proposed outcome

- For every frame whose clip features a character with a PropDesigner sheet, that sheet is
  attached as a reference, whether the prompt uses the token or a plain name.
- A user can see on each frame which references were sent and what each was labelled. View only,
  no adding or removing references.
- Generated frames match their image prompt and their characters' sheets measurably better
  than the current baseline (thresholds set after the baseline, see Measurement).
- No image job fails for having too many references.

## Affected users and systems

- Users: PD, creator
- Pipelines and project types: text-to-video: `text-to-video`, `text-to-video-nsfw`,
  `webnovel-trailer`, `webnovel-trailer-nsfw` (anime-bg variants are deprecated, skipped)
- Stages: `image-gen` (`ImageGenerator`, `NsfwImageGenerator`, `WebnovelTrailerImageGenerator`;
  the trailer component uses the same sheet matching). Upstream reads: PropDesigner, stage 35
  Story Adaptation roster, Storyboard image prompts.
- Backend: `image` job type, `workers/handlers/image_generation.py`,
  `providers/image/gemini.py`
- Data: image job docs (`reference_urls`, `reference_labels`),
  `projects/{pid}/imageGen/settings/frames`. Existing frames must still load.
- Prompts: the reference intro text in `gemini.py` may change (lockfile applies if it is a
  registered template).

## Constraints

- Measure first: no fix until the audit says which cause dominates.
- New behavior behind a gate, default OFF.
- Paid A/B on sandbox only. Sandbox CloudFront ignores `?t=`, so fixed-key overwrites go stale.
- NSFW and trailer variants must keep working.
- Gemini image 400s on long prompts: keep added text short.

## Out of scope

- Character sheet quality itself (layout, identity drift inside the sheet).
- Video stage reference binding (#962).
- Storyboard prompt quality. The reporter compares the image with the image prompt, not with the
  story or the stage 35 scene.
- Editing a frame's references by hand.

## Measurement

No baseline exists and there is no sample from the report. First step is a low-cost audit over
recent image jobs (sandbox, then prod read-only):

- share of frames where a featured character has a sheet but none was attached, split by
  plain-name vs token mismatch
- references per job, how many are earlier frames, how many jobs went over 10

Then a paid A/B on one sandbox project, scored by a judge on two axes: character-vs-sheet identity
and image-vs-image-prompt match. Earlier-frame references get their own arms, so that question is
settled by measurement:

- A: current behavior
- B: sheets bound correctly, earlier frames as today
- C: sheets bound correctly, earlier frames labelled identity-only, same part, capped at 1–2
- D: sheets bound correctly, no earlier frames

Judge also checks for drift carried forward: a frame copying an earlier frame's mistake.

## Open questions

- Which sandbox project should the A/B use? It needs PropDesigner sheets for its featured
  characters and recurring characters across scenes. (Originator)
- Originator believes earlier frames help consistency. Keep them, with which limits? Settled by A/B arms
  B–D above, not decided up front.
- Originator suggests: bind sheets from the clip's character roster, not from prompt text; label each
  reference with the exact prompt token; mark earlier frames "identity only"; cap references
  by priority (sheet > background > master > earlier frame); repeat the scene description after the
  images. For design to confirm or reject.
