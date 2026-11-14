# Plan: place sets and framing first

Source: intent/rc3-a-place-is-one-camera-relative-picture/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_PLACE_SETS_ENABLED` | off (on in `rc3.v2`) | Everything in the intent. The frontend reads it as `placeSets`. |

## Data

| Where | What |
|---|---|
| `projects/{p}/rc3Places/{backgroundId}` | `elements[{element, identity, wall}]`, `zones{label: wall}`, `light`, version, editor. |
| `projects/{p}/rc3PeopleChecks/{sha1(image)}` | `people`, `where`, `status` (`pass` or `fail`). |
| Background `angles[view:*]` | `faces`, `peopleCheck`. |
| Frame doc | `placeSet` per background asset: `wall`, `view`, `reason`, `people`. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_places.py` (new) | Record schema and cleaning, `set_block`, `SET_RULE`, `wall_for_zone`, `faced_wall`, `pick_plate`, people result. |
| `app/prompts/rc3_place_read.py` (new) | Record and people-check prompts. |
| `app/services/rc3_places.py` (new) | `people_check` (cached), `read_record`, `place_sources`. |
| `app/api/routes/rc3_places.py` (new) | `GET`, `/read`, `/record`, `/faces`, `/people`. |
| `app/core/rc3_zone_views.py`, `app/services/rc3_background_views.py` | `faces` and `peopleCheck` on views; a people check after every view draw. |
| `app/core/rc3_shot_spec.py` | `zones` on the spec. |
| `app/models/reference_roles.py`, `app/prompts/image.py` | The `continuity` role and note. |
| `app/core/rc3_visual_qa.py` | The place question against the record. |
| `app/workers/handlers/rc3_frame_generation.py` | Plate swap, SET block and rule, continuity role, record to the check, `placeSet`. |
| `src/lib/rc3/rc3Places.ts`, `src/app/api/rc3-places/[[...action]]/route.ts`, `components/PlaceSetPanel.tsx`, `steps/Rc3SheetsStep.tsx` | Client, proxy and panel (record editor, plate walls, people checks). |
| `public/translations.csv` | 21 keys. |

## Verification

- **Backend:** `tests/test_rc3_places.py` (13). Frame, spec, state, visual QA, world, profile, identity, clip, direction, approvals, view and role suites: 345 passed.
- **Frontend:** `PlaceSetPanel.test.tsx` (4) and the steps: 54 passed. `tsc` is clean.
- **Pending (paid, by the PD):**
  - Read the S02 room record: 1 vision call.
  - Draw about 4 plates and tag their walls.
  - Draw 6 S02 keyframes with different `toward`.
  - Check: at least 90 % follow FRAMING, the door identity is stable, 0 duplicated fixed elements, 0 people in plates (VIS-T03..T04, T22..T25).
