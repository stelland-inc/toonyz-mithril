# Intent: Hard-to-generate clips are not flagged before video generation

- **Author:** Rafi Ramadhan
- **Issue:** #971
- **Type:** feature
- **Status:** draft
- **Date:** 2026-10-26

## Problem
The PD finds out that a clip was hard for the video model only after paying for the render.
Some kinds of shot fail more often: contact that starts with force, a prop changing state,
two characters who must hold a set position or eyeline, a location change inside one call,
something forming or vanishing, precise hand movement. Nothing marks these clips before
submit, so the PD cannot decide where to look first or where to rewrite.

Source: PM/planning document *Criteria for Judging Hard-to-Generate Scenes*, application
doc v1.0 / judging policy v0.1, 2026-10-23 (not in the repo). On the 19 cuts it was derived
from, flagging level 2 caught 5 of 7 problem cuts (precision 5/6). The doc says itself that
these numbers come from the same 19 cuts and are not performance on new titles.

What exists today does not cover it:
- `detect_hard_categories` (`app/prompts/scene_redirection.py`, #277) is a keyword list for
  *content policy*: sexual, death, battle. It runs on storyboard source text and only logs.
- The #298 rule forces a 2-clip split for transformation scenes, inside the storyboard prompt.
  It is not a flag the PD can see.
- None of the doc's input fields (`events`, `contact_phase`, `gaze_target`, `location_path`,
  `required_visible_beats`) exist on any document.

## Proposed outcome
1. Before the PD submits video, every clip in the `video-gen` stage shows a risk level
   (2 / 1 / 0, or "withheld"), the doc's codes that apply (A1, A2, B, C, E, F, and D if it
   can be computed), and the exact phrase from the clip text behind each code.
2. A clip whose text is missing, or whose tags cannot be backed by a real quote from that
   text, shows "withheld", never level 0.
3. The flag is advisory. It never blocks submit, changes a prompt, or splits a clip.
4. We have a measured answer to "does the level predict PD rejection on new titles?",
   as precision and recall at level 2 and at level ≥1, over a set fixed before generation.

## Affected users and systems
- Users: PD
- Pipelines and project types: text-to-video, covering `text-to-video`, `text-to-video-nsfw`,
  `webnovel-trailer`, `webnovel-trailer-nsfw` (anime-bg variants: see Open questions)
- Stages: `direction-analysis` (its output is the text that gets tagged), `video-gen` (where the flag shows)
- Backend: the direction-analysis job chain; one new LLM call
- Data: new fields on clip documents; clips with no assessment must still load and show nothing
- Prompts: one new backend prompt (registry + lockfile). No existing prompt changes.

## Constraints
- New gate defaults OFF; sandbox first.
- Warn-only. Same stance as the QA-loop judges (#684).
- The tagger must read the text the video model actually receives. Direction Analysis
  overwrites the video prompts, so storyboard text is too early.
- A failed or partial tagging result is never stored as level 0.
- Cost: one cheap LLM call per clip or per part. Exact cap TBD (Open questions).
- Must not fight `detect_hard_categories` / #277 redirection or the #298 split.

## Out of scope
- Rewriting flagged clips, comparing original vs. rewrite, and the essential-event check
  (doc §4 and stages 4–5). These are a later intent, only on a GO.
- Retry budget, attempt and cost-cap records (doc §3, stage 6).
- New shot-card fields on stage 35 (`events`, `required_visible_beats`, …).
- Image-to-video and video-to-video pipelines.

## Measurement
No baseline exists on new titles. Steps, in order:
1. Tag accuracy: the PD reviews tags on about 50 already-generated clips from sandbox
   (no renders needed). Report per-code precision.
2. Prediction: on a set of new-title clips fixed before generation, compare level against
   the PD's success / partial / failure verdict, using the doc's definitions.
3. GO for a rewrite intent only if level 2 beats the base rejection rate. Threshold TBD with PM.

Prior art: the grid retry gate was pulled after flash false-positived 10 of 12 rerolls.
Tag precision is the first thing to check, not the last.

## Open questions
- Is there a per-clip PD verdict (accept / reject + reason) in `video-gen` today, or does
  measurement need one? (engineering to check; PD/PM to agree the reason list)
- D: a clip has one `backgroundId`, so a location change inside a call is rarely visible in
  data. Drop D for now, or read it from the clip text? (PM)
- Multi-shot clips (`MULTI_SHOT_CLIPS_ENABLED`): one level per clip, or per shot? (PM)
- Include the deprecating anime-bg variants? (product owner)
- Which titles and how many clips make up the validation set, and who judges? (PM + PD)
- What GO threshold for step 3? (PM)
- Should the PM document be committed next to this intent so the spec can cite it? (PM)
- Originator suggests: start with an offline script over sandbox clips that outputs a CSV,
  and wire the detector into the pipeline only after tag precision holds up.
