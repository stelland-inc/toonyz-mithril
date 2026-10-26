# Intent: A clip cannot leave out a character's sheet when the sheet works against the shot

- **Author:** Rafi Ramadhan
- **Issue:** #975
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-10-26

## Problem
Every character or item a clip features is sent to Seedance with its design sheet. Most of
the time that is what keeps the look right (#962/#964/#967). But in some shots the sheet
pulls the video the wrong way: the model draws the character the way the sheet shows it,
full size and fully visible, when the story needs it small, half-hidden or fading out.
There is no way for one clip to say "not this sheet here".

Source: manual production pilot of 〈The Guardian of the Four Gods〉 ep. 1 (Higgsfield,
10/16–10/23), feedback log 2026-10-23 (not in the repo), sections 2 and 7, rule R11.
- The monster's sheet was attached to the last shot. The model drew the monster huge, an
  "eyeball wall" over the whole background. The story needs it defeated and gone (worker:
  "Baek Eunho defeats the monster, so it must vanish completely").
- Fix (G5-C v2): sheet removed, monster limited by text only, "a SMALL round clump… no
  bigger than their heads. Only three or four tiny eyes… does not grow". Result: monster
  barely visible, used as the last cut.

What Mithril does, from the code:
- `selectReferenceSheets` (`src/components/Mithril/shared/referenceSelection.ts`) takes the
  clip's `focusCharacter` and `charactersFeatured`, then any other sheet the prompt text
  names. The WebnovelTrailer submit sends all of them, up to 9 images.
- #965 already knows some shots hide a face on purpose: for `patternBeat`s like
  `without_face` or `key_object_withheld`, Direction Analysis gets no roster and writes no
  `{ID}` placeholder (`WITHHELD_REVEAL_MARKERS`, `app/core/reference_binding.py`). The
  submit path does not read `patternBeat`, so those clips seem to still carry the sheet
  of the character they hide. Not yet confirmed on a real submit.

## Proposed outcome
1. A clip can go to video without a given character's sheet, while the character stays in
   the clip's story and roster.
2. Clips where a sheet works against the shot (a character that must look small, hidden,
   fading, or seen only as a shape) render the way the story asks more often than today,
   by PD review on the same clips.
3. Clips where the sheet helps (ordinary appearances) are unchanged.

## Affected users and systems
- Users: PD (decides or reviews), creators
- Pipelines and project types: text-to-video, all types ending in WebnovelTrailer; NSFW
  variants
- Stages: `story-adaptation` or `direction-analysis` (whichever knows the shot's intent),
  WebnovelTrailer video submit
- Backend: reference binding at submit (`app/core/reference_binding.py`)
- Frontend: `shared/referenceSelection.ts`, WebnovelTrailer submit
- Data: possibly a per-clip field; old clips without it must behave as today
- Prompts: possibly, if the model is asked to mark such clips; lockfile applies

## Constraints
- Default stays "send every featured sheet"; leaving one out is the exception.
- Any automatic decision behind a gate, default OFF.
- Must not break #964's binding: a sheet left out must also drop its `{ID}` placeholder,
  never leave "Image N" pointing at the wrong picture.
- Paid renders for the check: small fixed clip set, sized before spend.

## Out of scope
- How the character is described in text once its sheet is gone (the prompt wording).
- The variant-sheet bug where a clip gets the wrong age's sheet
  (`intent/character-variant-sheets-collapsed/`), a separate bug.
- Other pilot rules.

## Measurement
No baseline. First steps: (1) confirm on one real submit whether a `without_face`-type
clip carries the hidden character's sheet today; (2) count how often clips in sandbox
projects have a character that must look small, hidden or fading; (3) on a small set,
render with and without the sheet and have the PD judge blind which matches the story.

## Open questions
- Who decides to drop a sheet: the PD by hand per clip, or the pipeline from the shot's
  intent (e.g. #965's withheld-reveal beats)? (PD + Rafi)
- Is this common enough outside creature/monster shots to be worth building? (answered by
  the count)
- Should #965's withheld-reveal clips drop the sheet anyway, as a bug fix separate from
  this intent? (Rafi, after step 1)
