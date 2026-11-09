# Plan: Lip-synced dialogue in the character's own voice

Source: intent/1009-dialogue-clips-lip-sync-or-voice/intent.md, spec.md
Issue: #1009 (child of #799)
Status: accepted (revised 2026-11-09: RC3 is the primary target)
Date: 2026-11-05

## Context

Seedance dialogue clips today get either the character's ElevenLabs voice (the #801 mux, with lips
that don't speak the line) or Seedance's own voice (the old re-voice path, off everywhere). The
2026-11-05 probe showed a method that gives both: put the line in the Seedance prompt, then swap
in `eleven_v3` audio warped onto that clip's word timing, and regenerate when a check fails.

**RC3 is the primary target.** It will become the main flow once it's stable, so it is wired first
and validated hardest. WebnovelTrailer (`video_generation.py`) follows on the same shared core.
Today RC3 clips have no dialogue audio at all (`generate_audio=False`,
`rc3_clip_generation.py:281`), so for RC3 this is the first voice path, not a replacement.

The spec numbers its requirements D1–D15; this plan cites them as **R1–R15** (R*n* = spec D*n*).
**R16–R20** are RC3 requirements added in this revision (spec §4 and §9 updated to match).

### What RC3 adds (read 2026-11-09)

- **The package plans for external audio.** `rc3_video.py:36` declares `audio_modes: ["external"]`.
  Prompt 06 says external speech comes from the script's dialogue beats through a separate voice
  path, and *its length, secured before generation, feeds the request plan*. Our path is a
  hybrid: Seedance renders with `generate_audio=True` only to get mouth timing, and the shipped
  audio is still the external ElevenLabs line. `brief.audio_mode` stays `external`, and
  `providerPrompt` is untouched. Only `sentPrompt` gains the R4 suffix, as #1005 did for binding.
- **A clip is a plan job, which can span several shots.** The line is every dialogue beat in
  `primary_beat_ids` across all of the job's `shot_ids`, in order, not only `shot_ids[0]`.
- **Speaker IDs are glossary IDs** (`actor_refs`, e.g. `C_ELISA_PRESENT`). The first draft
  assumed `CharacterDocument.canonicalIds` holds the same IDs; **the 2026-11-09 sandbox check
  disproved that** (10 RC3 runs, 7 projects): the legacy `characterSheet` collection is empty
  everywhere, no character record has a `voiceId` or `masterCharacterId`, and the voice picker
  only exists in the never-run CharacterSheetGenerator. `actor_refs` do equal the PropDesigner
  character prop `name` (3 of 7 projects have props). **Decision: pool hash only.** Voice =
  `assignVoiceToCharacter(actor_ref)`, with an unused `voice_overrides` hook for a future
  per-character voice. #984's registry will make IDs stable across a series; nothing here
  depends on it. `UNKNOWN_SPEAKER` beats (`rc3_script.py:17`) skip lip-sync.
- **The budget cap is enforced per render.** `spent_usd` sums `costUsd` plus `history[].costUsd`,
  and the chain stops on `cost_unknown`. Every regeneration is a paid render, so it must be
  costed and checked against `budgetUsd` before it is submitted.
- **#1010 warns on Hangul in the sent prompt** (`providerTextCheck`). The spoken line is Korean
  on purpose, so the check must skip the suffix or every dialogue clip warns.
- **The final timeline wants measured dialogue frames.** The package's final timeline
  (`IMPLEMENTATION.md:26`) has `dialogue[{beat_id,start_frame,end_frame}]` from measured audio,
  not LLM estimates. The STT word times we already compute give exactly that. We record them
  now, and building the timeline stage is out of scope.

### RC3 requirements (new)

- **R16. Line from the plan job.** All dialogue beats across the job's shots. One speaker, else
  skip (R12). No beat text, or the speaker is `UNKNOWN_SPEAKER`, means skip.
- **R17. Duration fit before submit.** Synthesize the v3 line first (also prompt 06's "external
  length before generation"). If `line_sec × lipsync_stretch_max` + 0.5s onset exceeds
  `durationSec`, skip lip-sync with reason `line_too_long` and use the plain mux. Never
  change the planned duration.
- **R18. Budget per render.** Each attempt's `costUsd` lands in `history[]`, so `spent_usd` stays
  true. Before a regeneration, `spent + estimated render cost ≥ budgetUsd` ends the loop as
  `fallback` with reason `budget`. If a render has no token usage, stop regenerating and set
  `cost_unknown`, the same way the chain does today.
- **R19. Language check excludes the line.** `providerTextCheck` runs on `sentPrompt` without
  the R4 suffix.
- **R20. Measured dialogue timing.** On a pass, the clip doc gets
  `dialogueTiming: [{beatId, startSec, endSec}]` from the warped track's word times.

## Files that change

**Backend** (`mithril-backend/`)

| File | Change | Req |
|---|---|---|
| `app/core/lipsync_warp.py` (new) | Pure helpers: `word_check`, `seamless_segments`, `build_warp_args`, `build_swap_args`, `evaluate`, `delivery_tag` + mapping table, `beat_timing`. Ported from `scripts/probe_seedance_lipsync_remux.py` | R6–R10, R20 |
| `app/core/rc3_dialogue.py` (new) | Pure: `job_line(plan_job, storyboard, script) → {text, speaker, beat_ids} \| skip reason`, `fits_duration(line_sec, duration_sec, stretch_max)` | R16, R17 |
| `app/services/stt.py` (new) | `transcribe_words()` via ElevenLabs `scribe_v1`, word timestamps | R7, R10 |
| `app/services/tts.py` | `synthesize_dialogue(..., model_id=…)`; the default keeps `eleven_multilingual_v2` | R5 |
| `app/core/dialogue_mux.py` | v3 cache key `tts-v3-cache/{hash(text,voice,model,tag)}`, transcript cache, reuse `record_tts_credit` | R5, R6 |
| `app/core/voice_assignment.py` (new) | Python port of `assignVoiceToCharacter` (same 31-hash, same pool, `ELEVENLABS_VOICE_POOL` override) + `voice_for_speaker(actor_ref, voice_overrides=None)`. Pool hash only for now (sandbox check below) | R13 |
| `app/workers/handlers/lipsync_dialogue.py` (new) | `run_lipsync(...)`: attempts loop, checks, credits, report JSON to S3. Hooks injected by the caller: `before_regen()` (RC3: budget + cancel) and `on_render_cost()` (RC3: `history[]`) | R1, R10, R11, R18 |
| `app/workers/handlers/rc3_clip_generation.py` | Gate on: R16 line, R13 voice, pre-synth + R17 fit, `generate_audio=True` + reference + R4 suffix in `sentPrompt`, `run_lipsync` with budget/cancel hooks, inline `synthesize_and_mux` fallback, `dialogueTiming`. Gate off: byte-identical | R1, R4, R11–R13, R16–R20 |
| `app/core/rc3_language.py` | `provider_text_check` takes the prompt without the suffix (the caller passes it) | R19 |
| `app/workers/handlers/video_generation.py` | Replace `_try_attach_revoice_audio` with lip-sync prep (R4 suffix + reference). Call `run_lipsync` between `_stage_poll` and `_stage_complete`. Write `revoice_applied` + `lipsync_*` at completion. Keep the padding helper + moderation retry | R1–R4, R12, R14 |
| `app/models/job.py` | Additive: `lipsync_status`, `lipsync_attempts`, `seedance_raw_s3_file_name`, `lipsync_report_s3_key`, `revoice_delivery` (PD tag in) | R2, R3, R6 |
| `app/config.py` | Add `dialogue_lipsync_enabled` (False, WebnovelTrailer) and `rc3_dialogue_lipsync_enabled` (False, RC3), `lipsync_max_regenerations` (2), stretch 0.70/1.35, 80ms, CER 0.15, verify rate 1.0. Remove `seedance_revoice_enabled` | R10, R11, R14, R15 |
| `app/services/firestore.py` | Video clip status passes the new fields | R3 |
| `app/services/rc3_runs.py` (or wherever `update_clip` lands) | RC3 clip doc: `lipsyncStatus`, `lipsyncAttempts`, `lipsyncReason`, `rawVideoKey`, `lipsyncReportKey`, `dialogueTiming`; plan doc: per-job `dialogueDelivery` | R3, R6, R20 |

**Frontend** (`src/`)

| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | RC3 clip: `lipsyncStatus?`, `lipsyncAttempts?`, `lipsyncReason?`, `dialogueTiming?`; RC3 plan job: `dialogueDelivery?`; `WebnovelTrailerFrame`: `lipsyncStatus?`, `lipsyncAttempts?`, `dialogueDelivery?` | R3, R6, R20 |
| `components/Mithril/Rc3Script/components/VideoSection.tsx` | Badge on the shot row; delivery tag input on the job row before render (next to the #998 clip prompt editor if it has landed) | R6, R11 |
| RC3 Firestore service (the one `VideoSection` writes through) | Save `dialogueDelivery` on the plan job | R6 |
| `components/Mithril/services/firestore/jobQueue.ts` | Video job updates gain `lipsyncStatus`, `lipsyncAttempts` | R2, R3 |
| `components/Mithril/WebnovelTrailer/index.tsx` | Send `revoiceDelivery` with the existing revoice payload (`:2876-2895`); persist the lipsync fields. The `revoiceApplied` branch at `:1506` is unchanged | R2, R6 |
| `components/Mithril/WebnovelTrailer/ClipReviewModal.tsx` | Delivery tag input next to the dialogue | R6 |
| `components/Mithril/WebnovelTrailer/TrailerClipCard*` | Badge: Lip-synced / Plain audio + reason + ×N | R11 |
| `public/translations.csv` + generated module | `lipsync_*` keys (ko + en), including reasons `line_too_long`, `budget` | R11 |

## Order of work

Bottom-up; each step committable with the tree green. RC3 comes before WebnovelTrailer at every
layer that has both. The backend deploys first (additive fields, both flags OFF).

1. **Pure core** `lipsync_warp.py` + `tests/test_lipsync_warp.py`. Port the 14 probe tests, plus `word_check` CER cases (`감히`→`감이` passes; a different sentence fails), `evaluate` reasons, and `beat_timing` (R6–R10, R20). Done when: `pytest tests/test_lipsync_warp.py` passes and ruff exits 0.
2. **Services:** `stt.py`, `tts.py` `model_id`, v3 and transcript cache keys in `dialogue_mux.py` (R5, R7). Done when: `tests/test_stt.py` and `tests/test_tts_model.py` pass with mocked httpx, and the existing tts/mux tests are unchanged.
3. **Contract + config:** additive job fields, both lipsync flags, thresholds. `seedance_revoice_enabled` stays for now (R2, R3, R15). Done when: the models load old job docs without the fields (test), a config default test shows both flags OFF, and the full pytest suite is green.
4. **Orchestrator** `lipsync_dialogue.py` with injected submit, poll, download, tts, stt, `before_regen` and `on_render_cost` fakes, in `tests/test_lipsync_dialogue.py`: pass first time; wrong line → regen → pass; 3 failures → `fallback`; moderation refusal → `fallback` without regen; bad stream → regen; `before_regen` says stop → `fallback` reason `budget` with no extra submit; each render's cost reported once (R1, R10, R11, R18). Done when: those 7 cases pass.
5. **Voice resolution** `voice_assignment.py` (R13). DONE 2026-11-09. The sandbox check ran first and failed the plan's assumption (see Context), so the lookup is the pool hash only (decision by Rafi). GENDER FOLLOW-UP 2026-11-09: the pick is now gender-aware (glossary `gender` from `idConverter/data`, read in `rc3_lipsync.speaker_gender`, fail-open to the old whole-pool pick); `voice_for_speaker(..., gender=)` hashes within that gender's voices; the chosen `{speaker, voiceId}` is written to the clip doc as `lipsyncVoice` (audit only, not reused, so a glossary gender fix takes effect). Backend-only: the TS `assignVoiceToCharacter` is unchanged and the parity fixture still holds for the no-gender path. 12 new tests. Parity: `tests/fixtures/voice_assignment_parity.json` was computed once by `assignVoiceToCharacter`; `tests/test_voice_assignment.py` and `src/utils/__tests__/voiceAssignment.parity.test.ts` both assert it. Done when: both pass (20 pytest, 15 vitest), ruff 0.
6. **RC3 pure dialogue core** `rc3_dialogue.py` + `tests/test_rc3_dialogue.py` (R16, R17): multi-shot job collects beats in order; two speakers → `multi_speaker`; `UNKNOWN_SPEAKER` → `unknown_speaker`; no dialogue → `no_line`; fit boundary cases. DONE 2026-11-09: `job_line(plan_job, direction, script)` takes the direction (that is where `primary_beat_ids` live, not the storyboard); returns `{text, speaker, beats:[{id,text}]}` (the `beat_timing` input shape) or `{skip}`; a known plus an unknown speaker in one job → `unknown_speaker`. Done when: tests pass (14), ruff 0.
7. **Wire `rc3_clip_generation.py`** (R1, R4, R11–R13, R16–R20). Gate off: pin with a test that the submitted request and the clip doc fields are byte-identical to today. Gate on: single speaker → pre-synth, fit, suffix in `sentPrompt` only (`providerPrompt` unchanged), `generate_audio=True`, `run_lipsync`; regen costs land in `history[]` and `spent_usd` sees them; budget hit → `fallback` + inline mux; `providerTextCheck` unchanged by the suffix; pass writes `dialogueTiming`; two speakers / no voice / too long → skipped with reason and today's silent clip + inline mux. Done when: `tests/test_rc3_clip_handler.py` passes unchanged and the new gate-on cases pass. DONE 2026-11-09: `tests/test_rc3_clip_handler.py` unchanged (24 pass) + `tests/test_rc3_clip_lipsync.py` (9 gate-on/off cases); full pytest 3302 pass. New: `workers/handlers/rc3_lipsync.py` (prepare / plain_mux / params_for), `services/lipsync_media.py` (`FfmpegMedia`), `lipsync_warp.speak_prompt`. PD delivery tag is read from `plan_doc.dialogueDelivery[job_id]` (a map; step 8 writes it). RC3 books no TTS/STT credit (D11). Not unit-tested: `rc3_lipsync.prepare` / `plain_mux` / `FfmpegMedia` themselves (the handler tests replace them); they first run for real at step 12 on sandbox.
8. **RC3 frontend:** types, delivery tag on the job row, badge on the shot row, i18n keys (R3, R6, R11). Done when: vitest covers delivery tag save, the three badge states (applied / fallback with reason / ×N) and old clips without the fields; `npx tsc --noEmit` clean; `npm run i18n:generate -- --check` passes; `npm run lint` exits 0. DONE 2026-11-09: `saveRc3DialogueDelivery` (merge write of `plan.dialogueDelivery[jobId]` from the page, like the approvals; no backend route), `lipsyncBadge` and `dialogueBeatIds` helpers, badge + tag input on the RC3 shot row (tag input only on shots with a `dialogue` beat, plan `ready`), 25 `rc3_video_lipsync_*` / `rc3_video_delivery_*` keys. Vitest: 7 VideoSection cases, 3 `lipsyncBadge`, 1 `dialogueBeatIds`; tsc 0, lint 0, i18n guard ok. The #998 prompt editor had landed; the tag input sits under it as its own control (not part of its edit API).
9. **Wire `video_generation.py`**, remove the old path and its flag (R1–R4, R12, R14). Pin with a test: **gate off ⇒ the submitted request is byte-identical to today** for Seedance and non-Seedance. Gate on + one speaker ⇒ prompt suffix + reference + `generate_audio`, and `revoice_applied` is written only at completion. Update `tests/test_video_char_ref_format.py:85` (it patches `_try_attach_revoice_audio`). Done when: the new `tests/test_video_lipsync_stage.py` plus all existing video tests pass. DONE 2026-11-09: new `workers/handlers/trailer_lipsync.py` (`prepare` / `revert` / `job_fields`); `_stage_submit` calls it, `_stage_poll` now returns token usage, new `_stage_lipsync` replaces `_stage_upload` for a prepared clip (regens re-run `_stage_poll`, which books each render's credit; fallback ships the raw render with `-an` so Seedance's voice never ships, #801 mux follows), `_stage_complete` spreads `result['job_fields']` (empty when off, so its call is unchanged). `_try_attach_revoice_audio`, its padding constants and `seedance_revoice_enabled` removed; padding now lives in the shared `rc3_lipsync.reference_url`, whose helpers `v3_line` / `v2_line` / `reference_url` became public and take an `on_tts` credit hook (WT books the TTS credit, RC3 does not). Additions beyond the plan: `JobDocument.lipsync_reason`; the R17 fit check also runs for WebnovelTrailer (`line_too_long`); a refused audio at submit records `fallback` / `moderation`. STT credit still unbooked (no cost function). Tests: `tests/test_video_lipsync_stage.py` 22 pass, `test_video_char_ref_format.py` updated; full pytest 3324 pass (the 5 `test_id_converter_s3_895` failures are pre-existing). Not unit-tested: real ffmpeg / S3 in `_stage_lipsync`; first runs for real at step 12. Step 10 must also read `lipsync_reason` in `jobQueue.ts`.
10. **WebnovelTrailer frontend:** types, delivery field in ClipReviewModal + `revoiceDelivery` in the submit payload, badge on TrailerClipCard (R2, R6, R11). Done when: vitest shows the tag is saved and sent and the badge states render; `tsc`, i18n check and lint as in step 8. DONE 2026-11-09: the badge and tag input are now shared (`shared/LipsyncControls.tsx` + pure `shared/lipsyncBadge.ts`); `VideoSection` and `lipsyncBadge()` use them (no RC3 behavior change). The tag input is on `TrailerClipCard` (next to the prompt, only when the clip has `dialogue`), not in `ClipReviewModal`, which is a read-only image grid. The tag is a per-clip `dialogueDelivery`, saved at once (not debounced) and sent as `revoiceDelivery` on every submit (hook type, proxy route `revoice_delivery`). The result is stored per variant, `lipsyncA`–`D: {status, reason, attempts}`, because each variant has its own video; a completed job without a result clears the old badge. `jobQueue.ts` maps `lipsync_status` / `lipsync_attempts` / `lipsync_reason`; `restoreFrame` carries the new fields. The `revoiceApplied` branch is unchanged. Reuses the `rc3_video_lipsync_*` / `rc3_video_delivery_*` keys (no new i18n). Tests: 7 new `TrailerClipCard` cases, `lipsyncBadge.test.ts`, `restoreFrame` fixtures; vitest 572 pass over WebnovelTrailer + Rc3Script; tsc 0, lint 0, i18n guard ok. Not tested: the submit payload itself (inside the stage component), which tsc and the proxy field names cover.
11. **Sandbox deploy, both flags OFF.** Done when: a smoke render on sandbox, one RC3 clip and one WebnovelTrailer clip, is identical to before (no lipsync fields written).
12. **Validation set, flags ON on sandbox only** (spec §7). This is paid (~$18 Seedance + ElevenLabs) and **runs only after the user says go**. 20 clips, **at least 12 of them RC3** (including 2 multi-shot jobs and 1 line near the R17 fit limit), plus the R5 reference arm and the R6 Korean vs English tag arm on 6. Done when: the report has pass rates (first render, within cap), renders used, failure reasons, skip reasons (RC3), cost per clip, and PD blind listening, split by RC3 vs WebnovelTrailer; and the product owner sets the cost ceiling and pass-rate bar.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **RC3 package fidelity.** `generate_audio=True` + the suffix depart from the package's `external` mode as written; stella's #979 A/B compares against it | Could invalidate the A/B or be read as a package violation | Separate flag `rc3_dialogue_lipsync_enabled`; `providerPrompt` and `audio_mode` untouched; ask stella before turning it on (spec §9) |
| **Regenerations eat the RC3 budget** | A run hits `budgetUsd` sooner; later shots never render | R18: each render costed in `history[]`, budget checked before every regen, fallback reason `budget` visible on the badge |
| **Step 9 rewires `video_generation.py`**, the hot path for every provider | A regression breaks all video clips, not just dialogue | Gate-off byte-identical request test. Entered only for Seedance + gate + one speaker. Deploy with the flag off (step 11) |
| RC3 speakers have no stored voice (sandbox check: no `voiceId` anywhere, `canonicalIds` never match) | Voice is the pool hash, so a PD cannot choose one, and `C_LEON_PRESENT` / `C_LEON_YOUNG` get different voices | Accepted for now. Deferred: a `voiceId` on PropDesigner character props (needs a picker), era-suffix normalisation, #984 registry |
| Line longer than the planned clip | Last words cut, guaranteed fail, wasted renders | R17 fit check before the first submit; skip, never resize the plan |
| #998 (RC3 clip prompt editing) touches the same `VideoSection` job row | Merge conflict, two editors for one row | Step 8 places the delivery tag next to #998's editor if it has landed; otherwise a standalone input that #998 absorbs |
| Lip-sync evidence is by eye on 1 clip (old config comment: "two independent measurements found no lip-sync" for re-voice) | The method may not hold at scale | Validation set with PD blind judgement, RC3-weighted. No prod until it passes |
| Worker held for minutes per regeneration | Taskiq worker slots and timeouts; RC3 chain latency | Cap of 2 regens. Check the worker task timeout covers 3 renders before step 12; raise it or note it |
| STT false fails (mishearing) | Each one costs a render | CER 0.15 tolerance; the validation set measures the false-fail rate; tune `lipsync_word_cer_max` |
| v3 reads Korean bracket tags aloud | Wrong words in the shipped audio; the re-transcribe check catches it but costs renders | The R6 arm compares against the English mapping table |

## Rejected alternatives

- **WebnovelTrailer first, RC3 later** (the 2026-11-05 order). RC3 becomes the main flow, and its one possible blocker (the voice mapping) should surface before the riskiest A-path rewiring.
- **One flag for both flows.** RC3 needs its own off switch for the #979 A/B.
- **Change `brief.audio_mode` to `native` for lip-sync clips.** The shipped audio is still external; `native` would also fail `check_plan` against the `external`-only provider profile.
- **Stretch the planned duration to fit a long line.** It changes stella's plan; skip and mux instead (R17).
- **New lip-sync job type chained by the frontend.** RC3 has no frontend chain, a cap across jobs is harder, and it means 8 new registration points.
- **Keep Seedance's own voice (the old re-voice path).** The probe showed the frame overrides the reference voice (male reference → female voice).
- **ElevenLabs speech-to-speech on Seedance's audio.** It kept Seedance's voice.
- **A constant re-pace correction.** Re-pace varies 1.30–1.41x per clip (intent constraint).
- **Sentence or plain word warp.** Sentence failed 1/3 (120ms); word stuttered.
- **Per-project gate now.** Spec R15: deploy flags are enough for sandbox validation.

## Proof

- R1, R11, R18: `tests/test_lipsync_dialogue.py` (loop, cap, fallback, budget stop); `tests/test_rc3_clip_handler.py`; `tests/test_video_lipsync_stage.py`
- R2: test that `revoice_applied` is false at submit and true only on a pass; vitest that the frontend skips the mux only then
- R3: test that the shipped key replaces `s3_file_name` / RC3 `videoKey` and the raw key is stored
- R4: test pinning the prompt suffix; RC3 `providerPrompt` unchanged; gate off ⇒ unchanged prompt
- R5, R6: `tests/test_tts_model.py`, `test_lipsync_warp.py::delivery_tag`; vitest for both delivery fields
- R7–R10, R20: `tests/test_lipsync_warp.py` (ported probe tests incl. the `start_time` and 0.54s traps; `beat_timing`)
- R12, R16, R17: `tests/test_rc3_dialogue.py`; gate-on handler tests for one speaker vs two vs no line vs too long
- R13: Python↔TS voice parity fixture (pytest + vitest); sandbox check recorded in Context
- R14: grep shows no `seedance_revoice_enabled` / `_try_attach_revoice_audio`; the moderation retry test still passes
- R15: config default test (both flags OFF)
- R19: handler test that `providerTextCheck` is the same with and without the suffix
- All: `pytest`, `ruff check`, `npx tsc --noEmit`, `npm run test`, `npm run lint` (exit code), `npm run i18n:generate -- --check`
- Measured (step 12): baseline = probe (4/4 right line with the line in the prompt; seamless ≤60ms on 1 clip, an RC3 frame). Thresholds set by the product owner from the step-12 numbers.

## Out of scope

From the intent: BGM/SFX, non-Seedance providers, voice design, Seedance's voice as the character voice, multi-speaker clips. Also: the RC3 final-timeline stage itself (R20 only records the measured timing it will need). Deferred: a per-character voice (PropDesigner field + picker), a per-project or per-run gate, and a sample rate below 1.0 for the re-transcribe check (until the validation set shows it's safe).
