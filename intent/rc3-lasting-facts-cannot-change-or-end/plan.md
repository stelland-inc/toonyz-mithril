# Plan: W3, ledger v2 and the state resolver

Source: intent/rc3-lasting-facts-cannot-change-or-end/intent.md
Audit: docs/audit/MITHRIL_STORY_WORLD_AUDIT.md §9 W3 (ability and identity verbs moved to W7 and W8)
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_WORLD_STATE_ENABLED` / `NEXT_PUBLIC_RC3_WORLD_STATE_ENABLED` | off | world verbs in staging; v2 proposals; the resolved state for 01, every staging call and the check; the PD's ledger route |

## Ledger v2: `app/core/story_state.py` (pure)

**Defaults by attribute** (key, permanence):

| Attribute | Default key | Default permanence |
|---|---|---|
| outfit | `outfit` | scene |
| possession | `owner` | lasting |
| condition | `injury` | lasting |
| appearance | `hair` | lasting |
| item_condition | `whole` | lasting (`destroyed` is permanent) |
| place_condition | `whole` | lasting (`burning` is scene; `burned` is permanent) |

**`normalize(entry)`:** a v1 entry is read with these defaults, `origin: staging`, `timeline: main` and no `validUntil`. `value` stays text, so v1 readers keep working.

**`resolve(facts, rank)`:** the state at an episode's start.
- **Inputs:** approved facts from earlier episodes, and `rank`, which gives each project's episode order.
- **Rules:**
  - main timeline only;
  - `scene` and `temporary` facts are not carried;
  - a fact with `validUntil` is ended;
  - facts are sorted by rank, then scene, then shot, and the last fact per entity, attribute and key wins;
  - a fact whose value is `healed`, `repaired` or `intact`, or empty, clears its facet.
- **Output:** each entity with its active facts, its `entityKey` and `currentIds` (W2) when known.

**`active_facts(snapshots)`:** the active facts, flattened again for the contradiction check.

## Scene graph and staging

- **New verbs** in `rc3_scene_graph`, each needing `source_refs` (error `WORLD_CHANGE_WITHOUT_SOURCE`):
  - `heal` removes injuries from the condition;
  - `change_hair` sets `appearance`;
  - `damage`, `destroy` and `repair` act on a prop: `destroy` lets it go from any hand;
  - `damage`, `repair`, `burn`, `extinguish` and `flood` act on the place: the target is a zone or null, and the state gains `place.condition`;
  - `injure` keeps "injured" and adds the event's `detail`.
- **STAGING** prints the place condition and a character's appearance when set. Graphs without them are unchanged.
- **Staging prompt:** a WORLD STATE block is appended to whichever of the six templates is in use, as six new registered templates `…_world` (lock 63 → 69). It describes the verbs and `entry.place_condition`, and says to start from `world_state`.
- **Staging schema:** the world verbs, an event `detail`, and `entry.place_condition`.
- **Payload:** every scene's payload carries `world_state`: the resolved facts about the scene's characters and place (by current ID with W2, else by ID), plus all object facts.

## Proposals (cut) and checks (direction)

**Proposals.** `rc3_ledger.proposals_from_graphs(..., world=True, locations=…)` adds `key`, `detail`, `permanence`, `origin`, `timeline` and `validUntil`.
- **Proposals from the new verbs:**
  - `heal` proposes `condition/injury = healed`;
  - an object proposes `item_condition`, entity `prop:<description>`;
  - a place proposes `place_condition`, entity = the scene's `location_ref` from the script.

**Checks.** `rc3_ledger.contradictions` with the world facts:
- **`LEDGER_CONDITION`:** any condition, not only "injured" (the condition must mention the fact's words).
- **`LEDGER_ITEM_DESTROYED`:** a destroyed object starts a scene again.
- **`LEDGER_PLACE`:** a scene at a place with a lasting condition starts with no `place_condition`.

**Handlers:**
- **Script job:** `_world_state(project_id)` returns the resolved state from `list_earlier_ledger`, with ranks from its order and W2 annotation when that is on. `_previous_state` attaches it as `worldState`.
- **Direction:**
  - it passes `world_state` to staging;
  - the contradiction check uses the resolved active facts, so ended and superseded facts are not checked.

## The PD's ledger route (`/rc3-world/ledger`, 403 without the gate)

**Actions:**
- `approve` and `retire`;
- `edit`: value, detail, permanence;
- `end`: `validUntil {projectId, sceneId}`;
- `add`: a PD fact. It needs an entity, an attribute, a value, a scene and source paragraph ids, or is recorded as `origin: pd` and approved at once.

**Records:** each decision records `decidedBy` and `decidedAt`, and `add` is create-only.

**The ledger panel** (with the flag):
- uses the route;
- shows key, detail, permanence and validity;
- offers edit, end and add.

Without the flag it writes as before.

## Not changed

- **`value` stays text.** v1 readers, the 01 facts and the panel keep working.
- **Proposals are never applied.** Only approved facts resolve.
- **Without the gate:** the contradiction check reads only batch 14's attributes (`rc3_ledger.V1_ATTRIBUTES`), even if world facts exist in the ledger.
- **State is resolved at an episode's start.** A fact the PD ends inside the current episode still holds for that episode's staging and drops out from the next one. Ending mid-episode is the scene graph's job, through `heal` and `repair`.
- **Objects are matched by description.** An object's entity is `prop:` plus its normalized description (articles dropped), as possession matching already works. Staging props are still not linked to glossary `I_` IDs.

## Verification

- **Backend:** new `tests/test_rc3_world_state.py` covers:
  - normalization of v1 entries;
  - the resolver over the audit's §6 scenarios: blindness held for three episodes and healed in the third; a forest that burns, is extinguished and stays burned; a destroyed sword;
  - the verbs and their violations;
  - proposals;
  - the new checks;
  - the payload;
  - the templates;
  - the route;
  - the handlers with the gate on and off.

  Results (17 new tests):
  - **Full suite:** 4,086 passed. This includes the registry tests parametrized over the six new templates. 8 failures, the same known environment failures as before.
  - **Prompt lock:** 63 → 69. Only the six `rc3_staging_*_world` entries were added, and no existing hash changed.
  - **ruff:** no new errors.
- **Frontend:** 6 new tests cover the panel with the route (approve, edit, end, add, failure) and the proxy.
  - **Flag off:** the existing panel tests still pass.
  - **Full suite:** 2,578 passed.
  - **`tsc` and ESLint:** clean.
  - **Translations:** valid.
- **Fixed while testing:**
  - The destroyed-object check compared the raw `prop:` key with normalized descriptions, so it could miss a PD-entered fact.
  - A condition warning read "is eyes clouded"; it now reads "is blind (eyes clouded)".
- **QA (paid), audit §9 W3:**
  - the five §6 scenarios resolve as tabled;
  - an approved permanent fact survives three episodes.
