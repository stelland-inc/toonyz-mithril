# Plan: W6, flashbacks and dreams

Source: intent/rc3-flashbacks-carry-the-present/intent.md
Audit: docs/audit/MITHRIL_STORY_WORLD_AUDIT.md §9 W6
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_TIMELINE_STATE_ENABLED` / `NEXT_PUBLIC_RC3_TIMELINE_STATE_ENABLED` | off | Needs `RC3_STORY_TIMELINE_ENABLED`. Enables the timeline-aware staging chain, per-scene world state (as-of flashbacks), timeline checks, `dream_enter`, and the flashback anchor picker. |

## Pure logic

**`story_position`:**
- `scene_timelines(..., anchors=None)` adds `asOf` to a flashback from the run's `sceneTimelineAnchors`.
- A scene whose first shot opens with `dream_enter` is a dream (`transition`).

**`timeline_checks(script, timelines, assets)`:**
- **`FLASHBACK_UNANCHORED`:** a flashback with no anchor, so no lasting state is applied.
- **`FLASHBACK_PRESENT_VARIANT`:** a flashback beat's actor ID ends `_PRESENT`, and an asset of the same character with an earlier-age suffix exists (`CHILD`, `PRETEEN`, `TEEN`, `YOUNG`, `PAST`, `BEFORE`; the name part as in #984).

**`story_state.resolve_as_of(facts, rank, anchor, current_project)`:**
- **Kept:** approved, main, lasting or permanent facts placed strictly before the anchor, where a position is (episode rank, scene id).
- **Ended:** a fact whose `validUntil` is at or before the anchor.
- **Anchor `{start: true}`:** nothing.

`resolve` and `resolve_as_of` share one fold.

**`rc3_staging.stage_scenes(..., timelines=None, scene_world=None)`.** With `timelines`:
- **Main scenes** chain on the last main end state; the opening state goes to the first main scene.
- **A non-main block** (consecutive scenes on the same timeline) starts empty and chains within itself.
- **Failures:** a failed scene clears its own chain only.
- **Payload:**
  - `scene.timeline` gives `{timeline, asOf, note}`;
  - `world_state` comes from `scene_world[scene]` when given.

**`rc3_state_refs.asset_facts` and `shot_states`** take `scene_world` too, so the state sheets and W5's checks use the flashback's own state.

## Handlers

- **Script job:** `_world_states_as_of(project_id, anchors)` returns `{sceneId: state}` for anchored flashbacks.
  - **Ranks:** from the W1 episode order when it exists, else the ledger's nearest-first order.
  - **Identity:** the W2 annotation, when it is on.
- **Direction.** With the gate:
  - it passes the timelines and `scene_world` to staging;
  - `scene_world` holds the as-of state for anchored flashbacks, and `[]` for unanchored flashbacks and alternate scenes;
  - it passes `scene_world` to `shot_states` and `world_checks`;
  - it stores `timelineChecks`;
  - with transitions on, it lets staging write `dream_enter`.

## Route and UI

**`POST /rc3-world/timeline`** gains `as_of`: `{start: true}` or `{project_id, scene_id?}`, or null.
- **Validation:** it is valid only with `timeline: flashback` (422 otherwise).
- **Storage:** it is stored as `sceneTimelineAnchors.{sceneId}`. Clearing the timeline clears the anchor.

**The staging panel.** With the flag, a flashback scene shows its anchor and an "As of" picker:
- unknown;
- before the series;
- an episode from the W1 order, with an optional scene ID.

The panel also lists the timeline checks.

## Verification

- **Backend:** new `tests/test_rc3_timeline_state.py` covers:
  - the audit's §6.1 E2 S04 and §6.4 flashback rows through `resolve_as_of`;
  - chaining around a dream block and a flashback block;
  - the payload and its notes;
  - per-scene world state in shot states and checks;
  - the timeline checks;
  - `dream_enter`;
  - the route;
  - the handlers with the gate on and off.

  Results (10 new tests):
  - **Full suite:** 4,120 passed; 8 failures, the same known environment failures as before.
  - **Prompt lock:** unchanged at 77. `dream_enter` is a schema enum built in code; no template text changed.
  - **ruff:** no new errors.
  - **One W1 route test changed:** setting a timeline other than flashback now also clears the anchor, and the response carries `asOf`.
- **Frontend:** 1 new test covers the anchor picker (episodes from W1, save, label) and the timeline checks list.
  - **Full suite:** 2,585 passed.
  - **`tsc` and ESLint:** clean.
  - **Translations:** valid.
- **QA (paid), audit §9 W6:**
  - an anchored flashback is staged and drawn without later lasting states;
  - the scene after a dream starts where reality left off;
  - a dream leaves no fact.
