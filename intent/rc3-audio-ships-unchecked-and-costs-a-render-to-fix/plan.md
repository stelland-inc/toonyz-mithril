# Plan: Audio V5, audio QA and targeted re-voice

Source: intent/rc3-audio-ships-unchecked-and-costs-a-render-to-fix/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_AUDIO_QA_ENABLED` | off | each finished clip with audio, and each cut, gets an `audioQa` record (ffmpeg only, warn-only) |
| `RC3_REVOICE_ENABLED` / `NEXT_PUBLIC_RC3_REVOICE_ENABLED` | off | the clip card's "Re-voice the line"; the clip job's `revoice` mode |

## Audio QA: `app/core/rc3_audio_qa.py`

- **One ffmpeg pass:** `ebur128=peak=true`, `astats` (overall only) and `silencedetect=n=-45dB:d=0.5`.
  - `parse` reads stderr in ffmpeg 7.1's format (checked on 2026-11-14 against a tone, a gap and a hard clip).
  - It returns integrated LUFS, LRA, true peak, peak level, RMS, flat factor, duration and silences. A silence that runs to the end is closed at the duration.
- **Clip checks** (`clip_checks`):
  - true peak above −1 dBTP (warn);
  - clipping: a peak at ≥ −0.1 dBFS with a flat factor > 1 (fail);
  - for a voiced clip:
    - ≥ 90 % silent (fail);
    - quieter than −35 LUFS (warn);
    - the last word ending < 0.1 s before the clip end (warn, test 10);
    - the shipped attempt's character error rate > 0.15 (warn), read from the lip-sync report: the shipped audio's when V4 measured it, else Seedance's.
- **Cut checks** (`cut_checks`): loudness more than 1 LU from the master target (only when the master pass ran), true peak, and clipping.
- **Record** (`record`, audit §7.5): `{checks[{kind, level, value, target, message, action}], level, measuredAt, tool, calibrated: false, error}`. The level is the worst check's, and a measurement error is recorded, never raised.
- **Where it runs:**
  - in the clip handler, after the clip is uploaded, when it ships a line or Seedance audio;
  - in the cut handler, after the master pass;
  - on a re-voiced draw.

## Re-voice

- **Request.** `Rc3ClipJobSubmitRequest.revoice` and `revoice_reason` become the job fields `rc3_revoice` and `rc3_revoice_reason`.
- **`JobQueueService._create_rc3_revoice_job`:**
  - **Refusals:**
    - `revoice_disabled` without the gate;
    - `revoice_unavailable` unless the clip is `done` and has a `rawVideoKey`;
    - `revoice_running` while one is queued or running.
  - **The clip doc is never set to `queued`.** Only its `revoice` field tracks the job, so the clip stays done with its video.
- **Handler** (`process_rc3_clip` → `_revoice_job` → `_revoice_in`):
  1. **Voice the line.** `rc3_lipsync.prepare` voices it with today's voice, delivery, language and dictionary, so V1–V4 apply. Cached TTS is reused when nothing changed.
  2. **Download.** The stored raw render and the old lip-sync report are downloaded.
  3. **A synced clip** runs `lipsync_dialogue.check_render` on the raw render. This is the loop's own attempt checks, always verified, with V4 alignment when its gate is on: warp, swap, re-measure, evaluate.
  4. **A failure, or a fallback clip,** gets the line laid like the fallback: at the closed-mouth lead, or at the render's speech onset from the old report. It is timed with `placed_timing`.
  5. **Ship.** The new video, report and timing ship as a new draw. The previous draw goes to `history` with `costUsd: 0.0` and `revoiced: true`.
     - The clip's own cost is unchanged: the render is the same, so the plan's spend does not count it twice.
     - `rawVideoKey` is unchanged.
  6. **Record.** `revoice: {status: done, jobId, reason, at}`, plus `audioQa` with its gate.
  7. **On any failure:**
     - only `revoice: {status: failed, error}` is written;
     - the job fails;
     - the clip's video, status and timing are untouched.
  8. **No Seedance call** is made. The cost is TTS and STT (and alignment), booked as before.
- **Frontend:**
  - **Request:** the submit proxy forwards `revoice` and `revoice_reason` only for a re-voice, and `useRc3ClipOrchestrator.submitJob(shotId, chain, {reason})`.
  - **Clip card:**
    - "Re-voice the line" (with the flag, on a done clip with a raw render, disabled while one runs);
    - its status (queued, running, done, failed with the error);
    - the audio QA line.
  - **Cut card:** the audio QA line.
  - **`AudioQaLine`** shows the worst level and each check that is not ok, translated.

## Not done

- **Speaker similarity against the Voice Bible references:** this needs a local speaker-embedding model (for example ECAPA) the backend does not ship. The record's `kind` list has room for it, and it is the next step for tests 1, 2, 4 and 12.
- **A delivery check by an audio-capable model:** optional and paid.
- **Re-voicing clips without a raw render** (made before lip-sync): those need a Redo.
- **Calibration:** every threshold is the audit's initial one, and stays warn-only until PD labels exist (batch 6 method).

## Verification

- **Backend:** full suite 3,977 passed; 8 failures, the same known environment failures as before. `tests/test_audio_v5.py` (new, 11) covers:
  - real ffmpeg output parsed;
  - the clip checks (truncation, intelligibility, clipping, quiet, silent, unvoiced);
  - the cut checks with and without a target;
  - the record and line CER;
  - the clip QA with the gate, without it, and on a measurement error;
  - the cut QA against the master target;
  - re-voice refusals and the queued job that leaves the clip done;
  - a synced re-voice with no Seedance call, history at $0 and the cost unchanged;
  - the fallback placement (talking onset and closed-mouth lead);
  - a failed re-voice that keeps the clip.
- **A bug found and fixed by the tests:** a 0.0 dB peak (the clipped case itself) was read as missing.
- **Real ffmpeg 7.1:** `run_measure` on a 3 s clip (2 s tone, then silence) found the silence from 2.0 to 3.02 s, −30.2 LUFS, and true peak −25.4 dBTP. A last word at 2.95 s was flagged as truncation.
- **Frontend:** full suite 2,550 passed; `tsc` and ESLint are clean, and the translations are valid.
- **QA (paid), audit §11:**
  - **Test 10:** the ep.1 cut with the master pass: ±1 LU of the target and true peak ≤ −1 dBTP. Every voiced clip's last word ends ≥ 0.1 s before its end, and CER ≤ 0.15.
  - **Test 13:** re-voice one line after a voice change in the Voice Bible. Hash every other clip's audio; only the target changes, and no Seedance task is created.
