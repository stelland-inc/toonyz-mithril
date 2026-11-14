# Intent: RC3 checks continuity only at the edges, and expressions change once per shot

- **Author:** mizan
- **Issue:** none yet. This is phase W5 of `docs/audit/MITHRIL_STORY_WORLD_AUDIT.md` §9, and it follows W3 and W4.
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

### Continuity is checked only at the edges

W3 checks approved facts at a character's **first** appearance in an episode, and W4 brings lasting state into the pictures. Nothing checks the rest of the episode.

**The plan (staging) and the script:**
- A character who is injured since episode 1 can appear healthy in scene 4 of episode 2.
- A sword destroyed in scene 2 can be back in scene 5's entry.
- A blind character can "look at" a letter, in the staging or in the script ("편지를 읽는다").
- A speaker can be staged smiling joyfully on a line about a death, with nothing hidden.

**The vision checks.** They ask about the scene graph's own condition (W0), never about the lasting state W4 put into the picture:
- whether the eyes are clouded;
- whether the forest is charred;
- whether the destroyed sword is gone.

### Expressions change once per shot

A performance has a start and an end nuance, so neutral → surprised → afraid inside one exchange needs two shots, or is flattened into one change. The voice has the same two points.

## Proposed outcome

**With `RC3_WORLD_CHECKS_ENABLED`** (needs W3; warn-only, fail-open):

1. **Plan and script checks, by code, on every scene.** They run on the lasting state at each scene's start (W3's world state plus this episode's earlier changes, as W4 computes it), and are stored on the direction as `worldChecks` and shown in the staging panel.
   - `ENTRY_CONTRADICTS_STATE`: a present character whose staged condition does not show a lasting condition.
   - `ITEM_DESTROYED`: a destroyed object in a scene's entry.
   - `ACTS_AGAINST_CONDITION`: a blind character whose gaze is on a person, object or opening.
   - `SCRIPT_SEES_WHILE_BLIND`: a script beat where a blind character sees, reads or watches.
   - `EXPRESSION_AGAINST_LINE`: a speaker with a joyful nuance, hiding nothing, on a line of distress.
2. **Vision questions from the lasting state (W4's `shotStates`).**
   - **Keyframes and clips:** each character in frame and the place is asked whether it shows its lasting state, and a destroyed object is asked "visible?", expecting no.
   - **Calibration:** the answers are calibrated with the existing kind-based export. They block nothing until a PD adds their kinds to the redraw list.

**With `RC3_NUANCE_PATH_ENABLED`** (needs performances):

3. **Multi-step expressions.** A performance can carry a `nuance_path` of up to three steps, each with a nuance, a relative time and a cue.
   - **PERFORMANCE** describes the steps in order.
   - **Voice:** the line's segments take the nuance of their place on the path.
   - **Staging check:** the path must run in order, from the start nuance to the end nuance.

## Out of scope

These come with W7 and W8, where their profiles exist:
- **Ability checks** (`ABILITY_UNAVAILABLE`);
- **Relationship checks** (a wrong address).

Also out of scope:
- **A separate check that a place's state plate is missing.** W4's state sheet panel already lists each state and whether it has an approved sheet.
- **Making any finding block or redraw.** That needs calibration (κ ≥ 0.6), as with batch 6.
