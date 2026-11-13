# Plan: Scene graph v1 for RC3, behind two gates

Source: intent/rc3-shots-have-no-scene-state/intent.md and spec.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

## Gates

| Gate | Effect when on |
|---|---|
| `RC3_SCENE_GRAPH_ENABLED` | the staging pass runs in the direction job; the STAGING block goes to frame and clip prompts |
| `RC3_SEQUENTIAL_KEYFRAMES_ENABLED` | frames are drawn in order within a scene, each with the previous shot's frame as a `previous_shot` reference |

## Files that change

Backend (`mithril-backend/`)

| File | Change |
|------|--------|
| app/core/rc3_scene_graph.py (new) | entry state; `apply_event`; `walk`; `check` (errors and warnings, spec S2); `end_state`; `compile_staging`; `staging_for_shot` (current, non-failed graphs only) |
| app/core/rc3_staging.py (new) | `staging_payload`; `stage_scenes` (scene order, one repair round, `previous_state` carried, fail-open per scene) |
| app/prompts/rc3_staging.py, rc3_staging.schema.json (new) | `rc3_staging` v1 (English), Draft 2020-12 schema; characters carry an English `name` |
| app/prompts/registry.py, prompts.lock.json | `rc3_staging` registered and locked; `image_reference_roles` v2 |
| app/workers/handlers/rc3_calls.py | `call_stage(schema=, validator=)` for a Mithril-owned stage; package stages unchanged |
| app/workers/handlers/rc3_direction_generation.py | with the gate: source paragraphs (fail-open), staging per scene before the direction is written, `sceneGraphs` + `sceneGraphDigest`; staging calls share the direction's `calls` list but never mark it failed |
| app/workers/handlers/rc3_frame_generation.py | STAGING block in the image prompt only (`prompt` unchanged; `stagingBlock` recorded); with the sequential gate the previous shot's frame as a `previous_shot` reference (`previousShot` recorded) and, for chained jobs, the next shot of the scene queued after a draw or a failure |
| app/workers/handlers/rc3_clip_generation.py | STAGING block in the sent prompt before the one-shot line; `stagingBlock` recorded |
| app/workers/handlers/rc3_storyboard_generation.py | with the sequential gate only scene starts are queued (chained); the rest are `queued` with `waitingFor` |
| app/core/rc3_storyboard.py | `scene_neighbours`, `scene_starts` |
| app/models/job.py, app/services/firestore.py | `Rc3FrameJobSubmitRequest.chain` → job `rc3_chain` |
| app/models/reference_roles.py, app/prompts/image.py | role `previous_shot` with its continuity note; older roles render unchanged |
| app/config.py | the two gates, default off |

Backend tests:
- `test_rc3_scene_graph.py`: engine and block; the batch 1 door sequence, a letter handed over, an outfit change;
- `test_rc3_staging.py`: payload, order and carry, repair, failed repair, failed scene, handler on/off/failure;
- `test_rc3_staging_prompts.py`: frame and clip prompts;
- `test_rc3_sequential_keyframes.py`: neighbours, role text, queue on/off, chain, previous shot, failure keeps the chain.

Frontend

| File | Change |
|------|--------|
| services/firestore/types.ts | staging types; `Rc3Direction.sceneGraphs?`, `sceneGraphDigest?`; `Rc3Frame.waitingFor?`, `previousShot?`, `stagingBlock?` |
| Rc3Script/components/StagingPanel.tsx + test (new) | scene look and zones, per-shot camera, in-frame and changes, continuity checks by level, failed scene, stale note |
| Rc3Script/components/DirectionSection.tsx | mounts the panel |
| Rc3Script/components/StoryboardSection.tsx + test | "drawn after the previous shot" while waiting, "drawn following SHx" when done |
| public/translations.csv (+ generated) | `rc3_staging_*` (8), `rc3_storyboard_waiting_previous_shot`, `rc3_storyboard_drawn_after` |

## Cost and time when on (estimated, to measure)

| Gate | Cost | Time |
|---|---|---|
| `RC3_SCENE_GRAPH_ENABLED` | one Gemini call per scene, two when a repair is needed: 3–6 calls an episode, about $0.05–0.15 each | adds those calls, serial, to the direction job |
| `RC3_SEQUENTIAL_KEYFRAMES_ENABLED` | nothing extra | frames of a scene draw one after another: about 5 × 40 s per scene instead of about 3 min for all; scenes stay parallel |

## Measurement (paid; in the end-of-work QA run)

Rerun the batch 1 episode with both gates on and compare against B1:
- staging violations before and after repair;
- clips that contradict the staging, checked by eye and later by batch 6 QA. For example:
  - Eunho inside the room;
  - the door opened twice;
  - Narin dressed in bed;
- frame-to-frame drift in room, light and clothes.

## Verification

- Backend:
  - scene graph, staging, staging prompts and sequential keyframes tests (41 passed);
  - frame, clip, direction, storyboard, prompt lock and role tests unchanged with the gates off;
  - full suite: see the commit.
- Frontend: staging panel, direction, storyboard tests; full suite 2,503 passed; `tsc` and ESLint clean; translations valid.
