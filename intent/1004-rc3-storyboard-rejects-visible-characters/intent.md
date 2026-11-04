# Intent: RC3 storyboard rejects frames that draw a character the direction puts in shot

- **Author:** Rafi Ramadhan
- **Issue:** #1004 (part of #979; follows #982 storyboard)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-04

## Problem

Regenerating the storyboard (`rc3-storyboard`) on a fresh direction ends `ready` with
`checkErrors: ["FRAME_ASSET_NOT_IN_SHOT"]`, and then no frame is drawn
(`rc3_storyboard_generation.py:155` enqueues frames only on a clean check). The PD sees an error
and gets no images.

Evidence (sandbox project `mJAIrIoSgLEMrrXw3yvl`, run `9eac4edd-5bf2-4c3c-9d42-8acca91c0049`,
direction `59b4f388-b326-4b18-910f-acc7bff2f7a6`): both regenerations on 2026-11-04
(storyboards `8d025003…`, `257b5971…`) failed.

Example, shot S02_SH02:

1. Script beat `S02_B02`: `actor_refs` = Suare, Leon. Elisa does not act in it.
2. Direction composition: `엘리사의 등 너머로 방 안 전체를 조망하는 와이드 샷` (wide shot over
   Elisa's back). Elisa is visible but has no `acting` entry.
3. The shot's `asset_ids` are rebuilt from beat actors + acting + scene location only
   (`rc3_direction.py:257` `link_asset_ids`): Suare, Leon, background. No Elisa.
4. The storyboard follows the composition, draws Elisa, and asks for her sheet.
5. The check (`rc3_storyboard.py:105`) needs frame `asset_ids` ⊆ shot `asset_ids`, so it fails.

Same on S02_SH05 in one run (Leon's hair visible behind Elisa). The two sides disagree on
"in the shot": the shot list means *acts in its beats*, the frame means *visible*. The check
(#982 D6) was meant to catch an invented character, and cannot tell that from a character
the direction text asked for. It fires or not depending on how the direction is worded.

Skipping the check is no answer: drawn without her sheet, Elisa gets an invented look.

## Proposed outcome

- A frame may reference any sheet the direction itself holds (the direction's asset snapshot).
  The S02_SH02 storyboard above passes, its frames are drawn, and the S02_SH02 frame is drawn
  with Elisa's sheet as a reference.
- `FRAME_ASSET_NOT_IN_SHOT` still fires for an id the direction does not hold at all.
- Other checks (`FRAME_COVERAGE_OR_ORDER`, `REFERENCE_LIMIT`) behave as today.

## Affected users and systems

- Users: PD.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`
  (sandbox only, `RC3_ENABLED`).
- Stages: `rc3-storyboard`.
- Backend: `RC3_STORYBOARD` job (storyboard check). `RC3_FRAME` unaffected.
- Data: direction and storyboard docs under `projects/{id}/rc3Runs/{runId}/directions/…`;
  no new fields. Storyboards already saved with the error keep it.
- Prompts: none.

## Constraints

- Sandbox only, behind the existing RC3 gate. No new gate.
- No change to how shot `asset_ids` are built; the video step still reads them.
- No credits; paid sandbox proof needs go-ahead.

## Out of scope

- Old storyboards that already failed: they are not re-checked. The PD regenerates them
  (one paid storyboard call each).
- The video step (`rc3-video`) sends the shot's `asset_ids` (`rc3_video.py:114`), not the
  frame's, so S02_SH02's clip still gets no Elisa sheet even after this fix. Follow-up, not here.
- Run `c49d029e…` (direction `d50e602b…`): every shot has `asset_ids: []` because that direction
  was made when the project had almost no sheets. Re-running its direction fixes it.
- Directions made before #1000 holding stale sheet URLs (seen on direction `1f305127…`).

## Measurement

Baseline: on sandbox, 4 of 6 storyboards in this project carry `FRAME_ASSET_NOT_IN_SHOT`
(2 on direction `59b4f388…` for the visible-non-actor reason, 2 on `d50e602b…` for the
empty-list reason). Done when a regenerated storyboard on `59b4f388…` has empty `checkErrors`,
all frames drawn, and S02_SH02's frame references include `CHAR:C_ELISA_PRESENT`.

## Open questions

- Should the video step's sheets follow the frame's list (see Out of scope)? Rafi / PD,
  separate issue.
