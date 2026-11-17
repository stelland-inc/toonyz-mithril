# Intent: RC3 abilities have no shape, no look and no history

- **Author:** mizan
- **Issue:** none yet. This is phase W7 of `docs/audit/MITHRIL_STORY_WORLD_AUDIT.md` §9, and it follows W2–W6. It also takes the ability verbs moved from W3 and the ability check moved from W5.
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

#827 measured capability and status as the largest source of canon violations. Mithril has no ability as data.

**Pipeline A:** the Character Bible keeps abilities as free text (`정령사 능력`, `마력 상실`) among other attributes.

**RC3 has nothing at all:**
- **No look.** The staging cannot show an ability in use with a consistent visual language, so fire manipulation is drawn differently in every shot.
- **No reference.** No effect reference exists for frames and clips to share.
- **No history.** Losing an ability (a curse) or gaining one is not recorded.
- **No check.** Nothing stops a character from using an ability they lost.

## Proposed outcome

With `RC3_ABILITIES_ENABLED` (needs W3's world state; default off, fail-open):

1. **Typed ability profiles, per series.**
   - **Fields:**
     - an owner (the character's Korean name, keyed as in W2), a name and a description;
     - the look: the visual language every shot follows;
     - activation, limits, level, range, duration, side effects and cost;
     - whether it is available at the series start;
     - source paragraph IDs and evidence.
   - **Where:** `series/{s}/abilities`. Abilities are data no other system owns.
   - **Approval:** the PD writes and approves them in Project Settings.
   - **Suggestions:** the Character Bible's ability attributes are offered as suggestions, never imported automatically.
2. **An effect reference.** For each profile, the PD can draw one (a paid image of the effect alone, from its look). It becomes the reference every shot using the ability sends. If the look changes, the reference is stale.
3. **Staging can use, lose and gain abilities.**
   - **Verbs:** `use_ability`, `lose_ability`, `gain_ability`, each naming the ability's ID and citing the source.
   - **Payload:** each scene's payload lists its characters' abilities and whether they are available at the episode's start, with instructions.
   - **Ledger:** losing or gaining an ability proposes a W3 ledger fact (`ability`) for the PD.
4. **Frames and clips show the ability's look.**
   - **References:** a shot that uses an ability sends the effect reference, and clips do so within the reference limit.
   - **Text:** an ABILITY IN USE block describes the look.
   - **Vision question:** the keyframe and clip checks ask whether the effect shows.
5. **Checks** (warn-only):
   - `ABILITY_UNAVAILABLE`: an ability used while lost (from earlier episodes, or earlier in this one);
   - `ABILITY_UNKNOWN`: an ability used that the character has no approved profile for.

## Out of scope

- **Changing Pipeline A's Character Bible or its Stage 05 canon.** The Bible is only read for suggestions.
- **Availability that changes inside an episode reaching the next scenes' staging input.** The check catches a use after a loss in the same episode.
