# Intent: RC3 gives the same place a new ID each run

- **Author:** Rafi Ramadhan
- **Issue:** #1016 (child of #979; related #985, #1013, #1010)
- **Type:** bug
- **Status:** accepted
- **Date:** 2026-11-11

## Problem

RC3 prompt 01 (story understanding, `app/prompts/rc3/prompts/01_story_understanding.txt`) writes
the story pack's `locations`. Its only ID rule is line 3, "인물·장소·사건의 기존 ID를 재사용하고"
(reuse existing IDs). It does not say that a glossary place must keep its glossary `L_` ID, what to
do when a scene happens inside a glossary place, or how to write the ID of a place the glossary
lacks. The glossary is in the input (`source_bundle.glossary`, one entry per variant with `id`,
`type`, `name`, `description`), so the gap is the rule, not the data.

Prompt 02 takes its `location_ids` from the story pack (`build_editorial_contract`,
`app/core/rc3_script.py:106`), so 01's choice reaches the script, sheets, frames and clips.

Sandbox, 2026-11-10 (#985 step 11), two projects of one series, same source, one RC3 run each:

| Place | `7cgUYuQ2rWZ4i2vJcahj` | `UP4g0O8q5aE1Tos2SPUB` |
|---|---|---|
| Home | `L_HANGYEOUL_PENTHOUSE_PRESENT` (glossary) | `L_HANHYEOUL_NEWLYWED_HOME` (glossary) |
| Accident alley | `L_ACCIDENT_ALLEY_PRESENT` (glossary) | `L_ALLEY_NEAR_HOME` (not in glossary; glossary has no alley) |
| Hospital | `L_HOSPITAL_PRESENT` (glossary) | `L_HOSPITAL_ER` (not in glossary, although it has 병원 `L_HOSPITAL_PRESENT`) |

The same 3 places share 0 of 3 IDs. The home differs because the glossaries differ (#985's job).
The hospital differs only because 01 made up a part of a glossary place; no glossary or registry
fix reaches that. The #1013 audit (2026-11-06) found the same pattern for a doctor's office.

## Proposed outcome

- A place the glossary lists is written with its glossary `L_` ID, every run.
- A scene inside or in a part of a glossary place (a room, the ER, an entrance) uses that place's
  ID; a place next to it (the alley in front of a building) is its own place (spec D3);
  the finer detail (응급실, 골목 입구) is written in `locations[].facts`, not in a new ID.
- A place in the source that the glossary missed still gets an entry, with an ID starting
  `L_NEW_`, so #1013 can tell "missed by the glossary" (`L_NEW_*`) from "a part of a glossary
  place given its own ID" (any other non-glossary ID). `L_NEW_` is not for places without a
  source basis; every entry still needs `source_refs`, as the package already requires.
- On the two sandbox runs above: hospital → `L_HOSPITAL_PRESENT` in both; alley in
  `UP4g0O8q5aE1Tos2SPUB` → an `L_NEW_` ID.

## Affected users and systems

- Users: PD (place sheets and continuity across runs and episodes).
- Pipelines and project types: text-to-video, RC3 lane (#979).
- Stages: RC3 script stage (prompt 01 story understanding); downstream script, sheets, frames,
  clips consume the IDs unchanged.
- Backend: `rc3_script_generation` handler; `app/prompts/rc3_templates.py`.
- Data: story pack `locations[]` on new runs only. Old story packs keep their IDs and must still
  load.
- Prompts: `rc3_story_understanding` text and version change (backend lockfile applies).

## Constraints

- RC3 package files stay byte-identical (`SHA256SUMS.txt`, `tests/test_rc3_package.py`). Any rule
  is Mithril's own, appended after the package text, as #1010 did for language
  (`app/prompts/rc3_language.py`). Written in Korean to match the package.
- `rc3_story_understanding` bumps v2 → v3 and is relocked; prompts 02/03/05/06 unchanged.
- The story schema cannot change: `locations[]` has only `location_id`, `source_refs`, `facts`, so
  "new" can only be marked in the ID itself.
- Prompt 02's `check_script` keeps working unchanged (it checks scene place IDs against the story
  pack list only).
- No user setting; any check result goes to logs or the existing #1013 warning, not a knob.

## Out of scope

- Characters and items (`E_DOCTOR_01` vs `C_SUAS_MOTHER_UNNAMED`, #1013). Same gap, separate issue.
- Making two different glossaries agree on one place (#985, series place registry).
- Rewriting a non-glossary ID to its parent place in code after the call (which parent is
  ambiguous).
- A code check after the call that lists story-pack `location_id`s that are neither glossary IDs
  nor `L_NEW_`. Decided 2026-11-11: it ships with #1013's warning, not here.
- The A pipeline's place IDs.

## Measurement

Baseline: the two sandbox runs above (hospital 1 of 2 on glossary ID; 1 part-of ID,
`L_HOSPITAL_ER`). Re-run prompt 01 only (paid) on both projects, before and after, 3 runs each
(12 paid prompt-01 calls in all):

- share of script-used places on a glossary ID when the glossary has that place: target 100%;
- part-of IDs (non-glossary, not `L_NEW_`): must be 0;
- places in the source that the glossary missed carry `L_NEW_`: target 100%.

## Open questions

- ~~Does the post-call check ship here or with #1013?~~ Answered 2026-11-11: with #1013.
- ~~How many re-runs per project?~~ Answered 2026-11-11: 3 before and 3 after, per project.
- ~~Are glossary place IDs tagged inline in the paragraph text?~~ Answered 2026-11-11 (read-only
  probe of the two sandbox runs' `source.txt`): yes, but sparsely. 4 and 3 `L_` tags in ~310
  paragraphs, against 120+ `C_` tags; 2 of each glossary's places never appear tagged. The
  hospital is tagged once in both texts, at the same line ("여긴 L_HOSPITAL_PRESENT인 걸까"), and
  both runs cite the same paragraphs (P0287, P0294). `UP4g0O8q5aE1Tos2SPUB` wrote `L_HOSPITAL_ER`
  anyway, from "응급실" a few paragraphs on. So the model ignored an ID that was in its own input;
  a rule can point at inline tags, but the glossary list must stay the main reference, since most
  scene paragraphs carry no place tag. That project's alley is untagged ("여기 앞 골목에") and has
  no glossary entry, so it is a true miss (`L_NEW_` case).
