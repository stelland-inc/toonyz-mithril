# Intent: RC3 Direction starts before the PD can draw the sheets it needs

- **Author:** Rafi Ramadhan
- **Issue:** #1025 (child of #1022, next to #1023; cause of #1024's normal path)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-16

## Problem

Since #1023, approving the script starts Direction (`rc3-direction`) at once
(`useRc3AutoStart.ts`, trigger `script_approval`). The sheets step (`rc3-sheets`) stays locked
until the script is approved (`Rc3SheetsStep.tsx`, `rc3_step_approve_script_first`). So on a fresh
run the PD has no point at which to draw sheets before Direction runs: every script entity with no
sheet in the project yet lands in the direction's `missing` list
(`create_rc3_direction_job`, `services/firestore.py` ~2259).

The PD then draws those sheets and, with #1024, the direction goes stale. The normal path is:
approve the script, an auto-started direction runs, sheets are drawn, the PD runs Direction again.
That is two direction calls per run (~$0.08 each, #1023), the first one always thrown away, and
any PD shot edits on it are lost (#1024 option (a)).

Evidence: the #1024 baseline (sandbox, 2026-11-16) found 7 of 19 directions with a `missing` entry
that now has a sheet. The prompt 03 input carries no sheets (`direction_payload`); only the asset
snapshot depends on them, so starting Direction early gains nothing.

Smallest repro: new RC3 run in a project with no character sheets; approve the script. A direction
job starts with every character under "Without a sheet".

## Proposed outcome

On sandbox, in an RC3 project (`text-to-video-rc3`, `webnovel-trailer-rc3`):

1. Approving the script starts Direction, as #1023 does, only when every script character and
   place would have a sheet (the direction's `missing.characters` and `missing.locations` would be
   empty). A missing item sheet does not hold it (D1).
2. Otherwise the approval is saved and nothing starts. The direction step names the characters and
   places that still need a sheet and points the PD to `rc3-sheets`. Backgrounds that have an image
   but no place are listed apart, as "link to a place on Sheets" (D3).
3. Before approving, the approve control says which of the two will happen (#1023 D2), for example
   "Approve and start direction" vs "Approve (3 sheets needed first)".
4. Drawing the last missing sheet starts nothing (#1023 D3). The PD starts Direction with the
   existing button.
5. The PD can still start Direction by hand while sheets are missing, as today. This is also the
   path for a run with a character that will never get a sheet (D2).
6. A run whose sheets already exist (for example from an earlier run in the same project) behaves
   exactly as #1023: approval starts Direction.
7. Directions, runs and auto-start locks made before this change open and behave as today.

## Affected users and systems

- Users: PD.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-script` (approve control), `rc3-sheets`, `rc3-direction`.
- Backend: `rc3_direction` submit with `auto` (`create_rc3_direction_job`); no new job type.
- Data: run and direction docs under `projects/{p}/rc3Runs/{r}`; #1023 auto-start lock docs.
  Old docs must load unchanged.
- Prompts: none.

## Constraints

- Only the `script_approval` auto-start changes. Storyboard and plan auto-starts (#1023 outcomes
  2, 3) are untouched.
- "Has a sheet" must use the same test as the direction snapshot (`sheet_exists`, #1024 S3), or the
  approve control and the direction disagree.
- The backend must hold the rule too; the page alone is not enough (two tabs, a stale page).
- No per-PD or per-project toggle (technical behavior is a backend default). Any new gate defaults
  OFF. RC3 kill switch as today.
- #1024's stale check stays as the safety net for sheets drawn after a direction exists.

## Out of scope

- Auto-starting Direction when the last missing sheet is drawn (#1023 D3).
- Moving the sheet snapshot from Direction to the storyboard (option 2 in the #1024 discussion).
- A no-model relink of an existing direction's assets (rejected in #1024).
- Unlocking `rc3-sheets` before the script is approved.

## Measurement

Baseline: on sandbox, the share of directions with `autoStart.trigger == "script_approval"` whose
`missing` was non-empty at creation, and how many of those runs have a later direction on the same
`scriptDigest`. Not taken yet; first step (can extend `audit_rc3_missing_sheets.py`).

Done when, on sandbox:
- No new auto-started direction has a non-empty `missing.characters` or `missing.locations`.
- Approving a script with sheets missing starts nothing and shows the missing names; drawing them
  and clicking start makes one direction that is current under #1024.
- A run with all sheets drawn still auto-starts on approval.

## Decisions

Answered 2026-11-16 by Rafi Ramadhan.

- **D1 What holds the auto-start:** characters and places only. A missing item sheet does not;
  items came later (#999) and many never get a sheet. An item sheet drawn after Direction still
  makes it stale through #1024.
- **D2 A character that never gets a sheet** (an extra, a voice-only part): accepted. That run
  never auto-starts; the PD clicks the existing start button. No "no sheet needed" mark and no
  second approve action.
- **D3 Unlinked backgrounds:** listed apart from missing places, as "link to a place on Sheets".
  No guess from the name of which place a background belongs to (`build_assets` never matches by
  name).

## Open questions

- None for the product owner.
