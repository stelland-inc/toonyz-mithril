# Intent: CEO and PD can't A/B test how prompts refer to characters inside Mithril

- **Author:** Rafi Ramadhan
- **Issue:** #978
- **Type:** feature
- **Status:** draft
- **Date:** 2026-10-28

## Problem
CEO decision 10/27: compare two ways of referring to characters in the prompts that reach the
image and video models, through to video:
- **ID only:** `C_X`.
- **ID + appearance:** `C_X` with a short appearance description.

The CEO and PD want to run this comparison themselves in Mithril, on their own projects, and
judge the results by eye. Today they can't:
- **No per-project choice.** Prompt wording is fixed per deploy. Comparing means asking
  engineering to flip a flag between runs, and Direction Analysis auto-chains late, so the two
  formats can mix.
- **Copy project skips Story Adaptation.** `copyProject`
  (`src/components/Mithril/services/firestore/projects.ts:350`) does not copy
  `storyAdaptation/data` or its `parts`. A copy arrives without Stage 35 output or its approval
  (#901), so two copies can't start from the same adaptation, and their clips won't line up.
- **ID only breaks the video prompt.** The binder (`core/reference_binding.py`, #963) turns
  `{C_X}` into "from Image N". An ID-only beat reads "from Image 2 turns", with no subject.
- **Today is a mix of the two.** Storyboard image prompts use a bare `C_ID` (close to ID only).
  Direction Analysis beats use appearance + `{C_ID}` (close to ID + appearance, #965).

## Proposed outcome
- An admin (CEO/PD account) can set a project's character reference format to Default, ID only,
  or ID + appearance. The setting sits where Storyboard generation starts.
- Storyboard, the auto-chained Direction Analysis and video submit for that project follow the
  chosen format. Default is today's behavior, unchanged.
- Copying a project brings Story Adaptation and its approval along. Two copies of one project
  can each take a different format and regenerate the storyboard from the same adaptation.
- The project shows which format its current storyboard and video prompts were made with, so
  the person comparing knows what they're looking at.
- In ID only, a beat that names a character still has a subject in the final video prompt.
- The switch is temporary. It is removed once the CEO picks a format, and the winner becomes
  the default.

## Affected users and systems
- Users: CEO and PD (admin accounts) use the switch. Regular creators don't see it, and their
  projects don't change. Every user gets the copy fix.
- Pipelines and project types: text-to-video; `text-to-video`, `text-to-video-nsfw`,
  `webnovel-trailer(-nsfw)` (they share the prompts).
- Stages: `story-adaptation` (where Storyboard starts, the switch lives here), `storyboard`,
  `direction-analysis`, `image-gen`, `video-gen`.
- Backend: storyboard, storyboard derive and direction analysis prompt builders; the reference
  binder at video submit.
- Data: a per-project format value; `copyProject` gains Story Adaptation data, parts and
  approval. Projects without the value behave as today.
- Prompts: rule 3 slot text for Storyboard and Direction Analysis video (lockfile applies).

## Constraints
- Builds on #977. The format slot only exists with `COMMON_PROMPT_RULES_ENABLED` ON.
- Default (no value) is byte-identical to today.
- The binder change applies only to ID-only projects.
- New UI copy goes through `public/translations.csv` and typed `t()`; Korean first.
- Admin only: the switch is hidden from non-admin users.

## Out of scope
- Judging the results. Mithril offers no scoring sheet, blind setup or decision rule. The CEO
  and PD compare by eye.
- A side-by-side compare screen.
- The common rules themselves (#977); on-screen text and manga symbols (#973).
- Rolling the chosen format out as the default; that is the removal follow-up.

## Measurement
Done when an admin can copy a project twice, set ID only and ID + appearance, regenerate, and
get frames and video in both, each labelled with its format. The comparison's own result is
the CEO's call, not something this change measures.

## Open questions
- **ID + appearance wording:** the CEO's `C_X (appearance)` at the image stage, and today's
  appearance + `{C_X}` at video (the binder needs the braces). (CEO / PD)
- **Where the appearance text comes from:** the storyboard request already carries
  `characterAppearances` from the character sheets and master (`StoryAdaptation/index.tsx:1095`).
  Use that, or the model's own wording from the source? (PD)
- **Is the image-stage legend part of the format,** or the same for all? (PD)
- **Should copies keep Stage 35 approval,** including the original reviewer's ID? (product owner)
- **The prompt guide bans runtime A/B** (`guides/prompt-management.md:169`). Who signs off a
  temporary exception? (Rafi)
