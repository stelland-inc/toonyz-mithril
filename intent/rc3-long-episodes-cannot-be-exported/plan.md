# Plan: Export RC3 cuts of up to 60 clips by joining render groups

Source: intent/rc3-long-episodes-cannot-be-exported/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch2`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

Backend (`mithril-backend/`)

| File | Change |
|------|--------|
| app/core/video_cut.py | `MAX_GRAPH_CLIPS = 20` (one graph, as before); `MAX_CLIPS = 60`, `MAX_TOTAL_SEC = 600`; `build_cut_plan` refuses more than one graph's clips and takes `caption_prefix`; new `CutRender` and `build_cut_render` (one plan up to 20 clips, otherwise MP4 segments + a concat-demuxer join by stream copy) |
| app/workers/handlers/rc3_cut_generation.py | builds a `CutRender`; runs each segment with progress scaled to its share of the cut; runs the join; `durationSec` from the render |
| app/models/job.py | `RC3_CUT_MAX_CLIPS = 60` (same as `video_cut.MAX_CLIPS`) |
| tests/test_rc3_cut_core.py | limits; one graph equals the single plan; 25 clips → 20 + 5 segments, MP4 segments, join args and list file; caption file names unique per group |
| tests/test_rc3_cut_handler.py | 25 clips → two segment runs then the join; the join's output is uploaded; over-limit test moved to the new total |
| tests/test_rc3_cut_route.py | the request takes 28 clips and refuses 61; request limit equals the builder's |

Frontend

| File | Change |
|------|--------|
| src/app/api/rc3-cut/orchestrator/submit/route.ts | a validation-list `detail` becomes one line ("clips: …; clips.0.video_key: …") |
| src/app/api/rc3-cut/orchestrator/routes.test.ts | the reason is passed through; generic line when the list has no message |

## Measurement

- **Done, local, no paid calls:** the 25 clips of the 2026-11-13 batch 1 run, rendered through `build_cut_render` with real ffmpeg:
  - 2 segments, joined into a 126.07 s MOV (planned 126.04 s);
  - H.264 1280×720 at 30 fps, AAC;
  - a caption in the second segment drawn on the right clip.
- **Done, 2026-11-14, from the page (no AI calls), with the stack built from this branch:**
  - the batch 1 episode's 25 clips exported as cut `e174c8b1`;
  - "25 clips in 2 render(s)", 125.0 s;
  - render 12.7 s, 214 s in all (mostly downloading the clips);
  - H.264 1280×720 at 30 fps, AAC;
  - the join at 100 s is a clean hard cut;
  - no black frames.

## Verification

- Backend: cut core, handler and route tests (59 passed).
- Frontend: cut route and final-cut step tests (24 passed).
