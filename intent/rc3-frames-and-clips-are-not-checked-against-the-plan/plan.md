# Plan: Warn-only vision checks of RC3 keyframes and clips against the plan, behind a gate

Source: intent/rc3-frames-and-clips-are-not-checked-against-the-plan/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`, on top of scene graph v1 and performances; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Gate

`RC3_VISUAL_QA_ENABLED` turns the checks on. It has an effect only when `RC3_SCENE_GRAPH_ENABLED` is also on.

`RC3_VISUAL_QA_MODEL` picks the model; the default is `gemini-2.5-flash`. See "Model choice" below.

## Cost

There is one Flash call per drawn frame and one per shipped clip.

| Call | Input | Output | Cost |
|---|---|---|---|
| Keyframe | about 3–5k tokens (the frame and 1–3 sheets) | about 500 tokens | under $0.003 |
| 5 s clip | about 2k tokens more | about 500 tokens | under $0.005 |

The cost is booked like every RC3 call.

## Flow

1. **Questions.** `rc3_visual_qa.keyframe_checklist` and `clip_checklist` build numbered yes/no questions from the current scene graph. Each question has a kind, a severity (hard or soft), the expected answer and a correction. There are no questions without a current graph.
2. **Call.** `rc3_visual_qa_check.run_check` sends a payload with no expected answers, plus the character sheets in order, then the checked frame or clip as inline media. The template is `rc3_visual_qa` v1, the schema is `{answers: [{id, answer: yes|no|unsure, seen}]}`, and the call goes through `call_stage`.
3. **Recording.** The call is recorded at `rc3/{project}/{run}/qa/{keyframe|clip}_{shot}_{job}.json`.
4. **Judging.** `judge` counts passed, unsure and unanswered answers. It lists each mismatch with expected, seen and the correction. The level is `hard` if any hard question failed, otherwise `soft` if anything failed, otherwise `ok`.
5. **Where the result goes.**
   - Frame: `visualQa` is written right after the frame is done, before the job completes, so the next chained frame starts after it.
   - Clip: `visualQa` is part of the `done` write, after the script, direction and storyboard currency checks, so a clip that is thrown away is never checked.
6. **Failures never fail the frame or clip.** No API key, a provider error, a schema mismatch or media over 18 MB is stored as `visualQa.error` with `level: null`. `call_stage`'s "failed" status write is filtered out, and the handlers catch everything else.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/core/rc3_visual_qa.py (new) | checklists, `cast_names`, `payload`, `reply_schema`/`reply_errors`, `judge`, `image_mime`, `calibration_rows`, `cohen_kappa`, `score_rows`; `MAX_INLINE_BYTES`, `CALIBRATION_MIN_ITEMS = 50`, `KAPPA_READY = 0.6` |
| app/prompts/rc3_visual_qa.py (new) | `rc3_visual_qa` v1: answer only from the checked attachment, use sheets only to recognise people, unsure only when not visible, say what was seen |
| app/prompts/registry.py, prompts.lock.json | register and lock it (61 templates) |
| app/workers/handlers/rc3_calls.py | `call_stage(..., media=[(bytes, mime)])` sends the SDK's dict contents (text, then attachments) and records media types and sizes; it refuses media for a non-Gemini provider |
| app/workers/handlers/rc3_visual_qa_check.py (new) | `character_references`, `sheet_references`, `run_check` (never raises) |
| app/workers/handlers/rc3_frame_generation.py | `_check_frame` after the done write |
| app/workers/handlers/rc3_clip_generation.py | `_check_clip` (downloads only the characters' sheets) into the done write |
| app/config.py | `rc3_visual_qa_enabled`, `rc3_visual_qa_model` |
| scripts/rc3_visual_qa_calibrate.py (new) | `export` a run's answers to CSV with an empty `pd` column; `score` a labelled CSV (κ per kind, ready or not); no provider calls |
| tests/test_rc3_visual_qa.py (new) | both checklists on a two-character fixture; empty shot and stale graph; judge; payload hides answers; schema; mime; κ worked example and readiness; calibration rows and script; the call (attachment order, recording, cost); failed, oversized and non-Gemini calls; frame and clip handlers with the gate on and off |

**Frontend**

| File | Change |
|------|--------|
| services/firestore/types.ts | `Rc3VisualQa`, `Rc3VisualQaFinding`; `visualQa?` on frames and clips |
| Rc3Script/components/VisualQaLine.tsx + test (new) | passed count, or each mismatch (hard in red) with expected, seen and fix, or "did not run" |
| StoryboardSection.tsx, VideoSection.tsx + tests | the line on done frame and clip cards |
| public/translations.csv (+ generated) | `rc3_visual_qa_ok`, `_issues`, `_expected_seen`, `_fix`, `_not_run` |

## Model choice

**The default is `gemini-2.5-flash`**, the same model as the other Flash stages in this codebase.
- Google retires Gemini 2.5 and routes it to newer models from 2026-12-01.
- The decision for all RC3 text stages is still open. It is one setting here.

## Measurement (paid; in the end-of-work QA run)

- **Answer quality on batch 1.** Run the checks on the batch 1 keyframes and clips: about 50 frames and 25 clips, well under $1. Expected catches:
  - the extra people in S01;
  - the lettering in the frames and clips (V-04);
  - Narin's outfit change.
- **Labels.** Export the answers and have the PD label them. Score κ per kind.
- **Promotion.** A kind with κ ≥ 0.6 over 50 items can be proposed for auto-redraw (frames) or for stopping a chain (clips) in a follow-up.

## Verification

- **Backend:** visual QA tests 14 passed. Full suite 3,817 passed; 8 failures, the same known environment failures as before.
- **Frontend:** full suite 2,511 passed; `tsc` and ESLint clean; translations valid.
