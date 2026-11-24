# Intent: RC3 line timing is guessed by speech recognition, and lip sync has no evidence

- **Author:** mizan
- **Issue:** none yet (audio phase V4 of `docs/audit/MITHRIL_CHARACTER_VOICE_AUDIT.md` §10; §3.5, §9.2–9.4, acceptance test 6)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-14

## Problem

1. **Every word time comes from speech recognition**, even though the text is known.
   - Scribe STT is used for the TTS line, for Seedance's audio, for the shipped audio and for the fallback line (`lipsync_dialogue._check_attempt`, `rc3_lipsync.v3_line`, `placed_timing`).
   - STT guesses the words and their count. That is why a line whose transcript has a different word count could not line up (P3; V0 only made it fall back).
   - It also gives no confidence for the timing it returns.
2. **The fallback keeps a mouth that moves on someone else's timing.** When the loop cannot sync, the line is laid over a render whose mouth moved to Seedance's own speech. V0 moved the line to where that speech starts; the words inside it still drift.
3. **The choice of lip-sync approach has no evidence.**
   - Seedance re-speaks; it does not play the supplied track.
   - Korean is not a documented Seedance 2.0 prompt language.
   - The dedicated lip-sync models document human faces only.

   The audit asks for a small paid probe on stylised RC3 frames before deciding between "Seedance re-speak + warp" (A) and "silent render + lip-sync model" (B).

## Proposed outcome

**Behind `RC3_ALIGNMENT_ENABLED`** (default off):

1. **ElevenLabs forced alignment** (known text + audio → words with a loss score) is the timing source:
   - for the TTS line;
   - for Seedance's audio once its words pass the check;
   - for the shipped audio;
   - for the fallback line.
2. **STT only verifies.**
   - It checks that Seedance said the line, and that the TTS line said the text. A tag read aloud fails there and falls back, as before.
   - On the shipped audio it is a sampled check, as before.
3. **Recording.**
   - The clip records where its timing came from (`alignment`, `stt` or `placed`) and the alignment loss.
   - It records the word onset errors the loop measured (median and 95th percentile), for acceptance test 6.
4. **Cost.** Alignment is booked at the STT rate.

**Behind `RC3_CLOSED_MOUTH_FALLBACK_ENABLED`** (default off; costs one more render on a fallback):

5. **Closed-mouth re-render.** When the loop cannot sync a talking render, the clip is rendered once more with every mouth closed.
   - The line is laid over that render at a short lead, with alignment timing. This reads as a line over a still mouth, never a mouth on the wrong words.
   - If the re-render fails, the V0 fallback stays.
   - The clip records which fallback it shipped.

**A probe script** (`mithril-backend/scripts/probe_lipsync_models.py`; paid; nothing runs without `--run`):

6. **What it does.**
   - It takes a manifest of silent renders and line audio, and sends each pair to sync.so lipsync-2 and Kling lip sync (fal).
   - It writes a JSON and HTML report with the outputs side by side, for the PD to judge.
   - **Default is a dry run:** it prints the plan and the estimated cost.
   - The closed-mouth fallback renders (above) are natural inputs for it.

## Out of scope

- **Switching the pipeline to option B:** that is the decision the probe informs.
- **A mouth check from vision against word times** (beyond the existing soft check): V5.
