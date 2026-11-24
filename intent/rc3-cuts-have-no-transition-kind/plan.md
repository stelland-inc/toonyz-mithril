# Plan: Transitions, chained clips and dips for RC3, behind a gate

Source: intent/rc3-cuts-have-no-transition-kind/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`, on top of the scene graph and the batch 2 first-frame mode; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Gate

`RC3_TRANSITIONS_ENABLED`. It has an effect only when `RC3_SCENE_GRAPH_ENABLED` is also on. Chaining also needs `RC3_FIRST_FRAME_MODE_ENABLED`.

It adds no extra call. The existing staging call uses a longer template and schema:
- `rc3_staging_transitions`, or
- `rc3_staging_performance_transitions` when the performance gate is also on.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/prompts/rc3_staging.py | `TRANSITION_KINDS` (11); TRANSITIONS text; the two templates above (v1); `staging_bundle(performance, transitions)` returns template, schema and validator, and adds `shots[].transition_in {kind, reason}` when the gate is on |
| app/prompts/registry.py, prompts.lock.json | register and lock both templates (60 in the lock) |
| app/core/rc3_scene_graph.py | `check_transitions` (warnings `SCENE_OPENS_CONTINUOUS`, `CONTINUOUS_SETUP_CHANGED`, `OUTFIT_CHANGE_WITHOUT_SKIP`), joined into `check`; `transition_into(doc, shot)` returns kind, previous shot and chain depth; `dip_boundaries(doc)`; `MAX_CHAIN = 3` |
| app/workers/handlers/rc3_direction_generation.py | the staging call takes its template, schema and validator from `staging_bundle` |
| app/workers/handlers/rc3_clip_generation.py | a `continuous` shot at chain depth 1–3 whose previous clip is done and kept its last frame starts from that frame (`frameMode: chain`, `chainedFrom`); otherwise its keyframe as before |
| app/core/video_cut.py | `DIP_SEC = 0.3`; `with_dips(clips, shot_ids, dip_into)` fades out the clip before and fades in the clip of each dip shot; a fade the PD set is kept |
| app/workers/handlers/rc3_cut_generation.py | with the gates on, reads the direction doc and applies `with_dips` before the render |
| app/config.py | `rc3_transitions_enabled: bool = False` |
| tests/test_rc3_transitions.py (new) | bundle variants; the three rules (including Narin dressing mid-action from batch 1); depth and the chain cap; dips; clip handler chain and its fallbacks; cut handler dips with the gate on and off |

**Frontend**

| File | Change |
|------|--------|
| services/firestore/types.ts | `shots[].transition_in?`; `Rc3Clip.frameMode` adds `chain`; `chainedFrom?` |
| Rc3Script/components/StagingPanel.tsx + test | each shot's kind, with the reason as the title |
| Rc3Script/components/VideoSection.tsx + test | "continues from the last frame of SHx" on a chained clip; the sheets-not-sent note also applies to it |
| public/translations.csv (+ generated) | `rc3_video_chained_from` |

## Known limits

- **Clip order.** A chained clip needs the previous clip to be done first. The plan's chain runs shots in order, so this holds. A Redo of one shot uses whatever last frame the shot before it has at that moment.
- **The last-frame URL expires after 24 hours** (Seedance). When a chain resumes later, it reads the kept copy (`lastFrameUrl` on S3 from batch 2), not the provider URL.
- **No cross-dissolves.** Joins are hard cuts or dips only.

## Measurement (paid; in the end-of-work QA run)

On the batch 1 episode, with all gates on:
- **Continuous shots:** for each chained pair, check whether the action carries on with no restart (SSIM between the last frame of A and the first frame of B, plus a look).
- **Drift at depth 3:** check identity and outfit against the sheets.
- **Dips:** the S03 time skip shows one dip and no other fades.

## Verification

- **Backend:** transitions tests 8 passed; RC3, prompt and cut tests 1,292 passed. The one failure, `test_rc3_gate`, is a known environment failure.
- **Frontend:** StagingPanel and VideoSection tests 69 passed; `tsc` and ESLint clean; translations valid.
