# Intent: a silent, overlong cut is delivered

- **Author:** mizan
- **Issue:** none yet. This is roadmap task P0.4 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local). It covers VOX-03, VOX-04, VOX-05, DUR-04 and DUR-11, and root cause RC-08.
- **Type:** fix (changes business logic: a cut is no longer final by default)
- **Status:** draft
- **Date:** 2026-11-14
- **Approval:** the PD approved Phase 0 ("Mulai Phase 0"). The change sits behind `RC3_EXPORT_CONTRACT_ENABLED`, which is part of the `rc3.v1` profile.

## Problem

The 2026-11-13 final cut ran 80 s for a 60 s target and carried a silent audio track (−91 dB) under burned-in dialogue captions. It became the project's final video, and nothing checked it:

- **The package's final check had no caller.** `contracts.check_final` checks dialogue order, measured audio and truncation, but nothing called it.
- **The recorded length was computed,** from the plan's arithmetic, not measured from the file.
- **Silence was filled in.** Any clip without audio was filled with `anullsrc`.
- **Every finished cut became the final video** (`set_project_final_video`), and it downloaded automatically.

## Proposed outcome

1. **Every cut gets an export manifest** (`app/core/rc3_export_check.py`), written on the cut doc as `manifest`:
   - **Measured:** ffprobe gives duration, fps, size and whether there is audio.
   - **Length:** against the plan's target, with a tolerance of max(3 s, 10 %).
   - **Every dialogue beat of the script:** its shot, where it lands in the export (after trim and rate), whether it is truncated, and its mean volume by `volumedetect`. Audible means above −50 dB.
   - **`check_final`'s codes,** on a frame timeline built from the cut.
2. **Verdicts:**
   - `pass`;
   - `blocked`: dialogue not audible, dialogue left out, `FINAL_DIALOGUE_ORDER`, `SPEECH_TRUNCATION`, `FINAL_AUDIO_MEASUREMENT_MISSING`, or length out of tolerance;
   - `draft`: the PD chose a silent draft in P0.1.
3. **Only a deliverable cut becomes final.** A cut becomes the project's final video only when it passed, or when the PD accepts it with a written reason (`POST /rc3-cut-jobs/{id}/accept`, at least 10 characters). The acceptance is recorded as `manifest.override {by, reason, at, codes}`.
   - A silent draft never becomes final.
   - A blocked cut is kept and can still be downloaded, labelled "not final". It is not downloaded automatically.
4. **The cut doc's `durationSec` is the measured length.**
5. **The final-cut page shows the verdict and its reasons:** length, silent lines, left-out lines and cut-off lines. A blocked cut gets a reason field and "Accept as the final video".

## Out of scope

- **A watermark on silent drafts.** The verdict and label are the guard for now.
- **STT wording checks on the export** (QA V3).
- **Scene-cut, black-frame and caption-rule checks** (QA V7, V11, V12).
- **The project role check on accepting.** It comes with P0.3's authorization. Today only the job's owner can accept.
- **Pipeline A's export** (P3.3).
