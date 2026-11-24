# Plan: progress, observability and labels

Source: intent/rc3-running-work-is-invisible/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_PROGRESS_ENABLED` | off (on in `rc3.v3`) | Phases and ETA, health counters and alerts, `/rc3-health`. The frontend reads it as `progress`. |
| `RC3_QUALITY_PROFILE=rc3.v3` | | `rc3.v2` plus the Phase 2 switches. |

The image cost fix and the labels are not gated.

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/services/credits.py` | `IMAGE_MODEL_PRICING`, `image_call_cost`, thinking-token price. |
| `app/providers/image/gemini.py`, `base.py` | `IMAGE_USAGE` (model, tokens); `allow_fallback`. |
| `app/workers/handlers/rc3_calls.py` | `image_call()`. |
| RC3 frame handler, `rc3_background_views.py`, `rc3_world.py`, `prop_design_sheet_generation.py` | Book the real cost; `imageCall` on frames; no fallback; the head crop pass is booked. |
| `app/runtime/progress.py` (new) | `mark`, `record`, ETA from the health metrics. |
| `app/runtime/health.py` (new), `app/api/routes/rc3_health.py` (new) | Counters, stuck-job alert, snapshot, `GET /rc3-health`. |
| `app/runtime/reaper.py`, `lease.py` | Count and alert reaped jobs; count retries by class. |
| Script, direction, frame and clip handlers | Phase marks. |
| `app/config.py`, `rc3_profiles.py`, `rc3_approvals.py` | The setting, `rc3.v3`, `progress`. |
| `src/components/Mithril/Rc3Script/components/Rc3Progress.tsx`, `variantWord.ts`, `utils/entityLabels.ts` (new) | The progress line; labels. |
| `StoryboardSection.tsx`, `VideoSection.tsx`, `RunDetail.tsx`, `ScriptBeatEditor.tsx`, `services/firestore/types.ts` | Progress on frames, clips and runs; labels; speakers; the re-voice button. |
| `public/translations.csv` | 20 keys. |

## Verification

- **Backend:**
  - `tests/test_rc3_image_cost.py` (4) and `tests/test_rc3_progress.py` (8) pass.
  - The full suite passes, except the 8 tests that failed before Phase 0 (environment).
- **Frontend:**
  - `entityLabels.test.ts` (3), `Rc3Progress.test.tsx` (3) and the RC3 suite pass (782 tests).
  - `tsc` is clean.
- **Not yet observed:** a running job's phase and ETA in the sandbox. It needs `rc3.v3` and a paid draw.
