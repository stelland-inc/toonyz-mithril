# Intent: The Script step asks for an art style, which belongs with the sheets

- **Author:** Rafi Isakh
- **Issue:** #1156
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-12-17

## Problem

The RC3 Script step (stage 40, `rc3-script`) has an art style field (화풍) in its settings panel
(`Rc3Script/index.tsx:427`). It confuses the PD, because it is a picture setting on a writing page:

1. **It does not say what it is for.** The field has no hint. The style is sent to the script prompts inside the
   brief, but no RC3 prompt file tells the model to use it. Its real use is later, as prompt text for the sheets
   (stage 41) and the storyboard frames (stage 43).
2. **There is a second art style setting one step later.** Sheets has its own 화풍 기준 panel (reference images and
   style rules). Nothing on either page mentions the other.
3. **Sheets and frames can use different styles.** Both fall back to the brief's style, but each looks somewhere else
   first: sheets at the project's chosen style, frames at the Image Generator setting. A project that has one of
   those can draw its sheets in one style and its frames in another.
4. **A change there does not reach the current work.** The style is stored on the script run, so a new value needs a
   new, paid script run before any picture can use it.

Genre, which does belong with a script, is not shown on this page. It is chosen in Story setup (stage 1) and already
sent in the brief (`buildBrief`), but the PD cannot see which genre the script will be written with.

## Proposed outcome

- The Script step no longer asks for an art style.
- The Script step shows the genre from Story setup, read-only, with a way to go there and change it.
- The art style text is set on the Sheets step, next to 화풍 기준. It is saved once for the project.
- When that value is set, sheets and new storyboards both use it, ahead of every older source.
- Changing it does not need a new script run.
- A project where nobody sets it draws exactly as it does today.

## Affected users and systems

- Users: PD.
- Pipelines and project types: RC3 only. Pipeline A never reads the new value.
- Stages: Script (40), Sheets (41), Storyboard (43).
- Frontend: `Rc3Script/index.tsx`, `utils/brief.ts`, `hooks/useRc3Sheets.ts`, `steps/Rc3SheetsStep.tsx`,
  `components/StoryboardSection.tsx` (source label), `services/firestore/types.ts`, `public/translations.csv`.
- Backend: `core/rc3_storyboard.py` (`resolve_image_settings`) and its caller in `services/firestore.py`.
- Data: one new optional field on `projects/{id}/settings/pipeline`. No migration.
- Prompts: no prompt file changes.

## Constraints

- The brief keeps its `style` key, always filled. It is part of the delivered RC3 package's brief
  (`data/brief.example.json`).
- Genre keeps one home, `pipelineSettings.genreHint`. The Script step must not hold a second, editable copy.
- The page must not claim that genre shapes the script: no RC3 prompt refers to it yet.
- Existing runs, sheets, storyboards and frames are not changed, redrawn or marked outdated.
- New UI text goes through `t()` and `public/translations.csv`.

## Out of scope

- A prompt rule that makes the script follow the genre. This is a prompt decision for the product owner
  (joonghoshin-ux) and needs its own intent.
- Style presets or a style picker for RC3.
- Changing how the 화풍 기준 images and rules work, or when frames receive them.
- Applying a new style to an existing storyboard.

## Measurement

On sandbox:
- New project: the Script step shows the genre and no art style field. Set a style on Sheets, draw one sheet and make
  a storyboard: the sheet prompt and the storyboard's `imageSettings.stylePrompt` contain the same text, with no new
  script run.
- Existing project with no new value set: a sheet prompt and a new storyboard's `imageSettings` are the same before
  and after the change.

## Open questions

- ~~Does the product owner agree to take 화풍 off the Script step?~~ Yes: the product owner (joonghoshin-ux)
  requested this change (confirmed 2026-12-17).
- Is the Korean wording in spec §4 right? (PD)
