# Spec: Lip-synced dialogue in the character's own voice

- **Issue:** #1009 (child of #799)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-05

Seedance clips only, single-speaker dialogue only, behind `DIALOGUE_LIPSYNC_ENABLED` (default
OFF). Covers the WebnovelTrailer video job and the RC3 clip handler. The existing Seedance
re-voice path (`SEEDANCE_REVOICE_ENABLED`, off everywhere) is removed. The #801 mux stays exactly
as it is and becomes the last-resort fallback.

---

## 1. Summary

When the gate is on and a Seedance clip has one speaker's line and a voice:

1. **Submit.** Seedance gets the line twice: written into the prompt
   (`…; the character speaks: {<line>}`), and as `reference_audio`, with `generate_audio=True`.
   This makes the mouth move to our words.
2. **Final audio.** ElevenLabs `eleven_v3` speaks the line in the assigned voice, with an
   emotion tag in front (`[angry] …`).
3. **Check the words.** Speech-to-text (ElevenLabs `scribe_v1`, word timestamps) confirms
   Seedance said the line.
4. **Warp.** The v3 line is fitted onto this clip's word timing with the seamless warp (§4), then
   swapped in for Seedance's audio.
5. **Checks.** Right line, every stretch within range, every word within 80ms, audio stream
   timestamps sane. On a miss, regenerate the clip (at most twice). After that, ship the silent
   clip and let the #801 mux run as today.

The clip that ships carries the warped ElevenLabs audio. Seedance's own audio is never shipped.

What the code showed:

1. **The WebnovelTrailer inputs are already there.** The frontend sends `revoice_dialogue`,
   `revoice_voice_id` and `revoice_dialogue_hash` on every Seedance submit and leaves the
   decision to the backend gate (`WebnovelTrailer/index.tsx:2876-2895`, `app/models/job.py:178-182`).
2. **`revoiceApplied` already means "don't mux".** On completion the frontend chains the #801
   audio-embed job only when `!update.revoiceApplied` (`index.tsx:1506`). It is written once at
   submit today (`video_generation.py`, `_stage_submit`).
3. **A muxed clip replaces the frame's video.** The audio-embed result repoints
   `videoUrl${variant}` / `s3FileName${variant}` to the muxed file (`index.tsx:1636-1680`). The
   preview and `video_assemble` read the frame's video and nothing else.
4. **The video job runs submit → poll → upload → complete in one task**
   (`video_generation.py:117-135`), so a regeneration loop can live server-side between poll and
   complete.
5. **The dialogue parser already separates the emotion.** `parse_dialogue` returns
   `text / speaker / emotion` (`app/core/dialogue.py:43-48,83`), e.g. `윤보해 [울먹이며]: …` →
   emotion `울먹이며`.
6. **RC3 shots know their lines.** A shot's `primary_beat_ids` point to script beats
   (`rc3_video.py:155-158`), and dialogue beats carry `text` and a speaker in `actor_refs`
   (`rc3_script.py:193-236`). RC3 has no voice mapping and no audio path: `generate_audio=False`
   (`rc3_clip_generation.py:281`).
7. **There is no speech-to-text in the backend.** It's new. `app/services/tts.py` sends only
   `text` and `model_id` (`eleven_multilingual_v2`).
8. **The Seedance provider already supports the request shape.** `send_reference_audio` +
   `reference_audio_url` + `generate_audio` (`providers/seedance.py:126-165`), and refuses audio
   without `generate_audio`. The 1.8s minimum reference length is handled by padding in
   `video_generation.py:338-357`.

---

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **The lip-sync stage runs inside the clip job, between poll and complete.** One shared orchestration function is called from `video_generation.py` and `rc3_clip_generation.py`. | Finding 4. The regeneration cap is enforced server-side, survives navigation, and RC3 (which has no frontend chaining) gets the same path. No new job type, route or Taskiq task. |
| D2 | **Reuse `revoiceApplied` as the "already voiced, don't mux" signal, but set it at completion, true only when lip-sync passed.** | Finding 2: the frontend needs no new branching. Today it is set at submit; moving it to completion is what makes a failed lip-sync fall back to the mux automatically. |
| D3 | **The shipped file replaces the clip's video** (`video_url` / `s3_file_name` on the job, `videoRef` on the clip). The raw Seedance file is kept as `seedance_raw_s3_file_name`. | Finding 3: preview and assembly need no change. The raw file allows re-warping and debugging. |
| D4 | **The line goes in the prompt as a code constant:** `{prompt}; the character speaks: {{{spoken_text}}}`. It is appended at submit, after reference binding (#963 / #1005). | Run 1 of the probe: without it Seedance invented a line. It is a fixed suffix, not an LLM prompt, so it isn't a lockfile template (same as #1005 D11). RC3 stores it in `sentPrompt`. |
| D5 | **The Seedance reference is the existing `eleven_multilingual_v2` line** (#800 tts-cache, padded copy as today). **The shipped audio is `eleven_v3` with a tag.** | This is the configuration the probe tested. Using the v3 line as the reference too is plausible but untested; the validation set compares it (§7, arm R). |
| D6 | **Emotion tag:** a PD override `dialogueDelivery` on the clip if set; else the parsed emotion (finding 5) passed in brackets as written; else no tag. An empty tag is valid. | Intent decision 4. Whether v3 understands Korean bracket text (`[울먹이며]`) is unknown; the validation set measures Korean tags against an English mapping table (§7). The table is a code constant, not a prompt. |
| D7 | **Word check: same word count, and character error rate ≤ 0.15 against `spoken_text`** (punctuation and spacing removed). | The probe saw STT mishear one syllable (`감히` → `감이`). An exact match would regenerate good clips. 0.15 is a starting value, tuned on the validation set. |
| D8 | **Seamless warp, ported from the probe** (`seamless_segments`, fixed render-to-WAV-then-mux, silent `anullsrc` bed). Joins inside a phrase when the gap is < 150ms on both tracks, with a 10ms crossfade; splits at real pauses. | Probe: sentence level failed 1/3 at 120ms, word level stuttered, seamless was 60ms and sounded clean. The two ffmpeg traps (corrupt `start_time`, 0.54s offset) are fixed in the ported code and pinned by tests. |
| D9 | **Re-pace is measured on every clip. No constant correction anywhere.** | Intent constraint. It varied from 1.30x to 1.41x across identical runs. |
| D10 | **Checks (all must pass):** (a) D7 word check; (b) every piece's stretch within 0.70–1.35; (c) re-transcribe the shipped audio and compare every word start to Seedance's, ≤ 80ms; (d) audio stream `start_time` ≈ 0 and duration ≈ video duration. | Intent outcome 1–3. (c) is the only check that measures what ships; (d) catches what STT can't see. (c) runs on every clip for now; its sample rate is configurable for later. |
| D11 | **On a failed check, regenerate: resubmit the same request, up to 2 times (3 Seedance renders).** Then ship the raw clip as silent, `revoiceApplied=false`, and the #801 mux runs (WebnovelTrailer) or the handler muxes inline (RC3, §5). | Intent decisions 1 and 6. A moderation refusal on submit retries once without the audio and goes straight to the fallback, as the existing path does. |
| D12 | **Single speaker only.** WebnovelTrailer: the parsed speaker of the clip's line. RC3: all dialogue beats in `primary_beat_ids` share one speaker. Anything else skips lip-sync and takes today's path. | Intent decision 5. |
| D13 | **RC3 voice:** speaker entity ID → the character master or sheet `voiceId` for that glossary entry; if none, the same pool assignment as `voiceAssignment.ts`, ported to Python with the same hash so both sides agree. | Intent decision 3. Finding 6: RC3 has no mapping yet. |
| D14 | **Remove the old re-voice path:** `_try_attach_revoice_audio`, `seedance_revoice_enabled`. Keep its padding helper and its moderation retry. | Intent outcome. It ships Seedance's voice, which the probe ruled out. It is off everywhere, so nobody loses anything. |
| D15 | **One deploy-wide gate, `DIALOGUE_LIPSYNC_ENABLED`, default OFF.** | Intent constraint. Sandbox validation needs only a switch; a per-project setting can come later if the product owner wants it. |

---

## 3. Data

**Video job** (`app/models/job.py`, `JobDocument` and the status update), all optional:

| Field | Type | Meaning |
|---|---|---|
| `revoice_applied` | bool | Existing. Now set at completion: true only if lip-sync passed (D2) |
| `lipsync_status` | `"applied" \| "fallback" \| "skipped"` | Outcome. `skipped` = gate off, not Seedance, no line, or more than one speaker |
| `lipsync_attempts` | `{attempt, reason}[]` | One entry per failed render. `reason` ∈ `wrong_line`, `stretch_out_of_range`, `sync_over_80ms`, `stream_timestamps`, `moderation`, `error` |
| `seedance_raw_s3_file_name` | string | The unmodified Seedance render that was used |
| `lipsync_report_s3_key` | string | JSON in S3: transcripts, segments, stretch factors, word errors, costs |

**Clip** (WebnovelTrailer frame / Firestore clip): `lipsyncStatus`, `lipsyncAttempts` (for the
badge), `dialogueDelivery` (PD override tag, optional). **RC3 clip doc:** the same three fields,
plus `sentPrompt` now including the D4 suffix.

**S3:** v3 audio is content-addressed like #800, keyed by a hash of
`(spoken_text, voice_id, model, tag)` under `projects/{pid}/audio-embed/tts-v3-cache/`.
Transcripts of the reference line are cached by the same hash. Old clips and jobs have none of
these fields and load as today. No migration.

---

## 4. Backend

**Pure core** (`app/core/lipsync_warp.py`, no I/O; ported from
`scripts/probe_seedance_lipsync_remux.py` with its tests):
- `word_check(spoken_text, seed_words) -> (ok, cer)` (D7).
- `seamless_segments(ref_words, seed_words) -> segments` (D8).
- `build_warp_args(audio, out_wav, segments, duration)` and `build_swap_args(video, wav, out)`:
  render to WAV, then mux with `-c:v copy` (the same as `dialogue_mux.build_mux_args`).
- `evaluate(segments, shipped_words, seed_words, stream) -> list[reason]` (D10).
- `delivery_tag(override, parsed_emotion) -> str` (D6), plus the English mapping table.

**Services:**
- `app/services/stt.py`: `transcribe_words(audio_bytes, api_key) -> [{text, start, end}]`
  (`scribe_v1`, `language_code` from the dialogue language, word timestamps).
- `app/services/tts.py`: `synthesize_dialogue(..., model_id=…)` with a default that keeps today's
  behavior.

**Orchestration** (`app/workers/handlers/lipsync_dialogue.py`, a helper module, not a job type):
`run_lipsync(job_ctx, submit_fn, poll_fn, download_fn) -> LipsyncResult`. Per attempt: submit,
poll, download, transcribe Seedance, word check, synthesize or fetch v3 and its transcript, warp,
swap, re-transcribe, evaluate. Record credits for TTS, STT and every render (`credits.py`).

**`video_generation.py`:** `_stage_submit` attaches the reference audio and the D4 suffix when
`run_lipsync` applies (D12), replacing `_try_attach_revoice_audio`. Between `_stage_poll` and
`_stage_complete`, `run_lipsync` owns the remaining attempts and returns the file to upload.
`revoice_applied` and `lipsync_*` are written at completion.

**`rc3_clip_generation.py`:** the same call, with the RC3 line from the shot's dialogue beats
(D12) and the voice from D13. On fallback, RC3 muxes inline with
`dialogue_mux.synthesize_and_mux`, since it has no frontend chain. RC3 is the primary target
(revised 2026-11-09) and adds five rules, numbered D16–D20 in the plan:

- **D16:** the line is every dialogue beat across all of the plan job's `shot_ids`, in order.
  `UNKNOWN_SPEAKER` or no text means skip.
- **D17:** the v3 line is synthesized before submit. If `line_sec × stretch_max + 0.5s` exceeds
  `durationSec`, skip with reason `line_too_long`. The planned duration is never changed.
- **D18:** each render's `costUsd` goes into `history[]`, and the budget is checked before every
  regeneration. A hit means `fallback` with reason `budget`.
- **D19:** `providerTextCheck` (#1010) runs on `sentPrompt` without the D4 suffix.
- **D20:** a pass writes `dialogueTiming: [{beatId, startSec, endSec}]`, measured, for the package's
  final timeline.

`brief.audio_mode` stays `external` and `providerPrompt` is untouched; only `sentPrompt` changes.

**Config:** `dialogue_lipsync_enabled` (False, WebnovelTrailer), `rc3_dialogue_lipsync_enabled`
(False, RC3, its own switch for the #979 A/B), `lipsync_max_regenerations` (2),
`lipsync_stretch_min/max` (0.70/1.35), `lipsync_max_word_error_ms` (80),
`lipsync_word_cer_max` (0.15), `lipsync_verify_sample_rate` (1.0). Remove
`seedance_revoice_enabled`.

---

## 5. Frontend

- **Types:** the job update gains `lipsyncStatus`, `lipsyncAttempts`; the frame and RC3 clip
  gain `lipsyncStatus`, `lipsyncAttempts`, `dialogueDelivery`. The `revoiceApplied` handling is
  unchanged (D2).
- **Badge** on the WebnovelTrailer clip card and the RC3 shot row: "Lip-synced", or "Plain audio"
  with the reason (wrong line / stretch / sync / moderation), and "×N" when it was regenerated.
- **Delivery field** next to the clip's dialogue: a short text input for the tag, defaulting to
  the parsed emotion. It is saved to `dialogueDelivery` and sent with the submit. The backend
  hashes it into the v3 cache key, so a change re-synthesizes.
- **Copy:** new `lipsync_*` keys in `public/translations.csv` (ko + en), then
  `npm run i18n:generate`. Typed `t()` only.

---

## 6. What does not change

- Non-Seedance providers, the #801 mux, the #800 prewarm, `video_assemble`, BGM and SFX.
- Prompt templates and lockfiles (D4 is a code constant).
- Clips with no line, no voice, or more than one speaker.

---

## 7. Measurement (sandbox, gate on, before prod)

There is no baseline beyond the probe (one frame, one voice, one line).

- **Set:** 20 single-speaker clips. 4 voices (2 male, 2 female; Josh and Rachel included).
  Lines from 1 to 8 seconds, at least 4 with an internal pause. 3 frames with camera or head
  motion. At least 12 RC3 jobs, including 2 multi-shot jobs and 1 line near the D17 fit limit.
  Results are reported split by RC3 vs WebnovelTrailer.
- **Arms on a 6-clip subset:** R (reference = v2, D5) vs R' (reference = the v3 line); and
  Korean tags vs mapped English tags (D6).
- **Record per clip:** pass on the first render, pass within the cap, renders used, failure
  reasons, the final stretch range and max word error, and cost (Seedance, TTS, STT).
- **PD listening:** voice matches the assigned voice, lips in sync, delivery livelier than the
  plain mux. Blind against the same clip with the plain mux.
- **Cost:** about 20 × 1.5 renders × $0.61 ≈ $18 Seedance, plus ElevenLabs.
- **Decision:** the product owner sets the cost ceiling and the pass-rate bar from these numbers
  (intent open question 1). Prod rollout waits on that.

---

## 8. Risks

- **v3 doesn't understand Korean tags.** It may read them aloud or ignore them. Covered by the
  §7 arm; fall back to the mapping table.
- **Speech-to-text errors cause false regenerations,** costing a render each. D7's tolerance and
  the cap bound this. The validation set measures the false-fail rate.
- **Latency.** Each attempt adds TTS + 2–3 STT calls (seconds) on top of the render. A
  regeneration adds a full render (minutes). This is acceptable because it is off the UI thread,
  and the badge explains it.
- **Long lines past the clip length** lose their last words. The word check fails them, so they
  are regenerated, then fall back.
- **RC3 package fidelity.** The D4 suffix changes what is sent for RC3, as #1005 did. stella's
  #979 A/B may need it off per run (§9).

---

## 9. Open

- Product owner: cost ceiling and pass-rate bar after §7 (intent open question 1).
- stella: RC3 lip-sync has its own deploy flag (`rc3_dialogue_lipsync_enabled`) and leaves
  `providerPrompt` and `audio_mode: external` untouched; only `sentPrompt` gains the D4 suffix and
  the render sets `generate_audio=True` for mouth timing. Is that acceptable for the #979 A/B, or
  should it be a per-run choice, as #1005 §8 proposed for binding? Ask before the flag goes on.
- RC3 speaker → voice: the 2026-11-09 sandbox check found no stored voice (no `voiceId` on any
  character record, the legacy `characterSheet` path is empty, `canonicalIds` never match
  `actor_refs`). Decided: the pool hash of the `actor_ref` only (D13 reduced to its fallback).
  Open for later: a PropDesigner `voiceId` + picker, and whether era variants of one character
  should share a voice.
