# Intent: RC3's lasting state never reaches the picture

- **Author:** mizan
- **Issue:** none yet. This is phase W4 of `docs/audit/MITHRIL_STORY_WORLD_AUDIT.md` §9, and it follows W3.
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

W3 resolves what earlier episodes established and gives it to staging, but the keyframe and clip calls never see it.

**What the image and video models get:**
- **One identity sheet per character and one plate per place.** `state_ref` is always `entity_ref`.
  - A character blinded in episode 1 is drawn in episode 2 from a sheet with clear eyes.
  - A forest burned in episode 1 is drawn from the healthy forest's plate.
- **A STAGING block written by the staging model.** It mentions a lasting state only if the model carried it into the scene's entry.
- **References to destroyed objects.** A destroyed sword's sheet is still sent as a reference, so it comes back.

## Proposed outcome

With `RC3_STATE_REFS_ENABLED` (needs W3's `RC3_WORLD_STATE_ENABLED`; default off, fail-open):

1. **Each shot's visible lasting state, by code.** At staging, code computes each shot's visible lasting state and stores it on the direction as `shotStates`.
   - **Sources:** W3's resolved state from earlier episodes, plus this episode's own lasting changes before the shot. Dreams and flashbacks are excluded (W1).
   - **What counts:** for each character, place and object asset the shot uses, its condition, appearance, object condition or place condition.
   - **Key:** each state has a key and a text.
2. **State sheets, drawn on demand and approved by the PD.**
   - **Drawing:** the PD sees the states the episode needs and draws a state sheet for any of them. This is a paid image edit of the identity sheet or plate, about $0.04: "the same design, with only this change".
   - **Use:** only approved sheets are used.
   - **Staleness:** a sheet whose base sheet has since changed is stale and is not used.
3. **Frames and clips use the right reference.**
   - **Swap:** an approved state sheet replaces the identity sheet for that shot.
   - **Destroyed objects:** their references are not sent.
   - **No sheet:** without one, the identity sheet is sent as today.
   - **Text:** a short LASTING STATE block names the shot's lasting states, so the model is told even without a sheet.

## Out of scope

- **A series-wide visual library.** State sheets are drawn per episode, from that episode's own sheets, as W2 keeps sheets per project. Reusing a plate across episodes is a later step.
- **Linking staging props to glossary item IDs.** An object's state reaches its sheet only when the sheet's description matches the object's.
- **Calibrating the vision checks against state sheets** (W5).
