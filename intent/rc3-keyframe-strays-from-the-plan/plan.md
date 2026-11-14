# Plan: keyframes keep to the source, the framing and the background

Source: intent/rc3-keyframe-strays-from-the-plan/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; checked offline against the Q2 direction; redraws pending)
Date: 2026-11-14

## Changes

| File | Change |
|---|---|
| `app/core/rc3_scene_graph.py` | `is_fall(detail)` and `_FALL_WORDS`. `apply_event` keeps the posture for a `fall` that is not one, and `_event_sentence` reads it as a bump. `first_frame_cast(state, shot)`: present at the start, and in an `ECU`/`CU` close-up facing a character, only that character. Used by `_on_screen` (STAGING, places) and by the first-frame PERFORMANCE filter. |
| `app/core/rc3_visual_qa.py` | `keyframe_checklist(..., keyframe_fixes)` builds its cast from `first_frame_cast`. Characters a close-up leaves out are asked "visible? no". |
| `app/prompts/rc3_shot_rules.py` | `KEEP_THE_PLACE`. |
| `app/workers/handlers/rc3_frame_generation.py` | With `RC3_KEYFRAME_FIXES_ENABLED` and a background reference, appends `KEEP_THE_PLACE` before the lettering rule. |
| `tests/test_rc3_keyframe_strays.py` | The Q2 collision text, real falls, the close-up (character, door and wide shot), and the place rule with the gate on and off. |

The prompt lock is unchanged (77 templates). The staging schema is unchanged.

## The check sees the background (QA Q2 redraw, 2026-11-14; approved "Yes, build both")

- **What happened:** after these fixes, SH012 still leaned Narin on an invented door edge while the sheet's door stood at the back. Its check passed 7 of 8, because the vision model was sent only the character sheets.
- **The fix:** with `RC3_KEYFRAME_FIXES_ENABLED`, `_check_frame` also sends the frame's background reference, labelled "background: <name>".
  - `keyframe_checklist(..., background=label)` adds a soft `place` question, just before the lettering question.
  - The question: "Compare the place with the image labelled "<label>". Does the picture show a door, window or large piece of furniture that this background does not have (for example a second front door)?" The expected answer is "no".
  - The locked vision prompt is unchanged. The question itself names which image to compare with.
- **Tests:** `tests/test_rc3_redraw_following.py` checks the question and that the background goes to the check only with the gate.

## Verification

- **Offline, free, on direction `1cde2dd4…`:**
  - SH007 and SH009 now print Narin "standing".
  - SH009 keeps the split place from `a10e1688`.
  - SH011 has only Baek Eunho in frame, with "Not in frame: Narin", and its PERFORMANCE covers only him.
- **Tests:** backend 4,204 passed (known environment failures deselected). ruff reports nothing new. Prompt lock 77.
- **Pending:** redrawing SH006–SH012 in order (paid, by the PD).
