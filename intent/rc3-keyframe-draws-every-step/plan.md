# Plan: a keyframe shows the shot's first moment

Source: intent/rc3-keyframe-draws-every-step/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; checked offline against the Q2 direction; SH001 confirmed by a paid redraw)
Date: 2026-11-14

## Setting

| Setting | Default | Effect |
|---|---|---|
| `RC3_KEYFRAME_FIXES_ENABLED` | off | Keyframe STAGING and PERFORMANCE describe only the shot's start. The keyframe check asks that late arrivals are not visible and holds the head count to the model's own words. |

## Changes

| File | Change |
|---|---|
| `app/core/rc3_scene_graph.py` | `compile_performance(..., first_frame)`: the start nuance only, and no performance for someone not yet present. `compile_staging(..., first_frame)`: no late arrivals and no events. `staging_for_shot` and `performance_for_shot` pass it on. A gaze description loses its trailing full stop (ungated). |
| `app/core/rc3_visual_qa.py` | `seen_people(text)`: the number of people a `seen` text states, or None. `keyframe_checklist(..., keyframe_fixes)`: late arrivals are asked as "visible? no", and the crowd item carries `count`. `judge`: a "yes" whose `seen` states another count becomes "no". |
| `app/workers/handlers/rc3_frame_generation.py` | Passes `settings.rc3_keyframe_fixes_enabled` to the staging block, the performance block and the checklist. The clip handler is unchanged. |
| `app/config.py` | `rc3_keyframe_fixes_enabled: bool = False`. |
| `tests/test_rc3_keyframe_first_frame.py` | The path and the shift, a late arrival in staging, performance and the check, the count override, and the reading of counts. |

The prompt lock is unchanged (77 templates).

## Verification

- **Offline, free,** on direction `1cde2dd4…`:
  - SH001's block gives the boy only "eyes on the speaker, small nods…".
  - SH006's block has Narin alone, with the door closed and no events. Its check asks "Is Baek Eunho visible?" with "no" expected.
  - SH005 loses its "then…, then…" path.
- **Tests:** backend 4,189 passed (known environment failures deselected). ruff reports nothing new. Prompt lock 77.
- **Paid redraw of SH001** (2026-11-14, $0.04 booked; the user clicked Redraw).
  - The boy is drawn once, with his starting expression.
  - The check passed 8 of 8, with the head count carrying `count: 2` and the model writing "two people in a field".
- **Not run:** a redraw of SH006 (the late arrival). That fix is checked offline only.
