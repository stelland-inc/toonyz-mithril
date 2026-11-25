# Plan: Give RC3 prompt 06 each job's neighbour states, behind a gate

Source: intent/rc3-clips-ignore-the-shot-before/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch2`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Files that change

Backend (`mithril-backend/`)

| File | Change |
|------|--------|
| app/prompts/rc3_neighbour_rules.py (new) | `RC3_NEIGHBOUR_RULES` (Korean); `neighbour_states(plan, direction)`, pure |
| app/prompts/rc3_templates.py | `ACTIVE_RC3_VIDEO_REQUEST_NEIGHBOURS_PROMPT` (`rc3_video_request_neighbours` v1) = video request + the block |
| app/prompts/registry.py, prompts.lock.json | register and lock the new template; existing hashes unchanged |
| app/core/rc3_video.py | `video_payload(..., neighbours=False)` adds `neighbour_states` when asked |
| app/workers/handlers/rc3_video_request_generation.py | the gate picks the template and the payload; writes `neighbourContext` |
| app/config.py | `rc3_neighbour_context_enabled: bool = False` |
| tests/test_rc3_neighbour_rules.py (new) | states on the batch 1 door sequence; multi-shot jobs; unknown shots; template |
| tests/test_rc3_video_request_handler.py, tests/test_rc3_video_core.py | gate on and off; the payload's eighth input only when asked |

No frontend change: the field is recorded for runs and measurement only.

## Measurement

With the gate on, rebuild the video plan of the batch 1 episode and compare the 06 prompts of the door sequence (S03_SH010–SH020, SH130–SH140):
- no repeated "opens the door";
- staging carried from the shot before.

This costs one Gemini call and needs the PD's go-ahead.

## Verification

Backend: neighbour rules, video request handler, video core, shot rules and prompt lock tests (133 passed).
