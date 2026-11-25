# Intent: RC3 continuity leaks between episodes and scenes

- **Author:** mizan
- **Issue:** none yet. This is phase W0 of `docs/audit/MITHRIL_STORY_WORLD_AUDIT.md` §9, and it follows batches 8, 14 and 16.
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14

## Problem

The story world audit found seven places where state that the code already has is lost or leaks. Each was verified in the code.

1. **The series ledger has no order.** `list_series_ledger` reads every other project in the series, so a fact approved in episode 5 reaches episode 2's `previous_state` and its contradiction check.
2. **Scene facts are carried forward.** `approved_facts` keeps every approved entry. An approved outfit is scene-scoped and should revert, but it is still sent to the next episode as a fact.
3. **The first scene starts empty.** The staging pass starts every episode with `previous_state = None`. The previous episode's end state and approved facts reach prompt 01 only, never the scene graph, so a character injured in episode 1 can enter episode 2 healthy.
4. **Staging never sees the script's time of day.** `staging_payload` sends the scene's id, place and beats, but not its `time_context`, so the model guesses the time of day for `look`.
5. **Props drop out of the picture prompt.**
   - The STAGING block never prints a prop's `condition` (a cracked lantern is drawn whole).
   - It never prints a prop lying in the place, held by nobody.
6. **No vision question checks a condition.** The keyframe and clip checks ask about outfits and held objects, never about a character's visible condition (a bandage, a sling, being soaked).
7. **The end state's place is only a description.** `rc3EndState` records where each character was last seen as a zone description ("a narrow wet alley"). It does not record the script's `location_ref`.

## Proposed outcome

With one gate, `RC3_CONTINUITY_FIXES_ENABLED` (default off, fail-open):

1. **Earlier episodes only.** The series facts come only from the episodes before this one, found by walking `predecessorId` within the series, until W1 adds an episode order.
2. **No scene facts carried.** Scene-scoped facts are not carried to another episode.
3. **The first scene starts from the previous episode.** Its staging starts from the same previous state that 01 receives: the end state plus the approved facts.
4. **Time of day sent.** The staging call gets the scene's `time_context`.
5. **Props printed.** STAGING prints a held prop's condition, and the props lying in the zones on screen.
6. **Conditions checked.** The keyframe and clip checks ask whether a character's condition is visible.
7. **Place recorded.** The end state records the scene's `location_ref` beside the description.

With the gate off, nothing changes.

## Out of scope

The later audit phases (W1–W8) are not part of this work:
- an episode order;
- the entity registry;
- ledger v2, with validity, permanence and new attributes;
- state sheets;
- timelines.

Also unchanged:
- **The staging prompt text.** The new inputs describe themselves (the end state carries its own note), so no template or prompt lock changes.
- **A failed scene still resets the chain** (`previous = None`).
