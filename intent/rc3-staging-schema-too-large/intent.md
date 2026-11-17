# Intent: RC3 staging fails when every gate is on

- **Author:** mizan
- **Issue:** none yet. This was found by QA step Q1 on 2026-11-14 (`docs/test-runs/2026-11-14-qa-q1-sabangsin-ep1-comparison.md`, local). The user approved the fix ("Yes, fix it").
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14

## Problem

With the master QA plan's full gate set on, Gemini 2.5 Pro refused every staging call before generating anything. Its reason: "The specified schema produces a constraint that has too many states for serving".

- **Effect:** direction completes, because staging fails open, but with no scene graph. Scene state, performances, the voice line fields, the world, ability and relationship checks and the timeline state then do nothing for the whole episode.
- **Why tests missed it:** unit tests cannot see a limit that lives on the provider side, and no paid run had ever used the gates together.
- **The trigger:** a probe of each gate combination (tiny calls, well under $0.05) found it to be the V2 line fields (`RC3_VOICE_PERFORMANCE_ENABLED`) together with the W5 expression path (`RC3_NUANCE_PATH_ENABLED`). Each is accepted alone. W5 repeated the 51-value nuance enum, with 0..1 number bounds, inside the deepest array (shots → performances → nuance_path).

## Proposed outcome

1. **A lighter `nuance_path` schema.** A step's nuance is a plain string and its time is an unbounded number. The prompt still asks for a nuance from the list.
2. **The checks move to code.**
   - `known_path` keeps only lexicon nuances and holds `at` to 0..1, before a path is described (PERFORMANCE block) or voiced (V2 segments).
   - `check_performance` reports any unknown nuance or out-of-range time as `NUANCE_PATH` (warn-only).
3. **A free tripwire test.** The full-gate staging schema must stay within the size Gemini accepted (302 enum values, depth 18).
4. **`scripts/probe_staging_schema.py`.** A paid but tiny probe to run before any paid run that follows a schema change.

## Out of scope

- **Making the other nuance fields strings** (`nuance`, `start_nuance`, `end_nuance`, `conceal`). They are accepted today and keep their enum.
- **The `UNKNOWN_ZONE` and `ACTOR_ABSENT` errors left after the repair call.** They are a separate staging-quality item, seen in Q1.
