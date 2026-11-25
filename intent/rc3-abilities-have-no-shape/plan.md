# Plan: W7, abilities

Source: intent/rc3-abilities-have-no-shape/intent.md
Audit: docs/audit/MITHRIL_STORY_WORLD_AUDIT.md §5.2, §6.2, §8, §9 W7
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_ABILITIES_ENABLED` / `NEXT_PUBLIC_RC3_ABILITIES_ENABLED` | off | Needs `RC3_WORLD_STATE_ENABLED`. Enables the profiles and their route, the ability verbs in staging, the payload abilities, ability ledger facts, the effect references and block in frames and clips, the vision question, and `abilityChecks`. |

## Pure logic: `app/core/story_abilities.py`

- **`ability_id(owner_key, name)`:** `abl_` plus a short hash.
- **`owners(glossary, profiles)`:** `{currentCharacterId: [profile]}`, matched by the W2 name key of the glossary name.
- **`available_at_start(profile, character_ids, world_state)`:** the last `ability` fact for that key, else the profile's `initiallyAvailable`.
- **`staging_abilities(scene, owners, world_state)`:** the payload list for the scene's characters, plus a `note` that explains the verbs.
- **`uses(direction, scene_graphs, profiles, skip)`:** `{shotId: [{abilityId, name, actor, known}]}`, from `use_ability` events.
- **`checks(direction, scene_graphs, owners, world_state, skip)`:**
  - `ABILITY_UNAVAILABLE`: unavailable at the episode's start, or lost in an earlier shot of this episode and not regained;
  - `ABILITY_UNKNOWN`: the actor has no approved profile with that ID.
- **`block(uses, profiles)`:** "ABILITY IN USE (keep the look):" plus one line per use.
- **`effect_prompt(profile)`:** the image prompt for an effect reference.

## The scene graph and the ledger

**Verbs:** `ABILITY_VERBS = (use_ability, lose_ability, gain_ability)`.
- **Requirements:** each needs a known actor, a `detail` (the ability ID) and `source_refs`; violations are `ABILITY_WITHOUT_ID` and `WORLD_CHANGE_WITHOUT_SOURCE`.
- **Effect on state:** none.
- **Event sentences** name the ability.

**Schema:** `staging_bundle(..., abilities=True)` adds them to the verb enum, with the world schema only.

**Ledger:**
- **Proposals:** `proposals_from_graphs(world=True)` proposes `ability` facts from `lose_ability` ("unavailable") and `gain_ability` ("available"), with `key` = the ability ID.
- **W3 defaults:** `story_state.DEFAULTS` gains `ability: (ability, lasting)`.

## Storage and route

**`series/{s}/abilities/{abilityId}`** (the project's own without a series) holds the profile:
- `status`: draft, approved or retired;
- `effectImageRef`, plus `effectLook`, the look it was drawn from.

**Route `/rc3-world/abilities`** (403 without both gates). Actions:
- **`list`:** the profiles.
- **`save`:** create or update. The owner and name are required, and the ID is derived from them. A changed look marks the effect stale.
- **`approve` and `retire`.**
- **`draw_effect`:** paid, one Gemini image, booked, uploaded to S3, and stored on the profile.
- **`candidates`:** Character Bible attributes whose category or name mentions 능력, ability, power, skill, 마법 or 마력, with their evidence. They are read-only, for the PD to turn into profiles.

## Handlers

**Direction.** With the gate it:
- reads the profiles and the glossary (fail-open);
- gives each scene's payload its `abilities`;
- offers the verbs;
- stores `abilityUses` and `abilityChecks`.

**Frame and clip:** a shot with uses:
- reads the profiles;
- appends approved, current effect references:
  - for frames, as extra references;
  - for clips, up to `REFERENCE_LIMIT`;
- appends the block.

**Vision:** `keyframe_checklist` and `clip_checklist(..., abilities=True)` add the `ability` question "Does {who} use {name}, looking like: {look}?" from `abilityUses` and the profile looks the handler passes.

## UI

**Project Settings, RC3 project in a series, with the flag:** an "Abilities" section with:
- the profiles, each with its owner, look, status and effect thumbnail;
- a form to create and edit;
- Approve and Retire;
- Draw effect (with its cost);
- "Suggestions from the Character Bible", each of which pre-fills the form.

**The staging panel** lists `abilityChecks`.

## Verification

- **Backend:** new `tests/test_rc3_abilities.py` covers:
  - the audit's §6.2 scenario: available at the start, used in E2, sealed in E4 and refused, regained at level 3 in E6;
  - owners and IDs;
  - the payload;
  - uses and checks;
  - verbs and proposals;
  - the schema;
  - the route, with the image provider mocked;
  - the handlers with the gate on and off.

  Results (11 new tests):
  - **Full suite:** 4,131 passed; 8 failures, the same known environment failures as before.
  - **Real handlers:** the frame and clip handlers were run through their real test harnesses.
  - **Prompt lock:** unchanged at 77. The verbs are a schema enum built in code, and the instructions travel in the scene payload's `abilities.note`.
  - **ruff:** no new errors.
  - **No paid call was made.**
- **Frontend:** 8 new tests cover the abilities section (list, stale effect, save, approve, draw, edit, suggestion, failure), when Project Settings shows it, the ability checks, the proxy and the ledger label.
  - **Full suite:** 2,593 passed.
  - **`tsc` and ESLint:** clean.
  - **Translations:** valid.
- **Decisions:**
  - **Where the effect reference goes in clips:** it is added after the roster is bound, so the numbering of the shot's own sheets is unchanged. It is not sent in first-frame mode, where the keyframe already shows the effect.
  - **Snapshot vs current look:** the look in `abilityUses` is the staging-time snapshot, used by the vision question. The text block prefers the current approved look.
- **QA (paid), audit §9 W7:** the §6.2 scenario holds, and the same effect reference is sent in every shot that uses the ability.
