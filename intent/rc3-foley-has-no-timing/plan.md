# Plan: Timed Foley in the RC3 final cut, behind a gate

Source: intent/rc3-foley-has-no-timing/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/core/rc3_visual_qa.py | `clip_checklist(..., timing=True)` adds `timing` items with `event = "SHOT#i"` for the Foley verbs. The reply schema allows `seconds`. `event_times(check)` |
| app/core/rc3_sound_plan.py | `FOLEY_VERBS`; Foley cues carry `event`; `segments(..., event_times, trims_in, rates)` returns `foley` placed at `clip start + (t - trim) / rate`, within the clip |
| app/core/video_cut.py | `SoundLayer.fade`; `FOLEY_VOLUME`, `FOLEY_FADE_SEC` |
| app/workers/handlers/rc3_sound.py | `render_foley` (2 s, no loop); Foley layers; the report counts `foley` |
| app/workers/handlers/rc3_clip_generation.py | the timing questions with the gate |
| app/workers/handlers/rc3_cut_generation.py | `_event_times` from the clips' checks (only the draw the cut uses), passed with the trims and speeds |
| app/config.py | `rc3_foley_enabled` |
| tests/test_rc3_foley.py (new), tests/test_rc3_sound.py | timing questions; event times; placement after trim and speed; a kept attack; one render; the request; event times from the right draw |

**Frontend:** `soundBed.foley`; the cut card line counts the Foley cues.

## Verification

- **Backend:** Foley tests 7 passed; sound, visual QA, cut and clip tests 81 passed.
- **Frontend:** final cut step tests 10 passed; `tsc` and ESLint clean.
- **QA (in A3 and A4):** listen to the door and fall cues in ep.1, and check that each lands within about a quarter second of the picture. Also note how often the model gives no time.
