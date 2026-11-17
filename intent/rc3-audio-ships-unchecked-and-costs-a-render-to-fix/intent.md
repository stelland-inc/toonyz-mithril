# Intent: RC3 audio ships unchecked, and fixing one line costs a video render

- **Author:** mizan
- **Issue:** none yet (audio phase V5 of `docs/audit/MITHRIL_CHARACTER_VOICE_AUDIT.md` §10; §3.10, P7, acceptance tests 10 and 13)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-14

## Problem

1. **Nothing measures the audio of a clip or a cut before export** (audit §3.10).
   - There is no peak, clipping, silence or truncation check.
   - Technical QC records only whether an audio stream exists.
   - The master pass (V0) normalises loudness but does not judge it.
2. **The only fix for a bad line is Redo, which renders the video again** ($0.6–1.2 per clip). A new voice, a new delivery or a mispronounced name costs a whole Seedance render, and the new render can move differently.

## Proposed outcome

**Behind `RC3_AUDIO_QA_ENABLED`** (default off; free: ffmpeg only):

1. **Every finished clip with audio is measured** in one ffmpeg pass:
   - `ebur128` for integrated loudness and true peak;
   - `astats` for the peak level, flat factor (clipping) and RMS;
   - `silencedetect` for silences.
2. **The clip's checks are:**
   - true peak above −1 dBTP;
   - clipping;
   - a voiced clip that is mostly silent or far too quiet;
   - a last word ending within 0.1 s of the clip end (truncation);
   - the line's character error rate from the lip-sync report above 0.15.
3. **The cut's checks are** loudness off its target by more than 1 LU, true peak, and clipping.
4. **Recording.** The result is stored as an audio QA record (`audioQa`, audit §7.5) on the clip and the cut, and shown on their cards.
   - Each check has a kind, a level, the value, the target, a message and the action that fixes it.
   - Everything is warn-only and marked `calibrated: false`. Nothing is blocked.

**Behind `RC3_REVOICE_ENABLED`** (default off; costs TTS and STT, never Seedance):

5. **Re-voice a clip's line** from the clip card.
   - The line is voiced again with the voice, delivery, language and dictionary as they are now.
   - It is warped onto the clip's stored raw render with the same checks as the loop, and shipped as a new draw.
   - **Fallback clips:** a clip that shipped as a fallback gets the new line laid the same way (at the render's speech onset, or at the lead over a closed-mouth render).
   - **The previous draw stays in the history,** so the cut can still choose it.
   - **The clip stays `done`.** The re-voice runs beside it, and a failed re-voice leaves the clip as it was.
   - **Cost.** The render's cost is not counted again.

## Out of scope

- **Speaker similarity against the Voice Bible's references:** this needs a local speaker-embedding model the backend does not have. The QA record has room for it, and it is the next step for tests 1, 2 and 12.
- **A delivery check by an audio-capable model:** optional in the audit, and paid.
- **Re-voicing a clip that has no stored raw render** (clips made before lip-sync): it needs a Redo.
