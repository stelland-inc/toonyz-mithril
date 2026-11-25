# Intent: RC3 episodes forget the episode before, and a character's voice changes with its ID

- **Author:** mizan
- **Issue:** none yet (batch 8 of the production-workflow redesign; WR R4 phases 2 and 4; design `docs/audit/MITHRIL_SERIES_CONTINUITY_MODEL.md` §3.3, §6; audit AU-11)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

**Each episode starts blank.** RC3 prompt 01 has a `previous_state` input for what the series knows when an episode starts. Mithril hard-codes it to `None` (`rc3_script_generation.py`). Episode 2 does not know:
- where episode 1 left each character;
- what they last wore or held;
- who has which object.

Since batch 3, the scene graphs of an approved direction hold exactly this, but nothing keeps it after the episode.

**Voices belong to an ID, not to a character.** `voice_for_speaker` hashes the actor ID into the pool:
- each age variant of a character gets a different voice;
- with four male speakers, a collision is likely (about 81 %, audit AU-11);
- nothing is stored, so the PD cannot see or keep a cast across episodes.

## Proposed outcome

1. **End state** (`RC3_CARRY_FORWARD_ENABLED`, on top of the scene graph gate). When a final cut completes, code builds the episode's end state from its direction's current scene graphs, in scene order:
   - each character's last-seen place, outfit, condition and held objects, and the scene they were last in;
   - each prop's last holder and place;
   - the last scene's place and time of day.

   It is stored on the project (`rc3EndState`) with the run, direction and cut it came from. Last-seen values are labelled as such: scene-scoped states revert by default (series model §4 rule 3), so 01 gets context, not facts to enforce.
2. **Carry-forward.** With the same gate, a new script run whose project has a predecessor (`predecessorId`) sends the predecessor's `rc3EndState` to 01 as `previous_state`. The run records `previousStateFrom`, and the run page says so. Without a predecessor or end state, 01 gets `None` as today.
3. **Series voices** (`RC3_SERIES_VOICES_ENABLED`).
   - **One cast entry per character identity:** the glossary entity's name, so age variants share it.
   - **Where it is kept:** under the series when the project has one, else under the project.
   - **A new identity** gets the first voice of its gender, from its hash position, that the cast does not use yet. The first claim wins (an atomic create), so parallel clips agree.
   - **An identity already cast** keeps its voice in every episode.
   - **Failures:** any error falls back to today's hashed voice.

## Out of scope

- **The ledger with approval states, promotions and contradictions** (series model §3.4, §4), and **`openThreads` drafted by a model**.
- **Stable entity keys and the library reuse of sheets** (R4 phases 0–2 beyond voices).
- **A page to edit the voice cast.** The cast is read and written by the backend; a PD override needs a UI.
