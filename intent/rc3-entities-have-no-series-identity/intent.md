# Intent: RC3 characters, places and items have no identity across a series

- **Author:** mizan
- **Issue:** none yet. This is phase W2 of `docs/audit/MITHRIL_STORY_WORLD_AUDIT.md` §9, and it follows W0 and W1. Related: #984, #985.
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Every RC3 continuity step compares glossary variant IDs, and those IDs are minted per project. #984 found that the same person gets a different ID in each episode:
- `C_YOORA_PRESENT` / `C_YURA_PRESENT`;
- only 6 of 97 ID sets matched.

Different people can also share an ID (two projects' `C_MOM`).

**What this breaks today:**
- **Silent misses.** An approved fact is stored under episode 1's ID. Episode 2's contradiction check looks for that ID, so a respelled character is never checked.
- **Wrong matches.** Two different mothers would be checked against each other.
- **Old IDs in the carried state.** The carried-forward end state and facts reach 01 and the first scene's staging under the old episode's IDs, with nothing saying which character they are in this episode.

The #984 and #985 registries can rewrite IDs for new glossaries, but:
- both are gated off;
- they never rewrite existing projects;
- items have no registry at all.

The PD also has nowhere to confirm "same person" (수완 / 이수완) or "different person" (a body swap). The registry docs have the fields (`nameAliases`, `nameSplits`), but nothing writes them.

## Proposed outcome

With `RC3_ENTITY_REGISTRY_MODE` (`off` | `shadow` | `on`, default `off`):

1. **One identity key per character, place and item in a series.**
   - Code computes the key from each project's glossary and the #984/#985 rules, without rewriting any ID.
   - An exact Korean name joins characters and places across episodes.
   - These stay per episode:
     - role-only names (엄마, 사장님);
     - bare generic places (카페);
     - unregistered extras;
     - places that hold several variants.
   - Items join only when the PD confirms them, because two episodes' "휴대폰" are not one phone.
2. **A series report for the PD.** It lists:
   - every entity with the IDs each episode used;
   - IDs that drift, which are now resolved;
   - IDs shared by different entities;
   - names that may be the same person (one contains the other);
   - items with the same name in several episodes.

   The PD can link two names, mark a name as a different person in one episode, or confirm a recurring item. These decisions are written to the existing registry docs.
3. **Shadow mode.** The report is available, and the contradiction check also runs by identity and is stored beside the ID-based result, so the difference can be measured.
4. **On mode.**
   - The carried-forward state and facts say which IDs of this episode each one applies to.
   - The contradiction check compares by identity.

## Out of scope

- **Reusing sheets across episodes by identity, and identity-anchored variant sheets.** These need the series visual library and state sheets (W4). Sheets stay per project, with the PD's links.
- **Voice Bible keys.** Profiles key on the glossary's Korean name (`name:…`) or a master, which already survives ID drift. Applying PD aliases to them can follow if the shadow report shows aliased names.
- **Rewriting stored IDs.** #984 and #986 forbid it.
- **A stored `entities` collection.** Everything an entity is today is already owned elsewhere: names and IDs by the glossaries, and "same" and "different" by the registry docs. A stored copy would be a second source of truth. It can be added when an entity owns data of its own (place and item profiles, W7).
