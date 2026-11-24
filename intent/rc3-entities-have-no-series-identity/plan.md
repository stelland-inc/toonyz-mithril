# Plan: W2, series identity for characters, places and items

Source: intent/rc3-entities-have-no-series-identity/intent.md
Audit: docs/audit/MITHRIL_STORY_WORLD_AUDIT.md §9 W2 (narrowed; see the intent's Out of scope)
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_ENTITY_REGISTRY_MODE` / `NEXT_PUBLIC_RC3_ENTITY_REGISTRY_MODE` | `off` | `shadow`: the series report and the PD's decisions; the contradiction check also runs by identity, stored apart. `on`: the carried state and the contradiction check use identity. |

## Identity keys: `app/core/story_entities.py` (pure)

**`series_index(glossaries, registries, order)`** returns `{keys, entities, issues, summary}`.
- **`glossaries`:** `{projectId: glossary}`.
- **`registries`:** the docs `characterRegistry/map`, `placeRegistry/map` and `itemRegistry/map`.
- **`keys`:** `{projectId: {variantId: entityKey}}`.

**Entity keys:**
- A key looks like `C:유라`, `L:유라대표실` or `I:나린의목걸이`. A per-episode key adds `#projectId`.
- **Characters:**
  - the key is `name_key`, then the PD's `nameAliases`;
  - it is per episode when:
    - the name is in `nameSplits[project]`;
    - the name is a generic role name;
    - the character is an extra whose name no named character of the series has (the #984 rule).
- **Places:**
  - the key is `place_key`, then aliases;
  - it is per episode for a split, a bare generic place, or an entry with several variants (the #985 rules).
- **Items:**
  - the key is `name_key`, then aliases;
  - it is series-wide only when the PD confirmed it (`itemRegistry/map.names`), otherwise per episode.

**Issues:**
- **`ID_DRIFT` (info):** a series entity with different IDs across episodes.
- **`ID_COLLISION`:** one ID used for different entities in different episodes.
- **`MAYBE_SAME`:** characters only. One series name contains the other (2+ characters); the PD may link them.
- **`SAME_NAME_ITEM`:** a per-episode item name found in 2+ episodes; the PD may confirm it.

**`annotate_state(state, index, from_project, current_project)`** adds `entityKey` and `currentIds` to the end state's characters and to its approved facts:
- `currentIds` are the IDs of this episode with the same key;
- each fact is read under its own `projectId`.

**`rc3_ledger.contradictions`:**
- a fact that has `currentIds` is checked against those IDs (none means the character is not in this episode);
- without them, it is checked against its own ID, as before.

## Storage and reads (`Rc3RunService`)

- **`series_glossaries(series_id)`** and **`registry_docs(series_id)`:** the three registry docs; `itemRegistry` is new, with the same shape.
- **`entity_index(project_id)`:** the index for the project's series, ordered by W1 when that is on; None without a series.
- **`set_identity_decision(series_id, change)`:** writes one PD decision with a merge:
  - `link`: `nameAliases[alias] = canonical`;
  - `split`: `nameSplits[project]` gains the name;
  - `confirm_item`: `names[key] = key`;
  - `unlink`, `unsplit` and `unconfirm_item` reverse them.

  The #984/#985 ID rewrite reads the same aliases and splits, so one decision serves both.

## Routes (`/rc3-world`, 403 when the mode is `off`)

- **`POST /entities {project_id}`:** the report, with entities by kind and episode count, the issues, and the summary. 409 without a series.
- **`POST /entities/decision {project_id, action, kind, name, canonical?}`:**
  - 422 for an unknown action or kind;
  - 422 when `link` lacks `canonical` or links a name to itself;
  - otherwise it returns the new report.

## Where identity applies

- **Script job:** `_previous_state` is also used for the first scene's staging. With `on`, it annotates the end state and the facts with `entityKey` and `currentIds`.
- **Direction:** `_ledger_conflicts`:
  - with `shadow`, it also stores the identity-based result as `ledgerConflictsShadow`;
  - with `on`, the identity-based result is `ledgerConflicts`.

## UI

**Project Settings, in a series** (RC3 types, mode not `off`): an "Entities in this series" section.
- **Counts:** recurring entities and per-episode entities.
- **Issues, each with its action:**
  - "Same character" links a `MAYBE_SAME` pair;
  - "Same item" confirms a `SAME_NAME_ITEM`;
  - drift and collisions are listed only.
- **Recurring entities:** each with its episodes and IDs.
- **Per-entity actions:**
  - "Different person in this episode" splits a series character or place in the current episode;
  - linked names can be unlinked.

**Staging panel (`shadow`):** shows when the identity check differs from the ID check.

## Verification

- **Backend:** new `tests/test_rc3_entities.py` covers:
  - the #984 data: a respelled ID and a respelled name (containment);
  - role-only and generic names, extras, splits and aliases;
  - body-swap names staying apart;
  - places with several variants;
  - items needing confirmation;
  - the issues;
  - annotation;
  - contradictions by identity;
  - the service and the routes;
  - the handlers in each mode.

  Results (15 new tests):
  - **Full suite:** 4,063 passed; 8 failures, the same known environment failures as before.
  - **Prompt lock:** unchanged.
  - **ruff:** no new errors.
- **Frontend:** 6 new tests cover the review section, when Project Settings shows it, the shadow note and the proxy's decision.
  - **Full suite:** 2,572 passed.
  - **`tsc` and ESLint:** clean.
  - **Translations:** valid.
- **Each episode's own name:** an entity row records the name each episode used (`projectNames`), and a split is sent under that name. When the PD has linked a respelled name, the series name would miss the episode's own entry.
- **QA (paid or sandbox read), audit §9 W2 acceptance:**
  - in a two-episode series, every recurring named character and place resolves to one key;
  - the PD finds no wrong merge in the report.
