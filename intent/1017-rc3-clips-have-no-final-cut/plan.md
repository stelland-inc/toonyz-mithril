# Plan: RC3 clips can be cut into one finished video

Source: intent/1017-rc3-clips-have-no-final-cut/intent.md, spec.md
Issue: #1017
Status: done (sandbox-verified by Rafi 2026-11-16)
Date: 2026-11-12

## Context
RC3 is the main pipeline. It ends at one clip per shot (`rc3-video`), so a PD can't get one finished video
out of Mithril. A's `timeline-review` can't serve it (it reads A's clip store). The spec (accepted) adds a
`rc3-final-cut` step (stage 45), a "use this draw" choice in `rc3-video`, timed Korean dialogue captions, and a
new backend export job `rc3_cut`. This plan orders that work bottom-up, one green commit per step.

Covers `text-to-video-rc3` and `webnovel-trailer-rc3` (shared `RC3_STAGES`). No NSFW RC3 variant exists.
No prompt changes. No new gate: backend routes mount through `include_rc3_routers` (`rc3_enabled`
kill-switch), frontend through `NEXT_PUBLIC_RC3_ENABLED`.

## Files that change

Backend (`mithril-backend/`)
| File | Change | Req |
|------|--------|-----|
| scripts/audit_rc3_cut_size.py (new) | read-only sandbox audit: clips, done clips, total/max seconds per video plan | sizing |
| app/workers/handlers/rc3_clip_generation.py | history entry also copies `lipsyncStatus` + `dialogueTiming`; a new draw writes `chosenVideoKey: None` | R3, R9 |
| app/core/video_cut.py (new) | pure: clamps (same limits as `exportSpec.ts`), cue windows after trim/rate, ffmpeg argument builder (canvas, trim, atempo/setpts, fades, volume, silent audio, `drawtext` per cue with `enable`) | R4, R7 |
| app/assets/fonts/NotoSansKR-Variable.ttf (new) | copy of `public/fonts/NotoSansKR-Variable.ttf`; shipped by existing `COPY app/` | R4 |
| app/config.py | `rc3_cut_font_path` default to the asset above | R4 |
| app/models/job.py | `JobType.RC3_CUT`; `Rc3CutClip`, `Rc3CutJobSubmitRequest`, `Rc3CutJobStatusResponse`; `JobQueueDocument` cut fields | R6, R8 |
| app/core/state_machine.py | transitions for `rc3_cut` if the generic image-style ones don't apply | R8 |
| app/services/firestore.py | `create_rc3_cut_job`, cut doc `.../videoPlans/{plan}/cuts/{jobId}` writes, project `finalVideoUrl` | R8 |
| app/api/routes/rc3_cut_jobs.py (new) | `/rc3-cut-jobs/{submit,status,cancel}` | R6, R8 |
| app/api/routes/__init__.py, app/api/rc3_gate.py | register router in `RC3_ROUTERS` | R1 |
| app/workers/handlers/rc3_cut_generation.py (new) | D14 checks, S3 download by key, probe, run ffmpeg via `video_cut`, upload `projects/{p}/rc3/{run}/cuts/{jobId}.{ext}`, write cut doc + `finalVideoUrl`, log `latencyMs`/`renderSec` | R5–R8 |
| app/workers/tasks.py | `process_rc3_cut_job` task | R8 |
| tests/test_rc3_cut_core.py, test_rc3_cut_handler.py, test_rc3_cut_route.py (new); tests/test_rc3_clip_handler.py | see Proof | all |

Frontend (`src/`)
| File | Change | Req |
|------|--------|-----|
| components/Mithril/services/firestore/types.ts | `Rc3Clip.chosenVideoKey?`, history entry `lipsyncStatus?`/`dialogueTiming?`; `Rc3Cut` type | R3, R8, R9 |
| components/Mithril/services/firestore/rc3Runs.ts | `rc3ChosenDraw(clip)`, `markRc3ClipDraw(...)` (merge write), `subscribeToRc3Cuts(...)`, `toRc3Cut` | R3, R8 |
| components/Mithril/hooks/useRc3Selection.ts | add `planId` (cleared when run/direction/storyboard changes) | R2 |
| components/Mithril/Rc3Script/components/VideoSection.tsx | plan button writes `planId`; draw list with "Use this draw" + "Used in final cut" badge | R2, R3 |
| components/Mithril/VideoTimeline/mockClips.ts | `TimelineClip.captionCues?` | R4 |
| components/Mithril/VideoTimeline/captionCues.ts (new) | pure: map cues through trim/rate; active cue at a playhead | R4 |
| components/Mithril/VideoTimeline/VideoTimelineEditor.tsx | show active cue when `captionCues` set, else `caption` (A path unchanged) | R1, R4 |
| components/Mithril/Rc3Script/utils/finalCut.ts (new) | pure `rc3TimelineClips(plan, clips, frames, storyboard, direction, script)`: chosen draw, left-out shots, stale notes, cues vs joined caption | R4, R5, R9 |
| app/api/rc3-cut/orchestrator/{submit,status,cancel}/route.ts (new) + routes.test.ts | thin proxies, same shape as `api/rc3-clip/orchestrator` | R8 |
| components/Mithril/Rc3Script/hooks/useRc3CutOrchestrator.ts (new) + test | submit + Firestore status; `initialSnapshotRef`, `processedJobIdsRef`, `pendingUpdates`, `clearPendingUpdates`, reset on project change | R8 |
| components/Mithril/Rc3Script/steps/Rc3FinalCutStep.tsx (new) | pickers (run/direction/storyboard/plan), amber notes, editor, `ExportDialog`, progress, latest cut + collapsed "Earlier cuts (N)", auto-download on completion | R1, R2, R5, R8 |
| components/Mithril/config/projectTypes.ts | `{ id: 45, key: 'rc3-final-cut', ... component: 'Rc3FinalCutStep' }` at end of `RC3_STAGES` | R1 |
| components/Mithril/Mithril.tsx | component map entry | R1 |
| public/translations.csv + src/lib/i18n/translations.generated.ts | new keys, ko first | R1 |
| Rc3Script/steps/Rc3Steps.test.tsx, components/VideoSection.test.tsx, utils/finalCut.test.ts, VideoTimeline/captionCues.test.ts, hooks/useRc3Selection.test.ts | see Proof | all |

## Order of work
1. **Measure cut size (sizing).** `scripts/audit_rc3_cut_size.py`, read-only on sandbox `collection_group("videoPlans")` + clips. Free. Done when: plan updated with max/median clip count and seconds; choose one ffmpeg graph if max ≤ 20 clips and ≤ 180 s, else per-clip segments + concat demuxer (affects step 7).
   **Result (2026-11-12, sandbox, 6 plans):** max 17 clips / 9 done / 45 s; median 2 clips / 8 s; longest clip 5 s. → **one ffmpeg graph**. Sandbox plans are small; builder still caps at 20 done clips / 180 s and fails `invalid_request` above, so a bigger prod plan cannot starve the worker.
2. **Clip handler: history keeps line data, redraw clears pick (R3, R9).** Done when: `pytest tests/test_rc3_clip_handler.py` covers both; old history entries still load.
3. **Frontend types + draw helpers (R3, R9).** `chosenVideoKey`, history fields, `rc3ChosenDraw` (invalid key → current), `markRc3ClipDraw`. Done when: unit tests in `rc3Runs.test.ts` green, `npx tsc --noEmit` clean.
4. **Plan selection (R2).** `planId` in `Rc3Selection`; `VideoSection` writes it and reads it as default. Done when: `useRc3Selection.test.ts` + `VideoSection.test.tsx` green.
5. **Draw list in `rc3-video` (R3).** Expand "N earlier draws", "Use this draw", badge, i18n keys. Done when: `VideoSection.test.tsx` covers mark + badge; `npm run i18n:generate -- --check` passes.
6. **Timed captions in the editor (R4, R1).** `captionCues` type, `captionCues.ts`, editor shows active cue. Done when: `captionCues.test.ts` green; A `timeline-review` tests unchanged.
7. **Backend `video_cut` core + font (R4, R7).** Pure builder, clamps, cue windows; font asset + setting. Done when: `pytest tests/test_rc3_cut_core.py` green (no ffmpeg needed); one local ffmpeg smoke run on two sample clips burns Korean text.
8. **Backend `rc3_cut` job (R5–R8).** CLAUDE.md checklist: enum + models, state machine, firestore methods, route, router in `RC3_ROUTERS`, handler, task. Done when: `test_rc3_cut_handler.py` (D14 key checks, left-out, cut doc, `finalVideoUrl`) and `test_rc3_cut_route.py` green; full `pytest` green.
9. **Frontend proxies + orchestrator hook (R8).** Done when: `routes.test.ts` + `useRc3CutOrchestrator.test.ts` (initial snapshot, return after navigation) green.
10. **`finalCut.ts` mapping (R4, R5, R9).** Done when: `finalCut.test.ts` covers chosen draw, invalid key, failed/generating left out, stale note, cues vs joined caption, pre-#1009 docs.
11. **Stage 45 + `Rc3FinalCutStep` (R1, R2, R5, R8).** Done when: `Rc3Steps.test.tsx` covers stepper position, plan default, amber notes, export disabled while running, latest + earlier cuts; `npx tsc --noEmit`, `npm run test`, `npm run lint` (exit 0), i18n check pass.
12. **Sandbox verify (all).** Deploy backend first (additive contract), then frontend. One project per RC3 type: export, ffprobe length vs timeline (R7), frames at cue times (R4), one failed shot (R5), older draw (R3), leave/return during export (R8), A `timeline-review` export unchanged (R1). Free (no provider calls), but a redraw for R3 is a paid Seedance call: ask first, or use a clip that already has history.
13. **#1014 note (D19).** Comment on #1014 naming `rc3_cut` as unbooked RC3 spend — ask before posting.

## Risks
| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Step 8 is the riskiest**: one ffmpeg graph over many inputs | memory/time on the shared `mithril_jobs` worker; delays paid clip jobs | step 1 sizes it; segment fallback; cut is a single job per plan, second export disabled |
| `drawtext` per cue (many filters) | long filter strings, escaping Korean | text via `textfile`, as A does (`concatClips.ts`); unit test the builder |
| Page writes `chosenVideoKey` on clip doc | Firestore rules may block client writes to clip docs | check rules in step 3; approvals already merge-write sibling docs (`markRc3FrameApproved`) |
| Redraw vs page pick race | wrong draw used | handler's `null` wins (D4); accepted |
| Shared editor change | could alter A preview/export | cues only when set; A tests in step 6 + sandbox in step 12 |
| Font +~10 MB in image | build size | accepted |

## Rejected alternatives
- Point stage 39 / Next.js concat route at RC3 clips: 300 s `maxDuration`, trusts browser URLs, branches A's code.
- Extend `video_assemble`: video-to-video contract (`restyle_job_ids`, audio modes) would carry two shapes.
- Python copy of the caption rule + parity test: caption text is not a trust risk; one TS rule is enough.
- Persist `Rc3Selection` in Firestore: other RC3 steps hold it in memory; out of scope.
- `fonts-noto-cjk` apt package: much larger than one TTF; `COPY app/` already ships assets.

## Proof
- R1: `Rc3Steps.test.tsx` (stage 45 after `rc3-video`); A timeline tests unchanged; sandbox A export.
- R2: `useRc3Selection.test.ts`, `Rc3Steps.test.tsx` plan default.
- R3: `test_rc3_clip_handler.py` (redraw clears pick), `VideoSection.test.tsx`, `finalCut.test.ts`; sandbox older-draw export.
- R4: `captionCues.test.ts`, `test_rc3_cut_core.py` cue windows; sandbox frames at cue times.
- R5: `finalCut.test.ts`, `test_rc3_cut_handler.py` `leftOut`; sandbox failed shot.
- R6: `test_rc3_cut_handler.py` foreign/unknown key → `invalid_request`, nothing uploaded.
- R7: `test_rc3_cut_core.py` durations; sandbox ffprobe within ±0.1 s per clip.
- R8: `useRc3CutOrchestrator.test.ts`, `Rc3Steps.test.tsx` earlier cuts; sandbox leave/return.
- R9: `finalCut.test.ts` + `rc3Runs.test.ts` with pre-#1009 docs and old history entries.
- Always: `npx tsc --noEmit`, `npm run test`, `npm run lint` (exit code), `npm run i18n:generate -- --check`, backend `pytest`.
- Baseline: none (no RC3 cut exists); step 1 records size numbers.

## Out of scope
From intent: English/translated subtitles, whole-cut voice/music, stills for missing shots, credit booking,
migrating `video_assemble` or A's concat route, A `timeline-review` changes. Deferred by plan: persisting
`Rc3Selection` across reloads; narration captions.
