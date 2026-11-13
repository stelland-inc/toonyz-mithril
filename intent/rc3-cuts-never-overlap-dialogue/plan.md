# Plan: J and L cuts in the RC3 final cut, behind a gate

Source: intent/rc3-cuts-never-overlap-dialogue/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/core/rc3_jl_cuts.py (new) | `plan_overlaps(shot_ids, kinds, lines, clips)` returns `[{after, before, kind, sec}]`. `apply_overlaps` sets `trim_out` on the speaker's clip (L) or `trim_in` on the next speaker's clip (J), and gives the `SoundLayer`s that carry the cut audio across. Constants for the leads and limits. |
| app/core/video_cut.py | `SoundLayer.source_start` (the filter trims `atrim=start:start+length`) |
| app/core/rc3_jl_cuts.py (captions) | `apply_overlaps` copies the cue part inside the laid-across window onto the other clip, shifted to its source seconds (L: `listener trim_in - cut point`; J: `speaker end - overlap`). It skips a clip with a single whole-clip caption and sets `captionCarried` on each overlap. The builder already clips cues to each clip's trim. |
| app/workers/handlers/rc3_cut_generation.py | `_dialogue_timing` (the cut's draw: current or from history); `_jl_cuts` before the render (fail-open); `_lay_sound(..., extra_layers, bed)` mixes the overlaps with or without the sound bed; `jlCuts` on the cut |
| app/config.py | `rc3_jl_cuts_enabled` |
| tests/test_rc3_jl_cuts.py (new), tests/test_rc3_sound.py | L and J lengths and their limits; what is left alone; trims and layer placement; the offset in the mix; the cut with the gate on (overlaps, mixed, no sound bed) and off |

**Frontend:** `Rc3Cut.jlCuts?`; the cut card counts J and L cuts (detail in the title); two translations.

## Checked without paid calls

Real ffmpeg 7.1, an L cut at 3.6 s of a line from 1.0 to 4.2 s:
- the line continues over the next shot (−23.5 dB at 3.7–4.1 s);
- it ends with the line (silent at 4.4–4.9 s).

## Verification

- **Backend:** J/L tests 8 passed (3 for captions: L onto a trimmed listener, J onto the shot before, a whole-clip caption kept); the timeline windows run on without a break. Cut, sound, Foley, series, ledger and transition tests 57 passed.
- **Frontend:** final cut step tests 11 passed; `tsc` and ESLint clean.
- **QA (in A4):** the PD watches the S03 exchange: the reaction comes in under the line, and the reply is heard before its face.
