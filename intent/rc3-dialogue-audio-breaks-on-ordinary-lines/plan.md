# Plan: Audio V0, reliability of RC3 dialogue audio

Source: intent/rc3-dialogue-audio-breaks-on-ordinary-lines/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_AUDIO_FIXES_ENABLED` | off | items 1–5 below (RC3 only) |
| `ELEVENLABS_STT_MODEL` | `scribe_v1` | STT model; `scribe_v3` also takes secondary languages |
| `ELEVENLABS_STT_USD_PER_HOUR` | 0.20 | estimate booked for STT |
| `RC3_SOUND_MODEL` | `eleven_text_to_sound_v3` | sound bed and Foley model (v2 is removed on 2027-03-01) |
| `RC3_MASTER_LOUDNESS_ENABLED` | off | two-pass master loudness of the final cut |
| `RC3_MASTER_LUFS` / `_TRUE_PEAK` / `_LRA` | −16 / −1.5 / 11 | master targets |

## Changes

1. **Language.**
   - `app/core/speech_language.detect` returns the primary language (more Hangul → `ko`, else `en`) and a secondary one when the other script has at least 2 letters.
   - `stt.transcribe_words(language_code=None)` lets Scribe detect the language. `secondary_language_codes` is sent only to `scribe_v3`.
   - `v3_line(language=…)` transcribes in the line's language and caches the transcript under `{hash}.{lang}`.
   - The loop's STT (`_transcriber`) uses `Prepared.language`.
2. **Korean tags.** `delivery_tag(..., english=True)` with the gate, in `prepare` and `measure_lines`.
3. **Mismatch.** `LipsyncParams.render_on_mismatch` (with the gate) renders once and finishes `fallback / ref_mismatch` with the render, instead of `skipped` with no clip.
4. **Refused submit.** When a submit with reference audio is refused, `render()` resubmits `_without_audio(...)`: speaking instruction removed, `NOBODY_SPEAKS` appended, no reference, `generate_audio=False`. It returns `moderation=True`, and the loop now keeps that render as the clip to fall back on.
5. **Placed fallback.**
   - `_speech_onset` takes the onset from the last checked attempt's Seedance words, else one transcript of the render, else 0.
   - `plain_mux(delay_sec=…)` → `build_mux_args(..., delay_sec)` uses `adelay`.
   - `placed_timing` transcribes the v2 line and shifts it by the onset to get `dialogueTiming`, so captions and J/L cuts work on fallback clips.
6. **Retries.** `app/core/http_retry.send_with_retries` (3 tries, 1 s then 3 s) on 429/5xx, timeouts and transport errors. Used by TTS, STT, sound and music.
7. **Rate limit.** Sound and music calls take the `elevenlabs` slot.
8. **STT cost.** Booked in the RC3 clip path (`book_stt`: wav bytes / 32,000 = seconds; line transcripts by their last word end).
9. **Sound model.** `rc3_sound.sound_model()` from the setting; the cache key includes the model.
10. **Master loudness.**
    - `app/core/loudness`: measure → normalise (linear, measured values) → the second pass's report.
    - `rc3_cut_generation._master` after the sound pass; fail-open.
    - The cut stores `loudness` (before, after, target, mode, error), and the cut card shows it.
11. **Stale texts fixed.** The Foley docstring in `rc3_sound_plan.py`, and the "listed only" label in the staging panel.

## Files

**Backend:** app/core/{speech_language,http_retry,loudness}.py (new); app/core/dialogue_mux.py; app/services/{stt,tts}.py; app/workers/handlers/{rc3_lipsync,lipsync_dialogue,rc3_clip_generation,rc3_cut_generation,rc3_sound}.py; app/core/rc3_sound_plan.py; app/config.py. Tests: tests/test_audio_v0.py (new, 15); test_stt, test_rc3_sound, test_rc3_foley, test_rc3_speech_timing, test_rc3_series, test_rc3_lipsync_voice, test_video_lipsync_stage (fakes and expectations).

**Frontend:** `Rc3Cut.loudness?`; the cut card line; translations `rc3_cut_loudness*`; the Foley label.

## Checked without paid calls

Real ffmpeg 7.1:
- **Before:** a quiet cut measured −62.9 LUFS.
- **After:** an independent measurement read −16.04 LUFS integrated and −13.2 dBTP true peak.
- **Mode:** the pass ran in linear mode.
- **Streams:** the video was copied (h264, 10.0 s) and the audio came out at 48 kHz.

## Not done

- **TTS `language_code`:** v3 support is undocumented, and it would change the audio.
- **TTS price per model:** depends on the account plan; it is a decision.
- **Pipeline A:** keeps its fixed `"kor"` STT. The gate is RC3 only.

## Verification

- **Backend:** V0 tests 15 passed. Full suite 3,900 passed; 8 failures, the same known environment failures as before.
- **Frontend:** full suite 2,532 passed; `tsc` and ESLint clean; translations valid.
- **QA (in A3, with a valid ElevenLabs key):**
  - one English line and one mixed line;
  - one forced reference mismatch;
  - a fallback clip has `dialogueTiming` and captions that follow the voice;
  - a mastered ep.1 cut measures −16 ± 1 LUFS and ≤ −1.5 dBTP.
