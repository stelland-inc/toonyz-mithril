# Intent: Multi-shot clip prompts never reach Seedance

- **Author:** Rafi Ramadhan
- **Issue:** #988
- **Type:** bug
- **Status:** accepted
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

Observed (reproduced offline, 2026-10-31): a rule-compliant `shot_count=2` output (`shots_a-d`
filled, `dynamic_description_a-d` empty) run through `build_direction_analysis_result` and
`assemble_video_prompts` stores no shot field, clears the beats, and assembles a `legacy` prompt
with an empty camera line on every variant:
`Action: … Camera:  Setting: … Style & Mood: …`. Not yet seen on a real run: whether Gemini
actually leaves `dynamic_description_X` empty. If it fills both, `Camera:` has text but the shots
are still missing.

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
  video job `prompt_source`. No stored Direction Analysis doc is multi-shot yet (see
  Measurement), so there is nothing to backfill.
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
Baseline (sandbox, 2026-10-31, `scripts/audit_multi_shot_prompts.py`, newest Story Adaptation
job of 80 projects over 120 days, both flags on):
- 3 of 2,063 adapted clips (0.1%) have `shotCount: 2`; 400 (19.4%) are split clips. Most
  two-shot scenes change subject, so splitting takes them. The bug is real but rarely hit.
- None of the 3 has a storyboard (projects `HPWUgYOkx1ljPBhAyTuU`, `o53AMbRqrxomCSIxN1Sr`,
  `oY06CfZMfVVjZLc5ppYD`), so no stored Direction Analysis doc or video job shows the defect.
  Prod is in the same state (originator) and was not read.
- The defect itself is confirmed by the offline repro under Problem; that repro becomes the test
  fixture.

Done means: on one sandbox `shotCount: 2` clip run through Storyboard and Direction Analysis
(paid LLM calls, plus one Seedance render to see the sent text), the sent prompt
(`resolved_prompt` else `prompt` on the video job) shows both shots, `prompt_source.format` is
multi-shot, and a clip that is not multi-shot has unchanged text. The same run answers whether
Gemini leaves `dynamic_description_X` empty.

## Open questions
- ~~Keep same-subject cuts in one clip, always split, or drop the second shot?~~ Answered
  (originator, 2026-10-31): keep one clip with a cut inside it, the deployed setting.
- ~~What does the multi-shot prompt carry besides the two shot lines?~~ Answered (originator,
  2026-10-31): `Shot 1:` / `Shot 2:` lines (action + camera, shot 2 opens with
  `Cut to [size], [angle]`), then one shared `Setting:`, `Style & Mood:`, `Lighting:` and
  `Avoid:` for both shots. `Avoid:` must not list `cuts` (`ALWAYS_AVOID`,
  `core/direction_beats.py:28`), which would contradict the cut.
- ~~How many clips already have `shotCount: 2`, and do they need a Direction Analysis
  re-run?~~ Answered: 3 on sandbox, none with a storyboard, so nothing to re-run or backfill.
