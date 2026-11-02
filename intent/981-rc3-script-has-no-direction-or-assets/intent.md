# Intent: An approved RC3 script can't be turned into shots tied to the project's sheets

- **Author:** Rafi Ramadhan
- **Issue:** #981 (child 2 of epic #979)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-10-29

## Problem
Child 1 (#980) ends with an approved RC3 script: scenes of ordered action / dialogue / reaction
beats, with approver and version. The next RC3 step can't run in Mithril:
- **Nothing runs RC3 03 (direction).** 03 turns the approved script into shots. Its inputs are
  the script, the story view rendered from it, the brief, the story pack and allowed preset
  candidates (`app/prompts/rc3/IMPLEMENTATION.md`, stage table). Each shot claims beats in
  `primary_beat_ids`, and every beat must be claimed once, in order (`check_direction`:
  `BEAT_COVERAGE_OR_ORDER`).
- **Shots must point at real assets, and 03 can't name them.** Each shot carries `asset_ids`;
  `check_direction` fails any ID outside the asset list (`UNKNOWN_ASSET`). 03 never receives an
  asset list. RC3 fills that list with 04 (asset design), which the epic leaves out; its step 4
  links `asset_ids` after assets are fixed.
- **The project already has sheets, in another shape.** Character sheets are PropDesigner props
  with `category == "character"`; backgrounds are BgSheet documents, some carrying
  `matchedLocationId` (a glossary `L_` id, `types.ts:1177`). RC3's asset list
  (`assets.schema.json`) wants `asset_id`, `entity_ref`, `state_ref`, `kind`, `description`,
  `design_origin`, `source_refs`. The script's entity IDs come from the glossary and from 01;
  01 may create IDs no sheet has.
- **No direction view or approval.** RC3 05 (storyboard, child 3) takes an approved direction;
  RC3 README lists a PD check after direction.

## Proposed outcome
From an approved RC3 script, an admin can:
- run RC3 03 and see its `blocked` / `review` issues when it returns them, instead of shots;
- see the project's character and background sheets as RC3 assets, and which script characters
  and places have no sheet;
- read the shots: beats each covers, purpose, entry/exit state, camera, focus, composition,
  acting, audio intent, linked sheets;
- approve the direction, recording its version and approver.

Checkable:
- The saved direction passes the package's `direction` schema and `check_direction` against the
  approved script and the asset list built from the sheets.
- Each shot's `asset_ids` are filled by the server from the beats' `actor_refs` and the scene's
  place, matched to sheets. 03's inputs stay as RC3 lists them.
- A script entity with no sheet is listed, not blocking: the admin makes it in PropDesigner /
  BgSheet on the B project before storyboard.
- Direction can only start from an approved script; approving a new direction run starts with
  no approval.
- Every 03 call's raw request and response is saved.
- The A project's Direction Analysis, PropDesigner and BgSheet behave exactly as before.

## Affected users and systems
- Users: admin runs it; PD reads and approves. Regular creators see nothing.
- Pipelines and project types: text-to-video (same type as child 1).
- Stages: reads child 1's RC3 run, `prop-designer` (characters only) and `bg-sheet`; does not
  change them or `direction-analysis`.
- Backend: RC3 03 job (new job type or a step on child 1's); LLM provider layer reused.
- Data: direction, asset list, direction approval and call logs under the RC3 run data, apart
  from today's documents. Sheets are read, not written.
- Prompts: RC3 `03_direction` registered and locked (#979 exception), text as delivered.

## Constraints
- Everything from epic #979: branch `rc3-test`, additive only, admin only, RC3 text as
  delivered, typed `t()` for UI copy.
- Presets off (`preset_mode` = `off`, test C out of scope): 03 gets no preset candidates.
- Validation uses the package's schema and `check_direction` unchanged. The direction schema
  uses `anyOf`, `allOf` and `if`/`then`, same handling as child 1.
- Asset kinds: characters and backgrounds only. Objects (PropDesigner `category == "object"`)
  are not assets in this child.

## Out of scope
- RC3 04 (asset design) and making new sheets from RC3; sheets are made with today's tools.
- Storyboard and video (children 3, 4).
- Editing shots in the page; a change means a rerun.
- Costume / age / injury states: today's sheets have one look per character.

## Measurement
Done when one sandbox run on child 1's approved script produces a `ready` direction that passes
the schema and `check_direction` with sheet-linked `asset_ids`, the page shows it with any
missing sheets listed, and an approval is recorded. No baseline: 03 has never run on a real LLM,
so the first run's schema and check result is itself the first measurement; any `blocked` /
`review` result is recorded, not hidden.

## Open questions
- Which LLM runs 03: the Story Adaptation model like child 1, or the deploy's Direction
  Analysis model (what A uses for direction)? (Rafi)
- How a character sheet maps to a glossary character ID, and what happens to backgrounds
  without `matchedLocationId`. To confirm in the code before the spec. (Rafi)
- `design_origin` for existing sheets: `source` or `test_design`? Most sheets are designed for
  the test, not described in the novel. (PD)
- ~~Who fills `asset_ids`~~ Answered 2026-10-29: the server, after 03.
- ~~Missing sheet~~ Answered 2026-10-29: listed, not blocking.
- ~~Direction approval~~ Answered 2026-10-29: in the app, like the script.
- ~~Asset kinds~~ Answered 2026-10-29: characters and backgrounds.
