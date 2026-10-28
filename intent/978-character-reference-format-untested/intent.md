# Intent: No measured answer on how image and video prompts should refer to characters

- **Author:** Rafi Ramadhan
- **Issue:** #978
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-10-28

## Problem
CEO decision 10/27: compare two ways of referring to characters in the prompts that reach
the image and video models, run through to video inside Mithril on Episode 1.
- **Test A, ID only:** `C_X`.
- **Test B, ID + appearance:** `C_X (appearance)`.

Today's format is neither. Storyboard `imagePrompt*` uses a bare `C_ID` (close to A), and the
Stage 9 legend matches it to the sheets. Direction Analysis `beats[].action` uses
appearance + `{C_ID}` (close to B, #965). Nobody has measured which one renders two or more
characters better.

What blocks a fair run today:
- **No per-project prompt switch.** Prompt gates are deploy-wide. Running two arms means
  flipping a flag between runs, and Direction Analysis auto-chains late, so arms can mix.
- **The rule 3 slot exists but nothing feeds it.** #977 added
  `render_common_rules(stage, character_slot)` (`app/prompts/common_rules.py:184`), and it
  renders only when `COMMON_PROMPT_RULES_ENABLED` is on. No caller passes a slot.
- **Copy project skips Story Adaptation.** `copyProject`
  (`src/components/Mithril/services/firestore/projects.ts:350`) copies `settings/pipeline`
  but not `storyAdaptation/data` or its `parts`. A copy arrives without Stage 35 output or
  its approval (#901), so the arms can't share one adaptation and their clips won't line up.
- **Test A breaks the video prompt as worded.** The binder (`core/reference_binding.py`,
  #963) turns `{C_X}` into "from Image N". An ID-only beat reads "from Image 2 turns", with
  no subject. A bare `C_X` without braces reaches Seedance raw. The CEO's Test B wording has
  no braces either.
- **PropDesigner reads the storyboard.** Prop and character detection takes the storyboard
  scenes as input (`api/generate_prop_sheet/detect`), and Storyboard is where the arms
  differ.

## Proposed outcome
- Two sandbox projects, copied from one Episode 1 project after `bg-sheet`, share the same
  Story Adaptation, character sheets, prop sheets and backgrounds. They differ only in the
  rule 3 slot. Each arm reruns `storyboard` (and the auto-chained `direction-analysis`),
  then `image-gen` and `video-gen`.
- The arm is fixed per project, so a late Direction Analysis job can't run with the other
  arm's text.
- In Test A, a beat that names a character still has a subject in the final video prompt.
- The PD scores every clip with two or more characters blind, frames and then video, as
  O/X for: swapped character (wrong speaker, flipped left/right), character count, and
  sheet match. Plus two checks that the common rules hold: no ID in dialogue, no banned
  words.
- The decision is recorded on #978: switch to A only if A clearly wins. A tie means B
  (video already runs it).

## Affected users and systems
- Users: PD (runs and scores), CEO (decides).
- Pipelines and project types: text-to-video; `text-to-video` (test project). The NSFW and
  trailer variants share the prompts but aren't tested.
- Stages: `story-adaptation` (copied, not rerun), `storyboard`, `direction-analysis`,
  `image-gen`, `video-gen`; `prop-designer` / `bg-sheet` run once in the source.
- Backend: storyboard, storyboard derive and direction analysis prompt builders; the
  reference binder at video submit.
- Data: a per-project arm value; `copyProject` gains Story Adaptation data, parts and
  approval state. Projects with no arm value must behave exactly as today.
- Prompts: the rule 3 slot text for the Storyboard and Direction Analysis stages (lockfile
  applies).

## Constraints
- Sandbox only, on the client's Episode 1 project. Nothing changes in prod.
- No arm set means today's behavior, byte-identical. Any new gate defaults to OFF.
- Both arms run with `COMMON_PROMPT_RULES_ENABLED` and reference binding (#962) ON.
- The binder change for Test A must not touch projects without an arm.
- No hard cost cap: render every clip with two or more characters in Episode 1, for each
  arm (Seedance about $0.61 per 5s clip).

## Out of scope
- The common rules themselves (#977).
- On-screen text and manga symbols (#973).
- A third arm for today's mixed format.
- Rolling the winner out to prod; that is a follow-up once the decision is recorded.

## Measurement
No baseline. Per-clip O/X table for A and B on the same clip list. Episode 1 probably has
about 10 clips with two or more characters (count not yet taken). One run per arm is
directional, not conclusive.

## Open questions
- **Rerunning Storyboard in the copies may rename background and prop references**, leaving
  some clips without a matching sheet. Is that acceptable, or must the rerun keep the
  source's IDs? (Engineering checks the rate; PD decides.)
- **What counts as "clearly wins"?** For example, a gap of 3 or more clips on the swap score.
  (CEO)
- **Test B wording:** `C_X (appearance)` or appearance + `{C_X}` as at video today? Braces
  decide whether the binder sees it. (CEO / PD)
- **Where does the appearance text come from:** the sheet description, or the model's own
  wording? (PD)
- **Is the Stage 9 frame legend part of the arm,** or the same in both? (PD)
