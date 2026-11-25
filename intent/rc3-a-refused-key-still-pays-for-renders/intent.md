# Intent: a refused key still pays for renders

- **Author:** mizan
- **Issue:** none yet. This is roadmap task P0.1 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local). It covers VOX-01, VOX-02, VOX-06, VOX-13 and PERF-08, and blocker 9.
- **Type:** fix (changes business logic: audio fails closed)
- **Status:** draft
- **Date:** 2026-11-14
- **Approval:** the PD approved Phase 0 ("Mulai Phase 0"). The fail-closed behaviour sits behind `RC3_PROVIDER_READINESS_ENABLED`, which is part of the `rc3.v1` profile, so turning it on is one explicit choice.

## Problem

On 2026-11-13 ElevenLabs answered `401 invalid_api_key`:

1. **Late detection.** The key was found only at the first TTS call of each clip. A free preflight script existed, but nothing called it.
2. **Paid silent clips.** Each dialogue clip then rendered silent on Seedance, was marked done, and the chain went on: $9.76 for 16 silent clips. The only sign was a small badge.
3. **Paid checks that can't run.** Inside the lip-sync loop, an ElevenLabs failure of the checker (STT or alignment) counted as a bad render and bought up to two more Seedance renders.
4. **Quota looked like a bad key.** A quota error (also a 401) was reported as a rejected key.

## Proposed outcome

1. **Readiness service** (`app/services/provider_readiness.py`):
   - The preflight checks, moved from the script, plus the ElevenLabs subscription's remaining characters.
   - Verdicts: `ok`, `missing`, `refused`, `quota`, or `error` (the check itself failed). `error` never blocks.
   - Cached for 10 minutes in Redis, shared by the API and the workers.
2. **Generate, Redo and Re-voice are refused with 409** and a typed detail `{code, provider, status, reason, message}` when a needed provider is not ready:
   - Seedance is always needed.
   - ElevenLabs is needed when lip-sync is on and the shots speak.

   Nothing is queued or paid. The message says so.
3. **A silent draft is the PD's explicit choice.** "Generate a silent draft" sends `audio_mode: silent_draft`, which is recorded on the plan (`audioMode`, by, at) and shown as a badge.
4. **A refusal at run time stops the clip before Seedance** (`VOICE_UNAVAILABLE`), and the chain with it. The queued shots fail with the same code. The refusal trips a 10-minute breaker, so later TTS calls fail fast with no request.
5. **A checker that cannot run never buys another render.** An ElevenLabs HTTP failure (auth, quota, 429, 5xx) inside the lip-sync check ends the loop with `checker_unavailable`. This is ungated: another render could not be checked either.
6. **Quota gets its own reason,** `quota_exceeded`.

## Out of scope

- **A provider status endpoint** (`/health/providers`) and a check at worker start.
- **Checking each Voice Bible voice ID** (`GET /v1/voices/{id}`).
- **Pipeline A audio** (roadmap P3.3).
- **The export check** that blocks silent dialogue in the cut (P0.4).
