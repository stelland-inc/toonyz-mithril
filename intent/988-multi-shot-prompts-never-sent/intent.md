# Intent: Multi-shot clip prompts never reach Seedance

- **Author:** Rafi Ramadhan
- **Issue:** #988
- **Type:** bug
- **Status:** draft
- **Date:** 2026-10-31

## Problem
`MULTI_SHOT_CLIPS_ENABLED` and `CLIP_SPLITTING_ENABLED` are both on in sandbox and prod
(code default OFF for both; originator, 2026-10-31). So Story Adaptation splits a two-shot scene
whose subject changes into two clips, and keeps a same-subject two-shot scene as one clip with
`shotCount: 2` and a 12/15s duration (`story_adaptation_generation.py:617-625`, #667/#668, #686).
The issue's "nobody has hit this because the flag is off" is wrong: this is live. Direction Analysis then asks the model for
`shots_a-d` on that clip instead of `dynamic_description_a-d` (`MULTI_SHOT_RULE_TEXT`,
`prompts/direction_analysis.py:662`). The shots never reach the video provider:

- `build_direction_analysis_result` clamps `shots_a-d` but does not store them on the doc
  (`core/direction_analysis.py:52-53`); only `shots_a` is kept, as `final_shot` input.
- The one assembler from #987 has only `beat` and `legacy` branches; multi-shot clips go to
  `legacy` (`core/video_prompt.py:65-74`). The old Python `Shot 1: …, camera … Shot 2: …`
  renderer was deleted in #987 child 1, so the shot lines now exist nowhere.
- `PromptSource.format` allows only `beat | legacy` (`models/job.py:100`).

Observed (from code, not yet measured): a multi-shot clip is sent as a legacy prompt and renders as
one shot. Because the rule tells the model to write shots *instead of* dynamic descriptions, its
`Camera:` line is likely empty too.

Expected: the sent prompt describes both shots.

## Proposed outcome
- A `shotCount: 2` clip's prompt as sent to Seedance describes both shots, for every variant (A-D).
- The video job's `prompt_source` (#987) says the prompt is multi-shot.
- Every clip without `shotCount: 2` keeps byte-identical sent text.

## Affected users and systems
- Users: PD (renders that drop the second shot); dev (tracing)
- Pipelines and project types: text-to-video: `text-to-video`, `text-to-video-nsfw`, `webnovel-trailer`, `webnovel-trailer-nsfw`
- Stages: StoryAdaptation (sets `shotCount`), DirectionAnalysis, WebnovelTrailer (video)
- Backend: `direction_analysis` and `video` job types; `direction_analysis_generation.py`
- Data: storyboard clip `directionAnalysis` (`videoPrompts`, and whatever holds the shots);
  video job `prompt_source`. Existing multi-shot docs (sandbox and prod) hold no shots and cannot
  be backfilled without a Direction Analysis re-run. Prod data is due to be wiped before the #987
  deploy, so prod old docs may not matter.
- Prompts: `direction_analysis_video` text is not expected to change (lockfile applies if it does)

## Constraints
- Flag code defaults stay OFF; clips that are not multi-shot keep byte-identical text (#987 parity
  fixtures stay green).
- One assembler (#987): the multi-shot shape lives in `video_prompt.py`, not a second copy.
- Manual edits and CSV imports keep winning over Direction Analysis (#959).
- Sandbox first, then prod.

## Out of scope
- Choosing between multi-shot and clip splitting (`CLIP_SPLITTING_ENABLED`, #686/#689). Both
  already ship, branched on whether the subject changes; this intent only makes the multi-shot path work.
- Shots beyond 2 (`_MAX_MULTI_SHOTS`).
- Changing the multi-shot rule text or the beat format.

## Measurement
No baseline. First step: on sandbox, find or make a `shotCount: 2` clip and record its
Direction Analysis doc and the sent prompt (`resolved_prompt` else `prompt` on the video job).
Confirm the shot lines are missing and whether `Camera:` is empty. Done means the same check shows
both shots in the sent prompt and `prompt_source.format` is multi-shot, and a clip that is not
multi-shot has unchanged text.

## Open questions
- Confirm PD still wants same-subject cuts kept in one clip (the deployed setting, per PD's
  #686 addendum) rather than dropped or always split. (PD; not asked yet)
- What does the multi-shot prompt carry besides the two shot lines (Setting, Style & Mood,
  Lighting, Avoid)? (PD, then design)
- How many sandbox and prod clips already have `shotCount: 2`, and do they need a Direction Analysis re-run? (dev, measure step)
