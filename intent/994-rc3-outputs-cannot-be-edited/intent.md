# Intent: The PD can't fix an RC3 output on the page; every change is a rerun

- **Author:** Rafi Ramadhan
- **Issue:** #994 (epic; part of #979 alongside #991)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-02

## Problem
RC3 is replacing the current text-to-video pipeline (A) on sandbox (#991). A lets the PD edit
stage output in the page (e.g. the Storyboard tab prompts, #931). RC3 does not. Every RC3 stage
only shows what the model produced:

- **Script** (`rc3-script`): brief fields are typed before the run
  (`src/components/Mithril/Rc3Script/index.tsx:158-218`). The script, beats and dialogue
  are read-only. #980 scoped this out: "a change means a rerun or a data edit"
  (`intent/980-rc3-script-cannot-be-made-or-approved/intent.md:67`).
- **Direction** (`rc3-direction`): shots are read-only. #981: "a change means a rerun"
  (`intent/981-rc3-script-has-no-direction-or-assets/intent.md:73`).
- **Storyboard** (`rc3-storyboard`): 05 frame text is read-only. #982: "a text change means a
  05 rerun" (`intent/982-rc3-shots-have-no-first-frame/intent.md:75`).
- **Video** (`rc3-video`): the only input is the cost cap
  (`Rc3Script/components/VideoSection.tsx:629`). The per-clip `providerPrompt` is
  "sent as written" (`mithril-backend/app/core/rc3_video.py:172`).

So fixing one wrong line or one bad shot means rerunning the whole model call, which costs
money and can change everything else, or editing the Firestore doc by hand. If RC3 is the
pipeline PDs use, that isn't workable.

## Proposed outcome
On sandbox, in an RC3 project, the PD can edit each stage's output in the page and keep working
without a rerun:

1. **Script:** edit beat text, dialogue lines and speakers. The story and screenplay views
   and the digest update to match.
2. **Direction:** edit shot fields.
3. **Storyboard:** edit each shot's 05 frame text, then draw or redraw the frame from the
   edited text.
4. **Video:** edit each clip's prompt before it is sent to Seedance.
5. An edit goes through the same schema check and deterministic checks as model output
   (e.g. `run_check_script`, `run_check_direction`, `check_frames`, `plan_errors`). A failure
   shows inline and blocks approval.
6. Editing an approved stage clears its approval. Downstream work built on the old digest
   shows as stale (the existing D9 digest-pin pattern). Nothing reruns on its own.
7. The model's original output stays readable next to the edit (what was generated vs.
   what the PD changed).
8. The RC3 package prompt templates (`app/prompts/rc3/`) are not editable and not changed.

## Affected users and systems
- Users: PD (primary), admin.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-script`, `rc3-direction`, `rc3-storyboard`, `rc3-video`. `rc3-sheets` is not
  in this epic.
- Backend: RC3 core modules (`app/core/rc3_{script,direction,storyboard,video}.py`) already
  expose validate / check / digest per stage. Approval and staleness live in
  `src/components/Mithril/services/firestore/rc3Runs.ts`.
- Data: `projects/{id}/rc3Runs/...`. Runs made before this change must still open and
  approve.
- Prompts: none. Templates stay as delivered (SHA256SUMS).

## Constraints
- Sandbox only, like #991. Prod is unchanged.
- One child per stage, picked up one at a time.
- Model output is never overwritten in a way that loses it.
- The approval digest must cover the edited content, so a stale downstream run can't
  pass as current.
- No auto-rerun and no new model cost from an edit. Redrawing a frame or sending a clip
  stays an explicit PD action.
- New UI copy goes through `public/translations.csv` and typed `t()`.

## Out of scope
- Editing RC3 package prompt templates.
- Editing sheets (`rc3-sheets`).
- Editing the 01 story pack (understanding).
- Auto-rerunning downstream stages after an edit.
- Prod rollout.

## Measurement
Done when, on sandbox, a PD fixes one dialogue line, one shot field, one frame text and one
clip prompt in the page, each edit passes the checks, approval re-pins to the edited digest,
and downstream stages show stale until rerun. No baseline: today no RC3 output can be edited.

Possible follow-up: count edits per run as an RC3-vs-A quality signal (how much the PD has to
fix).

## Decisions (Rafi, 2026-11-02)
- **Direction fields.** The 03 shot schema has no duration and no enum field. Shot length
  comes from `shot_lengths(script, direction)` (`app/core/rc3_video.py:53`).
  - Editable text fields: `purpose`, `entry_state`, `exit_state`, `camera_movement`, `focus`,
    `composition`, `acting`, `audio_intent`.
  - `asset_ids` is editable only through a picker over the project's linked assets.
  - `shot_id`, `scene_id` and `primary_beat_ids` are locked. Changing structure means a rerun.
- **Script structure.** Only beat text and speaker can be edited. Beats can't be added or
  removed. Shots link to beats by `primary_beat_ids`, so a text edit leaves downstream stale
  but valid, while a structural edit would make it invalid. A structural change means a 02
  rerun. Revisit if PDs ask for it often.
- **Edit record and A/B.** The package expects edits: its process table has "edit records"
  (수정 기록) (`app/prompts/rc3/README.md:36`). The PD hands in "reasons for each edit, by
  timecode" (타임코드별 수정 이유) (line 166). A changed script or direction voids the old
  hash's approval (line 111).
  - Every edit is stored next to the model original with who made it, when, the field, the
    old and new value, and an optional reason.
  - Runs with edits are tagged. The A/B reports "RC3 as generated" and "RC3 + PD edits",
    plus an edit count per stage.
- **Child order.** Script, then direction, then storyboard, then video. This follows the
  dependency chain. The shared mechanics (original vs. edit, checks, re-pinning the digest,
  marking downstream stale) are proven first where downstream exists. The core already
  supports a script edit (#980 R7). Video comes last because it has no downstream, which
  makes it the smallest child.

## Open questions
- Does stella agree that the #979 A/B reports both "as generated" and "+ PD edits"?
  (Rafi to confirm with stella)
