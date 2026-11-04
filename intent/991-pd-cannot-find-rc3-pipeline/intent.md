# Intent: The PD can't find or step through RC3; it hides behind an admin link

- **Author:** Rafi Ramadhan
- **Issue:** #991 (child 5 of epic #979)
- **Type:** improvement
- **Status:** accepted
- **Date:** 2026-11-02

## Problem
The CEO asked to replace the current text-to-video pipeline (A) with RC3. RC3 is built
(#980–#983, branch `rc3-test`) but a PD can't use it as a pipeline:

- **Hidden.** RC3 is one stage, `rc3-script`, with `visibility: 'tool'`
  (`src/components/Mithril/config/projectTypes.ts:88`). The stepper never shows it. The only way
  in is an admin-only button on the Story Adaptation page
  (`src/components/Mithril/StoryAdaptation/index.tsx:1603`).
- **Admin-only.** The page renders nothing for non-admins, and every RC3 proxy returns 403 for
  any role but `admin` (`src/app/api/rc3-script/orchestrator/adminSession.ts:20`).
- **Inside A.** To reach RC3 the PD walks A's stepper (Story Adaptation, then Prop Designer,
  BG sheet, Image, Video). Nothing tells them which steps belong to which pipeline.
- **Assets come from A.** RC3 reuses the project's character and background sheets (#981 D4),
  but Prop Designer and BG Sheet detect those from A's storyboard
  (`storyboardGenerator.scenes`, `PropDesigner/index.tsx:2555`). Remove A's stages and RC3 has
  no sheets.

#979 listed "Rolling RC3 out as the default" as out of scope. This change brings it in, on
sandbox only.

## Proposed outcome
On sandbox, any signed-in user who creates a new `text-to-video` or `webnovel-trailer` project
steps through RC3, not A:

1. The stepper shows one step per RC3 stage, in order: source → script (approve) → direction
   (approve) → character and background sheets → storyboard first frames (approve) → silent
   video clips. No admin link, no detour through A.
2. Character and background sheets are detected from the approved RC3 script (beat
   `actor_refs`, scene `location_ref`), not from A's storyboard. Every character and location
   the approved script uses can get a sheet before the storyboard step.
3. RC3 is not admin-only on sandbox.
4. Projects that existed before the switch keep A's stepper and still open.
5. On prod nothing changes: the same code ships and both types use A, as today.
6. A's code stays in place. Sandbox can return to A without reverting commits.

## Affected users and systems
- Users: PD (primary), admin. Creators on prod see nothing.
- Pipelines and project types: text-to-video; `text-to-video` and `webnovel-trailer`, new
  projects only. NSFW and anime-bg variants keep A.
- Stages: `rc3-script` becomes visible; `story-adaptation`, `video-script`, `storyboard`,
  `direction-analysis`, `image-gen`, `video-gen`, `timeline-review` leave the sandbox stepper;
  `prop-designer` and `bg-sheet` stay but read RC3's script. `id-converter` / `story-splitter`
  supply the source as today.
- Backend: RC3 jobs (#980–#983) unchanged in purpose; their admin gate may change. Sheet
  detection needs an RC3 source.
- Data: `projects/{id}/rc3Runs/...` as today. Existing sandbox projects with A data must still
  open. The #981 asset snapshot links sheets by glossary ID / `matchedLocationId`; RC3-detected
  sheets must still link.
- Prompts: possibly sheet-detection prompts. RC3 package prompts in `app/prompts/rc3/` are
  never edited.

## Constraints
- Sandbox only. Prod keeps A. A gate that defaults OFF decides which pipeline the stepper shows.
- Additive: A's stages, jobs and data are not deleted. `sandbox` is promoted to prod, so A
  fixes must keep flowing (#988, #989).
- RC3 scope from #979 stays: silent video, no audio, no assembly, no credits, no 04/07/08.
- New UI copy goes through `public/translations.csv` and typed `t()`.
- The #979 A/B still needs an A video from the same source. It is made on prod (Rafi,
  2026-11-02), so it costs prod credits.

## Out of scope
- Prod rollout, credits, audio/TTS, assembly, production hardening.
- Image-to-video and video-to-video pipelines; NSFW and anime-bg text-to-video variants.
- Deleting A's code. That waits for the PD's verdict.
- Migrating existing A projects to RC3; they keep A's stepper.

## Measurement
Done when, on sandbox, a PD with no admin link opens a text-to-video project and reaches
silent clips through the stepper alone, with sheets detected from the RC3 script. On prod, the
text-to-video stepper is unchanged. No baseline: today no PD can reach RC3 without the admin
link.

Precondition, measured first: one paid sandbox run through today's admin page
(#980 step 11, #981 step 9, #982 step 9, #983 step 11) produces silent clips. It runs in
parallel with this change's design and code (Rafi, 2026-11-02); if it fails, the jobs are
fixed before the stepper reaches the PD.

Waiting A work, parked while sandbox runs RC3 (invalidated if RC3 wins):
#967 re-audit (due 2026-11-04; run it first or park it), #969 child 7, #971 child 5,
#941 / #946 sandbox audits.

## Open questions
Answered 2026-11-02 (Rafi): admin gate drops on sandbox; one stepper step per RC3 stage;
`text-to-video` + `webnovel-trailer`; new projects only; A's video from prod; sheets from the
approved script; both types get the identical RC3 stepper (webnovel-trailer's own
`WebnovelTrailer*` screens are not used for RC3 projects); the paid end-to-end run
(#980 step 11 through #983 step 11) happens first, on today's admin page, before the stepper
is built. Revised 2026-11-02: the run goes in parallel; it gates the PD getting the
stepper, not the design or code.

None open.
