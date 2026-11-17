# Plan: RC3 storyboard check accepts any sheet the direction holds

Source: intent/1004-rc3-storyboard-rejects-visible-characters/intent.md, spec.md
Issue: #1004
Status: done (sandbox-verified by Rafi 2026-11-16)
Date: 2026-11-04

## Context

`check_frames` rejects a storyboard frame that names a sheet missing from its shot's
`asset_ids`. Shot lists are built from acting characters only (`link_asset_ids`), while 05
draws every character the direction composition puts in frame (S02_SH02: "over Elisa's back").
Result on sandbox: `FRAME_ASSET_NOT_IN_SHOT`, frames never drawn. Spec (accepted, D1–D8): test
frame ids against the direction doc's `assets` snapshot instead, in both callers. Backend only.

## Files that change

Backend only. No frontend, prompt, schema or Firestore change.

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/core/rc3_storyboard.py` | `check_frames(storyboard, direction, limit, assets)`: allowed set = `{a["asset_id"] for a in assets or []}`; docstring + `FRAME_ASSET_NOT_IN_SHOT` comment say "not in the direction's assets" | R1, R2, R5 |
| `mithril-backend/app/workers/handlers/rc3_storyboard_generation.py:140` | pass `direction_doc.get("assets") or []` | R1, R3 |
| `mithril-backend/app/api/routes/rc3_storyboard_jobs.py:180` | pass `direction.get("assets") or []` | R4 |
| `mithril-backend/tests/test_rc3_storyboard_core.py` | pass `BUILT["assets"]` in all `check_frames` calls; add R1 and D3 tests | R1, R2, R5 |
| `mithril-backend/tests/test_rc3_storyboard_handler.py` | add case: 05 names in-direction, not-in-shot id → clean, frames queued | R3 |
| `mithril-backend/tests/test_rc3_storyboard_route.py` | `_EditService.direction` gains `assets` matching `DIRECTION` shot ids (else D3 flags every frame); add R4 edit test | R4 |

## Order of work

One commit is fine (signature change breaks callers until all land); split below for review.

1. Core: change `check_frames` signature + rule; update core tests to pass `BUILT["assets"]`;
   add `test_asset_in_direction_but_not_in_shot_passes` (R1) and
   `test_direction_without_assets_flags_every_id` (D3). Keep `test_asset_outside_shot_is_flagged`
   (CHAR:EXTRA not in assets, R2) and coverage/limit tests unchanged (R5).
   Done when: `pytest tests/test_rc3_storyboard_core.py` green.
2. Callers: worker passes `direction_doc.get("assets") or []`, edit route passes
   `direction.get("assets") or []` (R3, R4). Fix `_EditService.direction` fixture to carry
   assets for the `DIRECTION` shot ids (build via `rc3_direction.build_assets` or literal
   `{"asset_id": …}` list matching existing fixtures). Add handler test (05 adds an asset in
   `built["assets"]` but not in the linked shot → `checkErrors == []`, frame queued) and route test
   (storyboard whose frame has such an id → edit 200).
   Done when: `pytest tests/test_rc3_storyboard_core.py tests/test_rc3_storyboard_handler.py tests/test_rc3_storyboard_route.py` green and `grep -rn "check_frames(" app` shows only the two updated callers.
3. Full RC3 suite + ruff: `pytest tests -k rc3` and `ruff check app tests` (backend lint).
   Done when: green, apart from the known unrelated `test_id_converter_s3_895.py` failures.
4. Sandbox proof (paid, needs Rafi's go-ahead; deploy = push `sandbox`, also needs go-ahead):
   regenerate storyboard on direction `59b4f388-b326-4b18-910f-acc7bff2f7a6`.
   Done when: storyboard `checkErrors` empty, all frames drawn, S02_SH02 frame references
   include `CHAR:C_ELISA_PRESENT` (re-run scratchpad `rc3_frame_assets.py`).

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: edit-route fixture has no `assets`** | With D3 (missing = empty) every existing #997 edit test would fail `check_failed` | Step 2 fixes the fixture in the same commit; route suite must be green |
| 05 names a real but out-of-scene character | New rule lets it through | Accepted in spec; watch in step 4; PD sees sheet chips on the frame card |
| Missed caller keeps old 3-arg call | TypeError at runtime | `assets` required positional; grep in step 2; both callers covered by tests |
| Real direction docs missing `assets` | Every frame flagged | Spec fact 3: all directions since #981 have it; D3 fails closed by design |

## Rejected alternatives

- Fix `link_asset_ids` to add characters named in composition: Korean name→ID text matching, fragile; also changes video refs (out of scope).
- Downgrade check to warning: would also pass truly invented ids.
- Optional `assets` arg with fallback to old rule: hides a missed caller (spec D2/D3).

## Proof

- R1: `test_rc3_storyboard_core.py::test_asset_in_direction_but_not_in_shot_passes`; sandbox step 4.
- R2: `test_asset_outside_shot_is_flagged` (kept), handler `test_check_error_is_stored_and_nothing_is_queued` (kept).
- R3: new handler test, frames queued; sandbox step 4.
- R4: new route edit test returns 200.
- R5: existing coverage/order and reference-limit core tests unchanged.
- Baseline: 4/6 storyboards in project `mJAIrIoSgLEMrrXw3yvl` carry the error; target: regenerated one on `59b4f388…` clean.

## Out of scope

From intent: re-checking old storyboards; clip step using frame sheets (`rc3_video.py:114`);
run `c49d029e…` empty shot lists; pre-#1000 stale sheet URLs. No frontend change.
