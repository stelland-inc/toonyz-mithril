# Plan: provider readiness and fail-closed audio

Source: intent/rc3-a-refused-key-still-pays-for-renders/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-14

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_PROVIDER_READINESS_ENABLED` | off (on in `rc3.v1`) | Parts 2–4 of the intent. The checker stop (part 5) and the quota reason (part 6) are ungated. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/services/provider_readiness.py` (new) | `check`, `classify_elevenlabs`, `mark_refused`, `is_refused`, `plan_has_dialogue`, `plan_problem`. |
| `mithril-backend/app/api/routes/rc3_clip_jobs.py` | `_require_ready_providers` before a job is created. Records the silent-draft choice. |
| `mithril-backend/app/models/job.py` | `Rc3ClipJobSubmitRequest.audio_mode`. |
| `mithril-backend/app/workers/handlers/rc3_clip_generation.py` | `VOICE_UNAVAILABLE`: stop before Seedance, fail the queued shots. |
| `mithril-backend/app/workers/handlers/rc3_lipsync.py` | `REASON_QUOTA`, `ACCOUNT_REASONS`; the breaker in `prepare`; a run-time refusal trips it. |
| `mithril-backend/app/workers/handlers/lipsync_dialogue.py` | `REASON_CHECKER_UNAVAILABLE`: an ElevenLabs HTTP failure in the check ends the loop. |
| `mithril-backend/scripts/rc3_preflight.py` | Uses the service's checks. |
| `mithril-backend/app/config.py`, `app/core/rc3_profiles.py` | The setting, on in `rc3.v1`. |
| `src/app/api/rc3-clip/orchestrator/submit/route.ts` | Forwards `audioMode`; passes a typed refusal's `code` and `message`. |
| `src/components/Mithril/Rc3Script/hooks/useRc3ClipOrchestrator.ts` | `submitJob(..., options)` and the refusal `code`. |
| `src/components/Mithril/Rc3Script/components/VideoSection.tsx` | The blocked notice with "Generate a silent draft", and the silent-draft badge. |
| `src/components/Mithril/shared/LipsyncControls.tsx`, `public/translations.csv` | Labels for `quota_exceeded`, `checker_unavailable` and the new texts. |
| `mithril-backend/tests/test_provider_readiness.py` (new), VideoSection and proxy tests | VOX-T01, T03, T04, T12, T13, T26, T27; the breaker; the route. |

## Verification

- **Backend:** readiness 27 passed. Clip, lip-sync, voice, profile and provider-text tests: 663 passed.
- **Frontend:** VideoSection and the clip proxy (87 and 13 passed). `tsc` is clean.
- **No paid calls.** A live check needs the sandbox rebuilt with `RC3_PROVIDER_READINESS_ENABLED=true`. With today's invalid ElevenLabs key, Generate on a dialogue plan must then answer 409 without any Seedance cost.
