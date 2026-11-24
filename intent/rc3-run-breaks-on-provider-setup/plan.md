# Plan: Keep RC3 runs working through provider setup problems, and say what went wrong

Source: intent/rc3-run-breaks-on-provider-setup/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch1`; needs acceptance)
Date: 2026-11-14

Small enough that the spec is folded into this plan. No gate: items 1–2 change no generated output, and items 3–4 only
change what is recorded and shown when the voice step already failed.

## Files that change

Backend (`mithril-backend/`)

| File | Change | Outcome |
|------|--------|---------|
| app/__init__.py | `os.environ.setdefault("GOOGLE_GENAI_API_VERSION", "beta")` before any module creates a client | 1 |
| app/providers/llm/gemini.py | `_response_text` (safe), `empty_response_reason` (block / finish / safety); one retry for an empty reply unless the prompt was blocked; the reason in the error and the `ai_call` log | 2 |
| app/workers/handlers/rc3_lipsync.py | `REASON_AUTH_FAILED`, `is_auth_error`; `prepare` returns `Skipped(auth_failed)` with no line, so no plain mux is tried | 3 |
| app/workers/handlers/rc3_clip_generation.py | keep `plain_mux`'s result; write `dialogueAudio` on dialogue clips (applied, fallback, skipped) | 4 |
| tests/test_gemini_empty_response.py (new) | retry once, reason in the error, blocked prompt not retried, API version pinned and overridable | 1, 2 |
| tests/test_rc3_lipsync_failures.py (new) | auth detection, no line on `auth_failed`, `dialogueAudio` on every branch | 3, 4 |

Frontend

| File | Change | Outcome |
|------|--------|---------|
| services/firestore/types.ts | `Rc3Clip.dialogueAudio?` | 4 |
| shared/lipsyncBadge.ts | `silent` on the badge data (fallback or skip with `dialogueAudio: "none"`) | 4 |
| shared/LipsyncControls.tsx | "No audio" labels when silent; `auth_failed` reason | 3, 4 |
| Rc3Script/utils/video.ts | pass `dialogueAudio` | 4 |
| public/translations.csv (+ generated) | `rc3_video_lipsync_reason_auth_failed`, `rc3_video_lipsync_{fallback,skipped}_silent` | 3, 4 |
| utils/video.test.ts, components/VideoSection.test.tsx | badge cases | 4 |

## Verification

- **Backend:** run in the sandbox image with pytest (`mithril-backend-test:local`). New tests pass; RC3 clip, lip-sync
  and TTS booking suites pass.
- **Frontend:** vitest on `video.test.ts` and `VideoSection.test.tsx`; `tsc --noEmit` clean; `npm run i18n:check`
  (the new keys are referenced).
- **Live check on the local stack:**
  - a run with the invalid key shows "No audio (lip-sync skipped) · ElevenLabs key rejected" on dialogue clips;
  - a fresh image runs the glossary step without `GOOGLE_GENAI_API_VERSION` set in `.env`.
