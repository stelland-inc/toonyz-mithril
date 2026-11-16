# Intent: A sheet drawn after Direction ran does not make the direction stale

- **Author:** Rafi Ramadhan
- **Issue:** #1024 (separate bug, related to #1022 but not a child; found while verifying #1023; RC3 test lane epic #979)
- **Type:** bug
- **Status:** accepted
- **Date:** 2026-11-16

## Problem
On RC3, Direction (stage `rc3-direction`) takes a snapshot of the sheets that exist when it runs.
If some characters, places or items have no sheet yet, the PD finishes those sheets afterwards
on `rc3-sheets`. Nothing tells the PD the direction no longer matches. The storyboard and its
frames keep being built from the old snapshot, so the new sheets are never used.

Observed (PD, 2026-11-16): ran Direction with some sheets missing; the storyboard refused to
draw frames for lack of assets. After completing all character and background sheets, the
storyboard drew frames, but the frames still showed the newly drawn entities as "no sheet" and
were drawn without them. No stale badge appeared on Direction or the storyboard.

Why, from the code:
- Direction stores `assets`, `assetSources` and `missing` from the sheets at run time
  (`create_rc3_direction_job`, `services/firestore.py` ~2250).
- A frame's reference images come only from `direction.assetSources[...].imageRef`
  (`workers/handlers/rc3_frame_generation.py:91`, `core/rc3_storyboard.py:123`). An entity with
  no source is skipped without a warning, and the direction's shots cannot list it in
  `asset_ids`. The frame's "no sheet" tag (`missing_for_shot`, `core/rc3_storyboard.py:150`)
  reads the same snapshot, so it is accurate: that frame really was drawn without the sheet.
- The sheet-change check (`rc3DirectionSheetChanges`, `services/firestore/rc3Runs.ts:219`, #1000
  D10) only looks at sheets in the direction's `sheetPin`. An entity that had no sheet is not
  pinned, so drawing it later changes nothing the check can see.

Expected: drawing a sheet for something the direction listed as missing marks that direction
stale, the same way redrawing a pinned sheet does, so the PD knows to run Direction again.

Smallest repro: run Direction on a run where one character has no sheet; draw that character's
sheet on `rc3-sheets`; open `rc3-direction`. No "sheets changed" badge; the direction still
lists the character under "Without a sheet".

## Proposed outcome
- After a sheet is drawn for an entity the direction listed as missing, that direction shows the
  same "sheets changed" state as a redrawn pinned sheet, naming the entity.
- A stale direction cannot start a storyboard, and a storyboard started before the change shows
  stale, through the existing `sheets_changed` refusal and badges. No new refusal code.
- A direction with nothing missing, and one made before #1000 (no `sheetPin`), behave as today.
- Drawing a sheet for an entity the script never uses does not mark anything stale.

## Affected users and systems
- Users: PD running the RC3 test lane (stella's package).
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-sheets`, `rc3-direction`, `rc3-storyboard`.
- Backend: the sheet-change check used by the direction and storyboard submit routes
  (`sheets_changed`, `rc3_direction_jobs.py`, `rc3_storyboard_jobs.py`); no new job type.
- Data: `rc3Runs/{run}/directions/{id}` (`missing`, `sheetPin`); old directions must still load.
- Prompts: none.

## Constraints
- Frontend and backend checks must agree (the existing `sheets_changed` gate is on both sides).
- No change to what a stale direction does once flagged: it can be read, not used (#995 D5).
- Deploy order and kill switch as for the rest of RC3; sandbox only.
- No new gate unless the design finds a real risk to old runs.

## Out of scope
- Computing `missing` live. That would fix the label but not the draw, since references come
  from the snapshot.
- Starting a new direction automatically after a sheet change (#1023 D3: a sheet change never
  auto-starts; the PD often redraws several in a row).
- Other gaps in the pin: an extra background angle other than `medium`, and prompt or reference
  edits (not pinned by design, #1000). Not checked here; listed as an open question.
- Per-shot staleness (#1022 Phase 2).

## Measurement
No baseline. First step: scan sandbox runs for directions where `missing` is non-empty and the
named entity now has a sheet, and count how many have storyboards or frames built on them.

## Open questions
- Rafi: should a brand-new entity added to the glossary after Direction ran (not in `missing`,
  not in the pin) also mark the direction stale? The report only covers entities the direction
  already listed as missing.
- Rafi: was the "sheets changed" badge missing for an extra background angle, or only for
  entities that had no sheet? That decides whether the `medium`-only angle check belongs here.
- Rafi: should a frame drawn with an entity in its `missing` list show a stronger warning
  (the tag is small), or is stale on the direction enough?
