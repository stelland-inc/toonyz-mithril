# Plan: Structured performances for RC3, behind a gate

Source: intent/rc3-performances-are-generic/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`, on top of scene graph v1; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Gate

`RC3_PERFORMANCE_ENABLED`, effective only with `RC3_SCENE_GRAPH_ENABLED`. It adds no extra call: the existing staging call uses a longer template and schema.

## Files that change

Backend (`mithril-backend/`)

| File | Change |
|------|--------|
| app/prompts/rc3_performance_lexicon.py (new) | 55 nuances in 9 families; each with face/body cues and NOT cues; intensity words; `describe`, `contrast`, `lexicon_text` |
| app/prompts/rc3_staging.py | `rc3_staging_performance` v1 (base text + PERFORMANCE section + nuance list, hash includes the lexicon); `performance_schema()` adds `events[].salience` and `shots[].performances[]` (role, intent, nuance/start/end from the lexicon, intensity 1–5, gaze, reacts_to) |
| app/prompts/registry.py, prompts.lock.json | register and lock the template |
| app/core/rc3_scene_graph.py | `check_performance` (`NO_PERFORMANCE` warning, `MISSING_REACTION` error, `EMOTION_JUMP` warning), joined into `check`; `compile_performance`; `performance_for_shot` |
| app/workers/handlers/rc3_direction_generation.py | the gate picks the performance template and schema for the staging call |
| app/workers/handlers/rc3_frame_generation.py, rc3_clip_generation.py | PERFORMANCE block after the STAGING block, recorded in `stagingBlock` |
| app/config.py | `rc3_performance_enabled: bool = False` |
| tests/test_rc3_performance.py (new) | lexicon; template and schema; reactions on the batch 1 vanishing (S01_SH070); a reaction in the next shot; missing performance; emotion jump; block text; staging call and clip prompt with the gate on and off |

Frontend

| File | Change |
|------|--------|
| services/firestore/types.ts | `Rc3StagingPerformance`; `events[].salience?`; `shots[].performances?` |
| Rc3Script/components/StagingPanel.tsx + test | performances per shot: nuance or shift, intensity, intent, reacts to |
| public/translations.csv (+ generated) | `rc3_staging_reacts_to` |

## Measurement (paid; in the end-of-work QA run)

On the batch 1 episode, with the scene graph and performance gates on:
- **Reactions:** in S01_SH070 the girl reacts to the boy vanishing; in S03_SH130 Narin reacts to Eunho's warning.
- **Look-alike nuances:** a benchmark of 20 pairs (design §11.4, about $24) decides whether the lexicon cues read better than plain labels before this gate is a default.

## Verification

- Backend: performance tests (11 passed); scene graph and staging tests unchanged.
- Frontend: staging panel tests (5 passed); full suite 2,504 passed; `tsc` and ESLint clean; translations valid.
