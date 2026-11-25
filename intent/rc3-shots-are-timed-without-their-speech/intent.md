# Intent: RC3 shots are timed without their speech

- **Author:** mizan
- **Issue:** none yet (batch 10 of the production-workflow redesign; WR R3 "TTS before timing"; audio design `MITHRIL_AUDIO_LIPSYNC_DESIGN.md` §3.1, §4, root cause L3; roadmap P1-3)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

A shot's clip length comes from its scene's estimate, split equally across the scene's shots and snapped to an allowed length. The dialogue it carries is never measured when that length is chosen.

`check_plan` receives no measured audio. `AUDIO_MEASUREMENT_MISSING` is waived, so `SPEECH_DOES_NOT_FIT` can never fire.

The line is measured only when the clip is made: a line too long for its clip is skipped (`line_too_long`) and laid as narration. The shot that should have carried it was simply too short.

## Proposed outcome

Behind a default-off gate (`RC3_SPEECH_TIMING_ENABLED`, with the lip-sync gate):

1. **Measure first.** When the video plan is built, each job's spoken line (the same `job_line` the clip uses) is synthesized with:
   - the clip's voice (series voice when that gate is on);
   - the clip's tag (from the performance when that gate is on).

   It goes through the same cached v3 TTS, so the clip pays nothing again. A job without one known speaker, or any TTS error, is left out (fail-open).
2. **Fit.** A shot shorter than the shortest allowed length its line fits (the clip's own fit rule, `fits_duration`) is lengthened to it. The fill to the target runs after, as before. Shots are never shortened.
3. **Warn.** A line that fits no allowed length is a plan warning (`SPEECH_DOES_NOT_FIT`, with the shots), not a plan error. That clip plays the line as narration over closed mouths, as today. Splitting such a line is direction's job.
4. **Show.** Each dialogue shot's row shows the measured line, and the length it was lengthened from. The warning lists the shots that fit nothing.

## Out of scope

- **Dialogue on an episode timeline** (J/L cuts).
- **A PD delivery tag set after the plan:** it changes the TTS and its length at clip time. The fit is then rechecked at clip time, as today.
- **Feeding measured frames into `check_plan`.** The warning above replaces the package's hard error, so that one long line does not block the plan.
