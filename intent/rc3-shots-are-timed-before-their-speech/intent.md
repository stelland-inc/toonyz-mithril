# Intent: shots are timed before their speech

- **Author:** mizan
- **Issue:** none yet. Roadmap task P1.5 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local; RC-06).
- **Type:** feature (gated: `RC3_DURATION_PLANNER_ENABLED`, on in `rc3.v2`)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

The 2026-11-13 ep.1 targeted 60 s and planned 80 s.

- **No upper bound (DUR-01).** Nothing capped the plan total.
- **Flat lengths (DUR-07).** Each shot was its scene's estimate split equally.
- **Speech not measured first (DUR-02).** Speech was measured, if at all, after the shots were already timed.
- **Lines cut off (DUR-03).** Long lines were truncated by a 10 s cap, though Seedance takes 15 s.
- **Speed as the only fix (DUR-05).** The only tool was manual playback speed.
- **Korean lines rejected (VOX-07).** The reference word-count gate split Korean differently from STT.
- **No early signal (STY-16).** Nothing said "this cannot fit" before money was spent.

## Proposed outcome

1. **Script stage, warn-only.** The script records its speech load: the dialogue's spoken seconds and the scenes' estimates, against the target. `SPEECH_LOAD_HIGH` fires above 65 %.
2. **Plan stage.**
   - Every shot is timed from its speech first:
     - the measured TTS length where the plan measures lines;
     - otherwise an estimate from the text (Korean syllables, English words), marked `estimate` and warned as `SPEECH_ESTIMATED`.
   - Onset and tail are added on top.
   - One deterministic DP (`dp-v1`) picks render lengths of 4–15 s, so that the total is within max(3 s, 10 %) of the target with the least change from each shot's share.
   - A line is never given less than it needs.
3. **Honest verdicts.**
   - `fits`.
   - `over_infeasible`: the speech alone is over the target. It warns `DURATION_OVER_TARGET` and gives ranked remedies: drop or merge a shot with no speech, shorten a line, or raise the target.
   - `under`: even the longest shots fall short (`add_shots`).
   - A line longer than a 15 s clip blocks the plan (`LINE_LONGER_THAN_CLIP`, remedy `split_shot`). It is never truncated.
   - With measurement on, a voiceable line that could not be measured blocks the plan (`AUDIO_MEASUREMENT_MISSING`), unless the plan is a silent draft.
4. **No fitting by speed.** In RC3 the final cut hides the speed control and exports every clip at 1×.
5. **Korean references are matched by syllables** (within 10 %), not by whitespace words.

## Deviations from the audit design

- **Measurement stays where it is.** It runs only with `RC3_SPEECH_TIMING_ENABLED` and `RC3_DIALOGUE_LIPSYNC_ENABLED`, which are not in `rc3.v2`. Without them the planner times by estimate and says so.
- **Over-target warns.** The PD sees the remedies before any render and decides.
- **No clip-stage refit.** Re-measuring a rendered clip and refitting the changed shot waits for the export manifest's measurements.
- **The direction-stage shot-count range is unchanged.** It is still the batch-2 shot budget.

## Out of scope

- Applying a remedy from the UI. Remedies are listed; the PD edits the direction or the target.
- J/L cuts, captions and the edit decision list (P2.4).
