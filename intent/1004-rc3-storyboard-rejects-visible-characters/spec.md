# Spec: RC3 storyboard check accepts any sheet the direction holds

- **Issue:** #1004 (part of epic #979; follows #982)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-04

Sandbox only, behind the RC3 kill-switch (`RC3_ENABLED`). Backend only. No prompt, schema,
frontend, Firestore field or gate changes.

---

## 1. Summary

`check_frames` stops testing a frame's `asset_ids` against its shot's `asset_ids` and tests them
against the direction's asset snapshot (the direction doc's `assets`, built by `build_assets` at
direction submit). An id the direction holds passes; an id it does not hold still raises
`FRAME_ASSET_NOT_IN_SHOT`. Both callers, the storyboard worker and the storyboard edit route, use
the same rule.

## 2. Facts (from code, 2026-11-04)

1. `check_frames(storyboard, direction, limit)` (`app/core/rc3_storyboard.py:86`) reads only
   `direction["shots"]`: coverage/order, frame ids ⊆ shot ids (`:105`), and the reference limit.
2. Shot `asset_ids` are rebuilt server-side from beat `actor_refs` + `acting` + scene location
   (`rc3_direction.py:257` `link_asset_ids`). Composition text is never read.
3. The direction doc stores the snapshot as `assets` (list of `{asset_id, entity_ref, kind, …}`,
   `rc3_direction.py:33`) next to `assetSources` (`firestore.py:2220`). Every direction since #981
   has both.
4. 05 already receives that same `assets` list in its payload (`storyboard_payload`,
   `rc3_storyboard.py:51`), so every id it can name comes from there.
5. Two callers: the worker (`rc3_storyboard_generation.py:140`, passes `direction_doc["direction"]`)
   and the edit route (`rc3_storyboard_jobs.py:180`, `direction.get("direction")`). The edit
   route re-checks the **whole** storyboard after a text edit, so a storyboard that passes the
   new rule in the worker but meets the old rule in the route would refuse every edit with
   `check_failed`.
6. Frame drawing resolves references from `assetSources` (`frame_request`, `rc3_storyboard.py:117`),
   which holds every snapshot asset. No change needed there.
7. The frontend shows `checkErrors` codes as-is (`StoryboardSection.tsx:464`) and has no copy of
   the rule.

## 3. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| | *Accepted by Rafi 2026-11-04 as recommended.* | | |
| D1 | Allowed set | Frame ids must be in `{a["asset_id"] for a in direction_doc["assets"]}`. Shot `asset_ids` are no longer consulted for this rule. | Intent outcome. Fact 4: the same list 05 is told it may use. |
| D2 | Signature | `check_frames(storyboard, direction, limit, assets)`: `assets` is the direction doc's list, required positional. Both callers pass it. | Fact 5: one rule for worker and edit route. Required, so a missed caller fails loudly in tests, not silently with the old rule. |
| D3 | Direction with no `assets` | Treat as empty, so every frame id is flagged. No fallback to shot ids. | Fact 3: none exist today. An empty set fails closed, which is the safe side for an identity check. |
| D4 | Error code | Keep `FRAME_ASSET_NOT_IN_SHOT` as the name; docstring says "not in the direction's assets". | Old storyboards store the code (intent: not re-checked). Frontend shows it raw (fact 7). A rename buys nothing for a sandbox test lane. |
| D5 | Signal for "in direction, not in shot" | None. No warning, no new field. | Intent: not an error. The frame card already lists its sheets (`StoryboardSection.tsx:227`). |
| D6 | Shot `asset_ids`, video step | Unchanged. `link_asset_ids` and `rc3_video.py:114` untouched. | Intent constraint and out of scope. |
| D7 | Other checks | `FRAME_COVERAGE_OR_ORDER` and `REFERENCE_LIMIT` unchanged; the limit still counts the frame's own ids. | Intent outcome. |
| D8 | Old storyboards | Not re-checked. A regenerate uses the new rule. | Intent decision. |

## 4. Requirements

- R1. A frame id that is in the direction's `assets` but not in its shot's `asset_ids` gives no
  error (S02_SH02 with `CHAR:C_ELISA_PRESENT`).
- R2. A frame id not in the direction's `assets` gives `FRAME_ASSET_NOT_IN_SHOT`.
- R3. A clean storyboard from the worker enqueues its frames (existing behavior,
  `rc3_storyboard_generation.py:155`).
- R4. A text edit on a storyboard that passed R1 is accepted by the edit route.
- R5. Coverage/order and reference-limit results are identical to today for the same input.

## 5. Risks and proof

- **Risk: 05 names a real but wrong character** (in the direction, not in the scene). The new
  rule lets it through; the old rule caught it only by accident of `actor_refs`. Accepted: the
  PD sees the frame and its sheet chips and redraws or edits. Watch for it in the sandbox proof.
- **Risk: caller missed.** D2 makes `assets` required; `grep check_frames` shows exactly two
  callers (fact 5).

Proof:

1. Unit (`tests/test_rc3_storyboard_core.py`): the existing `test_asset_outside_shot_is_flagged`
   keeps passing with `CHAR:EXTRA` absent from `assets` (R2); new test with an id in `assets` but
   not in the shot passes clean (R1); new test with a direction doc missing `assets` flags (D3).
   Existing coverage and limit tests pass unchanged (R5).
2. Handler (`tests/test_rc3_storyboard_handler.py`): new case where 05 adds an in-direction,
   not-in-shot id, the storyboard is clean and frames are queued (R3). The existing
   `CHAR:EXTRA` case still stores the error and queues nothing.
3. Route (`tests/test_rc3_storyboard_route.py`): a text edit on such a storyboard returns 200 (R4).
4. Sandbox (paid, needs go-ahead): regenerate the storyboard on direction
   `59b4f388-b326-4b18-910f-acc7bff2f7a6`; `checkErrors` empty, all frames drawn, S02_SH02 frame
   references include `CHAR:C_ELISA_PRESENT`.

## 6. Open questions

None for this change. Video-step sheets following the frame stays a separate issue (intent).
