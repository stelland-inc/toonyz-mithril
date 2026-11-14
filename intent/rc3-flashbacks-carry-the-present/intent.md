# Intent: RC3 flashbacks and dreams carry the present

- **Author:** mizan
- **Issue:** none yet. This is phase W6 of `docs/audit/MITHRIL_STORY_WORLD_AUDIT.md` §9, and it follows W1, W3, W4 and W5.
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

W1 tags each scene's timeline, and its events no longer become lasting facts. Everything else still treats a flashback or a dream as the present.

- **The staging chain runs straight through.**
  - A flashback starts from the scene before it.
  - The scene after a dream starts from the dream's end state, so the dream's outfit, position or injury carries into reality.
- **Every scene receives the present's lasting state.** W3 sends the state at the episode's start to every scene, and W4 and W5 use it too. A flashback to before the fire is staged, referenced and checked with the character already blind and the forest already burned. This is audit §6.1, E2 S04: the character should be sighted.
- **There is no "as of" for a flashback.** A flashback has no anchor, so code cannot know what was true then.
- **Nothing warns about the wrong variant.** A flashback scene can use the present-day variant (`…_PRESENT`) while a younger variant exists.
- **Dreams are recognised on the way out only.** A dream is caught by its text or by the `dream_exit` that ends it, never by a transition into it.

## Proposed outcome

With `RC3_TIMELINE_STATE_ENABLED` (needs W1's `RC3_STORY_TIMELINE_ENABLED`; default off, fail-open):

1. **The staging chain follows the timeline.**
   - A main scene starts from the last main scene's end, skipping any dream or flashback in between.
   - A flashback, dream or imagined block starts empty and chains within itself.
   - Each scene's payload says its timeline, and what is true in it.
2. **A flashback resolves "as of" its anchor.**
   - **Setting the anchor:** in the staging panel the PD can set it to "before the series" or to an episode and scene. It is stored on the run.
   - **With an anchor:** its world state, state sheets and checks use what was true then, from approved facts before the anchor.
   - **Without one:** no lasting state is applied, and the scene is flagged `FLASHBACK_UNANCHORED`.
   - **Dreams and imagined scenes** keep the present's lasting state. They are the same people, but nothing that happens in them lasts.
3. **A variant check.** `FLASHBACK_PRESENT_VARIANT` flags a flashback beat that uses a `_PRESENT` ID while a younger variant of that character has a sheet.
4. **`dream_enter`.** It is a transition kind with transitions on. A scene that opens with it is a dream, as a scene followed by `dream_exit` already is.

## Out of scope

- **Guessing an anchor from the text.** "열 년 전" says how long ago, not which episode. The PD sets it.
- **Swapping variant IDs.** The variant is the script's choice, and the check only reports it.
- **Making this default-on.** #836 found that timeline-aware canon text made results worse. This applies timelines to positioned facts instead, and must be measured before default-on.
