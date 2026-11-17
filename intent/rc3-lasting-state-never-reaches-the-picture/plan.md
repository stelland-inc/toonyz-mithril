# Plan: W4, lasting state reaches keyframes and clips

Source: intent/rc3-lasting-state-never-reaches-the-picture/intent.md
Audit: docs/audit/MITHRIL_STORY_WORLD_AUDIT.md §9 W4
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_STATE_REFS_ENABLED` / `NEXT_PUBLIC_RC3_STATE_REFS_ENABLED` | off | `shotStates` at staging (needs `RC3_WORLD_STATE_ENABLED`); state-aware references and the LASTING STATE block in frames and clips; the state sheet panel and route |

## Pure logic: `app/core/rc3_state_refs.py`

**`shot_states(direction, scene_graphs, world_state, locations, assets, skip)`** returns `{shotId: [state]}`.
- **Facts at the start of each shot:**
  - the resolved world state;
  - this episode's lasting changes, from `proposals_from_graphs(world=True)`, made in earlier shots.

  A scene fact holds only inside its scene. A clearing value ends the facet.
- **Matching facts to the shot's assets** (its `asset_ids`):
  - a character by its ID (`currentIds` with W2);
  - a background by its place ID;
  - an object by its normalized description.
- **Each state:** `{assetId, stateKey, stateText, destroyed}`.
  - `stateKey` is a short hash of the asset and its sorted facets.
  - The text reads, for example, "blind (eyes clouded); hair: short silver bob".

**Other functions:**
- **`sources_for_shot(asset_sources, states, sheets)`:**
  - an approved, current state sheet replaces the asset's image, and its name gains the state;
  - a destroyed asset gets no image, so it is not sent;
  - otherwise the source is unchanged.
- **`lasting_block(states, asset_sources)`:** "LASTING STATE (keep): …" for the shot, or None.
- **`edit_prompt(kind, name, state_text)` and `sheet_id(asset_id, state_key)`.**

## Storage and the paid draw

**`projects/{p}/rc3StateSheets/{sheetId}`** holds:
- `assetId`, `stateKey`, `stateText`;
- `baseImageRef`, `imageRef`;
- `status`: `draft`, `approved` or `rejected`;
- `drawnBy`, `decidedBy`, `costUsd`.

A sheet is current only while `baseImageRef` equals the asset's source image.

**Route `/rc3-world/state-sheets`** (403 without the gate):
- **`list {project_id, run_id, direction_id}`:** the states the direction's shots need, each with its shots and its sheet (status, image, stale).
- **`draw {…, asset_id, state_key}`:** one Gemini image edit of the base sheet. It is synchronous, booked on the credits ledger, uploaded to S3, and saved as `draft`. It is refused for a state the direction does not need, and for a destroyed object.
- **`approve` and `reject {sheet_id}`.**

## Handlers

- **Direction:** `_stage` stores `shotStates` when both gates are on.
- **Frame:** with the gate:
  - references come from `sources_for_shot`;
  - the LASTING STATE block is appended after STAGING.
- **Clip:** the same, for the clip's references and prompt.

## UI

- **The direction's state sheet panel** (with the flag, and when the direction has `shotStates`):
  - lists each needed state with its shots;
  - shows the sheet's thumbnail and status;
  - offers Draw (paid, with its cost shown), Approve and Reject.
- **Proxy:** `rc3-world` actions `stateSheets` and `stateSheet`. The proxy's `maxDuration` rises to 120 s for the draw.

## Not changed

- **The identity sheets and the sheets step.**
- **A shot with no approved state sheet:** it is drawn as before, plus the text block.

## Verification

- **Backend:** new `tests/test_rc3_state_refs.py` covers:
  - shot states from the world state and from this episode's changes (before and after the shot, scene facts, clearing);
  - asset matching;
  - stable keys;
  - source replacement (approved, stale, draft, destroyed);
  - the block;
  - the staging handler;
  - the frame and clip references and prompts with the gate on and off;
  - the route, with the image provider mocked.

  No paid call is made.

  Results (9 new tests):
  - **Full suite:** 4,095 passed; 8 failures, the same known environment failures as before.
  - **Real handlers:** the frame and clip handlers were run with their real test harnesses.
  - **Prompt lock:** unchanged at 69.
  - **ruff:** no new errors.
- **Frontend:** 5 new tests cover the panel (list, draw, approve, reject, failure, hidden without flags or states) and the proxy.
  - **Full suite:** 2,583 passed.
  - **`tsc` and ESLint:** clean.
  - **Translations:** valid.
- **Fixed while testing:** a hair change used its event detail as its value and also kept it as its detail, so the state read "short silver bob (short silver bob)". The W3 proposal no longer copies it, and the state text skips a detail equal to the value.
- **QA (paid), audit §9 W4:**
  - a burned forest across E1 → E2;
  - a blind or injured character over two episodes;
  - the lasting state shows in ≥ 90 % of the shots that show the entity (PD-labelled).
