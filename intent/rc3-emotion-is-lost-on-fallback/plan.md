# Plan: emotional voice delivery

Source: intent/rc3-emotion-is-lost-on-fallback/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_VOICE_DELIVERY_ENABLED` | off (on in `rc3.v4`) | Everything in the intent. Exposed to the page as `voiceDelivery`. |
| `RC3_VOICE_PERFORMANCE_ENABLED`, `RC3_PERFORMANCE_ENABLED` | off (on in `rc3.v4`) | The existing compiled delivery this builds on. |

## Data

| Where | What |
|---|---|
| Plan `lineDirection` | `{[beatId]: {tag?, loudness?, pace?}}`, written by the page (merge). |
| Clip `lipsyncTake` | `{source: take \| flat, model, digest, deliveryKey}`. |
| Clip `revoice.unchanged` | The re-voice gave the same take. |
| Clip `lipsyncDelivery.sources` | `direction` and `vocal` (states with their source). |
| S3 `projects/{p}/audio-embed/take-ref/{digest}.mp3` | Seedance's reference audio from the take. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_voice_performance.py` | `compile_line(direction, vocal, perf2)`, `graded`, `MAX_TAGS`. |
| `app/core/rc3_vocal_state.py` (new) | `vocal_states`. |
| `app/workers/handlers/rc3_lipsync.py` | `line_direction`, `take_digest`, `take_record`, `take_timing`, `take_reference_url`, `plain_mux(take)`, `plain_line_path`; `Skipped.take`; `prepare` and `measure_lines` use `perf2`. |
| `app/workers/handlers/rc3_clip_generation.py` | Fallback, skipped line and re-voice lay the take and record it. |
| `app/config.py`, `rc3_profiles.py`, `routes/rc3_approvals.py` | The setting, `rc3.v4`, `voiceDelivery`. |
| `scripts/rc3_listening_test.py` (new) | `export`, `score`. |
| `src/components/Mithril/Rc3Script/components/DialogueRecordPanel.tsx`, `VideoSection.tsx`, `services/firestore/rc3Runs.ts`, `types.ts`, `useRc3Config.ts`, `public/translations.csv` | The line direction editor. |

## Verification

- **Backend:**
  - `tests/test_rc3_voice_delivery.py`: 13 tests.
  - The voice, lip-sync, audio V0–V7, clip handler, voice identity and profile suites: 221 passed.
- **Frontend:**
  - `LineDirectionEditor.test.tsx`: 2 tests.
  - The RC3 suite passes, and `tsc` is clean.
- **Pending (paid, needs a valid ElevenLabs key):**
  - A plan on `rc3.v4` with forced fallbacks: every clip has `lipsyncTake.source == "take"` and 0 flat reads (VOX-T16..T17).
  - A re-voice after a direction change gives a new digest (VOX-T21..T22).
  - The PD listening test on the QA-S1 lines, with ≥ 80 % delivery matches.
