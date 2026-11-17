# Plan: voice identity enforced; re-voice without a render

Source: intent/rc3-a-voice-is-whatever-resolves-first/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_VOICE_IDENTITY_ENABLED` | off (on in `rc3.v2`) | Everything in the intent. It needs `RC3_VOICE_BIBLE_ENABLED`, which `rc3.v2` now sets. The frontend reads it as `voiceIdentity`. |
| `RC3_REVOICE_ENABLED` | off (on in `rc3.v2`) | The re-voice action (Audio V5), now also for clips that shipped silent. |

## Data

| Where | What |
|---|---|
| Run doc | `voiceAcknowledged`: `{characterKey: {version, voiceId, by, at}}`. |
| Plan doc | `voiceGate` (`speakers`, `blocked`); `voiceAcknowledged` (the run's set at plan time). |
| Clip doc | `revoice.fromShipped` and `rawVideoKey` after a re-voice of a silent clip. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_voice_identity.py` (new) | `speakers`, `status`, `gate`, `revoice_source`, `VoiceNotAllowedError`. |
| `app/workers/handlers/rc3_voices.py` | `lookup`: profiles without creating drafts. |
| `app/workers/handlers/rc3_lipsync.py` | `choose_voice` enforces with no fallback; `prepare` skips with `voice_not_approved`. |
| `app/workers/handlers/rc3_video_request_generation.py` | The voice gate before measuring; `VOICE_NOT_APPROVED`. |
| `app/workers/handlers/rc3_clip_generation.py` | The stop before Seedance; re-voice over a silent clip's own video. |
| `app/services/firestore.py` | The re-voice queue check uses `revoice_source`. |
| `app/api/routes/rc3_voice_bible.py` | `POST /acknowledge`. |
| `app/config.py`, `rc3_profiles.py`, `rc3_approvals.py` | Setting, `rc3.v2` (Bible, identity, re-voice), `voiceIdentity`. |
| `src/components/Mithril/Rc3Script/components/VoiceGatePanel.tsx` (new), `VideoSection.tsx`, `services/firestore/types.ts` | The blocked list and acknowledgement on the plan. |
| `src/lib/rc3/rc3VoiceBible.ts`, `src/app/api/rc3-voice-bible/orchestrator/route.ts` | The `acknowledge` action. |
| `public/translations.csv` | 7 keys. |

## Verification

- **Backend:** `tests/test_rc3_voice_identity.py` (8). Voice, lip-sync, clip, audio, plan, cut, approval and route suites: 582 passed.
- **Frontend:** `VoiceGatePanel.test.tsx` (3) and the video section: 78 passed. `tsc` is clean.
- **Pending (paid, by the PD, after a valid ElevenLabs key):**
  - Approve or acknowledge the ep.1 voices.
  - Plan and render one shot.
  - Re-voice one clip that shipped silent, and check it records 0 Seedance cost (VOX-T18..T20, VOX-T25).
