# Intent: The PD can't fix a line in an RC3 script without rerunning the script

- **Author:** Rafi Ramadhan
- **Issue:** #995 (child 1 of epic #994)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-02

## Problem
The script step (`rc3-script`) shows the 02 script read-only. The script is
`run.script.scenes[].beats[]`, and each beat has `kind`, `actor_refs`, `text`, `delivery`,
`source_refs` and `event_refs` (`app/prompts/rc3/schemas/adaptation.schema.json`). A wrong line,
a wrong speaker or a clumsy action description can only be fixed by a new run (01 + 02
model calls, a new script, and every other beat can change too) or by editing the Firestore
doc by hand. #980 scoped editing out (`intent/980-rc3-script-cannot-be-made-or-approved/intent.md:67`).

A hand edit is unsafe today:
- The digest is only computed by the job (`app/core/rc3_script.py:133`). A hand-edited
  `run.script` keeps the old `views.scriptDigest`, so the old approval still counts
  (`isRc3ScriptApproved`, `src/components/Mithril/services/firestore/rc3Runs.ts:71`).
- Downstream jobs read the live `run.script`, not a pinned copy: storyboard
  (`app/core/rc3_storyboard.py:48`) and video (`app/core/rc3_video.py:128`,
  `handlers/rc3_video_request_generation.py:99`). A direction doc records the
  `scriptDigest` it was made from (`app/services/firestore.py:2097`), but nothing compares
  it again after submit. So a script changed under an existing direction would feed new
  text into old shots without warning.

## Proposed outcome
On sandbox, in an RC3 project, on the script step:

1. The PD can edit a beat's `text`. For a `dialogue` beat, the PD can also change the speaker,
   picking from the run's story-pack entities. Nothing else is editable.
2. The story and screenplay views and the script digest update to the edited script.
3. A save runs the same schema check and `run_check_script` as model output. If it fails,
   the error shows on the beat and the PD can't approve. Example: `DIALOGUE_SPEAKER_COUNT`.
4. Editing an approved script clears the approval. The PD approves the edited version.
5. A direction, storyboard or video made from the old digest shows as stale and can't be
   used to submit new storyboard or video work. Nothing reruns on its own.
6. The model's original script stays readable, and the PD can reset a beat or the whole script to it. Every edit is recorded with the beat ID,
   field, old and new value, who made it, when, and an optional reason. The run is tagged as
   edited.
7. Runs made before this change open and approve as today.

## Affected users and systems
- Users: PD (primary), admin.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-script` edits. `rc3-direction`, `rc3-storyboard` and `rc3-video` show stale.
- Backend: the checks and the digest are Python only (`app/core/rc3_script.py`,
  `app/prompts/rc3/contracts.py`). Today the frontend writes only `approval`.
- Data: `projects/{id}/rc3Runs/{runId}` (`script`, `views`, `approval`, and new edit record
  fields). Direction docs keep their `scriptDigest`.
- Prompts: none. Package templates and `contracts.py` stay as delivered.

## Constraints
- Sandbox only. No new model cost: a save is a check, not a model call.
- Approval stays pinned to a digest. A stale direction must not pass as current anywhere:
  not on the page, and not in the storyboard or video submit routes.
- Beat IDs, beat order, scene fields, `kind`, `delivery`, `source_refs` and `event_refs`
  stay locked (epic #994 decision). A speaker change also keeps `delivery`.
- New UI copy goes through `public/translations.csv` and typed `t()`.
- The `rc3-test` / `sandbox` branches carry #991. This builds on them.

## Out of scope
- Adding, removing or reordering beats or scenes. That still means a 02 rerun.
- Editing scene fields (`location_ref`, `time_context`, `purpose`, `estimated_duration_sec`).
- Editing the 01 story pack, or `adaptation_changes`.
- Editing direction, storyboard or video. Those are children 2-4.
- Carrying an edit into a new run, or rebasing an existing direction onto an edited script.

## Measurement
Done when, on sandbox, a PD:
1. changes one dialogue line and one speaker on an approved run;
2. sees the views and the digest change and the approval clear;
3. sees an invalid edit blocked with its check code;
4. re-approves;
5. sees the old direction marked stale;
6. can't submit a storyboard from the stale direction;
7. still sees the original text and the edit record.

No baseline exists.

## Decisions (Rafi, 2026-11-02)
- **Speaker change versus an existing direction.** A changed speaker can leave the direction's
  `acting` pointing at the old actor (`ACTING_SCOPE`). The direction is marked stale and the PD
  reruns it. Nothing is patched.
- **Edit in place, no revisions.**
  - `run.script` stays the current script. Downstream already reads it.
  - The 02 output is frozen as a copy the first time the script is edited, and never written
    again. It is the "as generated" side of the A/B.
  - Edits go into an append-only log.
  - Reverting a beat or the whole script to the model original is an ordinary logged edit.
    It clears approval like any other edit.
  - No revision subcollection. Directions already pin the digest, so stale detection doesn't
    need one.
- **Cost before child 2.** A direction rerun (03 call) after each script fix is accepted until
  child 2 lands. Child 1 ships on its own.

## Open questions
- none
