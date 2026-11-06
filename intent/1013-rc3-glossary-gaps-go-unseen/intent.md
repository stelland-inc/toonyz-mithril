# Intent: RC3 hides script characters and places the glossary missed

- **Author:** Rafi Ramadhan
- **Issue:** #1013 (child of #979)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-06

## Problem

The IdConverter glossary does not list every character, place and item in a source text. When an
RC3 excerpt needs one the glossary missed, prompt 01 (story understanding) gives it an ID of its own,
and the script uses that ID like any other. Nothing tells the PD.

- Prompt 01 receives the glossary and is told to reuse its IDs
  (`app/prompts/rc3/prompts/01_story_understanding.txt:3`). Nothing checks which IDs came from the
  glossary. The story pack's IDs go straight into the editorial contract
  (`app/core/rc3_script.py:106`), then into the script, the sheets step and the direction.
- On the sheets step (`rc3-sheets`) such a character still gets a row, labelled with the name the
  model gave it (`src/components/Mithril/Rc3Script/utils/sheets.ts:205`). It looks exactly like a
  glossary character. The PD cannot see that the glossary has a gap, or that the same person may
  have two rows.
- The ID the model picks has no fixed form and is not stable: `E_DOCTOR_01` and `E_SANGWOO_01` next
  to `C_SUAS_MOTHER_UNNAMED`; 이그니스 is `C_IGNIS_SPIRIT` in run `9eac4edd` and `E_IGNIS_PRESENT` in
  run `c49d029e` of the same project (`mJAIrIoSgLEMrrXw3yvl`).

Sandbox audit, 2026-11-06 (read-only; 6 projects, 11 RC3 runs with a story pack; glossary read as it
is today):

- 162 story-pack IDs; 17 are not in the project's glossary.
- **6 are used by the script** (a beat actor or a scene place), so they get a sheet row and reach
  frames and clips. All 6 are in the source text; the glossary missed them:

  | ID | Name | Source |
  |---|---|---|
  | `C_SUAS_MOTHER_UNNAMED` | 수아의 어머니 | P0023 + 3 more |
  | `E_DOCTOR_01` | 의사 | P0012 + 1 |
  | `L_DOCTOR_OFFICE_01` | (doctor's office) | P0012 + 1 |
  | `C_ASCENSIO_FACTION` | 황태자파 | P0042 + 2 |
  | `E_IGNIS_PRESENT` | 이그니스 (불의 정령왕) | P0105 |
  | `C_MCD_GUARDS_PRESENT` | 마법 통신부 기사들 | P0240 + 12 |

  Mostly minor or unnamed roles; one named character (이그니스).
- **11 are lore only**: in the story pack as context, used by no beat or scene, so no sheet, frame
  or clip (e.g. `G_FONTANA_FAMILY` 폰타나 공작가, `L_ATIEN_EMPIRE_PRESENT`, `C_JENIS_PAST`).
- Same source text rerun in one project: identical glossary IDs both times (two pairs).

The gap is found today only when a frame or clip looks wrong: a character drawn with no sheet, or
one person drawn from two sheets.

## Proposed outcome

- For every RC3 run, the PD can see which characters, places and items **the script uses** are not
  in the project's glossary, before drawing sheets. "Uses" means a beat actor, a scene place, or an
  item the script reaches; these are exactly the IDs that get a sheet row.
- Lore-only story-pack IDs are not shown anywhere.
- Each entry shows the name and facts from the story pack first, with the ID in small text, in
  plain words: e.g. "In the script, not in the glossary: 의사, 수아의 어머니 — these get sheets but
  have no glossary entry."
- **Script step (`rc3-script`):** the count and the list, next to the check errors.
- **Sheets step (`rc3-sheets`):** the same entries, as a "not in glossary" badge on their rows. One
  set, shown in two places.
- Worked out on load from the stored story pack, script and today's glossary, so runs made before
  this change show it too, and adding the character to the glossary clears it.
- Warning only and view only: it never blocks script approval, sheets, direction or video, and the
  PD cannot dismiss it in this change.
- A run whose script uses only glossary IDs shows nothing.

## Affected users and systems

- Users: PD.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-script`, `rc3-sheets`.
- Backend: none expected (computed on load from data the pages already read).
- Data: read only. `projects/{projectId}/rc3Runs/{runId}` story pack and script, and the IdConverter
  glossary; no new fields.
- Prompts: none. `app/prompts/rc3/` is the checksum-locked package and stays unchanged.

## Constraints

- Warn-only. `checkErrors` blocks approval, so the warning must not live there.
- The RC3 package files are not edited.
- No extra LLM call and no added cost per run.
- Accepted (Q2): the list follows today's glossary, not the glossary the run was made with. A
  glossary regenerated after a run can make a run's reused ID show as "not in the glossary"; the
  sheets step already reads today's glossary the same way.

## Out of scope

- Making the glossary catch these characters in the first place (IdConverter detection).
- Adding a missing character to the glossary, or linking it to a glossary ID, from the RC3 pages.
- Stabilising the ID the model picks for a missing character (이그니스 across runs).
- Cross-project drift of glossary IDs (#984 characters, #985 places).
- Changing prompt 01.
- Dismissing an entry (per run or per project). Add later if PDs ask.
- Lore-only IDs (11 of 17 on the baseline): harmless, they only feed the model's own story
  understanding. Not listed, not even behind a "show all"; the full story pack stays on the run doc
  for debugging.

## Measurement

Baseline above (sandbox, 2026-11-06): 17 story-pack IDs not in the glossary across 11 runs, 6 of
them used by the script. After the change, on the same runs: exactly those 6 appear for their run,
the 11 lore-only IDs do not, and no glossary ID does (0 false entries). Re-run on prod once RC3 runs
exist there. The same count, tracked over time, is a measure of glossary recall for #984.

## Open questions

Answered 2026-11-06 (Rafi):

1. Where shown: both steps — list on `rc3-script`, badge on `rc3-sheets` rows.
2. When computed: on load, from today's glossary.
3. Which: characters, places and items the script uses. Lore-only IDs (including the `G_` group)
   are not shown; listing all 17 would bury the 6 that matter.
4. Dismiss: no, view only.
5. Framing: these are real source characters the glossary missed, not inventions; only their ID is
   model-chosen.

None open.
