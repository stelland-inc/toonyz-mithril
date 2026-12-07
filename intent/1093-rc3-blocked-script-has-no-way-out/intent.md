# Intent: A blocked RC3 script run leaves the PD with no way out

- **Author:** Rafi Isakh
- **Issue:** #1093 (follow-up to #1091)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-12-07

## Problem

On the RC3 Script step (stage 40, `rc3-script`), either model call can answer `blocked` instead of a script:
- story understanding (prompt 01), with `storyIssues`;
- adaptation (prompt 02), with `scriptIssues`.

The handler then saves the run as `blocked` with no `script` and no `views`
(`rc3_script_generation.py:370-372`, `:402-404`).

Observed on sandbox, run `projects/SszdM3iiHxC1Ap230k4Z/rc3Runs/499b65de-6aa3-4ea0-8639-a30ef1c1957e`
(part 0, 2026-12-04):
- The story reading has no places (`storyPack.locations: []`). Its `unknowns` include "the specific place name
  and battlefield situation", so the text never names the place.
- Prompt 02 returned `blocked` with one script issue:
  `{code: "MISSING_LOCATION_DATA", path: "StoryPack.locations", repair_owner: "storypack", message: "StoryPack 및
  editorial_contract에 정의된 장소가 없어 … 장소 데이터 등록 및 매핑이 필요합니다."}`

What the page shows (workspace layout, `RunDetail.tsx`):
1. The status pill says "확인 필요 / Needs a look" (`rc3_script_status_blocked`).
2. The document area is empty. The tabs, the document and the approval footer all render only when
   `run.views` exists.
3. The checks panel lists the issue as a grey "Notes on the script" card (`scriptNote`, severity `info`,
   `reviewItems.ts:165-166`). It shows the model's own sentence, code and path. "Go to line" appears only when
   the path names a line (`issueLocation`), so this card has no button. The summary counts it as a note, not as
   something in the way.
4. The PD cannot do what the note asks. There is no screen to register or map a place for the story reading.

The real way forward is to write the script again: the toolbar's "Write script" button, perhaps after
changing the source text or settings. The page doesn't say so. It does work sometimes: run `38819b90` (same
project, same part, same day) came back `ready` with `L_NEW_BATTLEFIELD`.

The RC3 package expects more. `app/prompts/rc3/IMPLEMENTATION.md` step 1: "blocked는 누락 해결로 보낸다"
(blocked goes to resolving what is missing).

Scale (sandbox, read-only scan of all 111 `rc3Runs`, 2026-12-07):

| Status | Runs |
|---|---|
| ready | 102 |
| failed | 3 |
| blocked | 6 |

All 6 blocked runs:
- are from 2026-12-04, in projects `SszdM3ii` (1) and `Ti6STiVF` (5), all part 0;
- have a story reading with zero places;
- give a "location missing" reason, but under a different code each time: `MISSING_LOCATION_DATA`,
  `MISSING_LOCATION`, `LOCATION_NOT_FOUND`, `MISSING_LOCATIONS`. Some add a second reason
  (`CANNOT_ADAPT_SOURCE`, `NO_DRAMATIC_ACTION`, `INSUFFICIENT_SOURCE_PARAGRAPHS`, …).

Prompt 01 was v8 on three of them and v9 on three, so this follows the source text, not the 12-04 prompt
edit. The codes and `repair_owner` are free text in the package schemas (`adaptation.schema.json`: string,
`minLength: 1`), so the page cannot rely on a fixed list of codes.

The same source text also gave two `ready` runs in `Ti6STiVF` with zero places. Those failed
`UNKNOWN_LOCATION` and are the case #1091 fixed.

## Proposed outcome

A blocked run is shown as what it is: the model did not write a script. The page says why and offers the way
forward.

- In place of the empty document, a clear panel says that the story reading (or the script writer) stopped
  without a script. Which step stopped follows from where the issues are: `storyIssues` for prompt 01,
  `scriptIssues` for prompt 02.
- The model's issues are listed there as the reason, in its own words, with code and path as a detail. They are
  not grey notes in the side panel.
- The panel offers "Write the script again", the toolbar's run action, as on #1091's cards and disabled when
  the toolbar button is. It also says what may help before writing again: if the story text doesn't name a
  place, a person or an event, naming it in the text or the settings gives the model something to use.
- The status pill and the summary no longer suggest that a look at the page will resolve it.

Outcomes:
- A blocked run always shows the reason and at least one action that works.
- No blocked run shows only grey notes and an empty document.
- Measurable: on sandbox, the six blocked runs above each show the panel with the reason and "Write the script
  again", with no Firestore edits.

## Affected users and systems

- Users: PD.
- Pipelines and project types: RC3 only.
- Stages: Script (40), workspace layout. The stacked tool-page layout shows `storyIssues` and `scriptIssues` in
  its own lists; the spec decides whether it gets the panel too.
- Frontend: `Rc3Script/components/RunDetail.tsx` (blocked panel; passes `onRunAgain`, already wired by
  #1091), `utils/reviewItems.ts` (a blocked run's issues are the reason, not `info` notes),
  `public/translations.csv` (new strings, KO and EN).
- Backend: none expected. `status`, `storyIssues` and `scriptIssues` are already on the run doc.
- Data: none. Old blocked runs load and show the new panel.
- Prompts: none.

## Constraints

- No change to the prompts, the package under `app/prompts/rc3` (checked by `SHA256SUMS.txt`), or how the
  handler decides `blocked`.
- The model's codes are free text: no wording or behaviour may depend on one specific code such as
  `MISSING_LOCATION_DATA`. A general sentence plus the model's message must cover any code.
- "Write the script again" starts a paid run. Use the same handler and disabled state as the toolbar
  (`handleRun`, `canRun`), as #1091 does.
- New UI text goes through `t()` and `public/translations.csv`; no Korean literals in components.
- #1070's layout and #1091's cards stay as they are for ready runs.

## Out of scope

- Why prompt 01 creates no place when the text doesn't name one. That belongs to the prompt package's authors.
  It is the same pattern as the unnamed speaker (`rc3-unnamed-speaker-blocks-script`), but the fix there was
  outside the package and on a ready script; a blocked reply has no script to repair.
- A screen to add or map places, people or events in the story reading by hand.
- Retrying automatically when a run comes back blocked (cost, and the model may block again).
- `failed` runs (`run.error`), which already show an error box.

## Measurement

Open each of the six sandbox runs listed above in the Script step:
- before: an empty document, "Needs a look", grey notes, no action;
- after: the panel with the reason and "Write the script again".

Pressing it on one of them starts a run, as the toolbar does. That is one paid script call.

## Open questions

- Should the panel suggest what to change before writing again, beyond the general sentence? For example,
  when the story reading's `unknowns` mention a place, show them as "the model couldn't tell…". `unknowns` is
  also free text.
- Does the stacked tool-page layout need the panel, or is the workspace enough? It is used by the old
  workflow's projects.
- Should the status pill for `blocked` read "No script written" in place of "Needs a look"? The same key may be
  used in the runs list (check before changing).
