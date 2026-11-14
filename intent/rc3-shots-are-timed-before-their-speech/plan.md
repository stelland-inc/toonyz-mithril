# Plan: the speech-first duration planner

Source: intent/rc3-shots-are-timed-before-their-speech/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_DURATION_PLANNER_ENABLED` | off (on in `rc3.v2`) | Everything in the intent. The frontend reads it as `durationPlanner`. |

## Data

| Where | What |
|---|---|
| Run doc | `speechLoad`: `speechSec`, `scenesSec`, `targetSec`, `share`, `warnings`. |
| Plan doc | `duration` (architecture §3.11): `targetSec`, `toleranceSec`, `solver`, `speech`, `shots[{needSec, desiredSec, renderSec, speechSource, …}]`, `plannedTotalSec`, `verdict`, `lineTooLong`, `remedies`. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_duration.py` (new) | Speech estimate, `speech_load`, `needs`, `solve` (dp-v1), `remedies`, `plan_codes`. |
| `app/workers/handlers/rc3_video_request_generation.py` | 4–15 s profile, the solve in place of fill-to-target, codes, the `duration` record. |
| `app/workers/handlers/rc3_script_generation.py` | `speechLoad`. |
| `app/core/lipsync_warp.py`, `app/workers/handlers/lipsync_dialogue.py` | `same_length`, which compares Korean syllables. |
| `app/config.py`, `rc3_profiles.py`, `rc3_approvals.py` | Setting, `rc3.v2`, `durationPlanner`. |
| `src/components/Mithril/Rc3Script/components/DurationPlanPanel.tsx` (new), `VideoSection.tsx`, `services/firestore/types.ts` | Verdict, remedies and per-shot lengths on the plan. |
| `VideoTimeline/VideoTimelineEditor.tsx`, `TimelineTrack.tsx`, `ClipItem.tsx`, `steps/Rc3FinalCutStep.tsx` | `speedLocked`: no speed control; export at 1×. |
| `public/translations.csv` | 14 keys. |

## Verification

- **Backend:** `tests/test_rc3_duration.py` (11). Plan, script, lip-sync, clip, video, dialogue, budget and speech suites: 507 passed.
- **Frontend:** `DurationPlanPanel.test.tsx` (3), video section, steps and timeline: 140 passed. `tsc` is clean.
- **Pending (paid, by the PD):**
  - TTS for about 14 ep.1 lines (under $1), with speech timing on.
  - One full ep.1 render under the Q-plan budget.
  - Check:
    - 60 s ± 6 s planned;
    - 0 truncated lines;
    - the 80 s case is reported with remedies before any render (DUR-T01..T08, T11, T14, VOX-T14..T15, T23..T24, STY-T28).
