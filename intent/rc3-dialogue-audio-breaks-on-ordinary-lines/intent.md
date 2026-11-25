# Intent: RC3 dialogue audio breaks on ordinary lines and ships unmeasured

- **Author:** mizan
- **Issue:** none yet (audio phase V0 of `docs/audit/MITHRIL_CHARACTER_VOICE_AUDIT.md` §10, problems P2, P3, P5, P7, P8)
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14

## Problem

The character voice audit found failures in the dialogue path that need no new design to fix:

1. **Every line is transcribed as Korean.** `transcribe_words` defaults to `language_code="kor"` and no caller changes it (`app/services/stt.py:24`). An English line, or an English word in a Korean line, is transcribed wrongly.
2. **A transcript that does not match the text fails the clip.** If the line's transcript has a different number of words than the text, `run_lipsync` stops before rendering and RC3 fails the clip with `provider_error` (`lipsync_dialogue.py:150-155`, `rc3_clip_generation.py:758-759`). The transcript is cached, so it fails every time. #1009 decided that dialogue must never cost a clip.
3. **A Seedance refusal of the input audio fails the clip.** Pipeline A retries without the audio (`video_generation.py:413-434`); RC3 does not.
4. **The fallback ignores the picture.** When lip sync fails, the v2 line is laid at t = 0 over a render whose mouth moved on Seedance's timing, and the clip has no `dialogueTiming`. So captions cover the whole clip, and J/L cuts skip it.
5. **A Korean delivery tag reaches eleven_v3 as Korean.** `EMOTION_TAGS_EN` exists but is never used, so the model may read the tag aloud.
6. **No ElevenLabs call retries.** Sound and music calls also skip the shared rate limit, and STT is never booked.
7. **Loudness is set only when the optional sound pass runs.** Nothing measures the final cut's loudness or true peak.
8. **`eleven_text_to_sound_v2` is removed on 2027-03-01.** The sound bed and Foley use it.

## Proposed outcome

**Behind `RC3_AUDIO_FIXES_ENABLED`** (default off; RC3 only):

1. **Each line's language** is detected from its script (Hangul vs Latin).
   - STT gets that language, plus the other one as `secondary_language_codes` when both appear and the STT model is Scribe v3.
   - The STT model is a setting (`ELEVENLABS_STT_MODEL`, default unchanged).
   - The line transcript cache is keyed by language too, so an old Korean transcript is not reused.
2. **A mismatched line transcript renders once and falls back** instead of failing the clip.
3. **A refused submit with reference audio is retried once without audio**, and the speaking instruction is replaced by "Nobody speaks…". The run then falls back.
4. **The fallback line is laid at the moment the render starts speaking** (the first word Seedance's own audio has, or 0 when it has none), and the clip gets `dialogueTiming` from the line's words shifted to that moment.
5. **A Korean delivery tag is mapped to English** before it reaches eleven_v3.

**Always** (no change to output unless a call fails):

6. **Retries.** ElevenLabs TTS, STT, sound and music calls retry twice with backoff on 429, 5xx and timeouts.
7. **Rate limit.** Sound and music calls take the shared ElevenLabs rate-limit slot.
8. **STT cost.** STT in the RC3 clip path is booked as an estimate ($0.20/h).
9. **Sound model.** The sound model is a setting, defaulting to `eleven_text_to_sound_v3`. The sound bed and Foley are already gated off, and their cache key includes the model.

**Behind `RC3_MASTER_LOUDNESS_ENABLED`** (default off):

10. **Master pass.** The final cut gets a two-pass loudness normalisation to a target (`RC3_MASTER_LUFS`, default −16 LUFS integrated; `RC3_MASTER_TRUE_PEAK`, default −1.5 dBTP). The measured result is stored on the cut (`loudness`) and shown on the cut card.

## Out of scope

- `language_code` for TTS: v3 support is undocumented, and it changes the audio and its cache.
- Per-model TTS pricing: depends on the account's plan; a decision, not code.
- Everything from V1 onwards in the audit.
