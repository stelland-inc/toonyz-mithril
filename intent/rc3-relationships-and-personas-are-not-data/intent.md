# Intent: RC3 relationships and identity states are not data

- **Author:** mizan
- **Issue:** none yet. This is phase W8 of `docs/audit/MITHRIL_STORY_WORLD_AUDIT.md` §9, and it follows W2–W7. It also takes the identity verbs moved from W3 and the relationship check moved from W5.
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

**Relationships.**
- **In Pipeline A:** they are free text on Character Bible masters (`relationshipType`, at most 6 per character). They have no type, no inverse and no change over time.
- **In RC3:** nothing:
  - the staging does not know that two characters are mother and child, so performances cannot follow it;
  - nothing catches a script line where a child calls her mother "언니";
  - an estrangement or a reconciliation cannot be recorded.

**Identity states.** A persona, a possession, a disguise or a changed form is at best a separate glossary variant ID, and #984 found body-swap IDs named from opposite sides. Nothing says:
- that the possessed character is the same body with a different look and voice;
- when the state begins and ends.

There is also nothing to keep a persona apart from an emotion.

## Proposed outcome

With `RC3_RELATIONSHIPS_ENABLED` (needs W3's world state; default off, fail-open):

1. **Typed, directional relationships per series** (`series/{s}/relationships`).
   - **Fields:**
     - from and to (the characters' Korean names, keyed as in W2);
     - a type from a fixed vocabulary, whose inverse is derived: parent/child, sibling, spouse, partner, friend, enemy, mentor/student, superior/subordinate, other;
     - the story's own word, the dynamics, and the sources.
   - **Approval:** the PD writes and approves them.
   - **Suggestions:** the Character Bible's relationships are offered as suggestions, typed by their wording, never imported.
2. **A relationship's status changes in the ledger.** It is a W3 fact (`relationship`, key `status`, for example "estranged"), added by the PD from the source. Each scene's staging gets its characters' relationships and current status, so performances can follow them.
3. **A wrong address is caught.** `WRONG_ADDRESS` flags a line addressed to someone (V2 `addressee`) that calls them by a kinship word their relationship rules out. It is warn-only and looks only at vocatives: "언니,", "엄마!", "sister,".
4. **Identity states per series** (`series/{s}/identityStates`).
   - **Fields:**
     - an owner (the body);
     - a kind: persona, possession, disguise or form;
     - a label, the visible marks (look), an optional voice, and the sources.
   - **Approval:** the PD approves them.
   - **Staging:** it can switch a character into a state, or back with `none`, through `switch_identity` / `transform`, citing the source. That is a W3 ledger fact (`identity_state`).
5. **A possessed character keeps their body's identity sheet.**
   - **Pictures:** the active state is a W4 lasting state ("possessed by the fox spirit (eyes amber)"), so it gets its own state sheet, edited from the body's sheet, and the LASTING STATE text.
   - **Voice:** while a state with a voice is active, the character's lines use that voice.
   - **Not an emotion:** a performance can never set an identity state; only an event can.

## Out of scope

- **Changing the Character Bible or Pipeline A's Stage 05 canon.** They are read for suggestions only.
- **Writing persona voices into the Voice Bible.** The voice is kept on the identity state, which the Voice Bible does not model.
- **Detecting address words that are not vocatives.** "엄마가 해줄게" is a parent speaking of herself, not an address.
