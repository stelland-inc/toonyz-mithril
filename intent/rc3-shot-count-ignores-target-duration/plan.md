# Plan: An RC3 shot budget from the target duration, and 4–10 s clips, behind a gate

Source: intent/rc3-shot-count-ignores-target-duration/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch2`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

Backend (`mithril-backend/`)

| File | Change |
|------|--------|
| app/prompts/rc3_shot_budget.py (new) | `RC3_SHOT_BUDGET_RULES` (Korean); `shot_budget`, `budget_report`, `over_target`; `BUDGET_REQUEST_DURATIONS_SEC = 4..10` |
| app/prompts/rc3_templates.py | `rc3_direction_budget` v1 and `rc3_direction_one_framing_budget` v1; `direction_template(one_framing, shot_budget)` |
| app/prompts/registry.py, prompts.lock.json | register and lock both; existing hashes unchanged |
| app/workers/handlers/rc3_direction_generation.py | template from `direction_template`; writes `shotBudget` with the gate |
| app/core/rc3_video.py | `seedance_profile`, `brief_overlay`, `shot_lengths`, `fill_to_target` take an optional list of lengths (default the 5/8/10 grid) |
| app/workers/handlers/rc3_video_request_generation.py | the gate passes 4–10 s; writes `planWarnings` (`OVER_TARGET`) |
| app/models/provider.py, app/providers/seedance.py | `VideoSubmitRequest.exact_duration`: send a whole 4–15 s as given, otherwise snap to the grid as before |
| app/workers/handlers/rc3_clip_generation.py | RC3 clips set `exact_duration=True` (5/8/10 are sent unchanged) |
| app/config.py | `rc3_shot_budget_enabled: bool = False` |
| tests/test_rc3_shot_budget.py (new) | budget maths; templates; direction gate on and off; lengths and fill; profile; provider exact length; RC3 clips ask for exact length |
| tests/test_rc3_video_request_handler.py | gate on: 4–10 s profile and `OVER_TARGET`; gate off: grid, no warning |

Frontend

| File | Change |
|------|--------|
| services/firestore/types.ts | `Rc3ShotBudget`, `Rc3Direction.shotBudget?`, `Rc3VideoPlan.planWarnings?` |
| Rc3Script/components/DirectionSection.tsx + test | over / under budget warning |
| Rc3Script/components/VideoSection.tsx + test | over-target warning under the total |
| public/translations.csv (+ generated) | `rc3_direction_shot_budget_over`, `rc3_direction_shot_budget_under`, `rc3_video_over_target` |

## Measurement

Rerun direction on the batch 1 episode with both gates on, and compare:
- shot count (28 before);
- in-clip cuts;
- planned length (140 s before).

Direction costs one Gemini call; clips are paid separately and need the PD's go-ahead.

## Verification

- Backend: shot budget, video request handler, video core, shot rules, direction handler, clip handler, provider and prompt lock tests (215 passed, 1 skipped, plus 18 in the new file).
- Frontend: Direction and Video section tests (98 passed); `tsc` and ESLint clean; translations valid.
