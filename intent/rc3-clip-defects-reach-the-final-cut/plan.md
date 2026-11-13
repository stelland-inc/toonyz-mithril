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
| app/core/clip_checks.py (new) | ffmpeg arguments (scene score > 0.3, `blackdetect`, first-frame SSIM on 160×90 centre-cropped, blurred grey); parsers; `summarize` with the flags; pure |
| app/workers/handlers/rc3_clip_generation.py | with the gate, after shipping: write the clip, fetch the approved frame, run the three passes (60 s timeout each), record `clipChecks`; fail-open |
| app/config.py | `rc3_clip_checks_enabled: bool = False` |
| tests/test_rc3_clip_checks.py (new) | parsers and flags; real ffmpeg on synthetic clips (a hard cut, a fade, a still clip, the frame vs an inverted frame); handler with the gate on, off, and with a failed check |

Frontend

| File | Change |
|------|--------|
| services/firestore/types.ts | `Rc3ClipChecks`, `Rc3Clip.clipChecks?` |
| Rc3Script/components/VideoSection.tsx + test | warning list or "checks passed" line on the clip card |
| public/translations.csv (+ generated) | `rc3_video_check_cut`, `rc3_video_check_fade`, `rc3_video_check_opening`, `rc3_video_check_ok` |

## Calibration (done, local)

**Cuts.** On the batch 1 clips (2026-11-13), cuts were found in:
- S02_SH040, at 1.17 s and 1.33 s (a very fast pan);
- S03_SH030, at 1.83 s;
- S03_SH140, at 1.38 s.

This matches the earlier ffmpeg count. No clip has black segments.

**Opening similarity.**
- **The first setting was too strict.** It compared the clip's first frame and the approved frame as 320×180 grey.
  - A clip bound in first-frame mode (the probe, S03_SH010) visibly opens on its frame but scored 0.54.
  - Seedance redraws the first frame with small line and colour changes, and the frame image is 1376×768 against a 1280×720 clip.
- **The setting now used:** both pictures centre-cropped to 16:9, shrunk to 160×90, blurred with σ = 1, grey.

| Clips (batch 1, reference mode) | 320×180 | 160×90 blurred |
|---|---|---|
| S03_SH010 (opens on the empty room) | 0.21 | 0.12 |
| S03_SH020 (restarts the door opening) | 0.14 | 0.13 |
| S03_SH030 (another point of view) | 0.25 | 0.22 |
| S03_SH120 (same face, framed wider) | 0.21 | 0.23 |
| S01_SH060 (much tighter than the frame) | 0.37 | 0.42 |
| S03_SH100 (door before the shoe) | 0.37 | 0.44 |
| the other 19 (open on the frame) | 0.55–0.87 | 0.62–0.95 |
| probe S03_SH010 in first-frame mode | 0.54 | 0.85 |

The threshold stays at 0.5. It separates the six openings that were checked by eye (0.12–0.44) from the rest (≥ 0.62).

Evidence: `docs/test-runs/media/2026-11-13-batch1-opening-similarity-pairs.png` (gitignored).

## Verification

- Backend: clip checks (8 passed), first-frame mode and clip handler tests (44 passed).
- Frontend: Video section tests (62 passed); `tsc` and ESLint clean; translations valid.
