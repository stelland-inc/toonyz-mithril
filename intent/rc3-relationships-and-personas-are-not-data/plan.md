# Plan: W8, relationships and identity states

Source: intent/rc3-relationships-and-personas-are-not-data/intent.md
Audit: docs/audit/MITHRIL_STORY_WORLD_AUDIT.md §5.2, §6.3, §8, §9 W8
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_RELATIONSHIPS_ENABLED` / `NEXT_PUBLIC_RC3_RELATIONSHIPS_ENABLED` | off | Needs `RC3_WORLD_STATE_ENABLED`. Enables the relationship and identity profiles and their routes, both in the staging payload, the identity verbs, identity facts as W4 lasting states, the persona voice, and `relationshipChecks`. |

## Pure logic

### `app/core/story_relations.py`

**Vocabulary and IDs:**
- **`TYPES`:** `parent`, `sibling`, `spouse`, `partner`, `friend`, `enemy`, `mentor`, `superior`, `other`. A type is stored from the side it names ("from is the parent of to").
- **`INVERSE`:** the words for the other side (`child`, `student`, `subordinate`).
- **`relationship_id(from_key, to_key, type)`:** symmetric types sort the two keys.

**Suggestions and names:**
- **`candidates(masters)`:** each master relationship whose `relationshipType` maps to a type by a Korean and English word table, oriented by whether the word names the target (어머니: the target is the parent) or the source (아들: the source is the parent). Unknown words become `other` with the word as the label.
- **`ids_by_key(glossary)`:** `{name key: [variant ids]}`.

**For staging:**
- **`scene_relationships(scene, profiles, keys, world_state)`:** the scene's actor pairs that have an approved relationship, with the status from the resolved `relationship` facts (`entityId` = relationship ID), and a note.

**The address check:**
- **`address_checks(direction, scene_graphs, script, profiles, keys)`:** `WRONG_ADDRESS` when a speaker's dialogue in a shot has a vocative their role rules out:
  - a child calls a parent sibling or child words;
  - a parent calls a child parent or sibling words;
  - siblings call each other parent or child words.

### `app/core/story_identity.py`

- **Constants and IDs:** `KINDS`; `identity_id(owner_key, label)`.
- **`labels(profiles)`:** `{stateId: "label (look)"}`, for W4's state text.
- **`scene_identities(scene, owners, world_state)`:** the payload list (`active` from the resolved fact), with a note.
- **`by_shot(shot_states_facts, profiles)`:** `{shotId: {characterId: {stateId, label, voiceId}}}`, from W4's facts.
- **`persona_voice(direction_doc, shot_id, speaker)`:** the active state's voice, or None.

## Shared changes

**Verbs:**
- **`IDENTITY_VERBS = (switch_identity, transform)`:** each needs an actor, a `detail` (a state ID or `none`) and `source_refs`.
- **Schema:** they are in the verb enum with the world schema and this gate.

**Ledger:**
- **Proposals:** `proposals_from_graphs(world=True)` proposes `identity_state` (key `identity`, value the state ID or `none`). A performance never does.
- **W3 defaults:** `story_state.DEFAULTS` gains `identity_state: (identity, lasting)` and `relationship: (status, lasting)`. `none` already clears a facet.

**W4:**
- **Visible state:** `rc3_state_refs` counts `identity_state` as visible for characters.
- **Labels:** `shot_states(..., labels=…)` writes the state's label and look instead of its ID.

## Storage and routes

**Storage:** `series/{s}/relationships/{id}` and `series/{s}/identityStates/{id}` (the project's own without a series), through a generic profile store, `list_profiles`/`get_profile`/`set_profile`.

**`/rc3-world/relationships`:**
- `list`, `save` (from, to, type, label, dynamics, sources), `approve`, `retire`;
- `candidates`, from the Character Bible.

**`/rc3-world/identity-states`:**
- `list`, `save` (owner, kind, label, look, voice ID, sources), `approve` (needs a look), `retire`.

## Handlers and UI

- **Direction.** With the gate it:
  - gives each scene's payload `relationships` and `identity_states`;
  - offers the verbs;
  - passes labels to `shot_states`;
  - stores `identityStates` (per shot) and `relationshipChecks`.
- **Lip-sync:** `prepare` and `voice_layer` use `persona_voice` after the Voice Bible's choice.
- **Project Settings** (RC3, series, flag): a "Relationships" section and an "Identity states" section. Each lists its entries, with save, approve, retire and, for relationships, suggestions.
- **Staging panel:** relationship checks.
- **Ledger panel:** labels for `relationship` and `identity_state`.

## Verification

- **Backend:** new `tests/test_rc3_relations.py` covers:
  - the audit's §6.3 scenario: mother and child; estranged in E5, shown in staging; reconciled in E8;
  - suggestions with orientation;
  - the address check, including quiet non-vocatives;
  - identity verbs, proposals and the not-an-emotion rule;
  - identity as a W4 state with its label;
  - the persona voice;
  - the routes;
  - the handlers with the gate on and off.

  Results (11 new tests):
  - **Full suite:** 4,142 passed; 8 failures, the same known environment failures as before.
  - **Prompt lock:** unchanged at 77. The verbs are a schema enum built in code, and the instructions travel in the payload notes.
  - **ruff:** no new errors.
- **Frontend:** 6 new tests cover both sections (list, save, approve, suggestion, failure), when Project Settings shows them, the address checks, the proxy and the ledger labels.
  - **Full suite:** 2,599 passed.
  - **`tsc` and ESLint:** clean.
  - **Translations:** valid.
- **Decisions:**
  - **Where the persona's voice is kept:** on the identity state, not in the Voice Bible. The Voice Bible versions characters, and a persona is a state of one.
  - **Which characters carry identity states:** they reach `identityStates` (and the voice) through W4's facts for character assets, so a character with no sheet has none.
  - **What the address check reads:** vocatives only, so a parent speaking of herself ("엄마가 해줄게") is not flagged.
- **QA (paid), audit §9 W8:**
  - §6.3 holds;
  - a possessed character keeps the body's identity sheet with the persona's look and voice.
