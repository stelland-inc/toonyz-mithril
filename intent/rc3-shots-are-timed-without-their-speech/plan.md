# Plan: Speech-timed RC3 shots, behind a gate

Source: intent/rc3-shots-are-timed-without-their-speech/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Gate and cost

- **Gate:** `RC3_SPEECH_TIMING_ENABLED`. It has an effect only with `RC3_DIALOGUE_LIPSYNC_ENABLED` and an ElevenLabs key.
- **Cost:** one v3 TTS per dialogue line, booked as TTS credit. The clip's `prepare` hits the same cache (text, voice, model, tag), so a line is paid once unless the PD changes its delivery tag.

## Flow

In `rc3_video_request_generation`:
1. `shot_lengths` (unchanged).
2. With the gate on:
   - `rc3_lipsync.measure_lines(plan_jobs=build_plan(...)["jobs"])` returns `{shot: {lineSec, speaker, voiceId, text}}`;
   - then `rc3_video.speech_lengths(lengths, measured, durations, lipsync_stretch_max)` returns `(lengths, lengthened, too_long)`.
3. `fill_to_target` (unchanged; it only lengthens).
4. `build_plan`, `plan_errors` (unchanged).

`planWarnings` gets `SPEECH_DOES_NOT_FIT` when `too_long` is not empty. The plan doc stores:
- `speechTiming: {shot: {lineSec, lengthenedFrom}}`;
- `speechTooLong`.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/core/rc3_video.py | `speech_lengths` |
| app/workers/handlers/rc3_lipsync.py | `measure_lines` |
| app/workers/handlers/rc3_video_request_generation.py | measure, fit, warn, store |
| app/config.py | the gate |
| tests/test_rc3_speech_timing.py (new) | fitting on the 5/8/10 grid and the 4–10 budget lengths, never shortened, too long; measuring with the clip's voice and tag, skips and errors left out, no key; the plan lengthened and warned; nothing measured without the gate |

**Frontend**

| File | Change |
|------|--------|
| services/firestore/types.ts | `speechTiming?`, `speechTooLong?` on the plan |
| VideoSection.tsx + test | "lengthened from X s to fit its Y s line" / "line Y s (fits)" per shot; the warning |
| public/translations.csv (+ generated) | `rc3_video_speech_*` |

## Measurement (in the end-of-work QA run, step A3)

With a valid ElevenLabs key, on the batch 1 episode: no `line_too_long` skip remains for lines under the longest length. The PD checks that lengthened shots do not feel padded.

## Verification

- **Backend:** speech timing tests 4 passed.
- **Frontend:** VideoSection tests 65 passed; `tsc` and ESLint clean; translations valid.
