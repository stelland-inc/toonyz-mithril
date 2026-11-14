# Plan: redraw from here, in order

Source: intent/rc3-redraws-run-out-of-order/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; not yet used in the sandbox)
Date: 2026-11-14

## Changes

| File | Change |
|---|---|
| `app/models/job.py` | `Rc3FrameJobSubmitRequest.redraw_following`; `JobDocument.rc3_chain_redraw`. |
| `app/services/firestore.py` | `create_rc3_frame_job`: `rc3_chain = chain or redraw_following`, `rc3_chain_redraw = redraw_following`. |
| `app/workers/handlers/rc3_frame_generation.py` | `_start_next_frame`: with `rc3_chain_redraw`, a done next frame is redrawn (one being drawn is still skipped), and the next job carries `redraw_following`. |
| `src/app/api/rc3-frame/orchestrator/submit/route.ts` (+ test) | Forwards `redrawFollowing` as `redraw_following`. |
| `src/components/Mithril/Rc3Script/hooks/useRc3FrameOrchestrator.ts` | `submitJob(shotId, { redrawFollowing })`. |
| `src/components/Mithril/Rc3Script/utils/direction.ts` (+ test) | `laterShotsInScene(direction, shotId)`. |
| `src/components/Mithril/Rc3Script/components/StoryboardSection.tsx` (+ test) | The "Redraw from here to SHxxx, in order" button, with the later shots in its tooltip. |
| `public/translations.csv` (+ generated) | `rc3_storyboard_redraw_following` and `_hint` (ko, en). |
| `tests/test_rc3_redraw_following.py` | A done next shot is redrawn only in a redraw chain, a shot being drawn never is, and the request carries the field. |

## Verification

- **Backend:** 4,208 passed (known environment failures deselected). ruff reports nothing new. Prompt lock 77.
- **Frontend:** 786 RC3 tests passed; `tsc` and ESLint are clean.
- **Pending:** the PD redraws S02 and S03 with the button.
