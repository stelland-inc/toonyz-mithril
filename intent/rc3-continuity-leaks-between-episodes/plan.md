# Plan: W0, continuity fixes in what exists

Source: intent/rc3-continuity-leaks-between-episodes/intent.md
Audit: docs/audit/MITHRIL_STORY_WORLD_AUDIT.md §9 W0
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_CONTINUITY_FIXES_ENABLED` | off | All seven fixes below. They act only where their existing gates already act: carry-forward for 1–3, the scene graph for 3–6, and the vision checks for 6. |

## Changes

1. **Earlier episodes only.**
   - **`Rc3RunService.earlier_projects(project_id)`** returns the projects before this one, nearest first, by `predecessorId`. It stops at:
     - a project already seen (a cycle);
     - a missing project;
     - a project in another series;
     - 200 hops.

     Without a series it returns [].
   - **`list_earlier_ledger(project_id)`** returns their ledger entries, each with its `projectId`.
   - **Callers.** With the gate, the script job's `_previous_state` and the direction's `_ledger_conflicts` use it in place of `list_series_ledger`. A project without a series still uses its predecessor's ledger.
2. **No scene facts carried.** `rc3_ledger.approved_facts(entries, lasting_only=False)`: with `lasting_only`, a fact whose scope is `scene` is dropped. Both callers pass the gate. The PD cannot change a scope today, so every approved outfit is dropped.
3. **The first scene starts from the previous episode.**
   - **`rc3_staging.stage_scenes(..., opening_state=None)`:** the first scene's `previous_state` is `opening_state`. After that, each scene gets the previous scene's end state, as before.
   - **The direction handler's `_opening_state(project_id)`** calls the script job's `_previous_state`, so the first scene sees what 01 sees, with ledger decisions made since then included.
   - **Gates:** carry-forward, the scene graph and this gate.
   - **Data shape:** the end state keeps its own shape and its `note` ("last seen … may revert unless the new source keeps them"), plus `approvedFacts`.
4. **Time of day sent.** `staging_payload(..., with_time=False)`: with it, `scene.time_context` is sent. `stage_scenes(..., with_time=False)` passes it through.
5. **Props printed.** `compile_staging(..., continuity=False)` and `staging_for_shot(..., continuity=False)`:
   - **A held prop** is printed with its condition: "holding a lantern (cracked)".
   - **Props held by nobody** in a zone where someone in frame stands (or the zone the place line uses, when nobody is in frame) are printed as "Also in the place: a short sword, broken (by the stone table)."

   The frame and clip handlers pass the gate.
6. **Conditions checked.**
   - **`keyframe_checklist(..., conditions=False)`:** each character in frame with a condition gets the soft item `condition`: "Does {who} visibly show this condition: {condition}?"
   - **`clip_checklist(..., conditions=False)`:** a condition the shot changes is asked "at the end of the clip"; an unchanged one is asked "throughout the clip".
   - **Calibration:** the new kind is calibrated like the others. It blocks a redraw only if a PD adds `condition` to `RC3_REDRAW_KINDS`.
7. **Place recorded.** `end_state_from_graphs(..., script=None)` and `episode_end_state(..., script=None)`: with the script, `lastScene`, each character and each prop gain `locationRef`, the scene's `location_ref`. With the gate, the cut handler reads the run's script in its own fail-open step and passes it.

## Not changed

- **The staging prompt text, schemas and prompt lock.**
- **The behaviour with the gate off:** every new parameter defaults to the old behaviour.
- **A failed scene still resets the staging chain.**

## Verification

- **Backend:** new `tests/test_rc3_continuity_w0.py` (12 tests) covers every change with the gate on and off, the fail-open paths, and the cycle, other-series, missing-project and hop-limit stops.
  - **Full suite:** 4,012 passed; 8 failures, the same known environment failures as before.
  - **Prompt lock:** unchanged (63 templates).
  - **ruff:** no new errors. `firestore.py` has 86 both before and after; the touched handlers keep their 2 older errors.
- **Frontend:** not touched.
- **QA (paid), audit §9 W0 acceptance:**
  - a later episode's approved fact never appears in an earlier episode's `previous_state`;
  - a character injured in episode 1 is staged injured in episode 2's first scene, and the keyframe check asks about it.
