# Plan: Free ffmpeg checks on RC3 clips, behind a gate

Source: intent/rc3-clip-defects-reach-the-final-cut/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch2`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

Backend (`mithril-backend/`)

| File | Change |
|------|--------|
| app/core/clip_checks.py (new) | ffmpeg arguments (scene score > 0.3, `blackdetect`, first-frame SSIM at 320×180 grey); parsers; `summarize` with the flags; pure |
| app/workers/handlers/rc3_clip_generation.py | with the gate, after shipping: write the clip, fetch the approved frame, run the three passes (60 s timeout each), record `clipChecks`; fail-open |
| app/config.py | `rc3_clip_checks_enabled: bool = False` |
| tests/test_rc3_clip_checks.py (new) | parsers and flags; real ffmpeg on synthetic clips (a hard cut, a fade, a still clip, the frame vs an inverted frame); handler with the gate on, off, and with a failed check |

Frontend

| File | Change |
|------|--------|
| services/firestore/types.ts | `Rc3ClipChecks`, `Rc3Clip.clipChecks?` |
| Rc3Script/components/VideoSection.tsx + test | warning list or "checks passed" line on the clip card |
| public/translations.csv (+ generated) | `rc3_video_check_cut`, `rc3_video_check_fade`, `rc3_video_check_opening`, `rc3_video_check_ok` |

## Calibration (done, local, no paid calls)

Batch 1 clips (2026-11-13), run through `clip_checks` against their approved frames:

| Result | Clips |
|---|---|
| Cuts found | S02_SH040 (1.17 s, 1.33 s; a very fast pan), S03_SH030 (1.83 s), S03_SH140 (1.38 s). The same as the earlier ffmpeg count. |
| No black segments | all 25 |
| Opening similarity | 0.14–0.87 |
| Flagged below 0.5, opened elsewhere (checked by eye) | S01_SH060 0.37, S03_SH010 0.21, S03_SH020 0.14, S03_SH030 0.25, S03_SH100 0.37 |
| Flagged below 0.5, same subject framed wider | S03_SH120 0.21 |
| Lowest unflagged | S01_SH030 0.55: the listener on the right is missing |

Evidence: `docs/test-runs/media/2026-11-13-batch1-opening-similarity-pairs.png` (gitignored).

## Verification

- Backend: clip checks (8 passed), first-frame mode and clip handler tests (44 passed).
- Frontend: Video section tests (62 passed); `tsc` and ESLint clean; translations valid.
