# Plan: Give each RC3 clip the frame's extra characters, behind a gate

Source: intent/rc3-visible-characters-have-no-sheet/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch1`; needs acceptance)
Date: 2026-11-14

## Files that change

| File | Change |
|------|--------|
| mithril-backend/app/core/rc3_video.py | `frame_reference_extras(direction, frame_assets)` → `(added, dropped)`; `build_plan(..., extras)` appends them after the shot's own |
| mithril-backend/app/workers/handlers/rc3_video_request_generation.py | under the gate, read the storyboard frames' `asset_ids`, build the extras, write `frameRefExtras` / `frameRefDropped` on the plan |
| mithril-backend/app/config.py | `rc3_frame_refs_in_clip_enabled: bool = False` |
| tests: `test_rc3_video_core.py`, `test_rc3_video_request_handler.py` | extras and limit; plan still passes the package checks; gate off = today |

No frontend change: the shot row already lists the plan job's `reference_ids` under "Reference sheets".

## Rollout and measurement

- Default OFF. Sandbox ON together with the paragraph fix.
- On the client's episode 1, count:
  - frames whose characters appear in the clip without a sheet (2 shots in the 2026-11-13 run);
  - 05/06 reviewer issues about missing references.

## Verification

Backend tests in the sandbox image: RC3 video core, plan handler, clip handler and video route (171 passed).
