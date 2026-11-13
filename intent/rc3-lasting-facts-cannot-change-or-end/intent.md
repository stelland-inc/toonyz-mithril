# Intent: RC3's lasting facts cover three things, and none of them can end

- **Author:** mizan
- **Issue:** none yet. This is phase W3 of `docs/audit/MITHRIL_STORY_WORLD_AUDIT.md` §9, and it follows W0–W2.
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

The batch 14 ledger proposes three kinds of fact from staging: an outfit, an object handed over, and "injured". Lasting change is wider than that.

**What it cannot express:**
- **How someone is hurt.** A blinding is the same "injured".
- **Healing.** Nothing ever heals: there is no ending event and no `validUntil`, so an approved injury lasts forever.
- **Objects and places.** A sword cannot break or be destroyed, and a forest cannot burn: there is no verb, no fact and no check.
- **Permanence.** `scope` is a label. Nothing says a blinding is permanent and a wet coat is not.

**How state is carried:**
- The next episode receives the raw approved facts, not what is true at its start. A fact superseded later in the series is still carried.
- After the first scene, the staging pass sees only the previous scene's state. A forest burned in episode 1 is not in scene 3's input in episode 2.
- The PD can approve or retire a proposal, but cannot correct its value or permanence, end it, or add a fact the source states.
- Those writes come from the client.

## Proposed outcome

With `RC3_WORLD_STATE_ENABLED` (default off, fail-open):

1. **Ledger v2, without breaking v1.**
   - **New fields on entries:** `key` (which facet: `injury`, `hair`, `whole`), `detail`, `permanence`, `validUntil`, `timeline` and `origin`.
   - **Permanence:** `permanent`, `lasting`, `temporary` or `scene`, with defaults by attribute.
   - **v1 entries** are read as v2 with defaults. No document is rewritten.
2. **New attributes and staging verbs.**
   - **Verbs:** `heal`, `change_hair`, `damage`, `destroy`, `repair`, `burn`, `extinguish` and `flood`. `injure` gains a detail.
   - **New attributes:** `appearance`, `item_condition` and `place_condition`.
   - **Proposals:** each new verb needs a source paragraph and proposes a fact.
   - **Code:** the scene graph applies the verbs (a destroyed object is let go) and tracks the place's condition.
3. **A state resolver.** It computes what is true at the start of an episode from the approved facts of earlier episodes:
   - in episode order;
   - last fact per facet wins;
   - a "healed" or "repaired" fact clears the facet;
   - scene and temporary facts are not carried;
   - an ended fact is dropped.
4. **Where the resolved state goes:**
   - prompt 01 (`worldState`);
   - **every** scene's staging call (`world_state`);
   - the contradiction check, so a healed injury is no longer flagged.

   New checks: a destroyed object that reappears, and a place whose condition the staging leaves out.
5. **PD decisions through the backend.** The PD can approve, retire, correct (value, detail, permanence), end from a scene, or add a fact that cites the source. The ledger panel uses the route when the gate is on.

## Out of scope

- **Ability and identity verbs (`lose_ability`, `gain_ability`, `transform`, `switch_identity`).** They come with the typed profiles that give them meaning (W7, W8). Until then they would propose facts nothing reads.
- **State sheets and place plates, and printing lasting state into keyframe and clip prompts** (W4).
- **Resolving "as of" a flashback** (W6).
