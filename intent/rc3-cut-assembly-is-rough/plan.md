# Plan: assembly polish

Source: intent/rc3-cut-assembly-is-rough/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_ASSEMBLY_ENABLED` | off (on in `rc3.v3`) | Everything in the intent. |
| `RC3_TRANSITIONS_ENABLED`, `RC3_JL_CUTS_ENABLED`, `RC3_MOUTH_RULES_ENABLED` | off (on in `rc3.v3`) | The existing batch 5, 18 and 7 features this builds on. |

## Data

| Where | What |
|---|---|
| Cut doc `jlCuts.overlaps[]` | An L overlap also has `cutAt` (source seconds). |
| Cut doc `assembly` | `{fps, captionsTooShort[≤50], captionsTooShortCount}`. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_jl_cuts.py` | `plan_overlaps(..., fixes)`: untouched within `UNTOUCHED_SEC`, `cutAt`, the line's end plus `L_TAIL_SEC`, no L cut that would cut the line off. `apply_overlaps` uses `cutAt`. |
| `app/core/rc3_captions.py` (new) | `fit(cues, clip_start, clip_end)`. |
| `app/core/rc3_scene_graph.py` | `dip_boundaries(..., scene_changes)`. |
| `app/core/video_cut.py` | `ExportOptions.fps`, used by the filter graph. |
| `app/workers/handlers/rc3_cut_generation.py` | `_fit_captions`, `_probe_fps`, the `assembly` report. |
| `app/workers/handlers/rc3_clip_generation.py` | `_without_line` in the closed-mouth request. |
| `app/config.py`, `app/core/rc3_profiles.py` | The setting and `rc3.v3`. |

## Verification

- **Backend:**
  - `tests/test_rc3_assembly.py`: 13 tests.
  - The J/L, transition, cut, scene graph, profile, media, audio V0/V7, throughput and progress suites pass.
- **Pending (paid, DUR-T15..T21, DUR-T23, VOX-T29):**
  - One full render on `rc3.v3`. Check that the planned J/L overlaps appear in the export, that no caption cue is under 0.83 s or over 12 characters a second (or each one is reported), and that ffprobe reads 24 fps.
  - Three dialogue shots with lip-sync forced off: a vision check of whether any mouth moves.
