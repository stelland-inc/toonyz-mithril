# Plan: the sheet sets how a character looks

Source: intent/rc3-staging-text-overrides-the-sheets/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; verified offline and by a paid redraw of the Q2 keyframes)
Date: 2026-11-14

## Setting

| Setting | Default | Effect |
|---|---|---|
| `RC3_SHEET_LOOK_ENABLED` | off | Keyframe and clip prompts print only a sourced outfit change and no neutral condition. The vision checks ask the same. |

The three text fixes (a move with no place, a door named by its description, an unnamed id gaze) are not gated.

## Changes

| File | Change |
|---|---|
| `app/core/rc3_scene_graph.py` | `apply_event`: a sourced `change_outfit` sets `outfitChanged`. `NEUTRAL_CONDITIONS` and `is_neutral_condition`. `compile_staging(..., sheet_look)` and `staging_for_shot(..., sheet_look)`. `_event_sentence`: no "to ." and doors by description. `compile_performance`: doors are named, and an unnamed id gaze is dropped. |
| `app/core/rc3_visual_qa.py` | `keyframe_checklist` and `clip_checklist` take `sheet_look`. With it on, an outfit question is asked only for a sourced change, and a neutral condition is never asked. |
| `app/workers/handlers/rc3_frame_generation.py`, `rc3_clip_generation.py` | Pass `settings.rc3_sheet_look_enabled` to the staging block and to the checklists. |
| `app/config.py` | `rc3_sheet_look_enabled: bool = False`. |
| `tests/test_rc3_sheet_look.py` | The gate off (unchanged text), the gate on, a sourced and an unsourced change, the text fixes, and both checklists. |

The prompt lock is unchanged (77 templates). The staging schema is unchanged.

## Verification

- **Offline, free.** Direction `1cde2dd4…` (project `JxeExj1HOGNXoYYUm8S1`) was read from the sandbox and compiled with the gate off and on, for all 12 shots.
  - With it on, every entry outfit and every "normal" leaves the STAGING text. The sourced change in SH006 (P0038) is still printed for the rest of that scene.
  - Vision questions per shot drop by 2–4, for example SH010 from 14 to 10. The dropped questions are the outfit and "condition: normal" ones.
  - The storyboard text of Eunho's shots (SH009–SH011) never mentions his clothes. The turtleneck came only from STAGING.
- **Tests:** backend 4,184 passed (known environment failures deselected). ruff reports no new findings: the two it reports in the handlers are already on HEAD. Prompt lock 77.
- **Paid redraw** (2026-11-14, $0.48 booked). The 12 frames of storyboard `9f34bafc…` were redrawn in shot order with the gate on; the storyboard text was unchanged.
  - **Outfits:** the turtleneck and grey coat are gone. Baek Eunho wears his sheet's hanbok-style coat in all 5 of his frames.
  - **Hair:** black hair is down to 1 frame. Narin's short brown hair is down from 3 frames to 1.
  - **Vision:** findings went from 38 to 18, with no outfit or "normal" questions left.
- **Still open, outside this fix:**
  - **SH001 drew the boy three times,** once for each step of his PERFORMANCE path. Keyframes should get only the start of the path.
  - **The vision check misses some drift.** It does not count heads, and it does not compare hair against the sheet.
