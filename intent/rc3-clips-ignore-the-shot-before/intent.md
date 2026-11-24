# Intent: RC3 clip prompts ignore the shot before, so actions repeat and staging resets

- **Author:** mizan
- **Issue:** none yet (batch 2 of the production-workflow redesign; RC-1, RC3-4.4)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Prompt 06 writes one Seedance prompt per shot. The package tells it to express each job's "start and end state, before/after connection" from `job_context` (`06_video_request.txt:2`), and the package's `make_context` fills `previous_state` and `next_state` from the neighbouring shots (`contracts.py:78`).

Mithril calls 06 once for every job of a plan and builds one context over all shots (`rc3_video.py` `video_payload`). The span starts at the first shot and ends at the last, so both neighbour fields are always null. 06 sees the whole direction, but no per-job neighbour, and writes each prompt as a standalone description.

In the 2026-11-13 batch 1 run (direction `95196698`):
- **The opening action repeats.** S03_SH010 ends with the door open, yet the next prompt begins "As she opens the door, her forehead collides…".
- **The cut has no connecting staging.** Eunho's closing of the door is written without his position, and the clip put him inside the room.

## Proposed outcome

Behind a default-off gate (`RC3_NEIGHBOUR_CONTEXT_ENABLED`):

1. **The 06 payload gets `neighbour_states`, one entry per job, built in code from the approved direction.** Each entry holds:
   - the job's `entry_state` and `exit_state`;
   - the previous shot's `exit_state` and `composition`;
   - the next shot's `entry_state`;
   - `same_scene` on each side.
2. **06 uses a template version that appends a Mithril block after the language block.** It is written in Korean like the package, and the package files stay byte-identical. The block says:
   - within a scene, start where the previous shot ended (positions, outfit, held objects, door state);
   - do not restart an action the previous shot finished;
   - do not make people or objects appear or vanish unless this shot's action does it.
3. **The plan records `neighbourContext`**, so a run shows which prompt it used.

## Out of scope

- **Structured positions, props and outfit states.** The states stay the direction's prose; the scene graph is redesign batch 3.
- **Using the previous clip's last frame** (batch 2 record `rc3-clip-opening-frame-is-only-a-hint` and batch 5).
